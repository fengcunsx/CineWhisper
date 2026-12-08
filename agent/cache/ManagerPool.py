from threading import Lock
import asyncio
from sqlalchemy import create_engine
from reptile.RAG import EmbeddingMovies
from cache.MsgCacheLayer import MsgCacheLayer
from cache.ManagerSession import ManagerSession
from cache.ProfileMerger import ProfileMerger
from subagent.Manager import Manager


class ManagerPool:
    """
    Manager 实例池
    - 支持懒加载，按需创建
    - 有最大容量限制
    - 复用数据库连接池、FAISS 索引和 MCP client
    """
    def __init__(self, cache: MsgCacheLayer, max_size: int = 10, movieUrl: str = None,
                 alsUrl: str = "http://localhost:8000/mcp", alsTransport: str = "streamable_http",
                 idle_timeout: int = 300, merge_check_interval: int = 60,
                 **manager_kwargs):
        """
        :param cache: MsgCacheLayer 实例
        :param max_size: 最大池容量
        :param movieUrl: movie db url
        :param alsUrl: ALS MCP server URL
        :param alsTransport: ALS MCP transport
        :param idle_timeout: 会话空闲超时时间（秒），超时后合并 profile
        :param merge_check_interval: 合并检查间隔（秒）
        :param manager_kwargs: Manager 构造参数
        """
        self._cache = cache
        self._max_size = max_size
        self._movieUrl = movieUrl
        self._alsUrl = alsUrl
        self._alsTransport = alsTransport
        self._manager_kwargs = manager_kwargs
        self._pool = []
        self._lock = Lock()

        # 预创建共享资源
        self._engine = create_engine(movieUrl)

        # ProfileMerger
        self._profile_merger = ProfileMerger(
            profile_cache=self._cache._profile_cache,
            idle_timeout=idle_timeout,
            check_interval=merge_check_interval,
        )

        # 延迟加载
        self._rag = None
        self._alsClient = None

    @property
    def engine(self):
        """获取数据库 engine"""
        return self._engine

    @property
    def rag(self):
        """获取 FAISS 索引，延迟加载"""
        if self._rag is None:
            self._rag = EmbeddingMovies().run()
        return self._rag

    @property
    def alsClient(self):
        """获取 MCP ALS client，延迟加载"""
        if self._alsClient is None:
            from langchain_mcp_adapters.client import MultiServerMCPClient
            self._alsClient = MultiServerMCPClient(
                {
                    "recommend": {
                        "url": self._alsUrl,
                        "transport": self._alsTransport,
                    },
                }
            )
        return self._alsClient

    def get(self, user_id: str, session_id: int) -> tuple[Manager, ManagerSession]:
        """获取 manager + 绑定 session"""
        with self._lock:
            if self._pool:
                # 池中有空闲，复用
                manager = self._pool.pop()
            elif len(self._pool) < self._max_size:
                # 池空但未满，创建新的
                session = ManagerSession(user_id, session_id, self._cache)
                manager = Manager(
                    session=session,
                    movieUrl=self._movieUrl,
                    engine=self._engine,
                    rag=self.rag,
                    alsClient=self.alsClient,
                    profile_cache=self._cache._profile_cache,
                    **self._manager_kwargs
                )
                manager.bind_session(session)
                return manager, session  # Manager.__init__ 存的 session 和返回的是同一个对象
            else:
                # 池空且已满，抛异常
                raise RuntimeError(f"ManagerPool exhausted: max_size={self._max_size}")

        # 复用 manager 的情况：绑定新 session（Manager.__init__ 存的 session 已被 unbind_session 清除）
        session = ManagerSession(user_id, session_id, self._cache)
        manager.bind_session(session)
        return manager, session

    def put(self, manager: Manager):
        """归还 manager 到池中（不是会话结束，不触发合并）"""
        with self._lock:
            if len(self._pool) < self._max_size:
                manager.unbind_session()
                self._pool.append(manager)
            else:
                # 超过容量，不回收，让其被 GC
                pass

    def end_session(self, user_id: str, session_id: int):
        """
        会话结束，触发 profile 合并
        - 由 Go 端在会话结束时显式调用
        """
        self._profile_merger.on_session_end(user_id, session_id)

    def start_idle_checker(self):
        """启动空闲会话合并检查"""
        import threading
        thread = threading.Thread(target=self._run_idle_checker, daemon=True)
        thread.start()

    def _run_idle_checker(self):
        """运行空闲检查循环"""
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        loop.run_until_complete(self._profile_merger.start_idle_checker())

    @property
    def cache(self) -> MsgCacheLayer:
        """获取 cache 实例"""
        return self._cache

    @property
    def profile_merger(self) -> ProfileMerger:
        """获取 ProfileMerger 实例"""
        return self._profile_merger


if __name__ == '__main__':
    from .config.settings import DB_URL, MSG_URL, REDIS_HOST, REDIS_PORT, REDIS_DB, REDIS_PASSWORD, REDIS_SESSION_TTL
    from .subagent.Manager import Manager, ManagerState

    cache = MsgCacheLayer(
        redis_host=REDIS_HOST,
        redis_port=REDIS_PORT,
        redis_db=REDIS_DB,
        redis_password=REDIS_PASSWORD,
        redis_ttl=REDIS_SESSION_TTL,
        msg_url=MSG_URL,
    )

    # 测试 1: 池满后拒绝
    print("=== 测试 1: 池满后拒绝 ===")
    pool = ManagerPool(cache=cache, max_size=2, movieUrl=DB_URL, lightWindow=3)

    m1, s1 = pool.get("1", 1)
    m2, s2 = pool.get("2", 2)
    print(f"获取了 2 个 manager")

    try:
        m3, s3 = pool.get("3", 3)
        print("ERROR: 应该抛出异常")
    except RuntimeError as e:
        print(f"正确拒绝: {e}")

    # 测试 2: 归还复用
    print("\n=== 测试 2: 归还复用 ===")
    pool.put(m1)
    m3, s3 = pool.get("3", 3)
    print(f"复用了归还的 manager，session_id={m3.session_id}")

    # 测试 3: 完整对话流程
    print("\n=== 测试 3: 完整对话 ===")
    m, s = pool.get("1", 103)
    state = ManagerState(inputMsg="下午好，推荐一部好看的电影")
    response, movies = m.run(state)
    print(f"AI 回复: {response.content[:50]}...")
    print(f"推荐电影数: {len(movies)}")
    pool.put(m)