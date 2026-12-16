"""Omi conversation → transcript record. Synthetic data only, no network."""
import copy
import json
from zoneinfo import ZoneInfo

import pytest

from src import omi_adapter
from src.input_validation import ContractError, validate_input
from src.integration import ROOT

BERLIN = ZoneInfo("Europe/Berlin")
EXAMPLE = json.loads((ROOT / "examples" / "omi_conversation.json").read_text(encoding="utf-8"))


@pytest.fixture
def conversation():
    return copy.deepcopy(EXAMPLE)


def convert(conversation, user="Maya"):
    return omi_adapter.to_record(conversation, user, BERLIN)


def test_example_becomes_a_valid_transcript_record(conversation):
    record = convert(conversation)
    meeting, unknown = validate_input(record)
    assert unknown == []
    assert meeting.meeting_id == "omi-conv_7f3a9c21"
    assert record["title"] == "Northwind Retail escalation call"
    assert record["transcript"].splitlines() == [
        "Maya: Northwind Retail is still blocked. Their order exports have failed since the last release. "
        "Daniel, can you send them a status update by Wednesday?",
        "Daniel: Yes, no problem.",
        "Speaker 3: I'll reproduce the export failure in staging tomorrow.",
    ]
    assert record["participants"] == ["Maya", "Daniel", "Speaker 3"]


def test_start_time_is_moved_to_the_users_time_zone(conversation):
    assert convert(conversation)["started_at"] == "2026-12-14T10:00:00+01:00"


def test_created_at_is_used_when_started_at_is_missing(conversation):
    del conversation["started_at"]
    assert convert(conversation)["started_at"] == "2026-12-14T10:31:05.120000+01:00"


@pytest.mark.parametrize("segment, label", [
    ({"speaker": "SPEAKER_04", "is_user": False}, "Speaker 5"),
    ({"speaker_id": 1, "is_user": False}, "Speaker 2"),
    ({"speaker_name": "Dr: Ortiz", "is_user": False}, "Dr Ortiz"),
    ({"speaker_name": "42", "is_user": False}, "Speaker 42"),
    ({"is_user": False}, "Unknown speaker"),
])
def test_speaker_labels_always_fit_the_transcript_format(conversation, segment, label):
    conversation["transcript_segments"] = [{"text": "Hello there.", **segment}]
    record = convert(conversation)
    assert record["transcript"] == f"{label}: Hello there."
    validate_input(record)


def test_line_breaks_inside_a_segment_stay_on_one_line(conversation):
    conversation["transcript_segments"] = [{"text": "First part\nsecond: part third", "is_user": True}]
    assert convert(conversation)["transcript"] == "Maya: First part second: part third"


def test_unsafe_id_characters_are_replaced(conversation):
    conversation["id"] = "../../etc/passwd"
    meeting_id = convert(conversation)["meeting_id"]
    assert meeting_id == "omi-etc-passwd"
    assert "/" not in meeting_id and "." not in meeting_id


def test_long_ids_and_titles_are_cut_to_the_contract_limits(conversation):
    conversation["id"] = "x" * 200
    conversation["structured"]["title"] = "t" * 500
    record = convert(conversation)
    assert len(record["meeting_id"]) == 64 and len(record["title"]) == 200
    validate_input(record)


def test_missing_title_is_left_out(conversation):
    del conversation["structured"]
    assert "title" not in convert(conversation)


@pytest.mark.parametrize("change, code", [
    (lambda c: c.update(discarded=True), "OMI_DISCARDED"),
    (lambda c: c.update(transcript_segments=[]), "OMI_NO_SPEECH"),
    (lambda c: c.update(transcript_segments=[{"text": "   ", "is_user": True}, "junk"]), "OMI_NO_SPEECH"),
])
def test_nothing_to_process_is_skipped(conversation, change, code):
    change(conversation)
    with pytest.raises(omi_adapter.Skipped) as skipped:
        convert(conversation)
    assert skipped.value.code == code


@pytest.mark.parametrize("change, code, field", [
    (lambda c: c.pop("id"), "OMI_MISSING_FIELD", "id"),
    (lambda c: c.update(id=True), "OMI_MISSING_FIELD", "id"),
    (lambda c: c.update(id="///"), "OMI_MISSING_FIELD", "id"),
    (lambda c: c.pop("transcript_segments"), "OMI_MISSING_FIELD", "transcript_segments"),
    (lambda c: c.update(started_at="yesterday", created_at=None), "OMI_MISSING_FIELD", "started_at"),
    (lambda c: c.update(started_at="2026-12-14T09:00:00", created_at=None), "OMI_MISSING_FIELD", "started_at"),
])
def test_broken_payloads_are_rejected(conversation, change, code, field):
    change(conversation)
    with pytest.raises(ContractError) as error:
        convert(conversation)
    assert (error.value.code, error.value.field) == (code, field)


def test_payload_that_is_not_an_object_is_unreadable():
    with pytest.raises(ContractError) as error:
        convert(["not", "an", "object"])
    assert error.value.code == "OMI_UNREADABLE"


def test_settings_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("OMI_USER_NAME", "Maya")
    monkeypatch.setenv("OMI_TIMEZONE", "Europe/Berlin")
    assert omi_adapter.load_settings() == ("Maya", BERLIN)


@pytest.mark.parametrize("name, timezone, field", [
    ("", "Europe/Berlin", ".env"),
    ("Maya", "", ".env"),
    ("Maya", "Mars/Olympus", "OMI_TIMEZONE"),
])
def test_missing_or_bad_settings_are_config_errors(monkeypatch, name, timezone, field):
    monkeypatch.setenv("OMI_USER_NAME", name)
    monkeypatch.setenv("OMI_TIMEZONE", timezone)
    with pytest.raises(ContractError) as error:
        omi_adapter.load_settings()
    assert (error.value.code, error.value.field) == ("CONFIG_ERROR", field)


def test_record_is_written_under_its_meeting_id(conversation, tmp_path):
    path = omi_adapter.write_record(convert(conversation), tmp_path)
    assert path == tmp_path / "omi-conv_7f3a9c21.json"
    validate_input(json.loads(path.read_text(encoding="utf-8")))
