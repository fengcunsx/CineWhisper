from langchain.agents import create_agent
from llm import create_chat_model
from langchain_core.messages import HumanMessage, ToolMessage, AIMessage
from langchain_mcp_adapters.client import MultiServerMCPClient
import os
import asyncio




async def main():
    # 创建一个客户端来管理所有的tools
    client = MultiServerMCPClient(
        {
            "recommend": {
                "url": "http://localhost:8000/mcp",
                "transport": "streamable_http",
            },
            # "recommend": {
            #     "command": "python",
            #     "args": ["./recommendServer.py"],
            #     "transport": "stdio",
            # },
        }
    )

    tools = await client.get_tools() # 服务器返回所有tools的完整描述（name + description + schema）。
    print(tools)
    model = create_chat_model(model=None, timeout=120)
    agent = create_agent(model, tools)
    # agent = model.bind_tools(tools)
    # response = await agent.ainvoke({"messages": [HumanMessage("请为用户 138493 推荐电影，返回电影ID")]},debug=False)
    response = await agent.ainvoke({"messages": [HumanMessage("请为用户 150000 推荐电影，返回电影ID")]},debug=False)
    print(response['messages'][-1])
    print(response['messages'])
    res = await agent.ainvoke( {"messages": [AIMessage(content='', additional_kwargs={'tool_calls': [{'function': {'arguments': '{"userID": "150000"}', 'name': 'recommend'}, 'id': 'call_-8059565021376935680', 'index': 0, 'type': 'function'}]}, tool_calls=[{'name': 'recommend', 'args': {'userID': '150000'}, 'id': 'call_-8059565021376935680', 'type': 'tool_call'}])]})
    print(res)

if __name__ == '__main__':
    asyncio.run(main())
