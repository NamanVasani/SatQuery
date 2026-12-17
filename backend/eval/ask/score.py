"""Score the Ask SatQuery router on the question sets (offline: route + place words, no network).

Run from backend/:  python -m eval.ask.score
Each line of a set: [question, [accepted routes], expected place word or null].
Routes "unsupported" / "too_large" mean an honest refusal (HTTP 422).
"""

import json
from pathlib import Path

from fastapi import HTTPException

from app.ask_route import cannot, normalise, pick_route, place_phrase

HERE = Path(__file__).parent


def route_of(question: str) -> str:
    text = normalise(question)
    letters = [c for c in question if c.isalpha()]
    if letters and sum(1 for c in letters if c.isascii()) < len(letters) / 2:
        return "unsupported"
    if cannot(text, question):
        return "unsupported"
    phrase = place_phrase(question).casefold()
    if pick_route(text)[0] != "places" and phrase.replace("all of ", "") in {
        "africa",
        "asia",
        "europe",
        "antarctica",
        "the world",
        "world",
        "earth",
    }:
        return "too_large"
    route, _ = pick_route(text)
    if not route:
        return "unsupported"
    if route in ("current", "change"):
        from app.ask_route import INDEX_CUES, _has

        route += ":" + next((k for k, p in INDEX_CUES.items() if _has(text, p)), "ndvi")
    return route


def score(name: str) -> dict:
    rows = json.loads((HERE / name).read_text())
    hits = place_hits = 0
    misses = []
    for question, want, place in rows:
        got = route_of(question)
        ok = got in want
        place_ok = place is None or place.casefold().split()[0] in place_phrase(question).casefold()
        hits += ok
        place_hits += ok and place_ok
        if not (ok and place_ok):
            misses.append({"question": question, "want": want, "got": got, "place": place_phrase(question)})
    return {
        "set": name,
        "questions": len(rows),
        "route_correct": hits,
        "route_and_place_correct": place_hits,
        "misses": misses,
    }


if __name__ == "__main__":
    try:
        for set_name in ("tuning_questions.json", "heldout_questions.json", "heldout2_questions.json"):
            print(json.dumps(score(set_name), indent=1, ensure_ascii=False))
    except HTTPException as exc:  # pragma: no cover
        print(exc.detail)
