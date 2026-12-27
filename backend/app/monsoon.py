"""Monsoon flood tracker: a weekly Sentinel-1 flood check of flood-prone Indian districts.

* Which places: monsoon_districts.json (approximate boxes; its "source" field explains them).
* When: a background job wakes up every hour and runs once per ISO week, only in the monsoon months
  (MONSOON_MONTHS, default June-September) and only when MONSOON_SCHEDULER is on. An admin can
  start a run at any time from the admin API.
* Budget: at most MONSOON_MAX_CHECKS_PER_WEEK flood checks per ISO week for the whole app (each
  check is several Copernicus processing calls). Nothing runs while Copernicus processing is known
  to be refused (quota_guard), when no Copernicus key is configured, or when the flood logic is not
  installed. The first quota refusal stops the run; districts already checked are kept.
* Flood logic: the radar change detection in flood_check.py (PR #13). This module only needs a
  function bbox -> {flooded_km2, flooded_share, analysed_km2, latest_date}; until PR #13 merges the
  checker reports "not installed" and runs are recorded as skipped.
* Storage: monsoon_runs / monsoon_results in the accounts database (SQLite locally, Postgres online).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import secrets
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Awaitable, Callable

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from . import accounts, audit, feature_db, heavy_work, light_server, providers, quota_guard
from .config import get_settings
from .names import bilingual, city_local_name

log = logging.getLogger("satquery.monsoon")
router = APIRouter()
DISTRICTS_FILE = Path(__file__).with_name("monsoon_districts.json")
CHECK_INTERVAL_SECONDS = 3600
FIRST_CHECK_DELAY_SECONDS = 300
CAVEATS = [
    "Radar sees through clouds, but it measures newly dark (smooth, wet) ground compared with a dry-season "
    "picture. Calm water, wet fields and some smooth surfaces look alike, so treat the numbers as an indication, "
    "not an official flood report.",
    "Each district is an approximate box around its headquarters, not the official district boundary.",
    "Floods under dense tree cover or between tall buildings are often missed. Hill slopes are left out.",
    "A district is checked once a week at most; floods can rise and fall between radar passes (every 6-12 days).",
    "For warnings and relief, follow the India Meteorological Department, the Central Water Commission and "
    "your state disaster management authority.",
]
TABLES = [
    """CREATE TABLE IF NOT EXISTS monsoon_runs (
        id TEXT PRIMARY KEY,
        week TEXT NOT NULL,
        trigger TEXT NOT NULL,
        started_at TEXT NOT NULL,
        finished_at TEXT,
        status TEXT NOT NULL,
        checks_used INTEGER NOT NULL DEFAULT 0,
        sample INTEGER NOT NULL DEFAULT 0,
        note TEXT NOT NULL DEFAULT ''
    )""",
    """CREATE TABLE IF NOT EXISTS monsoon_results (
        run_id TEXT NOT NULL,
        district_id TEXT NOT NULL,
        week TEXT NOT NULL,
        checked_at TEXT NOT NULL,
        status TEXT NOT NULL,
        flooded_km2 REAL,
        flooded_share REAL,
        analysed_km2 REAL,
        latest_date TEXT,
        sample INTEGER NOT NULL DEFAULT 0,
        message TEXT NOT NULL DEFAULT '',
        PRIMARY KEY (run_id, district_id)
    )""",
]

Checker = Callable[[list[float]], Awaitable[dict]]


def load_districts() -> dict:
    return json.loads(DISTRICTS_FILE.read_text())


def iso_week(day: date) -> str:
    year, week, _ = day.isocalendar()
    return f"{year}-W{week:02d}"


def season_months() -> set[int]:
    months = set()
    for part in get_settings().monsoon_months.split(","):
        part = part.strip()
        if part.isdigit() and 1 <= int(part) <= 12:
            months.add(int(part))
    return months


def in_season(day: date) -> bool:
    return day.month in season_months()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _db():
    feature_db.ensure_tables("monsoon", TABLES)
    return accounts.connect()


# ----------------------------------------------------------------------------- checkers


async def sample_checker(bbox: list[float]) -> dict:
    """Repeatable made-up values for tests and demos; every stored row is marked sample."""
    seed = hashlib.sha256(json.dumps(bbox).encode() + date.today().isoformat().encode()).digest()
    area = (bbox[2] - bbox[0]) * (bbox[3] - bbox[1]) * 111.0 * 108.0
    share = (seed[0] / 255) ** 2 * 0.08
    return {
        "flooded_km2": round(share * area, 2),
        "flooded_share": round(share, 4),
        "analysed_km2": round(area * 0.9, 1),
        "latest_date": (date.today() - timedelta(days=seed[1] % 6)).isoformat(),
    }


def flood_logic_checker() -> Checker | None:
    """Wrap flood_check.run_flood_check (PR #13) when it is installed, else None."""
    try:
        from . import flood_check  # noqa: PLC0415 - optional until PR #13 merges
    except ImportError:
        return None

    async def check(bbox: list[float]) -> dict:
        from .main import service

        west, south, east, north = bbox
        result = await flood_check.run_flood_check(
            await service(get_settings()),
            flood_check.FloodCheckRequest(west=west, south=south, east=east, north=north),
        )
        return {
            "flooded_km2": result["flooded_km2"],
            "flooded_share": result["flooded_share"],
            "analysed_km2": result["analysed_km2"],
            "latest_date": result["latest_scene"]["date"],
        }

    return check


def default_checker() -> tuple[Checker | None, bool]:
    """(checker, is_sample)."""
    if get_settings().satquery_sample_checks:
        return sample_checker, True
    return flood_logic_checker(), False


# ----------------------------------------------------------------------------- runs


def checks_used_this_week(week: str) -> int:
    with _db() as db:
        row = db.execute(
            "SELECT COUNT(*) FROM monsoon_results WHERE week = ? AND status IN ('ok', 'failed')", (week,)
        ).fetchone()
    return int(row[0])


def _record_run(run: dict) -> None:
    with _db() as db:
        db.execute(
            "INSERT INTO monsoon_runs (id, week, trigger, started_at, finished_at, status, checks_used, sample, note) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (id) DO UPDATE SET finished_at = excluded.finished_at, "
            "status = excluded.status, checks_used = excluded.checks_used, note = excluded.note",
            (
                run["id"], run["week"], run["trigger"], run["started_at"], run.get("finished_at"),
                run["status"], run["checks_used"], int(run["sample"]), run["note"],
            ),
        )  # fmt: skip


def _record_result(run: dict, district_id: str, status: str, values: dict | None, message: str) -> None:
    values = values or {}
    with _db() as db:
        db.execute(
            "INSERT INTO monsoon_results (run_id, district_id, week, checked_at, status, flooded_km2, flooded_share, "
            "analysed_km2, latest_date, sample, message) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                run["id"], district_id, run["week"], _now(), status, values.get("flooded_km2"),
                values.get("flooded_share"), values.get("analysed_km2"), values.get("latest_date"),
                int(run["sample"]), message[:300],
            ),
        )  # fmt: skip


_running = asyncio.Lock()
MONSOON_PARALLEL = 2
DISTRICT_TIMEOUT_SECONDS = 300
TIMEOUT_MESSAGE = (
    f"The satellite server was too slow (we stopped waiting after {DISTRICT_TIMEOUT_SECONDS // 60} minutes)."
)
# Live progress of the run in progress (shown on the public page while a run is going).
PROGRESS: dict = {"run_id": None, "total": 0, "done": 0, "reused": 0, "current": [], "started": None}


def _week_result(week: str, district_id: str, sample: bool) -> dict | None:
    """This week's earlier successful check of the district (a repeat run reuses it, no satellite call)."""
    with _db() as db:
        row = db.execute(
            "SELECT flooded_km2, flooded_share, analysed_km2, latest_date FROM monsoon_results "
            "WHERE week = ? AND district_id = ? AND status = 'ok' AND sample = ? ORDER BY checked_at DESC LIMIT 1",
            (week, district_id, int(sample)),
        ).fetchone()
    return dict(row) if row else None


async def run_monsoon(
    trigger: str, checker: Checker | None = None, sample: bool | None = None, today: date | None = None
) -> dict:
    """Check every district once, inside this week's budget. Returns the run record."""
    today = today or date.today()
    settings = get_settings()
    if checker is None:
        checker, is_sample = default_checker()
    else:
        is_sample = bool(sample)
    run = {
        "id": secrets.token_hex(8),
        "week": iso_week(today),
        "trigger": trigger,
        "started_at": _now(),
        "status": "running",
        "checks_used": 0,
        "sample": is_sample,
        "note": "",
    }
    if _running.locked():
        raise HTTPException(409, "A monsoon run is already in progress.")
    async with _running:
        until = quota_guard.processing_blocked_until(today)
        has_key = bool(settings.cdse_client_id and settings.cdse_client_secret)
        used = await run_in_threadpool(checks_used_this_week, run["week"])
        left = max(0, settings.monsoon_max_checks_per_week - used)
        skip = None
        if checker is None:
            skip = (
                "skipped_no_flood_logic",
                "The radar flood check is not available on this server yet.",
            )
        elif not is_sample and until:
            skip = ("skipped_quota", quota_guard.message(until))
        elif not is_sample and not has_key and not providers.backup_available():
            skip = (
                "skipped_no_key",
                "No Copernicus key is configured, so no radar pictures can be processed.",
            )
        elif left == 0:
            skip = ("skipped_budget", f"This week's budget of {settings.monsoon_max_checks_per_week} flood checks is used up.")  # fmt: skip
        if skip:
            run["status"], run["note"] = skip
            run["finished_at"] = _now()
            await run_in_threadpool(_record_run, run)
            return run
        await run_in_threadpool(_record_run, run)
        districts = load_districts()["districts"]
        state = {"stopped": False, "reused": 0}
        PROGRESS.update(run_id=run["id"], total=len(districts), done=0, reused=0, current=[], started=_now())

        async def check_one(district: dict) -> None:
            """One district: a reused result from earlier this week, or a new radar check with a time limit."""
            name = district["name"]
            earlier = await run_in_threadpool(_week_result, run["week"], district["id"], is_sample)
            if earlier:
                PROGRESS["reused"] += 1
                state["reused"] += 1
                await run_in_threadpool(_record_result, run, district["id"], "ok", earlier, "Reused this week's earlier check.")  # fmt: skip
                return
            if state["stopped"] or run["checks_used"] >= left:
                reason = "quota" if state["stopped"] else "weekly budget reached"
                await run_in_threadpool(_record_result, run, district["id"], "skipped", None, f"Not checked: {reason}.")  # fmt: skip
                return
            run["checks_used"] += 1
            PROGRESS["current"].append(name)
            try:
                async with heavy_work.slot(
                    wait=None, background=True
                ):  # waits its turn; the time limit starts afterwards
                    values = await asyncio.wait_for(
                        checker(district["bbox"]), timeout=DISTRICT_TIMEOUT_SECONDS
                    )
            except asyncio.TimeoutError:
                await run_in_threadpool(_record_result, run, district["id"], "failed", None, TIMEOUT_MESSAGE)  # fmt: skip
                return
            except HTTPException as exc:
                if quota_guard.is_quota_error(exc):
                    run["checks_used"] -= 1
                    state["stopped"] = True
                    run["note"] = quota_guard.message(quota_guard.trip(today))
                    await run_in_threadpool(_record_result, run, district["id"], "skipped", None, "Not checked: quota.")  # fmt: skip
                    return
                detail = exc.detail if isinstance(exc.detail, str) else "The flood check failed."
                await run_in_threadpool(_record_result, run, district["id"], "failed", None, detail)
                return
            except Exception:
                log.exception("monsoon check failed for %s", district["id"])
                await run_in_threadpool(_record_result, run, district["id"], "failed", None, "The flood check failed.")  # fmt: skip
                return
            finally:
                if name in PROGRESS["current"]:
                    PROGRESS["current"].remove(name)
            await run_in_threadpool(_record_result, run, district["id"], "ok", values, "")

        try:
            # Two districts at a time: each check waits mostly on the satellite server, so this nearly
            # halves a run without hammering the backup providers (which slow down past ~4 parallel reads).
            for i in range(0, len(districts), MONSOON_PARALLEL):
                batch = districts[i : i + MONSOON_PARALLEL]
                await asyncio.gather(*(check_one(d) for d in batch))
                PROGRESS["done"] = min(len(districts), i + len(batch))
        finally:
            PROGRESS.update(run_id=None, current=[])
        stopped = state["stopped"]
        with _db() as db:
            failed = db.execute(
                "SELECT COUNT(*) FROM monsoon_results WHERE run_id = ? AND status = 'failed'", (run["id"],)
            ).fetchone()[0]
        if failed and not run["note"]:
            run["note"] = (
                f"{failed} of {len(districts)} districts could not be checked this time (the satellite server was "
                "slow or failed); they are tried again in the next run."
            )
        run["status"] = (
            "partial"
            if stopped or failed or run["checks_used"] + state["reused"] < len(districts)
            else "done"
        )
        run["finished_at"] = _now()
        await run_in_threadpool(_record_run, run)
        return run


def week_already_done(week: str) -> bool:
    with _db() as db:
        row = db.execute(
            "SELECT COUNT(*) FROM monsoon_runs WHERE week = ? AND trigger = 'schedule' AND status IN ('done', 'partial')",
            (week,),
        ).fetchone()
    return int(row[0]) > 0


async def scheduled_tick(today: date | None = None) -> dict | None:
    """One scheduler step: run when in season, switched on, and not yet run this week."""
    today = today or date.today()
    settings = get_settings()
    if not settings.monsoon_scheduler or not in_season(today):
        return None
    if await run_in_threadpool(week_already_done, iso_week(today)):
        return None
    return await run_monsoon("schedule", today=today)


async def _scheduler_loop() -> None:
    await asyncio.sleep(FIRST_CHECK_DELAY_SECONDS)
    while True:
        try:
            await scheduled_tick()
        except Exception:  # keep the loop alive; details stay in the server log
            log.exception("monsoon scheduler step failed")
        await asyncio.sleep(CHECK_INTERVAL_SECONDS)


_scheduler: asyncio.Task | None = None


async def start_scheduler() -> None:
    global _scheduler
    if get_settings().monsoon_scheduler and not light_server.on() and _scheduler is None:
        _scheduler = asyncio.create_task(_scheduler_loop())


async def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.cancel()
        _scheduler = None


router.add_event_handler("startup", start_scheduler)
router.add_event_handler("shutdown", stop_scheduler)


# ----------------------------------------------------------------------------- read side


def failure_note(failure, latest) -> str:
    """Plain reason a district has no fresh number, or "" when its newest result is good."""
    if not failure or (latest and latest["checked_at"] >= failure["checked_at"]):
        return ""
    message = failure["message"] or "The flood check failed."
    if message.startswith("Took longer than"):  # older wording stored before this fix
        message = TIMEOUT_MESSAGE
    return (
        f"Not checked in the last run. {message} "
        "The next run checks this district again (districts already done that week are not re-checked)."
    )


def latest_view(today: date | None = None) -> dict:
    """Public summary: each district's latest weekly result and the change from the week before."""
    today = today or date.today()
    data = load_districts()
    with _db() as db:
        rows = db.execute(
            "SELECT district_id, week, checked_at, flooded_km2, flooded_share, analysed_km2, latest_date, sample "
            "FROM monsoon_results WHERE status = 'ok' ORDER BY week DESC, checked_at DESC"
        ).fetchall()
        last_run = db.execute(
            "SELECT finished_at, status, note, sample FROM monsoon_runs WHERE finished_at IS NOT NULL "
            "ORDER BY finished_at DESC LIMIT 1"
        ).fetchone()
        last_ok = db.execute("SELECT MAX(checked_at) FROM monsoon_results WHERE status = 'ok'").fetchone()
        # Newest failure per district, shown when it is newer than the district's last good result
        # (bug: 10 of 16 districts timed out and the table only showed "–" with no reason).
        failures = {
            row["district_id"]: row
            for row in db.execute(
                "SELECT district_id, checked_at, message FROM monsoon_results WHERE status = 'failed' "
                "ORDER BY checked_at ASC"
            ).fetchall()
        }
    by_district: dict[str, list] = {}
    for row in rows:
        weeks = by_district.setdefault(row["district_id"], [])
        if all(existing["week"] != row["week"] for existing in weeks):
            weeks.append(row)
    features = []
    for district in data["districts"]:
        weeks = by_district.get(district["id"], [])
        latest = weeks[0] if weeks else None
        previous = weeks[1] if len(weeks) > 1 else None
        west, south, east, north = district["bbox"]
        props = {
            "id": district["id"],
            "name": district["name"],
            # "Mumbai (मुंबई)" when the built-in city list has a trusted local name of the same town.
            "label": bilingual(
                district["name"],
                city_local_name((south + north) / 2, (west + east) / 2, district["name"], max_km=0),
            ),
            "state": district["state"],
            "week": latest["week"] if latest else None,
            "flooded_km2": latest["flooded_km2"] if latest else None,
            "flooded_percent": round(latest["flooded_share"] * 100, 2) if latest else None,
            "analysed_km2": latest["analysed_km2"] if latest else None,
            "radar_date": latest["latest_date"] if latest else None,
            "change_km2": round(latest["flooded_km2"] - previous["flooded_km2"], 2)
            if latest and previous
            else None,
            "previous_week": previous["week"] if previous else None,
            "sample": bool(latest["sample"]) if latest else False,
            "problem": failure_note(failures.get(district["id"]), latest),
        }
        features.append(
            {
                "type": "Feature",
                "properties": props,
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [[west, south], [east, south], [east, north], [west, north], [west, south]]
                    ],
                },
            }
        )
    settings = get_settings()
    until = quota_guard.processing_blocked_until(today)
    if not in_season(today):
        state = "off_season"
    elif not settings.monsoon_scheduler:
        state = "paused"
    elif until:
        state = "quota"
    else:
        state = "active"
    return {
        "type": "FeatureCollection",
        "features": features,
        "last_updated": last_ok[0] if last_ok else None,
        "last_run": dict(last_run) if last_run else None,
        "state": state,
        "season_months": sorted(season_months()),
        "quota_blocked_until": until.isoformat() if until else None,
        "weekly_budget": settings.monsoon_max_checks_per_week,
        "sample_values": any(f["properties"]["sample"] for f in features),
        "source": data["source"],
        "caveats": CAVEATS,
        "running": (
            {
                "done": PROGRESS["done"],
                "total": PROGRESS["total"],
                "reused": PROGRESS["reused"],
                "checking": list(PROGRESS["current"]),
                "started_at": PROGRESS["started"],
            }
            if PROGRESS["run_id"]
            else None
        ),  # fmt: skip
    }


@router.get("/api/monsoon/latest")
async def monsoon_latest():
    """Public: the latest weekly flood check of each tracked district (no sign-in needed)."""
    return await run_in_threadpool(latest_view)


def _require_admin(request: Request) -> None:
    user = getattr(request.state, "user", None)
    settings = get_settings()
    if not settings.auth_required and user is None:
        return  # local single-user mode: the operator is the admin
    if not isinstance(user, dict) or not user.get("is_admin"):
        audit.admin_refused(request)
        raise HTTPException(403, "Only the admin can start a monsoon run.")


_admin_tasks: set[asyncio.Task] = set()


@router.post("/api/admin/monsoon/run")
async def admin_monsoon_run(request: Request):
    """Admin: start a monsoon run now (any month), still inside the weekly budget and quota checks."""
    _require_admin(request)
    if _running.locked():
        raise HTTPException(409, "A monsoon run is already in progress.")
    audit.admin_action(request, "monsoon-run")
    task = asyncio.create_task(run_monsoon("admin"))
    _admin_tasks.add(task)
    task.add_done_callback(_admin_tasks.discard)
    await asyncio.sleep(0.05)  # let quick skips (quota, no key) finish so the reply can show them
    return {
        "started": True,
        "finished": task.done(),
        "run": task.result() if task.done() and not task.exception() else None,
    }


@router.get("/api/admin/monsoon/runs")
async def admin_monsoon_runs(request: Request):
    _require_admin(request)

    def recent():
        with _db() as db:
            return [
                dict(row)
                for row in db.execute(
                    "SELECT id, week, trigger, started_at, finished_at, status, checks_used, sample, note "
                    "FROM monsoon_runs ORDER BY started_at DESC LIMIT 20"
                ).fetchall()
            ]

    return {"runs": await run_in_threadpool(recent)}
