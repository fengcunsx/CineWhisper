"""Restore a trusted local archive into EMPTY databases; never overwrite tables."""
import argparse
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
from backup_local import connection_args, digest, pg_tool


def main():
    from agent.config.settings import DB_URL, MSG_URL
    import psycopg2
    from psycopg2 import sql
    from sqlalchemy.engine import make_url
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--movies-db", help="New/empty target database; defaults to DB_URL database")
    parser.add_argument("--agent-db", help="New/empty target database; defaults to MSG_URL database")
    parser.add_argument("--index-dir", type=Path, default=ROOT / "localData" / "FAISS")
    args = parser.parse_args()
    targets = []
    # Validate ALL targets before restoring anything. No DROP/TRUNCATE operations.
    for label, url, target in [("movies", DB_URL, args.movies_db), ("agent", MSG_URL, args.agent_db)]:
        info = make_url(url)
        database = target or info.database
        parameters = dict(host=info.host or "localhost", port=info.port or 5432,
                          user=info.username or "postgres", password=info.password or "", connect_timeout=5)
        admin = psycopg2.connect(dbname="postgres", **parameters)
        try:
            admin.autocommit = True
            with admin.cursor() as cursor:
                cursor.execute("SELECT 1 FROM pg_database WHERE datname=%s", (database,))
                exists = cursor.fetchone() is not None
                if not exists:
                    cursor.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
        finally:
            admin.close()
        with psycopg2.connect(dbname=database, **parameters) as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema='public'")
                if cursor.fetchone()[0]:
                    raise RuntimeError(f"Refusing to overwrite nonempty database: {database}")
        targets.append((label, url, database))
    if len({(make_url(url).host, make_url(url).port, database) for _, url, database in targets}) != 2:
        raise RuntimeError("Movie and agent database targets must be different")
    (ROOT / ".runtime").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="restore-", dir=ROOT / ".runtime") as temporary:
        temp = Path(temporary)
        with zipfile.ZipFile(args.archive) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            if manifest.get("format") != 1:
                raise RuntimeError("Unsupported backup format")
            for name, metadata in manifest["files"].items():
                destination = (temp / name).resolve()
                if not destination.is_relative_to(temp.resolve()):
                    raise RuntimeError("Unsafe archive path")
                destination.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(name) as source, destination.open("wb") as output:
                    shutil.copyfileobj(source, output)
                if destination.stat().st_size != metadata["bytes"] or digest(destination) != metadata["sha256"]:
                    raise RuntimeError(f"Archive integrity check failed: {name}")
        print("Archive hashes verified.", flush=True)
        # Reject conflicting existing index files before database restore.
        indices = []
        for source in (temp / "localData" / "FAISS").rglob("*"):
            if source.is_file():
                destination = args.index_dir / source.relative_to(temp / "localData" / "FAISS")
                if destination.exists() and digest(source) != digest(destination):
                    raise RuntimeError(f"Conflicting index: {destination}; choose --index-dir")
                indices.append((source, destination))
        for label, url, database in targets:
            pg_args, env, _ = connection_args(url)
            print(f"Restoring {label} into {database}...", flush=True)
            subprocess.run([pg_tool("pg_restore"), *pg_args, "-d", database, "-j", "4", "--exit-on-error", "--no-owner", "--no-acl", str(temp / "databases" / f"{label}.dump")], env=env, check=True)
        for source, destination in indices:
            destination.parent.mkdir(parents=True, exist_ok=True)
            if not destination.exists():
                shutil.copyfile(source, destination)
    print("Restore complete. Point DB_URL/MSG_URL and Go DB settings to these targets before starting.")


if __name__ == "__main__":
    main()
