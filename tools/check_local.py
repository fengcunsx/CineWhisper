"""Read-only preflight: no embeddings, model calls or schema changes."""
import os
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    from agent.config.settings import DB_URL, MSG_URL, FAISS_INDEX_PATH, DEEPSEEK_API_KEY, ZHIPU_API_KEY
    from sqlalchemy import create_engine, inspect
    import redis
    errors = []
    if sys.version_info[:2] != (3, 12):
        errors.append("Use Python 3.12 (validated runtime).")
    for name, value in [
        ("JWT_SECRET", os.getenv("JWT_SECRET")),
        ("JWT_REFRESH_SECRET", os.getenv("JWT_REFRESH_SECRET")),
        ("DEEPSEEK_API_KEY", DEEPSEEK_API_KEY),
        ("ZHIPU_API_KEY", ZHIPU_API_KEY),
    ]:
        if not (value or "").strip():
            errors.append(f"Missing {name} in .env.local / process environment.")
    for filename in ["index.faiss", "index.pkl"]:
        if not (Path(FAISS_INDEX_PATH) / filename).is_file():
            errors.append(f"Missing FAISS {filename}; restore the trusted data bundle first.")
    for name, url, required in [
        ("movies", DB_URL, {"moviedetails", "users", "ratings", "movierecommendation", "top", "userprofile", "session_profile"}),
        ("agent", MSG_URL, {"theme", "conversationhistory"}),
    ]:
        engine = None
        try:
            engine = create_engine(url, connect_args={"connect_timeout": 3})
            missing = required - set(inspect(engine).get_table_names())
            if missing:
                errors.append(f"{name}: missing tables {sorted(missing)}; restore snapshot.")
            else:
                print(f"OK: {name} database tables")
        except Exception as exc:
            errors.append(f"{name}: check failed ({type(exc).__name__}; connection details omitted).")
        finally:
            if engine:
                engine.dispose()
    try:
        client = redis.Redis(host=os.getenv("REDIS_HOST", "localhost"), port=int(os.getenv("REDIS_PORT", "6379")),
                             password=os.getenv("REDIS_PASSWORD", "") or None,
                             db=int(os.getenv("REDIS_DB", "0")), socket_timeout=3, socket_connect_timeout=3)
        client.ping()
        client.close()
        print("OK: Redis")
    except Exception as exc:
        errors.append(f"Redis unavailable ({type(exc).__name__}).")
    for error in errors:
        print("ERROR:", error)
    if not errors:
        print("Preflight passed. Keys present; provider availability not tested.")
    return bool(errors)


if __name__ == "__main__":
    raise SystemExit(main())
