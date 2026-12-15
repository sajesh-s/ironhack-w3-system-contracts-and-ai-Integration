import json

import pytest

from src.input_validation import ContractError, load_json, validate_input

VALID = {
    "meeting_id": "demo-001",
    "started_at": "2026-12-14T10:00:00+01:00",
    "transcript": "Maya: Hello.\n\nPriya: Update: it works.",
}


def code_for(changes=None, remove=None):
    data = {**VALID, **(changes or {})}
    data.pop(remove, None)
    with pytest.raises(ContractError) as caught:
        validate_input(data)
    return caught.value.code, caught.value.field


def test_valid_input_splits_speaker_and_text():
    meeting, unknown = validate_input({**VALID, "extra": 1})
    assert meeting.lines == [("Maya", "Hello."), ("Priya", "Update: it works.")]
    assert unknown == ["extra"]


@pytest.mark.parametrize("field", ["meeting_id", "started_at", "transcript"])
def test_missing_required_field(field):
    assert code_for(remove=field) == ("INPUT_MISSING_FIELD", field)


@pytest.mark.parametrize("field, value", [
    ("meeting_id", 123), ("transcript", None), ("participants", "Maya, Priya"), ("participants", [1]),
])
def test_wrong_type(field, value):
    assert code_for({field: value}) == ("INPUT_INVALID_TYPE", field)


@pytest.mark.parametrize("field, value", [
    ("meeting_id", "../escape"), ("meeting_id", "demo-001\n"), ("started_at", "tomorrow"),
    ("started_at", "2026-12-14T10:00:00"), ("transcript", "   "), ("transcript", "x: " + "a" * 50_000),
    ("transcript", "Maya: Hello.\nno speaker here"), ("title", "a" * 201), ("participants", [" "]),
])
def test_bad_value(field, value):
    assert code_for({field: value}) == ("INPUT_INVALID_VALUE", field)


@pytest.mark.parametrize("content", [None, b"{not json", b"\xff\xfe", json.dumps([1]).encode()])
def test_unreadable_file(tmp_path, content):
    path = tmp_path / "input.json"
    if content is not None:
        path.write_bytes(content)
    with pytest.raises(ContractError) as caught:
        load_json(path)
    assert caught.value.code == "INPUT_UNREADABLE"
