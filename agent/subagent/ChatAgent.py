# 我们创建一个sub agent来聊天
# chat agent要能够和用户聊天
# 持久化用户的对话

import os
from langchain.agents import create_agent
from langchain.agents.middleware import SummarizationMiddleware
from llm import create_chat_model
from langchain_core.messages import HumanMessage, BaseMessage, AIMessage

from table.movies import MovieDetails




class ChatAgent:
    def __init__(self,model=None):
        '''

        :param model: DeepSeek chat model
        :param Max_Keep_Message: max msg to keep in msg window,if oversize summary msg
        '''
        # 我们最多在一次会话当中，保存30个对话

        self.__model = create_chat_model(model=model, timeout=120)
        dialogue_system_prompt = '''
            你是一个电影推荐系统的对话模块：
                功能： 你应该尽可能的发掘用户的电影偏好
                      你应该能够引发用户的观影兴趣
                      你应该能够引导话题
                      你应该能够和用户进行闲聊
        '''
        self.__dialogueAgent = create_agent(
            model=self.__model,
            system_prompt=dialogue_system_prompt,
        )
        movie_describe_prompt = """
            你是一个电影推销专家，能够根据用户的历史对话和给定的电影，生成一段话来像用户推荐电影。输出的对话为中文。请尽可能的为每一个电影进行推荐。但输出长度不要过长。
            **如果出现电影名称，演员名称或者导演名称，请使用原本的语言名称。不要将电影名称，演员和导演翻译成中午**
        """
        self.__movieAgent = create_agent(
            model=self.__model,
            system_prompt=movie_describe_prompt,
        )


    def dialogue(self,msg:list[BaseMessage])->AIMessage:
        # 简单的进行一次对话
        response = self.__dialogueAgent.invoke({'messages':msg})
        # 将消息持久化
        return response['messages'][-1]

    def movieDescription(self,msg:list[BaseMessage],movies: list[MovieDetails])->AIMessage:
        # 生成对电影的描述，这里传递轻量消息
        movieJson = [f'第{i}条电影为：\t'+m.model_dump_json() for i,m in enumerate(movies)]
        moviesDetails = f"总共有{len(movies)}条电影，请为这些电影都生成推荐理由。推荐的电影为："
        moviesDetails += '\n'.join(movieJson)
        msg.append(HumanMessage(content=moviesDetails))
        response = self.__movieAgent.invoke({'messages':msg})
        return response['messages'][-1]










