import json
from datetime import datetime

import pytest

from src.input_validation import ContractError, validate_input
from src.output_validation import build_card, resolve_due, resolve_items, validate_llm_output

PEOPLE = [{"name": "Maya Chen"}, {"name": "Priya Nair", "aliases": ["Pri"]},
          {"name": "Anna Berg"}, {"name": "Anna Lind"}]
MEETING, _ = validate_input({
    "meeting_id": "demo-001",
    "started_at": "2026-12-14T10:00:00+01:00",
    "transcript": "\n".join([
        "Priya: I'll test the fix tomorrow.",
        "Maya: Anna should call the customer on Friday.",
        "Maya: Pri, update the runbook next week.",
        "Maya: I'll do it.",
        "Priya: I'll do it.",
        "Maya: We agreed to roll back.",
    ]),
})


def task(**changes):
    return {"title": "Test the fix", "owner_spoken": "I", "due_spoken": "tomorrow",
            "source_quote": "I'll test the fix tomorrow.", **changes}


def validate(tasks=(), decisions=(), **extra):
    return validate_llm_output(json.dumps({"tasks": list(tasks), "decisions": list(decisions), **extra}), MEETING)


def without(record, key):
    return {name: value for name, value in record.items() if name != key}


def code_for(raw):
    with pytest.raises(ContractError) as caught:
        validate_llm_output(raw if isinstance(raw, str) else json.dumps(raw), MEETING)
    return caught.value.code


@pytest.mark.parametrize("raw, code", [
    ("Here are the tasks:", "LLM_INVALID_JSON"),
    ('```json\n{"tasks": [], "decisions": []}\n```', "LLM_INVALID_JSON"),
    ({"tasks": []}, "LLM_MISSING_FIELD"),
    ({"tasks": "none", "decisions": []}, "LLM_MISSING_FIELD"),
    ({"tasks": [without(task(), "owner_spoken")], "decisions": []}, "LLM_MISSING_FIELD"),
    ({"tasks": [without(task(), "source_quote")], "decisions": []}, "LLM_MISSING_FIELD"),
    ({"tasks": [], "decisions": [{"source_quote": "We agreed to roll back."}]}, "LLM_MISSING_FIELD"),
    ([], "LLM_INVALID_VALUE"),
    ({"tasks": [task(title=5)], "decisions": []}, "LLM_INVALID_VALUE"),
    ({"tasks": [task(title=" ")], "decisions": []}, "LLM_INVALID_VALUE"),
    ({"tasks": [task(title="a" * 121)], "decisions": []}, "LLM_INVALID_VALUE"),
    ({"tasks": [task(source_quote="I will test it.")], "decisions": []}, "LLM_UNGROUNDED_QUOTE"),
    ({"tasks": [task(owner_spoken="Tom")], "decisions": []}, "LLM_UNGROUNDED_VALUE"),
    ({"tasks": [task(due_spoken="Thursday")], "decisions": []}, "LLM_UNGROUNDED_VALUE"),
    ({"tasks": [task(source_quote="Pri, update the runbook next week.")], "decisions": []}, "LLM_UNGROUNDED_VALUE"),
    ({"tasks": [], "decisions": [], "summary": "x"}, "LLM_SCHEMA_VIOLATION"),
    ({"tasks": [{**task(), "priority": "high"}], "decisions": []}, "LLM_SCHEMA_VIOLATION"),
])
def test_rejected_llm_output(raw, code):
    assert code_for(raw) == code


def resolve(**changes):
    return resolve_items(validate([task(**changes)]), MEETING, PEOPLE)[0]


def test_first_person_becomes_the_speaker():
    item = resolve()
    assert (item["owner"], item["list"], item["labels"]) == ("Priya Nair", "todo", [])
    assert item["due"] == "2026-12-15T17:00:00+01:00"


def test_alias_matches_and_next_week_goes_to_review():
    item = resolve(owner_spoken="Pri", due_spoken="next week", source_quote="Pri, update the runbook next week.")
    assert (item["owner"], item["due"]) == ("Priya Nair", None)
    assert (item["list"], item["labels"]) == ("review", ["missing-due-date"])


@pytest.mark.parametrize("changes", [
    {"owner_spoken": None},
    {"owner_spoken": "Anna", "due_spoken": "Friday", "source_quote": "Anna should call the customer on Friday."},
    {"source_quote": "I'll do it."},  # two speakers said this
])
def test_unclear_owner_goes_to_review(changes):
    item = resolve(**changes)
    assert (item["owner"], item["list"], item["labels"]) == (None, "review", ["missing-owner"])


STARTED = datetime.fromisoformat("2026-12-14T10:00:00+01:00")  # a Monday


@pytest.mark.parametrize("spoken, expected", [
    ("Friday", "2026-12-18T17:00:00+01:00"),
    ("tomorrow", "2026-12-15T17:00:00+01:00"),
    ("today", "2026-12-14T17:00:00+01:00"),
    ("Friday at 3pm", "2026-12-18T15:00:00+01:00"),
    ("in two weeks", "2026-12-28T17:00:00+01:00"),
])
def test_clear_due_dates(spoken, expected):
    assert resolve_due(spoken, STARTED).isoformat() == expected


@pytest.mark.parametrize("spoken", [
    None, "next week", "By the End of the Month", "ASAP", "before the launch", "yesterday",
    "in January",   # dateparser would invent the 14th
    "14 December",  # dateparser would pick next year
])
def test_unclear_due_dates_are_missing(spoken):
    assert resolve_due(spoken, STARTED) is None


def test_build_card_and_decision():
    result = validate([task(owner_spoken=None, due_spoken=None)],
                      [{"text": "Roll back", "source_quote": "We agreed to roll back."}])
    items = resolve_items(result, MEETING, PEOPLE)
    lists = {"todo": "L1", "review": "L2", "decisions": "L3"}
    labels = {"missing-owner": "A", "missing-due-date": "B"}
    card, decision = (build_card(item, lists, labels) for item in items)
    assert card["idList"] == "L2" and card["idLabels"] == ["A", "B"] and "due" not in card
    assert card["desc"].splitlines()[0] == "Owner: missing"
    assert card["desc"].splitlines()[-1] == "source: demo-001 / task-1"
    assert decision["idList"] == "L3" and decision["desc"].splitlines()[-1] == "source: demo-001 / decision-1"
