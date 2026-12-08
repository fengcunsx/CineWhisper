"""
集中配置管理
所有硬编码配置统一在此文件管理，支持环境变量覆盖
"""

import os
from pathlib import Path
from dotenv import load_dotenv
from sqlalchemy.engine import URL

PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env.local", override=False)


# ============== 数据库配置 ==============
def _database_url(override, prefix, default_name):
    explicit = os.getenv(override)
    if explicit:
        return explicit
    return URL.create(
        "postgresql",
        username=os.getenv(f"{prefix}_USER", "postgres"),
        password=os.getenv(f"{prefix}_PASSWORD") or None,
        host=os.getenv(f"{prefix}_HOST", "127.0.0.1"),
        port=int(os.getenv(f"{prefix}_PORT", "5432")),
        database=os.getenv(f"{prefix}_NAME", default_name),
    ).render_as_string(hide_password=False)


DB_URL = _database_url("DB_URL", "MOVIES_DB", "movies")
MSG_URL = _database_url("MSG_URL", "AGENT_DB", "agent")


# ============== ZHIPU AI 配置 ==============
ZHIPU_API_KEY = os.getenv("ZHIPU_API_KEY", "")
ZHIPU_SEARCH_API_KEY = os.getenv("ZHIPU_SEARCH_API_KEY", "")  # 用于 web search


# ============== 第三方 API 配置 ==============
TAVILY_API_KEY = os.getenv("TAVILY_API_KEY", "")
TMDB_API_KEY = os.getenv("TMDB_API_KEY", "")


# ============== LLM 模型配置 ==============
# 主模型 (对话/推荐)
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
LLM_MODEL = os.getenv("LLM_MODEL", "deepseek-v4-flash")
# 推理模型 (意图识别等)
LLM_REASON_MODEL = os.getenv("LLM_REASON_MODEL", LLM_MODEL)
# 快速模型 (结构化输出重试)
LLM_FAST_MODEL = os.getenv("LLM_FAST_MODEL", LLM_MODEL)
# 推理模型
LLM_TEMPERATURE = float(os.getenv("LLM_TEMPERATURE", "0.2"))


# ============== gRPC 配置 ==============
GRPC_PORT = int(os.getenv("GRPC_PORT", "50051"))


# ============== FAISS 配置 ==============
FAISS_INDEX_PATH = os.getenv(
    "FAISS_INDEX_PATH",
    str(PROJECT_ROOT / "localData" / "FAISS" / "vectors")
)

FAISS_GTAG_PATH = os.getenv(
    "FAISS_GTAG_PATH",
    str(PROJECT_ROOT / "localData" / "FAISS" / "GTag")
)


# ============== Redis 配置 ==============
REDIS_HOST = os.getenv("REDIS_HOST", "localhost")
REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))
REDIS_DB = int(os.getenv("REDIS_DB", "0"))
REDIS_PASSWORD = os.getenv("REDIS_PASSWORD", "")
# 会话缓存 TTL (秒)
REDIS_SESSION_TTL = int(os.getenv("REDIS_SESSION_TTL", "1800"))  # 30分钟


# ============== 数据库连接池配置 ==============
DB_POOL_SIZE = int(os.getenv("DB_POOL_SIZE", "10"))
DB_MAX_OVERFLOW = int(os.getenv("DB_MAX_OVERFLOW", "20"))
DB_POOL_TIMEOUT = int(os.getenv("DB_POOL_TIMEOUT", "30"))


# ============== Manager 池配置 ==============
MANAGER_POOL_SIZE = int(os.getenv("MANAGER_POOL_SIZE", "10"))


# ============== 请求超时配置 ==============
REQUEST_TIMEOUT = int(os.getenv("REQUEST_TIMEOUT", "30"))
