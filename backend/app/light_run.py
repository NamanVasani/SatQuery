"""The light server's heavy checks: each one in its own short-lived copy of the API process (Linux only).

Why: the server has 512 MB. A check that ran inside the API left 25 to 50 MB behind every time, so the fifth or
sixth one no longer fitted. A copy that ends gives everything back, and if one ever needs too much, only the copy
is stopped: the site and everybody else's page go on.

How: when the API has loaded its code, and before it opens a thread, a database connection or a port, it forks a
"starter" that only waits. For each check the starter forks once more. The copies share the loaded code with the
API (nothing is loaded twice), run the normal route, write the answer to a file and end.

* One check at a time: the caller holds the one place in the line (heavy_work.slot).
* A watcher stops the copy when the whole container comes near its limit, when it takes too long, or when the
  visitor has gone.
* Long checks: the page asks to be answered later (POLL_HEADER), gets 202 at once and collects the answer from
  /api/runs/{id}/result, so no request stays open for minutes.
* Finished answers stay on disk for a while: the same question again costs nothing.
"""

from __future__ import annotations

import asyncio
import contextlib
import gc
import hashlib
import json
import logging
import os
import shutil
import signal
import socket
import sys
import tempfile
import time
from collections import OrderedDict
from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response

log = logging.getLogger("satquery.light")

POLL_HEADER = "X-SatQuery-Later"
STEP = 0.2  # seconds between two looks at the running copy
# Memory that cannot be given back (programs, not file copies the system may drop), for the whole container.
STOP_AT_MB = 440
KEEP_SECONDS = 3600
KEEP_MB = 120
FOLDER = Path(tempfile.gettempdir()) / "satquery-light"

TOO_BIG = (
    "This check needs more memory than this free server has, so it was stopped. "
    "Please choose a smaller square and try again."
)
FAILED = "This check stopped before it was finished. Please try again in a minute."

_starter: socket.socket | None = None
_turn: asyncio.Lock | None = None


# ---------------------------------------------------------------- the starter and its copies


def start() -> bool:
    """Fork the starter. Called once, at the end of loading the API."""
    global _starter
    if _starter is not None or not sys.platform.startswith("linux") or "pytest" in sys.modules:
        return False
    from . import accounts

    accounts.close_pool()  # creating the first admin may have opened it: no connection may be shared
    ours, theirs = socket.socketpair()
    gc.collect()
    gc.freeze()  # the loaded code stays shared: the collector will not touch (and so copy) it
    if os.fork() == 0:
        ours.close()
        try:
            _wait_for_work(theirs)
        finally:
            os._exit(0)
    theirs.close()
    ours.setblocking(False)
    _starter = ours
    return True


def ready() -> bool:
    return _starter is not None


def _wait_for_work(line: socket.socket) -> None:
    signal.set_wakeup_fd(-1)
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    asyncio._set_running_loop(None)
    gc.disable()
    while folder := line.recv(4096).decode():
        pid = os.fork()
        if pid == 0:
            line.close()
            gc.enable()
            with contextlib.suppress(OSError):  # if memory ever runs out, the system stops the copy first
                Path("/proc/self/oom_score_adj").write_text("1000")
            code = 1
            try:
                asyncio.run(_answer_to_file(Path(folder)))
                code = 0
            except BaseException:  # noqa: BLE001 - the copy ends here; the API answers for it
                log.exception("a light check failed")
            finally:
                os._exit(code)
        line.sendall(f"{pid}\n".encode())
        _, status = os.waitpid(pid, 0)
        line.sendall(f"end {status}\n".encode())


async def _answer_to_file(folder: Path) -> None:
    """In the copy: the normal route, without the middleware (the API did the sign-in and the limits already)."""
    from starlette.middleware.exceptions import ExceptionMiddleware

    from . import heavy_work, light_server

    main = sys.modules["app.main"]
    asked = json.loads((folder / "asked.json").read_text())
    body = (folder / "asked.body").read_bytes()
    light_server.tune_copy(asked["known"])
    sent = {"status": 500, "headers": []}
    sending = False

    async def receive():
        nonlocal sending
        if sending:
            await asyncio.Event().wait()
        sending = True
        return {"type": "http.request", "body": body, "more_body": False}

    with open(folder / "body", "wb") as file:

        async def send(message):
            if message["type"] == "http.response.start":
                sent["status"] = message["status"]
                sent["headers"] = [(k.decode("latin-1"), v.decode("latin-1")) for k, v in message["headers"]]
            elif message["type"] == "http.response.body":
                file.write(message.get("body", b""))

        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": asked["method"],
            "scheme": "http",
            "path": asked["path"],
            "raw_path": asked["path"].encode(),
            "root_path": "",
            "query_string": asked["query"].encode(),
            "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())],
            "client": ("127.0.0.1", 0),
            "server": ("127.0.0.1", 8004),
            "app": main.app,
            "state": {"user": asked["user"]},
        }
        request = Request(scope, receive)
        heavy_work.begin_request(request)
        handlers = {k: v for k, v in main.app.exception_handlers.items() if k not in (Exception, 500)}
        route = ExceptionMiddleware(_with_stacks(main.app.router), handlers=handlers)
        try:
            async with heavy_work.slot():
                await route(scope, receive, send)
        except HTTPException as problem:  # over its time limit
            answer = JSONResponse({"detail": problem.detail}, problem.status_code)
            file.seek(0)
            file.truncate()
            await answer(scope, receive, send)
        except Exception:
            log.exception("a light check failed: %s", asked["path"])
            file.seek(0)
            file.truncate()
            await (await main.unexpected_error(request, Exception()))(scope, receive, send)
        sent["refused"] = heavy_work.was_refused()
    (folder / "answer.tmp").write_text(json.dumps(sent))
    os.replace(folder / "answer.tmp", folder / "answer.json")


def _with_stacks(router):
    """FastAPI's routes expect this from its own outer middleware."""

    async def app(scope, receive, send):
        async with contextlib.AsyncExitStack() as stack:
            scope["fastapi_middleware_astack"] = stack
            await router(scope, receive, send)

    return app


# ---------------------------------------------------------------- the API's side


def used_mb() -> float | None:
    """Memory of the whole container that cannot be given back, or None where the system does not say."""
    try:
        parts = dict(line.split() for line in Path("/sys/fs/cgroup/memory.stat").read_text().splitlines())
        return (int(parts["anon"]) + int(parts["shmem"]) + int(parts["slab_unreclaimable"])) / 1048576
    except (OSError, KeyError, ValueError):
        pass
    try:  # older systems
        for line in Path("/sys/fs/cgroup/memory/memory.stat").read_text().splitlines():
            if line.startswith("total_rss "):
                return int(line.split()[1]) / 1048576
    except (OSError, ValueError):
        pass
    return None


class Kept:
    """Finished answers on disk, newest last."""

    def __init__(self) -> None:
        self.items: "OrderedDict[str, tuple[float, int, Path, dict]]" = OrderedDict()

    def get(self, key: str) -> tuple[Path, dict] | None:
        found = self.items.get(key)
        if found is None or time.monotonic() - found[0] > KEEP_SECONDS:
            return None
        self.items.move_to_end(key)
        return found[2], found[3]

    def put(self, key: str, folder: Path, answer: dict) -> None:
        self.drop(key)
        self.items[key] = (time.monotonic(), (folder / "body").stat().st_size, folder, answer)
        now = time.monotonic()
        for old in [k for k, v in self.items.items() if now - v[0] > KEEP_SECONDS]:
            self.drop(old)
        while len(self.items) > 1 and sum(v[1] for v in self.items.values()) > KEEP_MB * 1048576:
            self.drop(next(iter(self.items)))

    def drop(self, key: str) -> None:
        if old := self.items.pop(key, None):
            shutil.rmtree(old[2], ignore_errors=True)


KEPT = Kept()


class Shelf:
    """The few newest answers one copy leaves on disk for the next one (same use as heavy_work.KeptAnswers)."""

    def __init__(self, name: str, most: int = 12) -> None:
        self.folder, self.most = FOLDER / f"shelf-{name}", most

    def _file(self, key: str) -> Path:
        return self.folder / f"{hashlib.sha256(key.encode()).hexdigest()}.json"

    def get(self, key: str):
        try:
            return json.loads(self._file(key).read_text())
        except (OSError, ValueError):
            return None

    def put(self, key: str, value) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        self._file(key).write_text(json.dumps(value))
        for old in sorted(self.folder.iterdir(), key=lambda f: f.stat().st_mtime)[: -self.most]:
            old.unlink(missing_ok=True)


def question_key(path: str, body: bytes) -> str:
    try:
        body = json.dumps(json.loads(body), sort_keys=True).encode()
    except ValueError:
        pass
    return hashlib.sha256(path.encode() + b"\0" + body + time.strftime("%Y-%m-%d", time.gmtime()).encode()).hexdigest()


def reply(folder: Path, answer: dict) -> Response:
    skip = {"content-length", "content-type", "last-modified", "etag"}
    kind = next((v for k, v in answer["headers"] if k.lower() == "content-type"), "application/json")
    headers = {k: v for k, v in answer["headers"] if k.lower() not in skip}
    return FileResponse(folder / "body", status_code=answer["status"], media_type=kind, headers=headers)


def _known() -> dict:
    """What a check looks up in the database, read here so that the copy needs no connection. No secrets."""
    from . import key_store, providers

    return {name: key_store._read(name) for name in (providers.SETTINGS_NAME, key_store.STATUS_NAME)}


async def run(request: Request) -> Response:
    """The answer of a heavy route, made in a copy. The caller holds the slot."""
    global _turn
    from . import heavy_work, light_server

    if _turn is None:
        _turn = asyncio.Lock()
    path, body = request.url.path, await request.body()
    key = question_key(path, body)
    if saved := KEPT.get(key):
        return reply(*saved)
    FOLDER.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(dir=FOLDER))
    user = getattr(request.state, "user", None) or {}
    asked = {
        "method": request.method,
        "path": path,
        "query": request.url.query,
        "user": {"id": user["id"]} if "id" in user else None,
        "known": await asyncio.to_thread(_known),
    }
    (folder / "asked.json").write_text(json.dumps(asked))
    (folder / "asked.body").write_bytes(body)
    done = False
    try:
        async with _turn:
            why = await _in_a_copy(folder, light_server.run_seconds(path) + 15)
        for name in ("asked.json", "asked.body"):
            (folder / name).unlink(missing_ok=True)
        try:
            answer = json.loads((folder / "answer.json").read_text())
        except (OSError, ValueError):
            answer = None
        if answer is None or why:
            if why == "gone":
                raise HTTPException(499, "The page was closed before this check was finished.")
            if why == "time":
                raise heavy_work.TooLong()
            raise HTTPException(503, TOO_BIG if why == "memory" else FAILED)
        if answer.pop("refused", False):
            heavy_work.never_worked()
        if answer["status"] == 200:
            KEPT.put(key, folder, answer)
            done = True
            return reply(folder, answer)
        data = (folder / "body").read_bytes()
        kind = next((v for k, v in answer["headers"] if k.lower() == "content-type"), "application/json")
        return Response(data, answer["status"], media_type=kind)
    finally:
        if not done:
            shutil.rmtree(folder, ignore_errors=True)


async def _in_a_copy(folder: Path, seconds: float) -> str:
    """Runs the copy to its end. "" = it ended by itself, else why it was stopped."""
    from . import heavy_work

    loop = asyncio.get_running_loop()
    assert _starter is not None
    try:
        await loop.sock_sendall(_starter, str(folder).encode())
        text = (await loop.sock_recv(_starter, 64)).decode()
    except OSError:
        text = ""
    if not text:  # the starter is gone: only a fresh start of the whole server brings it back
        log.error("the starter of light checks has ended; restarting the server")
        os.kill(os.getpid(), signal.SIGTERM)
        return "failed"
    pid = int(text.split()[0])
    ended = asyncio.ensure_future(_end(loop, text))
    why, over, last = "", time.monotonic() + seconds, 0.0
    try:
        while not ended.done():
            await asyncio.wait({ended}, timeout=STEP)
            if ended.done():
                break
            now = time.monotonic()
            memory = used_mb()
            if memory is not None and memory > STOP_AT_MB:
                why = "memory"
            elif now > over:
                why = "time"
            elif now - last > 1:
                last = now
                if await heavy_work.visitor_gone():
                    why = "gone"
            if why:
                log.warning("light check stopped: %s (%s MB)", why, memory and round(memory))
                with contextlib.suppress(ProcessLookupError):
                    os.kill(pid, signal.SIGKILL)
                break
    finally:
        if not ended.done():
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
            await asyncio.shield(ended)
    status = await ended
    if not why and os.WIFSIGNALED(status) and os.WTERMSIG(status) == signal.SIGKILL:
        why = "memory"  # the system stopped it
    return why


async def _end(loop, text: str) -> int:
    while "end " not in text or not text.endswith("\n"):
        more = (await loop.sock_recv(_starter, 64)).decode()
        if not more:
            return 1
        text += more
    return int(text.rsplit("end ", 1)[1])
