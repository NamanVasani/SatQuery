"""One heavy satellite run at a time for the whole server, first come first served.

Why: a Full HD analysis needs 0.5 to 1.5 GB while it works. Two at once (two visitors, or one visitor
and a place check) used more memory than the small live machine has, and the system then stopped the
whole server for everybody (26 Dec 2026: four times in one evening). Now a run waits its turn.

* Saved (cached) answers and light requests never come here, so they never wait.
* A waiting run says so honestly: GET /api/runs/{id} answers "waiting" and how many runs are ahead.
* Waiting has a limit (WAIT_SECONDS) and ends with a plain message instead of a hanging page.
* The place in the line and the slot are always given back: finished, failed, cancelled or timed out.

Works for async code and for plain threads alike (the city report runs in threads).
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import ctypes
import functools
import gc
import logging
import os
import re
import sys
import threading
import time
from collections import OrderedDict, deque

from fastapi import APIRouter, HTTPException, Request

from .client_address import client_address

log = logging.getLogger("satquery.heavy")

SLOTS = max(1, int(os.environ.get("SATQUERY_HEAVY_RUNS", "1") or 1))
# nginx ends a silent request after 300 s: the wait must leave room for the run itself.
WAIT_SECONDS = 150
MAX_WAITING = 10  # more people than this in the line would only time out: say "busy" at once
CHECK_SECONDS = 0.25
IDLE_CLEAN_SECONDS = 60  # after this long without a heavy run, picture memory is given back
RUNS_KEPT = 200
# A run that hangs inside a map library cannot be stopped from here. After this long its turn is given to the
# next in line, so one stuck run can never close the whole server. The longest real run takes a few minutes.
STUCK_SECONDS = 15 * 60

BUSY = (
    "SatQuery is busy with other people's satellite checks right now, and yours waited too long for its turn. "
    "Nothing was used up. Please try again in a minute or two."
)
# One person: one run plus one waiting. Every page sends one heavy request per button press; the second place
# is for a second tab, or for pressing Stop and starting again while the first run is still ending.
PER_OWNER = 2
YOURS_RUNNING = "You already have a check running and one waiting. Please wait for one of them to finish."
RUN_HEADER = "X-SatQuery-Run"
RUN_ID = re.compile(r"[A-Za-z0-9_-]{8,64}\Z")

# The request being served (set by the middleware) and whether this run already holds the slot.
_current: contextvars.ContextVar[dict | None] = contextvars.ContextVar("satquery_run", default=None)
_holding: contextvars.ContextVar[bool] = contextvars.ContextVar("satquery_heavy_slot", default=False)


class Busy(HTTPException):
    def __init__(self):
        super().__init__(503, BUSY, headers={"Retry-After": "60"})


class TooManyOfYours(HTTPException):
    def __init__(self):
        super().__init__(429, YOURS_RUNNING, headers={"Retry-After": "30"})


class Ticket:
    """One place in the line. owner: the person it belongs to (None = the server's own work)."""

    __slots__ = ("owner", "background", "started")

    def __init__(self, owner: str | None, background: bool):
        self.owner, self.background = owner, background
        self.started = 0.0


class HeavyQueue:
    def __init__(self, slots: int = SLOTS, max_waiting: int = MAX_WAITING, per_owner: int = PER_OWNER):
        self.slots, self.max_waiting, self.per_owner = slots, max_waiting, per_owner
        self.running: list[Ticket] = []
        self.waiting: deque[Ticket] = deque()
        self._lock = threading.Lock()

    def join(self, owner: str | None = None, background: bool = False) -> Ticket:
        """Take a place at the end of the line.

        One person holds at most per_owner places (running and waiting together), so nobody can fill the
        line and lock everybody else out. The server's own work is not refused and does not use up the
        places meant for visitors."""
        with self._lock:
            if not background:
                if owner is not None:
                    mine = sum(t.owner == owner for t in (*self.running, *self.waiting) if not t.background)
                    if mine >= self.per_owner:
                        raise TooManyOfYours()
                visitors = sum(not t.background for t in self.waiting)
                if len(self.running) >= self.slots and visitors >= self.max_waiting:
                    raise Busy()
            ticket = Ticket(owner, background)
            self.waiting.append(ticket)
            return ticket

    def try_start(self, ticket: Ticket) -> bool:
        with self._lock:
            now = time.monotonic()
            for stuck in [t for t in self.running if now - t.started > STUCK_SECONDS]:
                log.error("a heavy run of %s never ended; its turn goes to the next in line", stuck.owner)
                self.running.remove(stuck)
            if len(self.running) < self.slots and self.waiting and self.waiting[0] is ticket:
                ticket.started = now
                self.running.append(self.waiting.popleft())
                return True
            return False

    def leave(self, ticket: Ticket) -> None:
        """Give the place back, whether it was still waiting or already running."""
        with self._lock:
            with contextlib.suppress(ValueError):
                self.waiting.remove(ticket)
            with contextlib.suppress(ValueError):
                self.running.remove(ticket)

    def ahead(self, ticket: Ticket) -> int:
        """Runs that finish or start before this one (0 = next)."""
        with self._lock:
            try:
                return self.waiting.index(ticket) + len(self.running)
            except ValueError:
                return 0

    def busy(self) -> bool:
        with self._lock:
            return bool(self.running or self.waiting)


QUEUE = HeavyQueue()
# Lighter runs (crop map, crop type, flood risk: under about 0.5 GB) go one at a time beside a heavy run, with
# the same limits per person and the same limited wait.
LIGHT = HeavyQueue(slots=1)

# ---------------------------------------------------------------- what a waiting page can ask

_runs: "OrderedDict[tuple[str, str], dict]" = OrderedDict()
_runs_lock = threading.Lock()


def owner_of(request: Request) -> str:
    """The signed-in person, else the visitor's own address (not the proxy's, which everybody shares)."""
    user = getattr(request.state, "user", None)
    if isinstance(user, dict) and "id" in user:
        return f"user:{user['id']}"
    return f"client:{client_address(request)}"


def begin_request(request: Request) -> contextvars.Token:
    """Called by the middleware for each request; remembers the page's own run id when it sent one."""
    run_id = request.headers.get(RUN_HEADER, "")
    record = {"state": "running", "ahead": 0, "request": request, "owner": owner_of(request)}
    if RUN_ID.match(run_id):
        with _runs_lock:
            _runs[(owner_of(request), run_id)] = record
            while len(_runs) > RUNS_KEPT:
                _runs.popitem(last=False)
    return _current.set(record)


def end_request(token: contextvars.Token) -> None:
    record = _current.get()
    if record is not None:
        record.update(state="finished", ahead=0, request=None)
    _current.reset(token)


def current_owner() -> str | None:
    record = _current.get()
    return record.get("owner") if record else None


def mark_refused() -> None:
    """No satellite work was done for this request, so it must not count towards the day's limit."""
    record = _current.get()
    if record is not None:
        record["refused"] = True


def _mark_worked() -> None:
    record = _current.get()
    if record is not None:
        record["worked"] = True


def was_refused() -> bool:
    """True when the request was refused before any satellite work. A run that already had a turn and was
    refused a later one (a question about a finished land-cover map) did use the satellites, so it counts."""
    record = _current.get()
    return bool(record and record.get("refused") and not record.get("worked"))


def note(state: str, ahead: int = 0) -> None:
    record = _current.get()
    if record is not None:
        record.update(state=state, ahead=ahead)


async def _gone() -> bool:
    """True when the visitor closed the page or pressed stop: a run nobody reads must not hold up others."""
    record = _current.get()
    request = record and record.get("request")
    if request is None:
        return False
    try:
        return await request.is_disconnected()
    except Exception:  # noqa: BLE001 - only a courtesy check
        return False


router = APIRouter()


@router.get("/api/runs/{run_id}")
async def run_state(run_id: str, request: Request):
    """Is my analysis waiting for its turn? state: waiting, running, finished or unknown."""
    with _runs_lock:
        record = _runs.get((owner_of(request), run_id))
        state, ahead = (record["state"], record["ahead"]) if record else ("unknown", 0)
    message = ""
    if state == "waiting":
        others = "1 other check" if ahead == 1 else f"{ahead} other checks"
        message = (
            f"Waiting for {others} to finish. Yours starts by itself." if ahead else "Your check starts next."
        )
    return {"state": state, "ahead": ahead, "message": message}


# ---------------------------------------------------------------- the slot


def _join(queue: HeavyQueue, owner: str | None, background: bool) -> Ticket:
    try:
        return queue.join(owner, background)
    except HTTPException:
        mark_refused()
        raise


@contextlib.asynccontextmanager
async def slot(wait: float | None = WAIT_SECONDS, background: bool = False, queue: HeavyQueue | None = None):
    """`async with slot():` around a heavy run. Inside a run that already has the slot it does nothing.

    wait=None: waits as long as it takes. background=True: the server's own batches, outside the per-person
    limit."""
    if _holding.get():
        yield
        return
    queue = queue or QUEUE
    ticket = _join(queue, current_owner(), background)
    started = time.monotonic()
    got = False
    try:
        while not (got := queue.try_start(ticket)):
            note("waiting", queue.ahead(ticket))
            if wait is not None and time.monotonic() - started > wait:
                raise Busy()
            if await _gone():
                raise HTTPException(499, "The page was closed before this check started.")
            await asyncio.sleep(CHECK_SECONDS)
        note("running")
        _mark_worked()
        token = _holding.set(True)
        try:
            yield
        finally:
            _holding.reset(token)
    finally:
        queue.leave(ticket)
        if got:
            _finished()
        else:
            mark_refused()


@contextlib.contextmanager
def slot_in_thread(wait: float | None = WAIT_SECONDS, on_wait=None, owner: str | None = None):
    """The same slot for code running in a plain thread. on_wait(ahead) is called while waiting."""
    if _holding.get():
        yield
        return
    ticket = _join(QUEUE, owner or current_owner(), False)
    started = time.monotonic()
    got = False
    try:
        while not (got := QUEUE.try_start(ticket)):
            ahead = QUEUE.ahead(ticket)
            note("waiting", ahead)
            if on_wait:
                on_wait(ahead)
            if wait is not None and time.monotonic() - started > wait:
                raise Busy()
            time.sleep(CHECK_SECONDS)
        note("running")
        _mark_worked()
        if on_wait:
            on_wait(None)
        token = _holding.set(True)
        try:
            yield
        finally:
            _holding.reset(token)
    finally:
        QUEUE.leave(ticket)
        if got:
            _finished()
        else:
            mark_refused()


def queued(check=None):
    """Decorator for a heavy endpoint. check(request) runs first, so a wrong request is refused at once
    instead of after a wait."""

    def wrap(run):
        @functools.wraps(run)
        async def inner(request, *args, **kwargs):
            if check:
                try:
                    check(request)
                except HTTPException:
                    mark_refused()
                    raise
            async with slot():
                return await run(request, *args, **kwargs)

        return inner

    return wrap


# ---------------------------------------------------------------- giving memory back

_cleaner: threading.Timer | None = None
_cleaner_lock = threading.Lock()


def _finished() -> None:
    from .providers import release_free_memory

    release_free_memory()
    _clean_later()


def _clean_later() -> None:
    global _cleaner
    with _cleaner_lock:
        if _cleaner is not None:
            _cleaner.cancel()
        _cleaner = threading.Timer(IDLE_CLEAN_SECONDS, clean_if_idle)
        _cleaner.daemon = True
        _cleaner.start()


def clean_if_idle() -> bool:
    """Drop the pictures kept for a quick repeat (they are on disk too) once nobody is running anything."""
    if QUEUE.busy() or LIGHT.busy():
        return False
    from . import providers

    providers.WINDOWS.clear()
    gc.collect()
    providers.release_free_memory()
    return True


def tune_allocator() -> bool:
    """Linux only: give every array over 1 MB its own mapping, so freeing it really gives the memory back.

    glibc otherwise raises that limit to 32 MB by itself after the first big array; Full HD arrays
    (4 to 30 MB) then come from its heap, which stays large for as long as the server runs."""
    if not sys.platform.startswith("linux"):
        return False
    try:
        libc = ctypes.CDLL("libc.so.6")
        m_trim_threshold, m_mmap_threshold = -1, -3
        return bool(libc.mallopt(m_mmap_threshold, 1 << 20) and libc.mallopt(m_trim_threshold, 1 << 20))
    except (OSError, AttributeError):
        return False


# ---------------------------------------------------------------- finished answers kept in memory


def _size(value) -> int:
    """Rough bytes of a finished answer: its text (base64 pictures) is nearly all of it."""
    if hasattr(value, "model_dump"):
        value = value.model_dump()
    if isinstance(value, (str, bytes)):
        return len(value)
    if isinstance(value, dict):
        return 64 + sum(_size(v) for v in value.values())
    if isinstance(value, (list, tuple)):
        return 64 + sum(_size(v) for v in value)
    return getattr(value, "nbytes", 32)


class KeptAnswers:
    """Newest finished answers, limited by their real size (16 answers with pictures were up to 300 MB)."""

    def __init__(self, limit_mb: float):
        self.limit = int(limit_mb * 1024 * 1024)
        self._items: "OrderedDict[object, tuple[object, int]]" = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key):
        with self._lock:
            hit = self._items.get(key)
            if hit is None:
                return None
            self._items.move_to_end(key)
            return hit[0]

    def put(self, key, value) -> None:
        size = _size(value)
        with self._lock:
            self._items.pop(key, None)
            self._items[key] = (value, size)
            while len(self._items) > 1 and sum(s for _, s in self._items.values()) > self.limit:
                self._items.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._items.clear()

    def __len__(self) -> int:
        return len(self._items)
