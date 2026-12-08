"""
Redis 会话缓存实现
- 读: Cache Aside Pattern + TTL
- 写: 延时双删 (Delay Double Delete)
- 淘汰: Redis LRU (maxmemory-policy)
"""

import json
import threading
import time
import logging
from typing import Optional

import redis
from langchain_core.messages import BaseMessage, messages_from_dict, messages_to_dict

from config.settings import (
    REDIS_HOST,
    REDIS_PORT,
    REDIS_DB,
    REDIS_PASSWORD,
    REDIS_SESSION_TTL,
)


logger = logging.getLogger(__name__)


class RedisSessionCache:
    """
    Redis 会话缓存

    读 (Cache Aside):
        cache.get() → 命中? → 直接返回
                     ↓ 未命中
                  从 DB 读取 → 写入 cache → 返回

    写 (延时双删):
        1. delete cache
        2. write DB
        3. sleep(500ms)
        4. delete cache
    """

    _DELAY_DELETE_SECONDS = 0.5  # 延时双删的延时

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
            decode_responses=False,  # 我们手动处理 bytes
        )
        self._client = redis.Redis(connection_pool=self._pool)
        self._ttl = session_ttl

    def _key(self, user_id: str, session_id: int) -> str:
        return f"session:{user_id}:{session_id}"

    def _serialize_messages(self, messages: list[BaseMessage]) -> str:
        """将消息列表序列化为 JSON"""
        dicts = messages_to_dict(messages)
        return json.dumps(dicts)

    def _deserialize_messages(self, data: bytes) -> list[BaseMessage]:
        """从 JSON 反序列化为消息列表"""
        dicts = json.loads(data)
        return messages_from_dict(dicts)

    def get(self, user_id: str, session_id: int) -> tuple[int, int, list[BaseMessage]]:
        """
        读取缓存 (Cache Aside)
        :return: (human_n, message_n, messages)
        """
        key = self._key(user_id, session_id)
        try:
            data = self._client.hgetall(key)
            if data:
                # 刷新 TTL
                self._client.expire(key, self._ttl)
                human_n = int(data[b"human_n"])
                message_n = int(data[b"message_n"])
                messages = self._deserialize_messages(data[b"messages"])
                logger.debug(f"Cache hit: {key}")
                return human_n, message_n, messages
        except redis.RedisError as e:
            logger.warning(f"Redis read error for {key}: {e}")

        logger.debug(f"Cache miss: {key}")
        return 0, 0, []

    def save(
        self,
        user_id: str,
        session_id: int,
        msg: Optional[BaseMessage],
        human_n: int,
        message_n: int,
    ):
        """
        保存单条消息到缓存 (追加模式)

        注意: 此方法不执行延时双删，仅更新缓存。
              延时双删由调用方在写 DB 完成后执行。
        """
        key = self._key(user_id, session_id)
        try:
            # 获取现有消息
            existing = self._client.hget(key, "messages")
            if existing:
                messages = self._deserialize_messages(existing)
            else:
                messages = []

            # 追加新消息
            if msg is not None:
                messages.append(msg)

            # 写入缓存
            self._client.hset(
                key,
                mapping={
                    "human_n": str(human_n),
                    "message_n": str(message_n),
                    "messages": self._serialize_messages(messages),
                },
            )
            self._client.expire(key, self._ttl)
            logger.debug(f"Cache saved: {key}, msg_count={len(messages)}")

        except redis.RedisError as e:
            logger.warning(f"Redis write error for {key}: {e}")

    def save_full(
        self,
        user_id: str,
        session_id: int,
        messages: list[BaseMessage],
        human_n: int,
        message_n: int,
    ):
        """
        保存完整消息列表到缓存 (覆盖模式，用于回填缓存)
        """
        key = self._key(user_id, session_id)
        try:
            self._client.hset(
                key,
                mapping={
                    "human_n": str(human_n),
                    "message_n": str(message_n),
                    "messages": self._serialize_messages(messages),
                },
            )
            self._client.expire(key, self._ttl)
            logger.debug(f"Cache full saved: {key}, msg_count={len(messages)}")

        except redis.RedisError as e:
            logger.warning(f"Redis write error for {key}: {e}")

    def delete(self, user_id: str, session_id: int):
        """
        删除缓存 (延时双删的第一步/最后一步)
        """
        key = self._key(user_id, session_id)
        try:
            self._client.delete(key)
            logger.debug(f"Cache deleted: {key}")
        except redis.RedisError as e:
            logger.warning(f"Redis delete error for {key}: {e}")

    def delete_with_delay(self, user_id: str, session_id: int):
        """
        延时双删 (异步执行)
        用于写 DB 完成后调用
        """
        def _delay_delete():
            time.sleep(self._DELAY_DELETE_SECONDS)
            self.delete(user_id, session_id)

        thread = threading.Thread(target=_delay_delete, daemon=True)
        thread.start()
        logger.debug(f"Delay delete scheduled: {self._key(user_id, session_id)}")

    def invalidate(self, user_id: str, session_id: int):
        """
        使缓存失效 (立即删除)，用于新会话开始
        """
        self.delete(user_id, session_id)
