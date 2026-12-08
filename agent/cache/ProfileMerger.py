"""
ProfileMerger - Session Profile → User Profile 合并执行器

职责:
    1. 合并任务队列管理
    2. 超时检测 - 空闲会话自动合并
    3. 执行合并 - session profile 合并到 user profile

触发时机:
    - 超时合并: 会话空闲 N 分钟后自动合并
    - 手动触发: add_merge_task()
"""

import asyncio
import logging
import threading
import time
from dataclasses import dataclass, field

from cache.ProfileCache import ProfileCache

logger = logging.getLogger(__name__)


@dataclass
class MergeTask:
    """合并任务"""
    user_id: str
    session_id: int
    created_at: float = field(default_factory=time.time)
    status: str = "pending"  # pending, merging, done, failed


class ProfileMerger:
    """
    Session Profile → User Profile 合并执行器

    Key 设计:
        - 任务队列: pending_merges (Sorted Set, score=timestamp)
        - 合并锁: merge_lock:{session_id} (String, TTL)
    """

    _LOCK_TTL = 300  # 5 分钟锁超时

    def __init__(
        self,
        profile_cache: ProfileCache,
        idle_timeout: int = 30 * 60,  # 30 分钟空闲超时
        check_interval: int = 60,  # 1 分钟检查间隔
    ):
        self._cache = profile_cache
        self._idle_timeout = idle_timeout
        self._check_interval = check_interval
        self._pending_tasks: dict[str, MergeTask] = {}  # {f"{user_id}:{session_id}": task}
        self._running = False
        self._task_lock = threading.Lock()  # 使用 threading.Lock 而非 asyncio.Lock

    # ==================== 任务管理 ====================

    def add_merge_task(self, user_id: str, session_id: int):
        """
        添加待合并任务
        - 用于会话结束时主动触发合并
        """
        key = self._task_key(user_id, session_id)
        task = MergeTask(user_id=user_id, session_id=session_id)

        with self._task_lock:
            self._pending_tasks[key] = task

        logger.debug(f"ProfileMerger add_merge_task: {key}")

    def remove_merge_task(self, user_id: str, session_id: int):
        """移除已完成的合并任务"""
        key = self._task_key(user_id, session_id)

        with self._task_lock:
            self._pending_tasks.pop(key, None)

        logger.debug(f"ProfileMerger remove_merge_task: {key}")

    def _task_key(self, user_id: str, session_id: int) -> str:
        return f"{user_id}:{session_id}"

    # ==================== 合并执行 ====================

    async def trigger_merge(self, user_id: str, session_id: int) -> bool:
        """
        手动触发合并
        - 用于会话结束时调用
        """
        key = self._task_key(user_id, session_id)

        # 1. 检查是否已有任务在执行
        if await self._acquire_lock(key):
            try:
                return await self._do_merge(user_id, session_id)
            finally:
                await self._release_lock(key)
        else:
            logger.warning(f"ProfileMerger: {key} is already merging, skip")
            return False

    async def _do_merge(self, user_id: str, session_id: int) -> bool:
        """
        执行合并: Session Profile → User Profile
        """
        key = self._task_key(user_id, session_id)
        logger.info(f"ProfileMerger _do_merge: {key}")

        # 1. 读取 session profile
        session_data = self._cache.read_session(user_id, session_id)
        if not session_data or not session_data.profile_tags:
            logger.debug(f"ProfileMerger: session profile empty, skip merge: {key}")
            self.remove_merge_task(user_id, session_id)
            return True

        # 2. 读取 user profile
        user_data = self._cache.read_user(user_id)
        old_tags = user_data.profile_tags.get("tags", []) if user_data and user_data.profile_tags else []
        new_tags = session_data.profile_tags.get("tags", [])

        # 3. 合并 tags (使用 ProfileCache 静态方法)
        merged_tags_list = ProfileCache.merge_tags(old_tags, new_tags, session_id)

        # 4. 生成新的 profile_text (使用 ProfileCache 静态方法)
        merged_text = ProfileCache.generate_profile_text(merged_tags_list)

        # 5. 写入 user profile (双写 PG + Redis)
        self._cache.write_user(user_id, {"tags": merged_tags_list}, merged_text)

        self.remove_merge_task(user_id, session_id)
        logger.info(f"ProfileMerger: merge success for {key}")
        return True

    # ==================== 锁机制 ====================

    async def _acquire_lock(self, key: str) -> bool:
        """获取合并锁"""
        lock_key = f"merge_lock:{key}"
        # 使用 Redis SETNX
        import redis
        try:
            result = self._cache._client.set(lock_key, "1", nx=True, ex=self._LOCK_TTL)
            return result is True
        except Exception as e:
            logger.warning(f"_acquire_lock error: {e}")
            return True  # 失败时放行

    async def _release_lock(self, key: str):
        """释放合并锁"""
        lock_key = f"merge_lock:{key}"
        try:
            self._cache._client.delete(lock_key)
        except Exception as e:
            logger.warning(f"_release_lock error: {e}")

    # ==================== 超时检测 ====================

    async def start_idle_checker(self):
        """
        启动空闲检测循环
        - 定期检查 pending_tasks
        - 合并超时的任务
        """
        self._running = True
        logger.info("ProfileMerger: idle checker started")

        while self._running:
            try:
                await self._check_idle_tasks()
            except Exception as e:
                logger.error(f"ProfileMerger idle check error: {e}")

            await asyncio.sleep(self._check_interval)

    async def stop_idle_checker(self):
        """停止空闲检测"""
        self._running = False
        logger.info("ProfileMerger: idle checker stopped")

    async def _check_idle_tasks(self):
        """检查空闲任务，触发合并"""
        now = time.time()

        with self._task_lock:
            tasks_to_merge = [
                (task.user_id, task.session_id)
                for key, task in self._pending_tasks.items()
                if task.status == "pending" and (now - task.created_at) >= self._idle_timeout
            ]

        for user_id, session_id in tasks_to_merge:
            logger.debug(f"ProfileMerger: triggering idle merge for {user_id}:{session_id}")
            await self.trigger_merge(user_id, session_id)

    # ==================== Manager 集成 ====================

    def on_session_inactive(self, user_id: str, session_id: int):
        """
        会话失活回调
        - 在 ManagerPool 或中间件中调用
        - 添加到合并队列
        """
        self.add_merge_task(user_id, session_id)

    def on_session_end(self, user_id: str, session_id: int):
        """
        会话结束回调
        - 立即触发合并
        - 在新线程中运行事件循环
        """
        import threading
        def _run_merge():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                loop.run_until_complete(self.trigger_merge(user_id, session_id))
            finally:
                loop.close()
        thread = threading.Thread(target=_run_merge, daemon=True)
        thread.start()
