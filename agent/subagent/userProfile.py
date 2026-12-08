from sqlalchemy import create_engine
from sqlmodel import select, Session
import os

from middleware.StructOutputMiddleware import StructOutMiddleware
from cache.ProfileCache import ProfileCache
from table.movies import UserProfile



class ProfileGenerator:

    def __init__(self, movieUrl: str, profile_cache: ProfileCache = None, debug: bool = False):
        self._engine = create_engine(movieUrl)
        self._profile_cache = profile_cache

    def set_profile_cache(self, profile_cache: ProfileCache):
        """设置 profile cache"""
        self._profile_cache = profile_cache

    def load_persistence_profile(self, user_id: str) -> str:
        '''
        加载持久化的用户画像（同步阻塞 IO，异步调用方需放进 asyncio.to_thread）
        - 优先从 Redis Cache 读取
        - Cache Miss 时从 PG 读取并回填
        :param user_id:
        :return: profile_text 字符串
        '''
        # 1. 尝试从 ProfileCache 读取
        if self._profile_cache:
            data = self._profile_cache.read_user(user_id)
            if data:
                return data.profile_text

        # 2. Fallback 到 PG
        with Session(self._engine) as session:
            stat = select(UserProfile.userProfile).where(UserProfile.user_id == user_id).limit(1)
            profile = session.exec(stat).all()

        return profile[0] if profile else ''

