"""Step 1: load a transcript file and validate it against the input contract."""
import json
import re
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

MEETING_ID = re.compile(r"[A-Za-z0-9_-]{3,64}")
TRANSCRIPT_LINE = re.compile(r"\s*([^\W\d][^:]{0,59}):\s*(\S.*)")


class ContractError(Exception):
    """A broken contract. `code` is one of the error codes in agents.md."""

    def __init__(self, code, message, field="-"):
        super().__init__(message)
        self.code, self.message, self.field = code, message, field

    def __str__(self):
        return f"ERROR {self.code}: {self.message} (field/card: {self.field})"


class Meeting(BaseModel):
    model_config = ConfigDict(strict=True, extra="ignore")

    meeting_id: str
    started_at: str
    transcript: str
    title: str = ""
    participants: list[str] = []

    @field_validator("meeting_id")
    @classmethod
    def check_meeting_id(cls, value):
        if not MEETING_ID.fullmatch(value):
            raise ValueError("must be 3-64 letters, digits, '_' or '-'")
        return value

    @field_validator("started_at")
    @classmethod
    def check_started_at(cls, value):
        try:
            has_timezone = datetime.fromisoformat(value).tzinfo is not None
        except ValueError:
            has_timezone = False
        if not has_timezone:
            raise ValueError("must be an ISO 8601 date-time with a timezone")
        return value

    @field_validator("transcript")
    @classmethod
    def check_transcript(cls, value):
        if not value.strip():
            raise ValueError("must not be empty")
        if len(value) > 50_000:
            raise ValueError("must be at most 50,000 characters")
        for number, line in enumerate(value.splitlines(), start=1):
            if line.strip() and not TRANSCRIPT_LINE.fullmatch(line):
                raise ValueError(f"line {number} is not in the form 'Speaker: text'")
        return value

    @field_validator("title")
    @classmethod
    def check_title(cls, value):
        if len(value) > 200:
            raise ValueError("must be at most 200 characters")
        return value

    @field_validator("participants")
    @classmethod
    def check_participants(cls, value):
        if any(not name.strip() for name in value):
            raise ValueError("names must not be empty")
        return value

    @property
    def started(self):
        return datetime.fromisoformat(self.started_at)

    @property
    def lines(self):
        """The transcript as (speaker, text) pairs."""
        matches = (TRANSCRIPT_LINE.fullmatch(line) for line in self.transcript.splitlines())
        return [(m[1].strip(), m[2].strip()) for m in matches if m]


def load_json(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ContractError("INPUT_UNREADABLE", f"cannot read the file as UTF-8 JSON ({type(error).__name__})", "file")
    if not isinstance(data, dict):
        raise ContractError("INPUT_UNREADABLE", "the file must contain one JSON object", "file")
    return data


def validate_input(data):
    """Return (meeting, unknown field names), or raise ContractError."""
    try:
        meeting = Meeting.model_validate(data)
    except ValidationError as error:
        problems = error.errors()
        # Report a missing field first, then a wrong type, then a bad value.
        rank = {"missing": 0, "value_error": 2}
        problem = min(problems, key=lambda p: rank.get(p["type"], 1))
        field = str(problem["loc"][0])
        if problem["type"] == "missing":
            raise ContractError("INPUT_MISSING_FIELD", f"required field '{field}' is missing", field)
        if problem["type"] == "value_error":
            raise ContractError("INPUT_INVALID_VALUE", f"'{field}' {problem['ctx']['error']}", field)
        raise ContractError("INPUT_INVALID_TYPE", f"'{field}' has the wrong type: {problem['msg']}", field)
    return meeting, sorted(set(data) - set(Meeting.model_fields))
