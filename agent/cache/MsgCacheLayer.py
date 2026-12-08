"""
MsgCache 统一层
- 组合 Redis (热缓存) + PG (持久化)
- 处理 cache miss 回填逻辑
- 对 Manager 暴露统一接口

Profile 模块:
- Session Profile: 会话画像
- User Profile: 用户持久画像
- 双写 PG + Redis
"""

import logging
from typing import Optional

from langchain_core.messages import BaseMessage, HumanMessage

from cache.MsgCache import MsgCache, CacheData
from cache.RedisMsgCache import RedisMsgCache
from cache.PgMsgCache import PgMsgCache
from cache.ProfileCache import ProfileCache, ProfileData
from config.settings import DB_URL


logger = logging.getLogger(__name__)


class MsgCacheLayer(MsgCache):
    """
    消息缓存统一层

    读流程 (Cache Aside):
        read() → Redis.get()
                   ├─ 命中 → return
                   └─ 未命中 → PG.read() → 回填 Redis → return

    写流程:
        write() → 检查是否有 summary
               → 有则 PG 持久化 summary
               → 更新 Redis (覆盖整个 messages)
    """

    def __init__(self,
                 redis_host: str = None,
                 redis_port: int = None,
                 redis_db: int = None,
                 redis_password: str = None,
                 redis_ttl: int = None,
                 msg_url: str = None,
                 db_url: str = DB_URL):
        """
        初始化缓存层
        """
        self._redis = RedisMsgCache(
            host=redis_host,
            port=redis_port,
            db=redis_db,
            password=redis_password,
            session_ttl=redis_ttl,
        )
        self._pg = PgMsgCache(msg_url=msg_url)
        self._profile_cache = ProfileCache(
            redis_host=redis_host,
            redis_port=redis_port,
            redis_db=redis_db,
            redis_password=redis_password,
            redis_ttl=redis_ttl,
            db_url=db_url,
        )

    # ==================== Profile ====================

    def read_session_profile(self, user_id: str, session_id: int) -> Optional[ProfileData]:
        """读取 Session Profile"""
        return self._profile_cache.read_session(user_id, session_id)

    def write_session_profile(self, user_id: str, session_id: int,
                             profile_tags: dict, profile_text: str):
        """写入 Session Profile (双写 PG + Redis)"""
        self._profile_cache.write_session(user_id, session_id, profile_tags, profile_text)

    def read_user_profile(self, user_id: str) -> Optional[ProfileData]:
        """读取 User Profile"""
        return self._profile_cache.read_user(user_id)

    def write_user_profile(self, user_id: str,
                          profile_tags: dict, profile_text: str):
        """写入 User Profile (双写 PG + Redis)"""
        self._profile_cache.write_user(user_id, profile_tags, profile_text)

    def read(self, user_id: str, session_id: int) -> CacheData:
        """
        读取缓存
        - 优先从 Redis 读取
        - 未命中时从 PG 加载并回填
        - 新 session 返回 new_session=True，theme_id=-1 (session 不存在)
        """
        # 1. 尝试从 Redis 读取
        cache_data = self._redis.read(user_id, session_id)

        if cache_data.theme_id > 0 and cache_data.messages:
            # session 存在，有历史消息
            logger.debug(f"MsgCacheLayer read: Redis hit for {user_id}:{session_id}")
            return cache_data

        # 2. Redis miss，从 PG 加载
        logger.debug(f"MsgCacheLayer read: Redis miss, loading from PG for {user_id}:{session_id}")
        pg_data = self._pg.read(user_id, session_id)

        if pg_data.theme_id > 0 and pg_data.messages:
            # PG 有数据，回填 Redis
            self._redis.write(
                user_id, session_id,
                messages=pg_data.messages,
                human_n=pg_data.human_n,
                message_n=pg_data.message_n,
                theme_id=pg_data.theme_id,
            )
            return pg_data

        # 3. PG 也没有，新 session（不创建 theme，等 Manager 运行完毕后再创建）
        logger.debug(f"MsgCacheLayer read: new session for {user_id}:{session_id}")
        return CacheData(
            human_n=0,
            message_n=0,
            theme_id=-1,  # -1 表示 session 不存在，0 表示还未创建 theme
            messages=[],
            new_session=True,
        )

    def write_single(self, user_id: str, session_id: int,
                     msg: BaseMessage, idx: int, theme_id: int,
                     tag: bool = False):
        """写入单条消息到 PG"""
        self._pg.write_single(user_id, session_id, msg, idx, theme_id, tag)

    def write_batch(self, user_id: str, session_id: int,
                    messages_with_idx: list[tuple[BaseMessage, int, bool]],
                    theme_id: int):
        """批量写入消息到 PG"""
        self._pg.write_batch(user_id, session_id, messages_with_idx, theme_id)

    def write(self, user_id: str, session_id: int,
              messages: list[BaseMessage],
              human_n: int, message_n: int, theme_id: int):
        """
        写入缓存
        - 仅更新 Redis (覆盖整个 messages)
        - PG 持久化由 write_single 处理
        """
        # 更新 Redis (覆盖整个 messages)
        self._redis.write(
            user_id, session_id,
            messages=messages,
            human_n=human_n,
            message_n=message_n,
            theme_id=theme_id,
        )

        logger.debug(f"MsgCacheLayer write: {user_id}:{session_id}, msg_count={len(messages)}")


    def create_theme(self, user_id: str, session_id: int,
                     abstract: str) -> int:
        """
        创建 theme
        - 持久化到 PG
        - 回填 Redis
        """
        # 1. 持久化到 PG
        theme_id = self._pg.create_theme(user_id, session_id, abstract)

        # 2. 回填 Redis
        self._redis.create_theme(user_id, session_id, abstract)
        self._redis.set_theme_id(user_id, session_id, theme_id)

        logger.debug(f"MsgCacheLayer create theme: {user_id}:{session_id}, theme_id={theme_id}")
        return theme_id

    def update_theme(self, theme_id: int):
        """
        更新 theme 的 updated_at
        """
        self._pg.update_theme(theme_id)

    def delete(self, user_id: str, session_id: int):
        """删除缓存"""
        self._redis.delete(user_id, session_id)
