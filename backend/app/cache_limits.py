"""Keep all download caches under one disk budget (SATQUERY_CACHE_GB, used online).

A free Hugging Face Space has a small disk that is wiped on restart, so caches are only
a speed-up there. When the budget is set, the oldest cached files across every cache
folder are deleted first until the total fits again. 0 = off (local default)."""

import logging
import threading
import time
from pathlib import Path

log = logging.getLogger(__name__)
DATA = Path(__file__).resolve().parents[1] / "data"
FOLDERS = (DATA / "cache", DATA / "crop_type_cache")
CHECK_EVERY_SECONDS = 300


def _files(folders):
    for folder in folders:
        if folder.is_dir():
            for path in folder.rglob("*"):
                try:
                    if path.is_file():
                        stat = path.stat()
                        yield stat.st_mtime, stat.st_size, path
                except OSError:
                    continue


def trim(limit_bytes: int, folders=FOLDERS) -> int:
    """Delete the oldest cached files until the total is at most limit_bytes; return bytes freed."""
    files = sorted(_files(folders))
    total = sum(size for _, size, _ in files)
    freed = 0
    for _, size, path in files:
        if total <= limit_bytes:
            break
        try:
            path.unlink()
        except OSError:
            continue
        total -= size
        freed += size
    return freed


def start(limit_gb: float) -> None:
    """Trim now and then every few minutes in a background thread (no-op when limit_gb <= 0)."""
    if limit_gb <= 0:
        return
    limit = int(limit_gb * 1024**3)

    def loop():
        while True:
            try:
                freed = trim(limit)
                if freed:
                    log.info("Cache budget: removed %.0f MB of old cached files", freed / 1024**2)
            except Exception as exc:  # the cache janitor must never stop the app
                log.warning("Cache budget check failed: %s", exc)
            time.sleep(CHECK_EVERY_SECONDS)

    threading.Thread(target=loop, name="cache-budget", daemon=True).start()
