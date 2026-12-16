"""Omi source adapter: turn one Omi conversation into the transcript record of the input contract.

python -m src.omi_adapter <omi_conversation.json>   # writes input/private/omi/<meeting_id>.json

The adapter only reshapes data. The record it builds still goes through step 1
(input validation) like any other transcript file, so the rest of the pipeline is unchanged.
"""
import argparse
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv

from src.input_validation import ContractError

ROOT = Path(__file__).parent.parent
OUTPUT_DIR = ROOT / "input" / "private" / "omi"
OMI_VARS = ("OMI_USER_NAME", "OMI_TIMEZONE")
UNSAFE_ID = re.compile(r"[^A-Za-z0-9_-]")
GENERIC_SPEAKER = re.compile(r"SPEAKER_?(\d+)", re.IGNORECASE)
MAX_TITLE = 200


class Skipped(Exception):
    """The conversation is valid but has nothing to process (discarded, or no speech)."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


def load_settings():
    """Read OMI_USER_NAME and OMI_TIMEZONE from the environment, or raise CONFIG_ERROR."""
    missing = [name for name in OMI_VARS if not os.environ.get(name, "").strip()]
    if missing:
        raise ContractError("CONFIG_ERROR", f"missing environment variables: {', '.join(missing)}", ".env")
    try:
        timezone = ZoneInfo(os.environ["OMI_TIMEZONE"].strip())
    except (ZoneInfoNotFoundError, ValueError):
        raise ContractError("CONFIG_ERROR", "OMI_TIMEZONE must be an IANA time zone such as Europe/Berlin", "OMI_TIMEZONE")
    return clean_label(os.environ["OMI_USER_NAME"]), timezone


def to_record(conversation, user_name, timezone):
    """Return a transcript record (input contract §3.1), or raise ContractError / Skipped."""
    if not isinstance(conversation, dict):
        raise ContractError("OMI_UNREADABLE", "the Omi payload must be one JSON object", "body")
    if conversation.get("discarded") is True:
        raise Skipped("OMI_DISCARDED", "Omi marked this conversation as discarded")

    meeting_id = _meeting_id(conversation.get("id"))
    segments = conversation.get("transcript_segments")
    if not isinstance(segments, list):
        raise ContractError("OMI_MISSING_FIELD", "'transcript_segments' is missing or not a list", "transcript_segments")

    lines = _lines(segments, user_name)
    if not lines:
        raise Skipped("OMI_NO_SPEECH", "the conversation has no spoken text")

    record = {
        "meeting_id": meeting_id,
        "started_at": _started_at(conversation, timezone),
        "participants": list(dict.fromkeys(speaker for speaker, _ in lines)),
        "transcript": "\n".join(f"{speaker}: {text}" for speaker, text in lines),
    }
    structured = conversation.get("structured")
    title = structured.get("title") if isinstance(structured, dict) else None
    if isinstance(title, str) and title.strip():
        record["title"] = " ".join(title.split())[:MAX_TITLE]
    return record


def clean_label(name):
    """A speaker label that fits 'Speaker: text': one line, no colon, starts with a letter."""
    label = " ".join(str(name).replace(":", " ").split())[:60].strip()
    if not label or not label[0].isalpha():
        label = f"Speaker {label}".strip()[:60]
    return label


def _meeting_id(value):
    if not isinstance(value, (str, int)) or isinstance(value, bool):
        raise ContractError("OMI_MISSING_FIELD", "'id' is missing or not a string", "id")
    safe = UNSAFE_ID.sub("-", str(value).strip()).strip("-")
    if not safe:
        raise ContractError("OMI_MISSING_FIELD", "'id' has no usable characters", "id")
    return f"omi-{safe}"[:64]


def _started_at(conversation, timezone):
    """Omi sends UTC; convert to the user's zone so 'tomorrow at 5pm' means local time."""
    for field in ("started_at", "created_at"):
        value = conversation.get(field)
        if not isinstance(value, str):
            continue
        try:
            moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            continue
        if moment.tzinfo is not None:
            return moment.astimezone(timezone).isoformat()
    raise ContractError("OMI_MISSING_FIELD", "'started_at' is missing or has no time zone", "started_at")


def _speaker(segment, user_name):
    if segment.get("is_user") is True:
        return user_name
    name = segment.get("speaker_name")
    if isinstance(name, str) and name.strip():
        return clean_label(name)
    number = segment.get("speakerId", segment.get("speaker_id"))
    if isinstance(number, int) and not isinstance(number, bool):
        return f"Speaker {number + 1}"
    generic = GENERIC_SPEAKER.fullmatch(str(segment.get("speaker", "")).strip())
    if generic:
        return f"Speaker {int(generic[1]) + 1}"
    return "Unknown speaker"


def _lines(segments, user_name):
    """(speaker, text) pairs in order, joining consecutive segments by the same speaker."""
    lines = []
    for segment in segments:
        if not isinstance(segment, dict) or not isinstance(segment.get("text"), str):
            continue
        text = " ".join(segment["text"].split())
        if not text:
            continue
        speaker = _speaker(segment, user_name)
        if lines and lines[-1][0] == speaker:
            lines[-1] = (speaker, f"{lines[-1][1]} {text}")
        else:
            lines.append((speaker, text))
    return lines


def write_record(record, output_dir=OUTPUT_DIR):
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"{record['meeting_id']}.json"  # meeting_id is already safe for a path
    path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def main():
    parser = argparse.ArgumentParser(description="Convert a saved Omi conversation into a transcript record.")
    parser.add_argument("omi_json")
    parser.error = lambda message: parser.exit(1, f"ERROR: {message}\n")
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")
    try:
        conversation = json.loads(Path(args.omi_json).read_text(encoding="utf-8"))
        record = to_record(conversation, *load_settings())
    except (OSError, ValueError):
        print(ContractError("OMI_UNREADABLE", "cannot read the file as UTF-8 JSON", "file"), file=sys.stderr)
        return 1
    except ContractError as error:
        print(error, file=sys.stderr)
        return 1
    except Skipped as skipped:
        print(f"SKIPPED {skipped.code}: {skipped.message}")
        return 0
    print(f"Record: {write_record(record)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
