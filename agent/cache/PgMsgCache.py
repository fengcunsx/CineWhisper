"""
Pg MsgCache 实现
- 持久化存储
- 提供 cache miss 时的数据加载
"""

import logging
from typing import Optional

from langchain_core.messages import BaseMessage, HumanMessage, AIMessage, SystemMessage
from sqlalchemy import create_engine, func
from sqlmodel import Session, select

from cache.MsgCache import MsgCache, CacheData
from config.settings import MSG_URL
from table.agent import ConversationHistory, Theme


logger = logging.getLogger(__name__)


class PgMsgCache(MsgCache):
    """
    PostgreSQL 消息缓存实现

    职责:
    1. 持久化 messages、themes
    2. 提供 cache miss 时的数据加载
    3. 管理 session 存在性
    """

    def write(self, user_id: str, session_id: int, messages: list[BaseMessage], human_n: int, message_n: int,
              theme_id: int):
        pass

    def __init__(self, msg_url: str = MSG_URL):
        self._engine = create_engine(msg_url)

    def read(self, user_id: str, session_id: int) -> CacheData:
        """
        从 PG 读取 (用于 cache miss 回填)
        - 加载自上次 summary 之后的所有消息
        """
        theme_id = self._get_theme_id(user_id, session_id)
        if theme_id is None:
            return CacheData(human_n=0, message_n=0, theme_id=-1, messages=[], new_session=True)

        messages = self._get_messages_after_summary(theme_id)
        human_n, message_n = self._calc_counters(messages, theme_id)

        return CacheData(
            human_n=human_n,
            message_n=message_n,
            theme_id=theme_id,
            messages=messages,
        )

    def _get_theme_id(self, user_id: str, session_id: int) -> Optional[int]:
        """获取 theme_id"""
        with Session(self._engine) as session:
            stmt = select(Theme.id).where(
                Theme.session_id == session_id,
                Theme.user_id == user_id
            ).limit(1)
            return session.exec(stmt).first()

    def _get_messages_after_summary(self, theme_id: int) -> list[BaseMessage]:
        """获取自上次 summary 之后的所有消息"""
        # 加载自 tag=True 的 summary 之后的所有消息
        stmt = select(ConversationHistory).where(
            ConversationHistory.theme_id == theme_id,
            ConversationHistory.idx >= func.coalesce(
                select(ConversationHistory.idx).where(
                    ConversationHistory.theme_id == theme_id,
                    ConversationHistory.tag == True
                )
                .order_by(ConversationHistory.idx.desc())
                .limit(1)
                .scalar_subquery(),
                -9999999
            )
        ).order_by(
            ConversationHistory.tag.desc(),
            ConversationHistory.idx.asc()
        )

        with Session(self._engine) as session:
            results = session.exec(stmt).all()

        return self._load_messages_tool(results)

    def _load_messages_tool(self, results) -> list[BaseMessage]:
        """解析读取的聊天记录"""
        human_n = -1
        messages = []

        for r in results:
            if r.role == 'user':
                messages.append(HumanMessage(content=r.message, id=r.id))
                if not r.id.startswith('human_summary') and r.id.startswith('human'):
                    human_n = int(r.id.split('-')[-1])
            elif r.role == 'ai':
                messages.append(AIMessage(content=r.message, id=r.id))
            elif r.role == 'system':
                messages.append(SystemMessage(content=r.message, id=r.id))

        return messages

    def _calc_counters(self, messages: list[BaseMessage], theme_id: int) -> tuple[int, int]:
        """计算 human_n 和 message_n"""
        human_n = 0
        for msg in messages:
            if msg.id.startswith('human') and not msg.id.startswith('human_summary'):
                try:
                    human_n = int(msg.id.split('-')[-1])
                except (ValueError, IndexError):
                    pass

        human_n += 1  # 下一条消息的编号

        # 获取最后一条消息的 idx
        with Session(self._engine) as session:
            stmt = select(ConversationHistory.idx).where(
                ConversationHistory.theme_id == theme_id
            ).order_by(ConversationHistory.idx.desc()).limit(1)
            last_idx = session.exec(stmt).first()

        message_n = (last_idx + 1) if last_idx is not None else 0
        return human_n, message_n

    def write_single(self, user_id: str, session_id: int,
                     msg: BaseMessage, idx: int, theme_id: int,
                     tag: bool = False):
        """写入单条消息到 PG"""
        with Session(self._engine) as session:
            record = ConversationHistory(
                id=msg.id,
                theme_id=theme_id,
                message=msg.content,
                idx=idx,
                tag=tag,
                role='user' if isinstance(msg, HumanMessage) else 'ai',
            )
            session.add(record)
            session.commit()

        logger.debug(f"PG write single: theme_id={theme_id}, idx={idx}, tag={tag}")

    def write_batch(self, user_id: str, session_id: int,
                    messages_with_idx: list[tuple[BaseMessage, int, bool]],
                    theme_id: int):
        """批量写入消息到 PG"""
        with Session(self._engine) as session:
            records = []
            for msg, idx, tag in messages_with_idx:
                records.append(ConversationHistory(
                    id=msg.id,
                    theme_id=theme_id,
                    message=msg.content,
                    idx=idx,
                    tag=tag,
                    role='user' if isinstance(msg, HumanMessage) else 'ai',
                ))
            session.add_all(records)
            session.commit()

        logger.debug(f"PG write batch: theme_id={theme_id}, count={len(messages_with_idx)}")

    def create_theme(self, user_id: str, session_id: int,
                     abstract: str) -> int:
        """
        创建 theme 到 PG
        """
        with Session(self._engine) as session:
            theme = Theme(
                session_id=session_id,
                user_id=user_id,
                theme=abstract,
            )
            session.add(theme)
            session.flush()
            session.refresh(theme, attribute_names=['id'])
            theme_id = theme.id
            session.commit()

        logger.debug(f"PG create theme: user_id={user_id}, session_id={session_id}, theme_id={theme_id}")
        return theme_id

    def update_theme(self, theme_id: int):
        """
        更新 theme 的 updated_at
        """
        from sqlalchemy import update
        stmt = (
            update(Theme)
            .where(Theme.id == theme_id)
            .values(updated_at=func.now())
        )
        with Session(self._engine) as session:
            session.exec(stmt)
            session.commit()

