# 总的movieAGI
from cache.ManagerPool import ManagerPool
from subagent.Manager import ManagerState
from config.settings import DB_URL, MSG_URL, REDIS_HOST, REDIS_PORT, REDIS_DB, REDIS_PASSWORD, REDIS_SESSION_TTL
from cache.MsgCacheLayer import MsgCacheLayer
import logging

_pool = None


def createAgentPool(pool_size: int = 10, **manager_kwargs) -> ManagerPool:
    """创建 Manager 实例池"""
    global _pool
    cache = MsgCacheLayer(
        redis_host=REDIS_HOST,
        redis_port=REDIS_PORT,
        redis_db=REDIS_DB,
        redis_password=REDIS_PASSWORD,
        redis_ttl=REDIS_SESSION_TTL,
        msg_url=MSG_URL,
        db_url=DB_URL,
    )
    _pool = ManagerPool(
        cache=cache,
        max_size=pool_size,
        movieUrl=DB_URL,
        **manager_kwargs
    )
    # 启动空闲会话合并检查
    _pool.start_idle_checker()
    return _pool


def get_pool() -> ManagerPool:
    """获取全局 pool"""
    global _pool
    if _pool is None:
        _pool = createAgentPool()
    return _pool


def callAgent(user_id: str, session_id: int, msg: str) -> tuple:
    """
    进行一次对话
    :return: (response, movie_ids)
    """
    pool = get_pool()
    manager, session = pool.get(user_id, session_id)
    try:
        state = ManagerState(inputMsg=msg)
        response, movies,theme_id = manager.run(state)
        movie_ids = [str(m.id) for m in movies]
        return response, movie_ids,theme_id
    finally:
        pool.put(manager)


if __name__ == '__main__':
    import time

    # print("=== MovieAGI 测试用例 ===\n")
    u_id = "6"
    # # 测试 1: 单次对话 (推荐)
    # print("--- 测试 1: 单次对话 (推荐) ---")
    # start = time.time()
    # response, movie_ids = callAgent(u_id, 1, "下午好，推荐一部好看的电影")
    # print(f"AI 回复: {response.content[:80]}...")
    # print(f"推荐电影: {movie_ids}")
    # print(f"耗时: {time.time() - start:.2f}s\n")
    #
    # # 测试 2: 同一 session 继续对话
    # start = time.time()
    # print("--- 测试 2: 同一 session 继续对话 ---")
    # response, movie_ids = callAgent(u_id, 1, "再来一部喜剧")
    # print(f"AI 回复: {response.content[:80]}...")
    # print(f"推荐电影: {movie_ids}")
    # print(f"耗时: {time.time() - start:.2f}s\n")
    #
    # # 测试 3: 用户画像侧写
    # start = time.time()
    # print("--- 测试 3: 用户画像侧写 ---")
    # response, movie_ids = callAgent(u_id, 1, "我喜欢赛博朋克、科幻电影，汤姆哈迪是我的最爱")
    # print(f"AI 回复: {response.content[:80]}...")
    # print(f"耗时: {time.time() - start:.2f}s\n")
    #
    # # 测试 4: 验证 session profile 存储
    # print("--- 测试 4: 验证 session profile 存储 ---")
    # pool = get_pool()
    # session_data = pool.cache.read_session_profile(u_id, 1)
    # if session_data:
    #     print(f"Session Profile Tags: {len(session_data.profile_tags.get('tags', []))} 个")
    #     print(f"Session Profile Text: {session_data.profile_text[:50]}...")
    # else:
    #     print("Session Profile 未找到")
    # user_data = pool.cache.read_user_profile(u_id)
    # if user_data:
    #     print(f"User Profile Tags: {len(user_data.profile_tags.get('tags', []))} 个")
    #     print(f"User Profile Text: {user_data.profile_text[:50]}...")
    # else:
    #     print("User Profile 未找到 (需要合并后才有)")
    # print()
    #
    # # 测试 5: 不同 session
    # print("--- 测试 5: 不同 session ---")
    # start = time.time()
    # response, movie_ids = callAgent(u_id, 2, "我想看动作片")
    # print(f"AI 回复: {response.content[:80]}...")
    # print(f"推荐电影: {movie_ids}")
    # print(f"耗时: {time.time() - start:.2f}s\n")
    #
    # # 测试 6: 池复用
    # print("--- 测试 6: 池复用 ---")
    # start = time.time()
    # for i in range(3):
    #     response, _ = callAgent(u_id, i, "推荐点电影")
    #     print(f"  调用 {i+1} 完成")
    # print(f"3 次调用总耗时: {time.time() - start:.2f}s\n")
    #
    # # 测试 7: 触发会话结束合并 (手动调用)
    # print("--- 测试 7: 触发会话结束合并 ---")
    # pool.end_session(u_id, 1)
    # print("已触发合并，Session Profile → User Profile")
    # user_data = pool.cache.read_user_profile("1")
    # if user_data:
    #     print(f"合并后 User Profile Tags: {len(user_data.profile_tags.get('tags', []))} 个")
    #     print(f"合并后 User Profile Text: {user_data.profile_text[:80]}...")
    # print()
    #
    # print("=== 测试完成 ===")


    # 测试 1: 单次对话 (推荐)
    print("--- 测试 1: summary ---")
    for i in range(1):
        start = time.time()
        response, movie_ids,theme_id = callAgent(u_id, 4, "你好")
        print(f"AI 回复: {response.content[:80]}...")
        print(f"推荐电影: {movie_ids}")
        print(theme_id)
        print(f"耗时: {time.time() - start:.2f}s\n")
'''

=== MovieAGI 测试用例 ===

--- 测试 1: 单次对话 (推荐) ---
success
警告:  database "movies" has a collation version mismatch
DETAIL:  The database was created using collation version 1540.3,1540.3, but the operating system provides version 1541.2,1541.2.
HINT:  Rebuild all objects in this database that use the default collation and run ALTER DATABASE movies REFRESH COLLATION VERSION, or build PostgreSQL with the right library version.
警告:  database "movies" has a collation version mismatch
DETAIL:  The database was created using collation version 1540.3,1540.3, but the operating system provides version 1541.2,1541.2.
HINT:  Rebuild all objects in this database that use the default collation and run ALTER DATABASE movies REFRESH COLLATION VERSION, or build PostgreSQL with the right library version.
警告:  database "movies" has a collation version mismatch
DETAIL:  The database was created using collation version 1540.3,1540.3, but the operating system provides version 1541.2,1541.2.
HINT:  Rebuild all objects in this database that use the default collation and run ALTER DATABASE movies REFRESH COLLATION VERSION, or build PostgreSQL with the right library version.
AI 回复: 下午好！根据您提供的五部电影，以下是它们的推荐理由：

### 1. **《Stargate SG-1 Children of the Gods - Final...
推荐电影: ['131050', '102119', '114214', '103593', '122441']
耗时: 119.65s

--- 测试 2: 同一 session 继续对话 ---
AI 回复: 以下是五部喜剧电影的推荐理由：

### 1. **《Doggiewoggiez! Poochiewoochiez!》**
   这部电影讲述了在现代世界疯狂的...
推荐电影: ['120134', '130347', '113043', '107434', '99243']
耗时: 34.45s

--- 测试 3: 用户画像侧写 ---
AI 回复: 以下是五部电影的推荐理由，特别适合喜欢赛博朋克、科幻，并且是汤姆·哈迪粉丝的您：

### 0. **《Striking Distance》**
   这部动作...
耗时: 59.22s

--- 测试 4: 验证 session profile 存储 ---
Session Profile Tags: 4 个
Session Profile Text: 用户特征: 用户喜欢喜剧电影, 用户喜欢科幻电影, 用户喜欢赛博朋克电影, 用户喜欢汤姆哈迪...
User Profile 未找到 (需要合并后才有)

--- 测试 5: 不同 session ---
AI 回复: 以下是五部动作电影的推荐理由：

1. **《星球大战：新希望》**  
   这部经典动作科幻片讲述了卢克·天行者和汉·索洛联手，与R2-D2和C-3PO一起...
推荐电影: ['260', '1198', '1196', '2571', '96631']
耗时: 33.65s

--- 测试 6: 池复用 ---
  调用 1 完成
  调用 2 完成
  调用 3 完成
3 次调用总耗时: 101.27s

--- 测试 7: 触发会话结束合并 ---
已触发合并，Session Profile → User Profile

=== 测试完成 ===

进程已结束，退出代码为 0

'''
