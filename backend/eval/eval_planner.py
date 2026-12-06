"""Score the question planner against a hand-labelled set of questions.

    python eval/eval_planner.py           # rule grounding only (offline, used in CI)
    python eval/eval_planner.py --live    # full planner with the local Ollama LLM

A question counts as correct only if the tool (mode), the index (where it
matters) and the comparison years all match, or if an unsupported question is
rejected. Results are written to eval/results-<rules|live>.json.
"""

import argparse
import asyncio
import json
import sys
import time
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from fastapi import HTTPException  # noqa: E402
from app.assistant import QuestionInterpreter, requested_index, supported_request  # noqa: E402
from app.config import Settings  # noqa: E402


def expected_years(item):
    return [date.today().year if y == "now" else y for y in item.get("years", [])] or None


def rules_plan(question):
    mode, years = supported_request(question)
    return {
        "mode": mode,
        "index": requested_index(question) if mode in ("current", "change") else None,
        "years": years or None,
    }


async def live_plan(interpreter, question):
    plan = await interpreter.plan(question)
    years = [plan.before_year, plan.after_year] if plan.before_year else None
    return {"mode": plan.mode, "index": plan.index, "years": years}


def correct(item, got):
    if item.get("reject"):
        return got is None
    if got is None or got["mode"] != item["mode"]:
        return False
    if "index" in item and got["index"] != item["index"]:
        return False
    return got["years"] == expected_years(item) if item["mode"] == "change" else True


async def main(live, write=True):
    items = json.loads((HERE / "planner_questions.json").read_text())
    interpreter = QuestionInterpreter(Settings()) if live else None
    rows, latencies = [], []
    for item in items:
        started = time.perf_counter()
        try:
            got = await live_plan(interpreter, item["q"]) if live else rules_plan(item["q"])
            error = None
        except HTTPException as exc:
            if exc.status_code != 422:
                raise SystemExit(f"Planner unavailable ({exc.status_code}): {exc.detail}")
            got, error = None, exc.detail
        latencies.append((time.perf_counter() - started) * 1000)
        rows.append(
            {
                "question": item["q"],
                "expected": "reject" if item.get("reject") else item,
                "got": got,
                "rejected_with": error,
                "correct": correct(item, got),
            }
        )
    supported = [r for r, i in zip(rows, items) if not i.get("reject")]
    unsupported = [r for r, i in zip(rows, items) if i.get("reject")]
    summary = {
        "planner": "live (Ollama " + Settings().llm_model + ")" if live else "rule grounding only",
        "run_on": date.today().isoformat(),
        "questions": len(rows),
        "accuracy": round(sum(r["correct"] for r in rows) / len(rows), 3),
        "supported_correct": f"{sum(r['correct'] for r in supported)}/{len(supported)}",
        "unsupported_rejected": f"{sum(r['correct'] for r in unsupported)}/{len(unsupported)}",
        "median_ms": round(sorted(latencies)[len(latencies) // 2], 1),
    }
    if live:  # second pass shows the effect of the plan cache
        started = time.perf_counter()
        for item in items:
            try:
                await interpreter.plan(item["q"])
            except HTTPException:
                pass
        summary["cached_repeat_total_ms"] = round((time.perf_counter() - started) * 1000, 1)
        summary["first_pass_total_ms"] = round(sum(latencies), 1)
    out = HERE / f"results-{'live' if live else 'rules'}.json"
    if write:
        out.write_text(json.dumps({"summary": summary, "rows": rows}, indent=1))
    print(json.dumps(summary, indent=1))
    for r in rows:
        if not r["correct"]:
            print("WRONG:", r["question"], "->", r["got"] or r["rejected_with"])
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    asyncio.run(main(parser.parse_args().live))
