"""Restricted single-image questions grounded in four measured model classes."""

import re
from fastapi import HTTPException


def caption_question(question):
    """True if the question asks for a description or caption."""
    return bool(re.search(r"\b(describe|caption)\b", question, re.I))


def class_question(question):
    """True if the question asks about land-cover classes."""
    return bool(
        re.search(
            r"\b(fraction|percent\w*|coverage|describe|caption|dominant|dominates|how much|how green)\b",
            question,
            re.I,
        )
    )


def answer_scene(question, classes):
    """Answer a scene question using captioning, land cover or VQA."""
    text = question.casefold()
    if re.search(
        r"\b(count|how many|individual|person|people|cars?|height|depth|predict|risk|safe|pollution)\b", text
    ):
        raise HTTPException(
            422,
            "This model estimates broad pixel classes. Ask which cover dominates or what fraction is water, woody vegetation or artificial surface.",
        )
    cues = {
        "water": r"\b(water|lake|river)\b",
        "woody_vegetation": r"\b(vegetation|forest|trees?|woodland|green)\b",
        "artificial_surface": r"\b(urban|built[ -]?up|artificial|buildings?)\b",
        "other_land": r"\b(other land)\b",
    }
    requested = [name for name, pattern in cues.items() if re.search(pattern, text)]
    if requested and not classes:
        return ""
    equivalents = {
        "building": "artificial_surface",
        "road": "artificial_surface",
        "woodland": "woody_vegetation",
        "background": "other_land",
    }
    rows = (
        [row for row in classes if equivalents.get(row["label"], row["label"]) in requested]
        if requested
        else []
    )
    if not rows:
        if not re.search(
            r"\b(describe|caption|dominant|dominates|scene|land[ -]?cover|what.*(?:here|image|area))\b", text
        ):
            raise HTTPException(
                422,
                "Ask for a scene description, dominant land cover or a broad class fraction. This model cannot answer arbitrary visual questions.",
            )
        rows = sorted(classes, key=lambda row: row["fraction"], reverse=True)
    return (
        "Model-estimated cover among valid pixels: "
        + ", ".join(
            f"{row.get('name') or row['label'].replace('_', ' ')} {row['fraction']:.1%}" for row in rows
        )
        + ". These are pixel estimates, not object detections."
    )
