"""
MsgCache 抽象接口和实现
- 负责 Manager 的消息读写
- Redis 做热缓存，PG 做持久化
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Optional

from langchain_core.messages import BaseMessage


@dataclass
class CacheData:
    """Cache 读取返回的数据结构"""
    human_n: int           # 用户发言次数
    message_n: int          # 总消息数
    theme_id: int           # theme ID
    messages: list[BaseMessage]  # 消息列表
    new_session: bool = False    # 是否是新 session


class MsgCache(ABC):
    """
    消息缓存抽象接口

    职责:
    1. 管理 session 的 messages、human_n、message_n、theme_id
    2. 处理 cache miss (从 PG 回填)
    3. 处理 summary 触发 (替换窗口头部)
    4. 同步持久化到 PG
    """

    @abstractmethod
    def read(self, user_id: str, session_id: int) -> CacheData:
        """
        读取缓存
        - 未命中时自动从 PG 加载并回填
        """
        pass

    @abstractmethod
    def write_single(self, user_id: str, session_id: int,
                     msg: BaseMessage, idx: int, theme_id: int,
                     tag: bool = False):
        """
        写入单条消息到 PG
        """
        pass

    @abstractmethod
    def write_batch(self, user_id: str, session_id: int,
                    messages_with_idx: list[tuple[BaseMessage, int, bool]],
                    theme_id: int):
        """
        批量写入消息到 PG
        :param messages_with_idx: [(msg, idx, tag), ...]
        """
        pass

    @abstractmethod
    def write(self, user_id: str, session_id: int,
              messages: list[BaseMessage],
              human_n: int, message_n: int, theme_id: int):
        """
        写入缓存
        - 仅更新 Redis 缓存（覆盖整个 messages）
        """
        pass

    @abstractmethod
    def create_theme(self, user_id: str, session_id: int,
                     abstract: str) -> int:
        """
        创建 theme
        - 持久化到 PG
        - 回填 Redis
        """
        pass

    @abstractmethod
    def update_theme(self, theme_id: int):
        """更新 theme 的 updated_at"""
        pass
