"""Download free TMDB posters by MovieLens ID, with resumable local state.

Uses public Kaggle metadata, not an API key. Images remain TMDB content;
see doc/movie-posters.md for attribution and source details.
"""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
from datetime import datetime, timezone
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import shutil
import threading
import time
import zipfile
from urllib.parse import urlparse

import requests
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "localData" / "posters"
POSTERS = ROOT / "frontend" / "public" / "posters"
DATASET = "https://www.kaggle.com/datasets/asaniczka/tmdb-movies-dataset-2023-930k-movies"
METADATA_URL = "https://www.kaggle.com/api/v1/datasets/download/asaniczka/tmdb-movies-dataset-2023-930k-movies/TMDB_movie_dataset_v11.csv"
PATH_PATTERN = re.compile(r"^/[A-Za-z0-9]+\.(?:jpg|png)$")
LOCAL = threading.local()


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def session() -> requests.Session:
    if not hasattr(LOCAL, "session"):
        LOCAL.session = requests.Session()
        LOCAL.session.headers["User-Agent"] = "CineWhisper-PosterCache/1.0 (personal non-commercial project)"
    return LOCAL.session


def fetch_metadata(destination: Path) -> None:
    if destination.is_file():
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    part = destination.with_suffix(".download")
    with session().get(METADATA_URL, stream=True, timeout=(15, 60)) as response:
        response.raise_for_status()
        with part.open("wb") as output:
            for chunk in response.iter_content(1024 * 1024):
                output.write(chunk)
    if zipfile.is_zipfile(part):
        extracted = destination.with_suffix(".extracting")
        with zipfile.ZipFile(part) as archive:
            with archive.open(destination.name) as source, extracted.open("wb") as output:
                shutil.copyfileobj(source, output)
        extracted.replace(destination)
        part.unlink()
    else:
        with part.open(encoding="utf-8-sig", newline="") as source:
            if next(csv.reader(source), [])[:2] != ["id", "title"]:
                raise ValueError("Metadata response is not the expected CSV")
        part.replace(destination)


def candidates(links_path: Path, metadata_paths: list[Path]) -> list[dict]:
    with links_path.open(encoding="utf-8-sig", newline="") as source:
        links = list(csv.DictReader(source))
    by_tmdb: dict[str, list[dict]] = {}
    by_imdb: dict[str, list[dict]] = {}
    for link in links:
        item = {"movie_id": int(link["movieId"]), "tmdb_id": link["tmdbId"],
                "imdb_id": "tt" + link["imdbId"].zfill(7), "paths": []}
        by_tmdb.setdefault(item["tmdb_id"], []).append(item)
        by_imdb.setdefault(item["imdb_id"], []).append(item)
    for path in metadata_paths:
        with path.open(encoding="utf-8-sig", newline="") as source:
            reader = csv.DictReader(source)
            if not {"id", "poster_path", "imdb_id"} <= set(reader.fieldnames or []):
                raise ValueError(f"Missing metadata columns: {path.name}")
            for row in reader:
                poster = row.get("poster_path", "") or ""
                targets = by_tmdb.get(row["id"], []) + by_imdb.get(row["imdb_id"], [])
                for item in targets:
                    # Do not attach a poster when two known IMDb IDs disagree.
                    if row["imdb_id"] and item["imdb_id"] != row["imdb_id"]:
                        continue
                    if row["id"].isdigit():
                        item.setdefault("resolved_tmdb_id", row["id"])
                    if PATH_PATTERN.fullmatch(poster) and poster not in item["paths"]:
                        item["paths"].append(poster)
    return sorted((item for values in by_imdb.values() for item in values), key=lambda x: x["movie_id"])


class PosterPage(HTMLParser):
    def __init__(self):
        super().__init__()
        self.path = ""

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag != "img" or "poster" not in attrs.get("class", "").split() or self.path:
            return
        url = urlparse(attrs.get("src", ""))
        path = "/" + url.path.rsplit("/", 1)[-1]
        if url.hostname in {"media.themoviedb.org", "image.tmdb.org"} and PATH_PATTERN.fullmatch(path):
            self.path = path


def page_poster(item: dict) -> tuple[str, str]:
    """Refresh only missing images from a public page with a matching IMDb ID."""
    movie_id = item.get("resolved_tmdb_id") or item["tmdb_id"]
    if not movie_id.isdigit():
        return "", "no_tmdb_id"
    url = "https://www.themoviedb.org/movie/" + movie_id
    try:
        response = session().get(url, timeout=(10, 20))
        if response.status_code != 200:
            return "", f"page_http_{response.status_code}"
        ids = set(re.findall(r"imdb\.com/title/(tt\d+)", response.text))
        if item["imdb_id"] not in ids:
            return "", "page_identity_unconfirmed"
        parser = PosterPage()
        parser.feed(response.text)
        return parser.path, "page_found" if parser.path else "page_no_poster"
    except requests.RequestException as exc:
        return "", type(exc).__name__


def download(item: dict, output: Path, size: str, refresh_missing: bool = False) -> dict:
    target = output / f"{item['movie_id']}.jpg"
    result = {k: v for k, v in item.items() if k != "paths"}
    result["checked_at"] = now()
    if target.is_file() and target.stat().st_size:
        return dict(result, status="existing", bytes=target.stat().st_size)
    if refresh_missing:
        path, page_status = page_poster(item)
        result["page_status"] = page_status
        if path:
            item = dict(item, paths=[path] + [p for p in item["paths"] if p != path])
    if not item["paths"]:
        return dict(result, status="no_path")
    errors = []
    for path in item["paths"]:
        url = f"https://image.tmdb.org/t/p/{size}{path}"
        for attempt in range(3):
            try:
                with session().get(url, timeout=(10, 25), stream=True) as response:
                    if response.status_code == 404:
                        errors.append("404")
                        break
                    if response.status_code == 429 or response.status_code >= 500:
                        if attempt < 2:
                            delay = response.headers.get("Retry-After", "")
                            time.sleep(min(60, int(delay)) if delay.isdigit() else 2 ** (attempt + 1))
                            continue
                    response.raise_for_status()
                    if not response.headers.get("Content-Type", "").startswith("image/"):
                        errors.append("not_image")
                        break
                    part = target.with_suffix(".jpg.part")
                    try:
                        total = 0
                        with part.open("wb") as image_file:
                            for chunk in response.iter_content(64 * 1024):
                                total += len(chunk)
                                if total > 12 * 1024 * 1024:
                                    raise ValueError("Image exceeds 12 MB")
                                image_file.write(chunk)
                        with Image.open(part) as image:
                            image.verify()
                        # Store JPEG consistently, including rare PNG responses.
                        with Image.open(part) as image:
                            if image.format != "JPEG":
                                image.convert("RGB").save(part, format="JPEG", quality=90)
                        digest = hashlib.sha256(part.read_bytes()).hexdigest()
                        part.replace(target)
                        return dict(result, status="downloaded", bytes=target.stat().st_size,
                                    url=url, sha256=digest)
                    finally:
                        part.unlink(missing_ok=True)
            except (requests.RequestException, OSError, ValueError) as exc:
                if attempt < 2:
                    time.sleep(2 ** attempt)
                    continue
                errors.append(type(exc).__name__)
    return dict(result, status="unavailable", errors=errors)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--metadata", type=Path, help="Use a downloaded metadata CSV")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--limit", type=int, default=0, help="Download a sample; zero means all")
    parser.add_argument("--retry-unavailable", action="store_true")
    parser.add_argument("--refresh-missing-pages", action="store_true",
                        help="Refresh only missing posters from public TMDB pages, checking IMDb identity")
    parser.add_argument("--size", choices=["w342", "w500", "w780"], default="w500")
    args = parser.parse_args()
    if not 1 <= args.workers <= 16 or args.limit < 0:
        parser.error("workers must be 1..16; limit must be nonnegative")
    CACHE.mkdir(parents=True, exist_ok=True)
    POSTERS.mkdir(parents=True, exist_ok=True)
    metadata = args.metadata or CACHE / "TMDB_movie_dataset_v11.csv"
    if not args.metadata:
        fetch_metadata(metadata)
    sources = [metadata]
    older = CACHE / "movies_metadata.csv"
    if older.is_file() and older != metadata:
        sources.append(older)
    items = candidates(ROOT / "go_backend" / "data" / "link.csv", sources)
    if args.limit:
        items = items[:args.limit]
    state_path = CACHE / "downloads.jsonl"
    previous = {}
    if state_path.is_file():
        for line in state_path.read_text(encoding="utf-8").splitlines():
            try:
                entry = json.loads(line)
                previous[entry["movie_id"]] = entry
            except (ValueError, KeyError):
                continue  # A crash may leave one partial final record.
    counts: Counter = Counter()
    pending = []
    for item in items:
        old = previous.get(item["movie_id"], {})
        if (POSTERS / f"{item['movie_id']}.jpg").is_file():
            counts["existing"] += 1
        elif old.get("status") in {"unavailable", "no_path"} and not (args.retry_unavailable or args.refresh_missing_pages):
            counts["previously_unavailable"] += 1
        else:
            pending.append(item)
    print(json.dumps({"total": len(items), "with_paths": sum(bool(i["paths"]) for i in items),
                      "pending": len(pending), **counts}), flush=True)
    started = time.monotonic()
    with state_path.open("a", encoding="utf-8", buffering=1) as state, ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = [pool.submit(download, item, POSTERS, args.size, args.refresh_missing_pages) for item in pending]
        for index, future in enumerate(as_completed(futures), 1):
            result = future.result()
            state.write(json.dumps(result, ensure_ascii=False) + "\n")
            previous[result["movie_id"]] = result
            counts[result["status"]] += 1
            if index % 100 == 0 or index == len(pending):
                print(json.dumps({"processed": index, "pending_total": len(pending),
                                  "elapsed_seconds": round(time.monotonic() - started), **counts}), flush=True)
    files = list(POSTERS.glob("*.jpg"))
    missing = [item for item in items if not (POSTERS / f"{item['movie_id']}.jpg").is_file()]
    with (CACHE / "missing.csv").open("w", encoding="utf-8-sig", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(["movie_id", "tmdb_id", "imdb_id", "status", "page_status", "errors"])
        for item in missing:
            result = previous.get(item["movie_id"], {})
            writer.writerow([item["movie_id"], item["tmdb_id"], item["imdb_id"], result.get("status", ""),
                             result.get("page_status", ""), ";".join(result.get("errors", []))])
    summary = {"completed_at": now(), "source": DATASET, "image_source": "TMDB",
               "size": args.size, "total_link_records": len(items), "counts": dict(counts),
               "local_posters": len(files), "missing_in_selection": len(missing),
               "local_bytes": sum(p.stat().st_size for p in files)}
    (CACHE / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
