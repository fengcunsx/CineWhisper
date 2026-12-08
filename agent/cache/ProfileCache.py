"""
Profile 缓存层 - 双写 Redis + PG
- Session Profile: 会话画像
- User Profile: 用户持久画像

读写模式:
    读: Redis → Miss → PG 回填
    写: Redis + PG 双写
"""

import hashlib
import json
import logging
from datetime import datetime
from typing import Optional, List
from dataclasses import dataclass, field

import redis
from sqlmodel import Session, select
from sqlmodel import create_engine
from table.agent import SessionProfile
from table.movies import UserProfile
from config.settings import (
    REDIS_HOST,
    REDIS_PORT,
    REDIS_DB,
    REDIS_PASSWORD,
    REDIS_SESSION_TTL,
    DB_URL,
)
from table.agent import SessionProfile
from table.movies import UserProfile

logger = logging.getLogger(__name__)


@dataclass
class ProfileData:
    """画像数据结构"""
    profile_tags: dict = field(default_factory=dict)
    profile_text: str = ""
    updated_at: Optional[str] = None


class ProfileCache:
    """
    画像缓存层

    Key 设计:
        session_profile:{user_id}:{session_id} (Hash)
        user_profile:{user_id} (Hash)

    数据结构:
        profile_tags: JSON string
        profile_text: string
        updated_at: ISO timestamp
    """

    _SESSION_KEY_PREFIX = "session_profile"
    _USER_KEY_PREFIX = "user_profile"

    def __init__(
        self,
        redis_host: str = REDIS_HOST,
        redis_port: int = REDIS_PORT,
        redis_db: int = REDIS_DB,
        redis_password: Optional[str] = REDIS_PASSWORD,
        redis_ttl: int = REDIS_SESSION_TTL,
        db_url: str = DB_URL,
    ):
        # Redis
        self._pool = redis.ConnectionPool(
            host=redis_host,
            port=redis_port,
            db=redis_db,
            password=redis_password,
            decode_responses=True,
        )
        self._client = redis.Redis(connection_pool=self._pool)
        self._ttl = redis_ttl

        # PG
        self._engine = create_engine(db_url)
        self._SessionProfile = SessionProfile
        self._UserProfile = UserProfile

    # ==================== Session Profile ====================

    def _session_key(self, user_id: str, session_id: int) -> str:
        return f"{self._SESSION_KEY_PREFIX}:{user_id}:{session_id}"

    def _user_key(self, user_id: str) -> str:
        return f"{self._USER_KEY_PREFIX}:{user_id}"

    def read_session(self, user_id: str, session_id: int) -> Optional[ProfileData]:
        """
        读取 Session Profile
        - 优先 Redis
        - Miss 时从 PG 加载并回填
        """
        key = self._session_key(user_id, session_id)

        # 1. Redis
        try:
            data = self._client.hgetall(key)
            if data and data.get("profile_tags"):
                self._client.expire(key, self._ttl)
                logger.debug(f"ProfileCache read_session: Redis hit for {key}")
                return ProfileData(
                    profile_tags=json.loads(data.get("profile_tags", "{}")),
                    profile_text=data.get("profile_text", ""),
                    updated_at=data.get("updated_at"),
                )
        except redis.RedisError as e:
            logger.warning(f"Redis read_session error for {key}: {e}")

        # 2. Redis miss，从 PG 加载
        logger.debug(f"ProfileCache read_session: Redis miss, loading from PG for {key}")
        with Session(self._engine) as session:
            profile = session.exec(
                select(self._SessionProfile).where(
                    self._SessionProfile.session_id == session_id,
                    self._SessionProfile.user_id == user_id,
                )
            ).first()

            if profile:
                # 回填 Redis
                self._write_session_to_redis(key, profile.profile_tags, profile.profile_text)
                return ProfileData(
                    profile_tags=profile.profile_tags or {},
                    profile_text=profile.profile_text or "",
                    updated_at=profile.updated_at.isoformat() if profile.updated_at else None,
                )

        return None

    def write_session(self, user_id: str, session_id: int,
                      profile_tags: dict, profile_text: str):
        """
        写入 Session Profile (双写 Redis + PG)

        顺序: 先写 PG (持久化) → 再写 Redis (热缓存)
        - PG 失败则不写 Redis
        - PG 成功但 Redis 失败，下次读可从 PG 回填
        """
        key = self._session_key(user_id, session_id)
        now = datetime.now().isoformat()

        # 1. PG Upsert (先写持久层)
        with Session(self._engine) as session:
            profile = session.exec(
                select(self._SessionProfile).where(
                    self._SessionProfile.session_id == session_id,
                    self._SessionProfile.user_id == user_id,
                )
            ).first()

            if profile:
                # 更新
                profile.profile_tags = profile_tags
                profile.profile_text = profile_text
                profile.updated_at = datetime.now()
            else:
                # 插入
                profile = self._SessionProfile(
                    session_id=session_id,
                    user_id=user_id,
                    profile_tags=profile_tags,
                    profile_text=profile_text,
                )
                session.add(profile)

            try:
                session.commit()
            except Exception as e:
                session.rollback()
                logger.error(f"PG write_session error for {key}: {e}")
                raise

        # 2. Redis (后写热缓存，PG 成功才写)
        try:
            self._client.hset(
                key,
                mapping={
                    "profile_tags": json.dumps(profile_tags),
                    "profile_text": profile_text,
                    "updated_at": now,
                },
            )
            self._client.expire(key, self._ttl)
        except redis.RedisError as e:
            logger.warning(f"Redis write_session error for {key}: {e}")
            # Redis 失败不影响，PG 已有数据，下次读会回填

        logger.debug(f"ProfileCache write_session: {key}")

    def _write_session_to_redis(self, key: str, profile_tags: dict, profile_text: str):
        """回填 Redis"""
        try:
            self._client.hset(
                key,
                mapping={
                    "profile_tags": json.dumps(profile_tags),
                    "profile_text": profile_text or "",
                    "updated_at": datetime.now().isoformat(),
                },
            )
            self._client.expire(key, self._ttl)
        except redis.RedisError as e:
            logger.warning(f"Redis _write_session_to_redis error for {key}: {e}")

    def delete_session(self, user_id: str, session_id: int):
        """删除 Session Profile"""
        key = self._session_key(user_id, session_id)

        # 1. Redis
        try:
            self._client.delete(key)
        except redis.RedisError as e:
            logger.warning(f"Redis delete_session error for {key}: {e}")

        # 2. PG (软删除或删除)
        with Session(self._engine) as session:
            profile = session.exec(
                select(self._SessionProfile).where(
                    self._SessionProfile.session_id == session_id,
                    self._SessionProfile.user_id == user_id,
                )
            ).first()
            if profile:
                session.delete(profile)
                session.commit()

        logger.debug(f"ProfileCache delete_session: {key}")

    # ==================== User Profile ====================

    def read_user(self, user_id: str) -> Optional[ProfileData]:
        """
        读取 User Profile
        - 优先 Redis
        - Miss 时从 PG 加载并回填
        """
        key = self._user_key(user_id)

        # 1. Redis
        try:
            data = self._client.hgetall(key)
            if data and data.get("profile_tags"):
                self._client.expire(key, self._ttl)
                logger.debug(f"ProfileCache read_user: Redis hit for {key}")
                return ProfileData(
                    profile_tags=json.loads(data.get("profile_tags", "{}")),
                    profile_text=data.get("profile_text", ""),
                    updated_at=data.get("updated_at"),
                )
        except redis.RedisError as e:
            logger.warning(f"Redis read_user error for {key}: {e}")

        # 2. Redis miss，从 PG 加载
        logger.debug(f"ProfileCache read_user: Redis miss, loading from PG for {key}")
        with Session(self._engine) as session:
            profile = session.exec(
                select(self._UserProfile).where(
                    self._UserProfile.user_id == int(user_id),
                )
            ).first()

            if profile:
                # 回填 Redis
                self._write_user_to_redis(key, profile.profile_tags, profile.userProfile)
                return ProfileData(
                    profile_tags=profile.profile_tags or {},
                    profile_text=profile.userProfile or "",
                    updated_at=profile.id,  # 没有 updated_at，用 id 代替
                )

        return None

    def write_user(self, user_id: str,
                   profile_tags: dict, profile_text: str):
        """
        写入 User Profile (双写 Redis + PG)

        顺序: 先写 PG (持久化) → 再写 Redis (热缓存)
        - PG 失败则不写 Redis
        - PG 成功但 Redis 失败，下次读可从 PG 回填
        """
        key = self._user_key(user_id)
        now = datetime.now().isoformat()

        # 1. PG Upsert (先写持久层)
        with Session(self._engine) as session:
            profile = session.exec(
                select(self._UserProfile).where(
                    self._UserProfile.user_id == int(user_id),
                )
            ).first()

            if profile:
                # 更新
                profile.profile_tags = profile_tags
                profile.userProfile = profile_text
            else:
                # 插入
                profile = self._UserProfile(
                    user_id=int(user_id),
                    profile_tags=profile_tags,
                    userProfile=profile_text,
                )
                session.add(profile)

            try:
                session.commit()
            except Exception as e:
                session.rollback()
                logger.error(f"PG write_user error for {key}: {e}")
                raise

        # 2. Redis (后写热缓存，PG 成功才写)
        try:
            self._client.hset(
                key,
                mapping={
                    "profile_tags": json.dumps(profile_tags),
                    "profile_text": profile_text,
                    "updated_at": now,
                },
            )
            self._client.expire(key, self._ttl)
        except redis.RedisError as e:
            logger.warning(f"Redis write_user error for {key}: {e}")
            # Redis 失败不影响，PG 已有数据，下次读会回填

        logger.debug(f"ProfileCache write_user: {key}")

    def _write_user_to_redis(self, key: str, profile_tags: dict, profile_text: str):
        """回填 Redis"""
        try:
            self._client.hset(
                key,
                mapping={
                    "profile_tags": json.dumps(profile_tags),
                    "profile_text": profile_text or "",
                    "updated_at": datetime.now().isoformat(),
                },
            )
            self._client.expire(key, self._ttl)
        except redis.RedisError as e:
            logger.warning(f"Redis _write_user_to_redis error for {key}: {e}")

    def update_user_tags(self, user_id: str, profile_tags: dict):
        """
        增量更新 User Profile 的 tags
        - 用于合并后的增量更新
        """
        current = self.read_user(user_id)
        if current:
            new_text = current.profile_text
        else:
            new_text = ""

        self.write_user(user_id, profile_tags, new_text)

    # ==================== 静态工具方法 ====================

    @staticmethod
    def merge_tags(old_tags: List[dict], new_profile: List[str],
                  session_id: int = None) -> List[dict]:
        """
        合并 tags (去重 + 累加 merge_count)

        合并规则:
        1. 语义去重: 计算 tag hash，相似则去重
        2. 冲突仲裁: 以新的为准
        3. merge_count 递增
        """
        tag_map = {}
        for t in old_tags:
            tag_hash = t.get("tag_hash") or hashlib.sha256(t["tag"].encode()).hexdigest()
            t["tag_hash"] = tag_hash
            tag_map[tag_hash] = t

        now = datetime.now().isoformat()

        for p in new_profile:
            tag_hash = hashlib.sha256(p.encode()).hexdigest()
            if tag_hash in tag_map:
                # 已存在，merge_count + 1
                tag_map[tag_hash]["merge_count"] = tag_map[tag_hash].get("merge_count", 1) + 1
            else:
                # 新增
                tag_map[tag_hash] = {
                    "tag": p,
                    "tag_hash": tag_hash,
                    "source": "reflect",
                    "confidence": 0.8,
                    "merge_count": 1,
                    "merged_at": now,
                    "last_session_id": session_id,
                }

        return list(tag_map.values())

    @staticmethod
    def generate_profile_text(tags: List[dict]) -> str:
        """从 tags 生成纯文本 profile"""
        if not tags:
            return "未知用户"
        # 按置信度排序
        sorted_tags = sorted(tags, key=lambda t: t.get("confidence", 0), reverse=True)
        top_tags = sorted_tags[:20]
        lines = [t["tag"] for t in top_tags]
        return "用户特征: " + ", ".join(lines)
