# 耗时追踪工具模块
import asyncio
import time
import logging
import functools
from typing import Callable, Any
from contextlib import contextmanager

logger = logging.getLogger(__name__)

# 全局计时统计
_timing_stats = {}

def reset_timing_stats():
    """重置计时统计"""
    global _timing_stats
    _timing_stats = {}

def get_timing_stats():
    """获取计时统计"""
    return dict(_timing_stats)

class TimingStats:
    """计时统计类"""
    def __init__(self):
        self.timings = []

    def add(self, name: str, duration: float):
        if name not in _timing_stats:
            _timing_stats[name] = []
        _timing_stats[name].append(duration)

# 全局实例
_stats = TimingStats()

def timing(name: str = None):
    """计时装饰器"""
    def decorator(func: Callable) -> Callable:
        @functools.wraps(func)
        def sync_wrapper(*args, **kwargs) -> Any:
            start = time.time()
            try:
                result = func(*args, **kwargs)
                return result
            finally:
                duration = time.time() - start
                func_name = name or f"{func.__module__}.{func.__name__}"
                _stats.add(func_name, duration)
                logger.debug(f"[TIMING] {func_name}: {duration*1000:.2f}ms")
        @functools.wraps(func)
        async def async_wrapper(*args, **kwargs) -> Any:
            start = time.time()
            try:
                result = await func(*args, **kwargs)
                return result
            finally:
                duration = time.time() - start
                func_name = name or f"{func.__module__}.{func.__name__}"
                _stats.add(func_name, duration)
                logger.debug(f"[TIMING] {func_name}: {duration*1000:.2f}ms")
        if asyncio.iscoroutinefunction(func):
            return async_wrapper
        return sync_wrapper
    return decorator

@contextmanager
def timer(name: str = None):
    """计时上下文管理器"""
    start = time.time()
    name = name or "unknown"
    try:
        yield
    finally:
        duration = time.time() - start
        _stats.add(name, duration)
        logger.debug(f"[TIMING] {name}: {duration*1000:.2f}ms")
