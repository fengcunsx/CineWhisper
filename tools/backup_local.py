"""Create a private data archive: two PG snapshots + trusted FAISS files.

No API keys, environment files, Redis data or dependency folders are included.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def pg_tool(name):
    configured = os.getenv("PG_BIN")
    candidate = Path(configured) / (name + (".exe" if os.name == "nt" else "")) if configured else None
    if candidate and candidate.is_file():
        return str(candidate)
    found = shutil.which(name)
    if not found:
        raise RuntimeError(f"Missing {name}; set PG_BIN in .env.local")
    return found


def digest(path):
    value = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def connection_args(url):
    from sqlalchemy.engine import make_url
    info = make_url(url)
    env = os.environ.copy()
    env["PGPASSWORD"] = info.password or ""
    args = ["-h", info.host or "localhost", "-p", str(info.port or 5432), "-U", info.username or "postgres"]
    return args, env, info.database


def main():
    from agent.config.settings import DB_URL, MSG_URL, FAISS_INDEX_PATH, FAISS_GTAG_PATH
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Output exists; choose a new filename.")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    (ROOT / ".runtime").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="backup-", dir=ROOT / ".runtime") as temporary:
        temp = Path(temporary)
        entries = {}
        for name, url in [("movies", DB_URL), ("agent", MSG_URL)]:
            print(f"Exporting {name} database (read-only snapshot)...", flush=True)
            pg_args, env, database = connection_args(url)
            destination = temp / f"{name}.dump"
            subprocess.run([pg_tool("pg_dump"), *pg_args, "-d", database, "-Fc", "-Z", "1", "--no-owner", "--no-acl", "-f", str(destination)], env=env, check=True)
            subprocess.run([pg_tool("pg_restore"), "--list", str(destination)], check=True, stdout=subprocess.DEVNULL)
            entries[f"databases/{name}.dump"] = destination
        for label, directory in [("vectors", FAISS_INDEX_PATH), ("GTag", FAISS_GTAG_PATH)]:
            for filename in ["index.faiss", "index.pkl"]:
                path = Path(directory) / filename
                if label == "vectors" and not path.is_file():
                    raise RuntimeError(f"Missing required movie FAISS {filename}")
                if path.is_file():
                    entries[f"localData/FAISS/{label}/{filename}"] = path
        manifest = {"format": 1, "created_utc": datetime.now(timezone.utc).isoformat(),
                    "files": {name: {"bytes": path.stat().st_size, "sha256": digest(path)} for name, path in entries.items()}}
        partial = args.output.with_suffix(args.output.suffix + ".partial")
        try:
            with zipfile.ZipFile(partial, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as archive:
                for name, path in entries.items():
                    print(f"Archiving {name} ({path.stat().st_size:,} bytes)", flush=True)
                    archive.write(path, name)
                archive.writestr("manifest.json", json.dumps(manifest, indent=2) + "\n")
            partial.replace(args.output)
        finally:
            partial.unlink(missing_ok=True)
    print(f"Created {args.output.resolve()} ({args.output.stat().st_size:,} bytes)", flush=True)
    print("Keep this archive private: it includes user records and conversation history.")


if __name__ == "__main__":
    main()
