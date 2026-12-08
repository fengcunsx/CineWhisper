# zhipu ai不能结构化的输出pydantic的数据
# 为了避免每次重复的写json解析，我们能这里定义了middlreware
import asyncio
import json
import re

from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langchain.agents.middleware.types import StateT, hook_config, AgentState, ModelCallResult
from langchain.messages import SystemMessage
from typing import Callable, Any, Type, TypeVar, Generic, Awaitable
import os
from llm import create_chat_model

from langchain_core.messages import HumanMessage, AIMessage, ToolMessage
from langgraph.prebuilt.tool_node import ToolCallRequest

from langgraph.runtime import Runtime
from langgraph.types import Command
from langgraph.typing import ContextT
from pydantic import BaseModel, Field, ValidationError
from typing_extensions import NotRequired

T = TypeVar('T')

class Out(BaseModel):
    info :str = Field(description='返回的内容')

class CustomState(AgentState):
    structured_response : NotRequired[Out] # 结构化的pydantic basemodel的输出
    pending : NotRequired[bool] # 是否在解析输出阶段
    tries_left : NotRequired[int] # 尝试解析的次数
    errors : NotRequired[list[str]] # 解析失败的错误
    original_output_len: NotRequired[int]


class StructOutMiddleware(AgentMiddleware[CustomState],Generic[T]):
    state_schema = CustomState

    def __init__(self, output_examples : dict[str,T],format_model=Type[BaseModel], max_try:int =4,model=None):
        '''
        :param output_examples: 字典形式的输出规则，key为input，basemodel为输出的basemodel
        :param max_try: 解析尝试次数
        :param format_model: 要输出的pydantic basemodel
        :param model: 用来解析的模型，默认是zhipu的快速低价模型
        '''
        self.output_examples = output_examples
        self.format_model=format_model
        self.default_max_try = max_try
        self.model = model

    def __wrap_tool_call_tool(
        self,
        request: ModelRequest,
    ) -> ModelRequest:
        '''修改要放到warp里边'''
        pending = request.state.get('pending', False)
        if pending:
            # overwrite prompt
            errors = request.state.get('errors', [])
            out_example = '\n\n'.join(
                [f'{k} \n output: {v.model_dump_json()}' for k, v in self.output_examples.items()])
            strict_prompt = f"""
               你是一个专业的信息提取助手。**提取最后一条消息为指定的格式**
               你必须严格按照以下 JSON 格式输出结果，**不要输出任何其他文字、解释、markdown、代码块标记**。
               如果某个字段无法提取，请填 null。
               输出必须是纯 JSON 对象，不能有多余内容。

               输出格式必须为以下结构，并严格遵守字段名与类型，输出格式和一些样例输出：
               {out_example}

               请避免这些问题，如果有：
               {'\n'.join(errors)}"""

            request = request.override(system_message=SystemMessage(strict_prompt))
            # 换个快点的模型,快速低价模型
            request = request.override(
                model=create_chat_model(model=self.model, timeout=120))
            # 保证幂等，仅仅保存最新的消息
            if request.state['tries_left'] == self.default_max_try:
                msg_str = request.messages[-1].content
            else:
                msg_str = request.messages[-2].content
            request = request.override(messages=[HumanMessage(content=msg_str)])
        return request

    def wrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], ModelResponse],
    ) -> ModelResponse:
        r = self.__wrap_tool_call_tool(request)
        return handler(r)

    async def awrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], Awaitable[ModelResponse]],
    ) -> ModelCallResult:
        r = self.__wrap_tool_call_tool(request)
        return await handler(r)

    def __after_model_tool(self, state: StateT) -> dict[str, Any] | None:
        pending = state.get('pending', False)
        # 如果是在格式解析阶段
        if pending:
            # 尝试解析
            raw_text = state["messages"][-1].content
            # 尝试从输出中提取 JSON（智谱有时会包在 ```json ``` 里）
            json_str = raw_text.strip()
            if json_str.startswith("```json"):
                json_str = json_str[7:-3].strip()
            elif json_str.startswith("```"):
                json_str = json_str[3:-3].strip()

            # 正则兜底：找第一个 { ... }
            match = re.search(r'\{.*\}', json_str, re.DOTALL)
            if match:
                json_str = match.group(0)

            # # 我们尝试失败一次
            # if state["tries_left"] == self.default_max_try:
            #     json_str = json_str[2:]

            try:
                validated = self.format_model.model_validate_json(json_str)  # Pydantic 验证
                state["structured_response"] = validated
                state["jump_to"] = "end"  # 强制结束 agent 循环
                return state
            except ValidationError as e:
                state["errors"].append("上次的解析结果\t:{}".format(json_str) + "\t发生了错误" + str(e))
            except json.JSONDecodeError as e:
                state["errors"].append(
                    "上次的解析结果\t:{}".format(json_str) + "\t发生了错误 json_decode_error:" + str(e))
            except Exception as e:
                state["errors"].append(
                    "上次的解析结果\t:{}".format(json_str) + "\t发生了错误 :" + str(e))
            state["tries_left"] -= 1
            structured_response = state.get("structured_response", None)
            if state["tries_left"] <= 0 or structured_response is not None:
                state["jump_to"] = "end"  # 强制结束 agent 循环
            else:
                state["jump_to"] = "model"
            return state  # 继续 agent loop

    @hook_config(can_jump_to=["end",'model'])
    def after_model(self, state: StateT, runtime: Runtime[ContextT]) -> dict[str, Any] | None:
        return self.__after_model_tool(state)

    @hook_config(can_jump_to=["end", 'model'])
    async def aafter_model(
        self, state: StateT, runtime: Runtime[ContextT]
    ) -> dict[str, Any] | None:
        return self.__after_model_tool(state)


    def __after_agent_tool(self, state: StateT):
        # 如果是运行完了，那就尝试解析
        pending = state.setdefault('pending',False)
        if not pending:
            state['pending'] = True
            state['errors'] = []
            state['original_output_len'] = len(state['messages'])
            state['jump_to']='model'
            state['tries_left'] = self.default_max_try
            return state
        else:
            return None

    @hook_config(can_jump_to=["model"])
    def after_agent(self, state: StateT, runtime: Runtime[ContextT]):
        return self.__after_agent_tool(state)

    @hook_config(can_jump_to=["model"])
    async def aafter_agent(self, state: StateT, runtime: Runtime[ContextT]):
        return self.__after_agent_tool(state)



if __name__ == '__main__':
    import os
    from langchain.agents import create_agent
    from llm import create_chat_model

    model = create_chat_model(model=None, timeout=120)
    messages = [HumanMessage('早上好'),AIMessage("早上好"),HumanMessage("今天怎么样？")]
    agent = create_agent(system_prompt='你是一个开心的agent,治愈人们的心灵', model=model, debug=True, middleware=[StructOutMiddleware(output_examples={'我喜欢吃西瓜':Out(info='我喜欢吃西瓜')}, format_model=Out)])
    # res = agent.invoke({'messages':messages})
    res = asyncio.run(agent.ainvoke({'messages':messages}))
    print(res)
    print(res['structured_response'])
    print(res['messages'][-1])
    print(len(res['messages']))
    # print("*************************************************************************")
    # # middle 修改的system prompt并不会一直存在，在下一个聊天的时候就会改回来
    # res = agent.invoke({'messages': messages})
    # print(res)

