"""Steps 5 and 6: validate the LLM result, then resolve owners, dates and lists in code."""
import json
import re
from datetime import timedelta

from dateparser.date import DateDataParser
from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

from src.input_validation import ContractError

FIRST_PERSON = {"i", "i'll", "i'm", "i've", "me", "myself"}
VAGUE_DUE_PHRASES = (
    "this week", "next week", "end of the week", "this month", "next month",
    "end of the month", "soon", "later", "asap", "in a few days",
)
MAX_TITLE = 120
DEFAULT_DUE_HOUR = 17
MAX_DAYS_AHEAD = 300


# --- Step 5: is the LLM result allowed? ---

class StrictRecord(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    @field_validator("*")
    @classmethod
    def check_text(cls, value, info):
        if isinstance(value, str):
            if not value.strip():
                raise ValueError("must not be empty")
            if info.field_name in ("title", "text") and len(value) > MAX_TITLE:
                raise ValueError(f"must be at most {MAX_TITLE} characters")
        return value


class Decision(StrictRecord):
    text: str
    source_quote: str


class Task(StrictRecord):
    title: str
    owner_spoken: str | None  # may be null, but the key is required
    due_spoken: str | None
    source_quote: str


class Extraction(StrictRecord):
    decisions: list[Decision]
    tasks: list[Task]


def normalise(text):
    return " ".join(text.split()).casefold()


def contains_words(text, words):
    return re.search(rf"(?<!\w){re.escape(normalise(words))}(?!\w)", normalise(text)) is not None


def is_first_person(owner):
    return normalise(owner).replace("’", "'") in FIRST_PERSON


def validate_llm_output(raw, meeting):
    try:
        data = json.loads(raw)
    except ValueError:
        raise ContractError("LLM_INVALID_JSON", "the LLM response is not valid JSON", "response")
    try:
        result = Extraction.model_validate(data)
    except ValidationError as error:
        raise _schema_error(error)
    for name, records in (("decisions", result.decisions), ("tasks", result.tasks)):
        for index, record in enumerate(records):
            _check_grounding(record, f"{name}[{index}]", meeting)
    return result


def _schema_error(error):
    def code(problem):
        is_list_field = problem["loc"] in (("decisions",), ("tasks",))
        if problem["type"] == "missing" or is_list_field:
            return "LLM_MISSING_FIELD"
        if problem["type"] == "extra_forbidden":
            return "LLM_SCHEMA_VIOLATION"
        return "LLM_INVALID_VALUE"

    order = ["LLM_MISSING_FIELD", "LLM_INVALID_VALUE", "LLM_SCHEMA_VIOLATION"]
    problem = min(error.errors(), key=lambda p: order.index(code(p)))
    field = ".".join(str(part) for part in problem["loc"]) or "response"
    return ContractError(code(problem), f"the LLM response breaks the contract: {problem['msg']}", field)


def _check_grounding(record, where, meeting):
    """Every quote, owner and due date must really be in the transcript."""
    quote = record.source_quote
    if not any(normalise(quote) in normalise(text) for _, text in meeting.lines):
        raise ContractError("LLM_UNGROUNDED_QUOTE", "the quote is not in the transcript", f"{where}.source_quote")
    if isinstance(record, Decision):
        return
    for field in ("owner_spoken", "due_spoken"):
        value = getattr(record, field)
        if value is None:
            continue
        if field == "owner_spoken" and is_first_person(value):
            found = contains_words(quote, value)
        else:
            found = any(contains_words(f"{speaker}: {text}", value) for speaker, text in meeting.lines)
        if not found:
            raise ContractError("LLM_UNGROUNDED_VALUE", f"'{value}' is not in the transcript", f"{where}.{field}")


# --- Step 6: code decides the owner, date, list and labels ---

def resolve_owner(task, meeting, people):
    spoken = task.owner_spoken
    if spoken is None:
        return None
    if is_first_person(spoken):
        speakers = {s for s, text in meeting.lines if normalise(task.source_quote) in normalise(text)}
        if len(speakers) != 1:
            return None
        spoken = speakers.pop()
    matches = []
    for person in people:
        names = [person["name"], person["name"].split()[0], *person.get("aliases", [])]
        if normalise(spoken) in map(normalise, names):
            matches.append(person["name"])
    return matches[0] if len(matches) == 1 else None


def resolve_due(spoken, started):
    """Return a date-time, or None when the date is missing, vague or not believable."""
    if spoken is None or any(contains_words(spoken, phrase) for phrase in VAGUE_DUE_PHRASES):
        return None
    parser = DateDataParser(languages=["en"], settings={
        "RELATIVE_BASE": started,
        "PREFER_DATES_FROM": "future",
        "RETURN_TIME_AS_PERIOD": True,
    })
    parsed = parser.get_date_data(spoken)
    due = parsed.date_obj
    if due is None or parsed.period in ("month", "year"):  # "in January" names no day
        return None
    if due.tzinfo is None:
        due = due.replace(tzinfo=started.tzinfo)
    if parsed.period != "time":
        due = due.replace(hour=DEFAULT_DUE_HOUR, minute=0, second=0, microsecond=0)
    latest = started.date() + timedelta(days=MAX_DAYS_AHEAD)
    return due if started.date() <= due.date() <= latest else None


def resolve_items(result, meeting, people):
    items = []
    for number, task in enumerate(result.tasks, start=1):
        owner = resolve_owner(task, meeting, people)
        due = resolve_due(task.due_spoken, meeting.started)
        labels = [label for label, value in (("missing-owner", owner), ("missing-due-date", due)) if value is None]
        items.append({
            "key": f"{meeting.meeting_id} / task-{number}",
            "name": task.title,
            "owner": owner,
            "due": due.isoformat() if due else None,
            "list": "review" if labels else "todo",
            "labels": labels,
            "source_quote": task.source_quote,
        })
    for number, decision in enumerate(result.decisions, start=1):
        items.append({
            "key": f"{meeting.meeting_id} / decision-{number}",
            "name": decision.text,
            "owner": None,
            "due": None,
            "list": "decisions",
            "labels": [],
            "source_quote": decision.source_quote,
        })
    return items


def build_card(item, list_ids, label_ids):
    """Turn a resolved item into the Trello request body (output contract)."""
    lines = [f'Quote: "{item["source_quote"]}"', f"source: {item['key']}"]
    if item["list"] != "decisions":
        lines.insert(0, f"Owner: {item['owner'] or 'missing'}")
    card = {"name": item["name"], "idList": list_ids[item["list"]], "desc": "\n".join(lines)}
    if item["due"]:
        card["due"] = item["due"]
    if item["labels"]:
        card["idLabels"] = [label_ids[label] for label in item["labels"]]
    return card
