import time
from concurrent import futures
import grpc

from agent.movieAGI import createAgentPool, get_pool
from agent.subagent.Manager import ManagerState
from agent.config.settings import GRPC_PORT
from agent.rpc.python import agent_pb2
from agent.rpc.python import agent_pb2_grpc
from agent.rpc.python.agent_pb2_grpc import AgentServicer


class ChatAgentService(AgentServicer):
    def __init__(self, pool_size: int = 10, debug: bool = False):
        super().__init__()
        self._pool = createAgentPool(pool_size=pool_size, debug=debug)
        self._debug = debug

    def Chat(self, request, context):
        user_id = request.user_id
        session_id = request.session_id
        inputMsg = request.message

        manager, session = self._pool.get(user_id, session_id)
        try:
            state = ManagerState(inputMsg=inputMsg)
            response, movies, theme_id = manager.run(state)
            movie_ids = [str(m.id) for m in movies]
            print(f"theme_id={theme_id}")
        finally:
            self._pool.put(manager)

        if self._debug:
            print(f"user_id={user_id}, session_id={session_id}")
            print(f"response: {response.content}")
            print(f"movies: {movie_ids}")


        _theme_id = theme_id
        result = agent_pb2.ChatResponse(
            message=response.content,
            should_recommend=True if len(movie_ids) > 0 else False,
            recommend_movies=movie_ids,
            theme_id=_theme_id,
        )
        return result


def serve():
    # 创建服务器，绑定线程池
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=10))

    # 绑定服务到服务器
    agent_pb2_grpc.add_AgentServicer_to_server(ChatAgentService(pool_size=10, debug=True), server)

    # 监听端口
    server.add_insecure_port(f'[::]:{GRPC_PORT}')

    server.start()
    print(f'start server:\tListening on port {GRPC_PORT}')

    try:
        while True:
            time.sleep(86400)
    except KeyboardInterrupt:
        server.stop(0)


if __name__ == '__main__':
    serve()
