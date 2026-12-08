from langchain_core.messages import BaseMessage, HumanMessage

from cache.MsgCache import MsgCache, CacheData
from cache.ProfileCache import ProfileData


class ManagerSession:
    """
    Manager 的 msg 会话管理层
    - 绑定 user_id/session_id
    - 提供 load/save 接口给 Manager
    - 内部委托 MsgCacheLayer
    """
    def __init__(self, user_id: str, session_id: int, cache: MsgCache):
        self.user_id = user_id
        self.session_id = session_id
        self._cache = cache
        self.theme_id = -1
        self.human_n = 0
        self.message_n = 0

        # Profile 暂存（用于延迟写入）
        self._pending_profile_tags: dict = None
        self._pending_profile_text: str = None

    # ==================== Profile ====================

    def read_session_profile(self) -> ProfileData:
        """读取 Session Profile"""
        return self._cache.read_session_profile(self.user_id, self.session_id)

    def set_pending_profile(self, profile_tags: dict, profile_text: str):
        """暂存 Profile（不写入，等 flush 时再写入）"""
        self._pending_profile_tags = profile_tags
        self._pending_profile_text = profile_text

    def flush_profile(self):
        """将暂存的 Profile 写入 PG + Redis"""
        if self._pending_profile_tags is not None:
            self._cache.write_session_profile(
                self.user_id, self.session_id,
                self._pending_profile_tags,
                self._pending_profile_text
            )
            self._pending_profile_tags = None
            self._pending_profile_text = None

    def read_user_profile(self) -> ProfileData:
        """读取 User Profile"""
        return self._cache.read_user_profile(self.user_id)

    def write_user_profile(self, profile_tags: dict, profile_text: str):
        """写入 User Profile (双写 PG + Redis)"""
        self._cache.write_user_profile(self.user_id, profile_tags, profile_text)

    def load(self) -> tuple[list[BaseMessage], bool]:
        """加载消息，返回 (messages, new_session)"""
        data = self._cache.read(self.user_id, self.session_id)
        self.theme_id = data.theme_id
        self.human_n = data.human_n
        self.message_n = data.message_n
        return data.messages, data.new_session

    def save(self, response: list[BaseMessage]):
        """
        保存消息（内部处理 summary 和批量写入）
        :param response: 全部上下文消息（可能有 summary 在首位）
        """
        first_id = response[0].id
        has_summary = not first_id.startswith('human') and not first_id.startswith('recommend') and not first_id.startswith('chat')

        messages_with_idx = []
        if has_summary:
            summary_idx = self.message_n - len(response) + 3
            response[0].id = f'summary_{summary_idx}'
            messages_with_idx.append((response[0], summary_idx, True))

        for i, msg in enumerate(response[-2:]):
            messages_with_idx.append((msg, self.message_n + i, False))

        self._cache.write_batch(
            self.user_id, self.session_id,
            messages_with_idx=messages_with_idx,
            theme_id=self.theme_id,
        )

        self.human_n += 1
        self.message_n += 2

        self._cache.write(
            self.user_id, self.session_id,
            messages=response,
            human_n=self.human_n,
            message_n=self.message_n,
            theme_id=self.theme_id,
        )

    def create_theme(self, abstract_agent, msg: BaseMessage):
        """创建 theme"""
        abstract = abstract_agent.invoke({'messages': msg})['messages'][-1].content
        self.theme_id = self._cache.create_theme(self.user_id, self.session_id, abstract)

    def update_theme(self):
        """更新 theme 的最后对话时间"""
        self._cache.update_theme(self.theme_id)