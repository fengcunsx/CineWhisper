"""
Redis MsgCache 实现
- 热存储
- 支持 cache aside 模式
"""

import json
import logging
from typing import Optional

import redis
from langchain_core.messages import BaseMessage, HumanMessage, AIMessage, SystemMessage, messages_to_dict, messages_from_dict

from cache.MsgCache import MsgCache, CacheData
from config.settings import (
    REDIS_HOST,
    REDIS_PORT,
    REDIS_DB,
    REDIS_PASSWORD,
    REDIS_SESSION_TTL,
)


logger = logging.getLogger(__name__)


class RedisMsgCache(MsgCache):
    """
    Redis 消息缓存实现

    数据结构:
        msg_cache:{user_id}:{session_id} (Hash)
            ├─ theme_id: int
            ├─ human_n: int
            ├─ message_n: int
            └─ messages: JSON list
    """

    def update_theme(self, theme_id: int):
        pass

    _KEY_PREFIX = "msg_cache"

    def __init__(
        self,
        host: str = REDIS_HOST,
        port: int = REDIS_PORT,
        db: int = REDIS_DB,
        password: Optional[str] = REDIS_PASSWORD,
        session_ttl: int = REDIS_SESSION_TTL,
    ):
        self._pool = redis.ConnectionPool(
            host=host,
            port=port,
            db=db,
            password=password,
            decode_responses=False,
        )
        self._client = redis.Redis(connection_pool=self._pool)
        self._ttl = session_ttl

    def _key(self, user_id: str, session_id: int) -> str:
        return f"{self._KEY_PREFIX}:{user_id}:{session_id}"

    def _serialize_messages(self, messages: list[BaseMessage]) -> str:
        """将消息列表序列化为 JSON"""
        dicts = messages_to_dict(messages)
        return json.dumps(dicts)

    def _deserialize_messages(self, data: bytes) -> list[BaseMessage]:
        """从 JSON 反序列化为消息列表"""
        dicts = json.loads(data)
        return messages_from_dict(dicts)

    def read(self, user_id: str, session_id: int) -> CacheData:
        """
        读取缓存
        """
        key = self._key(user_id, session_id)
        try:
            data = self._client.hgetall(key)
            if data:
                self._client.expire(key, self._ttl)
                human_n = int(data[b"human_n"]) if b"human_n" in data else 0
                message_n = int(data[b"message_n"]) if b"message_n" in data else 0
                theme_id = int(data[b"theme_id"]) if b"theme_id" in data else 0
                messages = self._deserialize_messages(data[b"messages"]) if b"messages" in data else []

                logger.debug(f"Cache hit: {key}")
                return CacheData(
                    human_n=human_n,
                    message_n=message_n,
                    theme_id=theme_id,
                    messages=messages,
                )
        except redis.RedisError as e:
            logger.warning(f"Redis read error for {key}: {e}")

        logger.debug(f"Cache miss: {key}")
        return CacheData(human_n=0, message_n=0, theme_id=-1, messages=[], new_session=True)

    def write_single(self, user_id: str, session_id: int,
                     msg: BaseMessage, idx: int, theme_id: int,
                     tag: bool = False):
        """Redis 不需要写单条消息，PG 会处理"""
        return

    def write_batch(self, user_id: str, session_id: int,
                    messages_with_idx: list[tuple[BaseMessage, int, bool]],
                    theme_id: int):
        """Redis 不需要批量写，PG 会处理"""
        return

    def write(self, user_id: str, session_id: int,
              messages: list[BaseMessage],
              human_n: int, message_n: int, theme_id: int):
        """
        写入缓存 (覆盖模式)
        """
        key = self._key(user_id, session_id)
        try:
            self._client.hset(
                key,
                mapping={
                    "theme_id": str(theme_id),
                    "human_n": str(human_n),
                    "message_n": str(message_n),
                    "messages": self._serialize_messages(messages),
                },
            )
            self._client.expire(key, self._ttl)
            logger.debug(f"Cache write: {key}, msg_count={len(messages)}")

        except redis.RedisError as e:
            logger.warning(f"Redis write error for {key}: {e}")

    def replace_with_summary(self, user_id: str, session_id: int,
                             summary_msg: BaseMessage,
                             discard_before_idx: int,
                             human_n: int, message_n: int, theme_id: int):
        """
        触发 summary 时的写入

        这个接口保留但简化：
        - 仅用于 summary 触发后的写入
        - 由调用方传入完整的 messages（已替换过）
        """
        # 不再需要 discard_before_idx，直接覆盖
        self.write(user_id, session_id, [summary_msg], human_n, message_n, theme_id)

    def create_theme(self, user_id: str, session_id: int,
                     abstract: str) -> int:
        """
        创建 theme (仅写 Redis，返回临时 theme_id)
        实际持久化由调用方完成
        """
        import time
        theme_id = hash(f"{user_id}:{session_id}:{time.time()}") % (10 ** 9)

        key = self._key(user_id, session_id)
        try:
            self._client.hset(
                key,
                mapping={
                    "theme_id": str(theme_id),
                    "human_n": "0",
                    "message_n": "0",
                    "messages": "[]",
                },
            )
            self._client.expire(key, self._ttl)
            logger.debug(f"Cache create theme: {key}, theme_id={theme_id}")

        except redis.RedisError as e:
            logger.warning(f"Redis create theme error for {key}: {e}")

        return theme_id

    def set_theme_id(self, user_id: str, session_id: int, theme_id: int):
        """设置 theme_id"""
        key = self._key(user_id, session_id)
        try:
            self._client.hset(key, "theme_id", str(theme_id))
            self._client.expire(key, self._ttl)
        except redis.RedisError as e:
            logger.warning(f"Redis set theme_id error for {key}: {e}")

    def session_exists(self, user_id: str, session_id: int) -> bool:
        """判断 session 是否存在 (检查 Redis)"""
        key = self._key(user_id, session_id)
        try:
            return self._client.exists(key) > 0
        except redis.RedisError as e:
            logger.warning(f"Redis exists error for {key}: {e}")
            return False

    def delete(self, user_id: str, session_id: int):
        """删除缓存"""
        key = self._key(user_id, session_id)
        try:
            self._client.delete(key)
            logger.debug(f"Cache deleted: {key}")
        except redis.RedisError as e:
            logger.warning(f"Redis delete error for {key}: {e}")
