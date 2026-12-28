"""One heavy satellite run at a time for the whole server, first come first served.

Why: a Full HD analysis needs 0.5 to 1.5 GB while it works. Two at once (two visitors, or one visitor
and a place check) used more memory than the small live machine has, and the system then stopped the
whole server for everybody (26 Dec 2026: four times in one evening). Now a run waits its turn.

* Saved (cached) answers and light requests never come here, so they never wait.
* A waiting run says so honestly: GET /api/runs/{id} answers "waiting" and how many runs are ahead.
* Waiting has a limit (WAIT_SECONDS) and ends with a plain message instead of a hanging page.
* A run has a time limit (RUN_SECONDS), checked between its steps.
* A run whose threads still work after it ended (given up, cancelled) keeps its place until they are done.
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
import uuid
from collections import OrderedDict, deque
from pathlib import Path

import anyio
from fastapi import APIRouter, HTTPException, Request

from . import light_server
from .client_address import client_address

log = logging.getLogger("satquery.heavy")

SLOTS = max(1, int(os.environ.get("SATQUERY_HEAVY_RUNS", "1") or 1))
# nginx ends a silent request after 300 s: the wait must leave room for the run itself.
WAIT_SECONDS = 150
MAX_WAITING = 10  # more people than this in the line would only time out: say "busy" at once
CHECK_SECONDS = 0.25
IDLE_CLEAN_SECONDS = 60  # after this long without a heavy run, picture memory is given back
RUNS_KEPT = 400
RUNS_PER_OWNER = 20
# A run stops itself at its next step after this long, with a plain message. The slowest real run measured took
# 160 s on a Mac; the live machine is maybe two to three times slower, so normal slow checks are not cut off.
RUN_SECONDS = 8 * 60
# Only a run that hangs inside a map library gets here (a thread cannot be stopped from outside). Its turn is then
# given to the next in line, so one stuck run cannot close the server. It still holds memory, so at most
# MAX_EVICTED such runs may be alive: with one more stuck, new heavy work is refused instead of started.
STUCK_SECONDS = 15 * 60
MAX_EVICTED = 1
_now = time.monotonic  # the clock for both limits (tests put their own here)

BUSY = (
    "SatQuery is busy with other people's satellite checks right now, and yours waited too long for its turn. "
    "Nothing was used up. Please try again in a minute or two."
)
TOOK_TOO_LONG = (
    "This check took too long and was stopped, because the satellite archives are answering slowly right now. "
    "Please try again in a few minutes, or choose a smaller area."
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


class TooLong(HTTPException):
    def __init__(self):
        super().__init__(504, TOOK_TOO_LONG, headers={"Retry-After": "120"})


def _path() -> str:
    """The route of the request this run belongs to."""
    request = (_current.get() or {}).get("request")
    return request.url.path if request is not None else ""


class RunClock:
    """One run: its time limit and its place in the line, both shared with every thread it starts.
    cut: some step was already stopped by the limit, so the answer is not whole."""

    __slots__ = ("ends", "cut", "queue", "ticket")

    def __init__(self, queue: "HeavyQueue", ticket: "Ticket"):
        self.ends = _now() + (light_server.run_seconds(_path()) if light_server.on() else RUN_SECONDS)
        self.cut = False
        self.queue, self.ticket = queue, ticket


_clock: contextvars.ContextVar[RunClock | None] = contextvars.ContextVar("satquery_run_clock", default=None)


def check_time() -> None:
    """Between the steps of a run: stop here when its time is over. Outside a run it does nothing."""
    clock = _clock.get()
    if clock is not None and _now() > clock.ends:
        clock.cut = True
        raise TooLong()


def check_whole() -> None:
    """Before an answer is kept or sent: refuse one that misses parts because the time ran out."""
    clock = _clock.get()
    if clock is not None and clock.cut:
        raise TooLong()


def time_left(limit: float) -> float:
    """limit, or the rest of this run's time when that is shorter."""
    clock = _clock.get()
    return limit if clock is None else max(0.1, min(limit, clock.ends - _now()))


def carry(fn):
    """fn for another thread, as a part of the run that starts it: under its time limit, and the run keeps its
    place in the line until this thread has really ended, even when nobody waits for the result any more."""
    clock = _clock.get()

    @functools.wraps(fn)
    def run(*args, **kwargs):
        if clock is None:
            return fn(*args, **kwargs)
        clock.queue.thread_began(clock.ticket)
        token = _clock.set(clock)
        try:
            return fn(*args, **kwargs)
        finally:
            _clock.reset(token)
            if clock.queue.thread_ended(clock.ticket):
                _finished()

    return run


async def in_thread(fn, *args, **kwargs):
    """asyncio.to_thread for the steps of a run. A thread cannot be stopped: when a time limit or a cancel ends
    the wait for it, the run still counts as running until the thread is done (see carry)."""
    return await asyncio.to_thread(carry(fn), *args, **kwargs)


def save_whole(path: Path, write) -> None:
    """Keep a result on disk: write(file) goes to a temporary file that is renamed when complete, so a cut-off
    write can never be read. A run that was cut off by its time limit saves nothing."""
    check_whole()
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with open(part, "wb") as file:
            write(file)
        os.replace(part, path)
    finally:
        part.unlink(missing_ok=True)


@contextlib.contextmanager
def _limited(queue: "HeavyQueue", ticket: "Ticket"):
    """The body of a run: holds the slot, has a time limit, and never passes on a half-finished answer."""
    holding, clock = _holding.set(True), _clock.set(RunClock(queue, ticket))
    try:
        yield
        check_whole()
    except TooLong:
        raise
    except Exception as exc:
        check = _clock.get()
        if check is not None and check.cut:  # the real reason, not the "no archive answered" it led to
            raise TooLong() from exc
        raise
    finally:
        _clock.reset(clock)
        _holding.reset(holding)


class Ticket:
    """One place in the line. owner: the person it belongs to (None = the server's own work)."""

    __slots__ = ("owner", "background", "started", "reported", "threads", "left")

    def __init__(self, owner: str | None, background: bool):
        self.owner, self.background = owner, background
        self.started = 0.0
        self.reported = False
        self.threads = 0  # threads of this run that are working right now
        self.left = False  # the run is over, but the place is kept until its last thread has ended


class HeavyQueue:
    def __init__(self, slots: int = SLOTS, max_waiting: int = MAX_WAITING, per_owner: int | None = None):
        self.slots, self.max_waiting = slots, max_waiting
        # The light server: a page's pictures wait in the same line as its check (before, after and two maps).
        self.per_owner = per_owner or (light_server.PER_OWNER if light_server.on() else PER_OWNER)
        self.running: list[Ticket] = []
        self.waiting: deque[Ticket] = deque()
        # Lost their turn as stuck, but have not ended: they still hold memory.
        self.evicted: list[Ticket] = []
        self._lock = threading.Lock()

    def join(self, owner: str | None = None, background: bool = False) -> Ticket:
        """Take a place at the end of the line.

        One person holds at most per_owner places (running and waiting together), so nobody can fill the
        line and lock everybody else out. The server's own work is not refused and does not use up the
        places meant for visitors."""
        with self._lock:
            self._evict_stuck()
            if not background:
                if owner is not None:
                    mine = sum(t.owner == owner for t in self._places() if not t.background)
                    if mine >= self.per_owner:
                        raise TooManyOfYours()
                if any(self._stuck(t) for t in self.running):
                    log.error("heavy work refused: %d stuck run(s) are still alive", len(self.evicted) + 1)
                    raise Busy()
                visitors = sum(not t.background for t in self.waiting)
                if len(self.running) >= self.slots and visitors >= self.max_waiting:
                    raise Busy()
            ticket = Ticket(owner, background)
            self.waiting.append(ticket)
            return ticket

    def try_start(self, ticket: Ticket) -> bool:
        with self._lock:
            self._evict_stuck()
            if len(self.running) < self.slots and self.waiting and self.waiting[0] is ticket:
                ticket.started = _now()
                self.running.append(self.waiting.popleft())
                return True
            return False

    def _places(self) -> tuple[Ticket, ...]:
        return (*self.evicted, *self.running, *self.waiting)

    @staticmethod
    def _stuck(ticket: Ticket) -> bool:
        return _now() - ticket.started > STUCK_SECONDS

    def _evict_stuck(self) -> None:
        """Called with the lock held. A stuck run gives up its turn, unless too many others already did."""
        for ticket in [t for t in self.running if self._stuck(t)]:
            if len(self.evicted) < MAX_EVICTED and not light_server.on():  # there two runs never fit
                self.running.remove(ticket)
                self.evicted.append(ticket)
                log.error("a heavy run of %s never ended; its turn goes to the next in line", ticket.owner)
            elif not ticket.reported:
                ticket.reported = True
                log.error(
                    "another heavy run (%s) is stuck; no new heavy run starts until one ends", ticket.owner
                )

    def leave(self, ticket: Ticket) -> bool:
        """Give this ticket's own place back: waiting, running, or evicted earlier as stuck. While threads of
        the run still work, they hold its memory: then the last of them gives the place back. True = given."""
        with self._lock:
            ticket.left = True
            return self._give_back(ticket)

    def _give_back(self, ticket: Ticket) -> bool:
        if ticket.threads:
            return False
        for places in (self.waiting, self.running, self.evicted):
            with contextlib.suppress(ValueError):
                places.remove(ticket)
        return True

    def thread_began(self, ticket: Ticket) -> None:
        with self._lock:
            if ticket.left and not ticket.threads:  # its place may be somebody else's by now
                raise TooLong()
            ticket.threads += 1

    def thread_ended(self, ticket: Ticket) -> bool:
        """True when this was the last thread of a run that is already over: its place is free now."""
        with self._lock:
            ticket.threads -= 1
            return ticket.left and self._give_back(ticket)

    def ahead(self, ticket: Ticket) -> int:
        """Runs that finish or start before this one (0 = next)."""
        with self._lock:
            try:
                return self.waiting.index(ticket) + len(self.running)
            except ValueError:
                return 0

    def busy(self) -> bool:
        with self._lock:
            return bool(self._places())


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
    if RUN_ID.match(run_id) and can_wait(request):
        _remember(record, run_id)
    return _current.set(record)


# Only these can stand in the line, so only their run ids are kept.
_CAN_WAIT = re.compile(
    r"/api/(analysis/(change|farm-health|flood-check|landcover|optical-sar|question|sar|scene-question)"
    r"|satellite/(sar-)?image|cityreport/(build|start|pdf)|infrastructure/history|crop-map/area|crop-type/classify|crop-atlas/analyse"
    r"|flood-risk/area|nightlights/(analyze|country)|planet/ask|watch/places/\d+/check)"
)


def can_wait(request: Request) -> bool:
    return request.method == "POST" and bool(_CAN_WAIT.fullmatch(request.url.path))


def _remember(record: dict, run_id: str) -> bool:
    """Keep a run under its id. Nobody can push out somebody else's run that waits or works: a person's new run
    replaces only that person's oldest finished one, and when everything is full the new id is not kept
    (the run itself goes on as usual). False = not kept."""
    owner = record["owner"]
    with _runs_lock:
        old = _runs.get((owner, run_id))
        if old is not None and old["state"] != "finished":
            return False
        _runs.pop((owner, run_id), None)
        mine = [key for key in _runs if key[0] == owner]
        if len(mine) >= RUNS_PER_OWNER:
            done = next((key for key in mine if _runs[key]["state"] == "finished"), None)
            if done is None:
                return False
            del _runs[done]
        elif len(_runs) >= RUNS_KEPT:
            done = next((key for key, kept in _runs.items() if kept["state"] == "finished"), None)
            if done is None:
                return False
            del _runs[done]
        _runs[(owner, run_id)] = record
        return True


def forget(request: Request, run_id: str) -> None:
    """Drop the record begin_request made for this very request."""
    key, record = (owner_of(request), run_id), _current.get()
    with _runs_lock:
        if record is not None and _runs.get(key) is record:
            del _runs[key]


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


def never_worked() -> None:
    """The run had its turn but was refused inside it, before any satellite work (light_run)."""
    record = _current.get()
    if record is not None:
        record.update(refused=True, worked=False)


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


RAW_RECEIVE = "satquery.receive"


class KeepRawReceive:
    """Outermost middleware: keeps the web server's own receive() for _gone().

    request.is_disconnected() never says yes behind an "http" middleware: that wraps receive() in tasks that
    need more than one turn of the loop, and the check only gives them one."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            scope[RAW_RECEIVE] = receive
        await self.app(scope, receive, send)


async def _gone() -> bool:
    """True when the visitor closed the page or pressed stop: a run nobody reads must not hold up others."""
    record = _current.get()
    request = record and record.get("request")
    receive = request.scope.get(RAW_RECEIVE) if request is not None else None
    if receive is None:
        return False
    try:
        # A receive that is not answered at once means: still connected (the cancelled scope ends the wait).
        with anyio.CancelScope() as at_once:
            at_once.cancel()
            return (await receive()).get("type") == "http.disconnect"
    except Exception:  # noqa: BLE001 - only a courtesy check
        pass
    return False


# A page that collects its answer later asks how it stands every second or two; a browser asks only once a minute
# for a tab in the background.
LEFT_SECONDS = 150


async def visitor_gone() -> bool:
    """Has the person stopped or left? For a run that is collected later: no question about it for a while."""
    record = _current.get()
    if record and "asked_at" in record:
        return bool(record.get("stopped")) or _now() - record["asked_at"] > LEFT_SECONDS
    return await _gone()


def later(request: Request, run_id: str, work) -> None:
    """Do this request's work in the background: the page collects the answer at /api/runs/{id}/result."""
    record = {
        "state": "running", "ahead": 0, "request": request, "owner": owner_of(request), "asked_at": _now()
    }  # fmt: skip

    async def job():
        _current.set(record)
        answer = None
        try:
            answer = await work()
        except Exception:
            log.exception("a check in the background failed")
        finally:
            record.update(state="finished", ahead=0, request=None, answer=answer, task=None)

    if not _remember(record, run_id):
        mark_refused()
        raise TooManyOfYours()
    record["task"] = asyncio.create_task(job())


router = APIRouter()


@router.get("/api/runs/{run_id}/result")
async def run_result(run_id: str, request: Request):
    """The answer of a run that was started to be collected later."""
    with _runs_lock:
        record = _runs.get((owner_of(request), run_id)) or {}
    if record.get("state") == "running" or record.get("state") == "waiting":
        raise HTTPException(409, "This check is not finished yet.")
    if record.get("answer") is None:
        raise HTTPException(404, "This result is no longer kept. Please run the check again.")
    return record["answer"]


@router.delete("/api/runs/{run_id}")
async def stop_run(run_id: str, request: Request):
    """The person pressed stop or left the page: a run that is collected later ends now."""
    with _runs_lock:
        record = _runs.get((owner_of(request), run_id))
        if record is not None and "asked_at" in record:
            record["stopped"] = True
    return {"ok": True}


@router.get("/api/runs/{run_id}")
async def run_state(run_id: str, request: Request):
    """Is my analysis waiting for its turn? state: waiting, running, finished or unknown."""
    with _runs_lock:
        record = _runs.get((owner_of(request), run_id))
        state, ahead = (record["state"], record["ahead"]) if record else ("unknown", 0)
        if record and "asked_at" in record:
            record["asked_at"] = _now()
    message = ""
    if state == "waiting":
        others = "1 other check" if ahead == 1 else f"{ahead} other checks"
        message = (
            f"Waiting for {others} to finish. Yours starts by itself." if ahead else "Your check starts next."
        )
    return {"state": state, "ahead": ahead, "message": message}


# ---------------------------------------------------------------- the slot


def _allowed_on_the_light_server() -> bool:
    """Only a visitor's own live check or report PDF (light_server.answer lets nothing else come this far)."""
    record = _current.get()
    request = record and record.get("request")
    if request is None:
        return False
    method, path = request.method, request.url.path
    return light_server.may_run(method, path) or bool(light_server.PDF_ROUTE.fullmatch(f"{method} {path}"))


def _join(queue: HeavyQueue, owner: str | None, background: bool) -> Ticket:
    if light_server.on() and (background or not _allowed_on_the_light_server()):  # the last safety net
        mark_refused()
        raise HTTPException(503, light_server.REFUSAL)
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
    if light_server.on():  # one line for everything, and a shorter wait
        queue, wait = QUEUE, light_server.WAIT_SECONDS
    ticket = _join(queue, current_owner(), background)
    started = time.monotonic()
    got = False
    try:
        while not (got := queue.try_start(ticket)):
            note("waiting", queue.ahead(ticket))
            if wait is not None and time.monotonic() - started > wait:
                raise Busy()
            if await visitor_gone():
                raise HTTPException(499, "The page was closed before this check started.")
            await asyncio.sleep(CHECK_SECONDS)
        note("running")
        _mark_worked()
        with _limited(queue, ticket):
            yield
    finally:
        freed = queue.leave(ticket)
        if not got:
            mark_refused()
        elif freed:
            _finished()


@contextlib.contextmanager
def slot_in_thread(wait: float | None = WAIT_SECONDS, on_wait=None, owner: str | None = None):
    """The same slot for code running in a plain thread. on_wait(ahead) is called while waiting."""
    if _holding.get():
        yield
        return
    queue = QUEUE
    ticket = _join(queue, owner or current_owner(), False)
    started = time.monotonic()
    got = False
    try:
        while not (got := queue.try_start(ticket)):
            ahead = queue.ahead(ticket)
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
        with _limited(queue, ticket):
            yield
    finally:
        freed = queue.leave(ticket)
        if not got:
            mark_refused()
        elif freed:
            _finished()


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

    if light_server.on():
        light_server.give_back()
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
            limit = light_server.KEPT_MB * 1024 * 1024 if light_server.on() else self.limit
            while len(self._items) > 1 and sum(s for _, s in self._items.values()) > limit:
                self._items.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._items.clear()

    def __len__(self) -> int:
        return len(self._items)
