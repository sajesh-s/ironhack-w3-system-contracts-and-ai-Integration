"""Command-line entry point: runs steps 1-8 in a fixed order.

python -m src.integration <transcript.json> [--dry-run]
"""
import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

from src import llm_transform
from src.input_validation import MEETING_ID, ContractError, load_json, validate_input
from src.output_validation import build_card, resolve_items, validate_llm_output
from src.trello_client import TrelloClient

ROOT = Path(__file__).parent.parent
LIST_NAMES = {"todo": "To Do", "review": "Needs Review", "decisions": "Decisions"}
LLM_VARS = ("OPENAI_API_KEY", "LLM_MODEL")
LIST_VARS = {
    "todo": "TRELLO_LIST_TODO_ID",
    "review": "TRELLO_LIST_REVIEW_ID",
    "decisions": "TRELLO_LIST_DECISIONS_ID",
}
LABEL_VARS = {
    "missing-owner": "TRELLO_LABEL_MISSING_OWNER_ID",
    "missing-due-date": "TRELLO_LABEL_MISSING_DUE_ID",
}
TRELLO_VARS = ("TRELLO_API_KEY", "TRELLO_TOKEN", *LIST_VARS.values(), *LABEL_VARS.values())
SECRET_VARS = ("OPENAI_API_KEY", "TRELLO_API_KEY", "TRELLO_TOKEN")


def run(input_path, dry_run=False, evidence_dir=ROOT / "evidence"):
    """Run the pipeline once and return the exit code."""
    evidence = {"input_file": Path(input_path).name, "dry_run": dry_run, "status": "crashed", "error_code": None}
    exit_code = 1
    try:
        _pipeline(input_path, dry_run, evidence_dir / "processed.json", evidence)
        evidence["status"], exit_code = "success", 0
    except ContractError as error:
        evidence.update(status="failed", error_code=error.code, error=str(error))
        print(error, file=sys.stderr)
        exit_code = 2 if error.code == "DUPLICATE_SOURCE" else 1
    finally:
        print(f"Evidence: {_write_evidence(evidence, evidence_dir)}")  # step 8
    return exit_code


def _pipeline(input_path, dry_run, ledger_path, evidence):
    # Step 1: load and validate the input
    data = load_json(input_path)
    candidate = data.get("meeting_id")
    if isinstance(candidate, str) and MEETING_ID.fullmatch(candidate):
        evidence["meeting_id"] = candidate
    meeting, unknown = validate_input(data)
    evidence["input_validation"] = "passed"
    if unknown:
        evidence["warnings"] = [f"ignored unknown field '{name}'" for name in unknown]
        print(f"WARNING: ignored unknown fields: {', '.join(unknown)}", file=sys.stderr)

    # Step 2: new, resume or duplicate?
    ledger = {} if dry_run else _read_config(ledger_path, default={})
    entry = ledger.get(meeting.meeting_id)
    if entry and entry["status"] == "complete":
        raise ContractError("DUPLICATE_SOURCE", "this meeting was already processed; no cards created", meeting.meeting_id)
    _require_env(() if dry_run else TRELLO_VARS)

    resuming = entry is not None
    if resuming:
        evidence["resumed"] = True
        items = entry["items"]
    else:
        items = _extract(meeting, evidence)  # steps 3-6
    evidence["resolved_items"] = items
    for item in items:
        print(f"  [{LIST_NAMES[item['list']]}] {item['name']} | owner: {item['owner'] or '-'} | due: {item['due'] or '-'}")
    if dry_run:
        print("Dry run: nothing was sent to Trello.")
        return

    # Step 7: send the cards, recording each one as soon as it exists
    if not resuming:
        entry = ledger[meeting.meeting_id] = {"status": "in_progress", "items": items, "cards": {}}
        _save_ledger(ledger_path, ledger)
    client = TrelloClient(
        os.environ["TRELLO_API_KEY"], os.environ["TRELLO_TOKEN"],
        {name: os.environ[var] for name, var in LIST_VARS.items()},
        {name: os.environ[var] for name, var in LABEL_VARS.items()},
    )
    evidence["trello"] = client.log
    for item in items:
        if item["key"] in entry["cards"]:
            continue
        card = build_card(item, client.list_ids, client.label_ids)
        try:
            created = client.create_card(card, item["key"], look_first=resuming)
        except ContractError as error:
            done = ", ".join(entry["cards"]) or "none"
            error.message += f"; {len(entry['cards'])} of {len(items)} cards created: {done}"
            raise
        entry["cards"][item["key"]] = created["id"]
        _save_ledger(ledger_path, ledger)
    entry["status"] = "complete"
    _save_ledger(ledger_path, ledger)
    evidence["cards"] = entry["cards"]
    print(f"Done: {len(items)} cards in Trello.")


def _extract(meeting, evidence):
    """Steps 3-6: select fields, call the LLM, validate, resolve."""
    _require_env(LLM_VARS)
    people = _read_config(ROOT / "config" / "people.json")
    fields = meeting.model_dump(include={"title", "participants", "transcript"})
    evidence["fields_sent_to_llm"] = fields
    raw = llm_transform.call_llm(llm_transform.build_messages(fields))
    evidence["raw_llm_response"] = raw
    result = validate_llm_output(raw, meeting)
    evidence["llm_validation"] = "passed"
    return resolve_items(result, meeting, people)


def _require_env(names):
    missing = [name for name in names if not os.environ.get(name)]
    if missing:
        raise ContractError("CONFIG_ERROR", f"missing environment variables: {', '.join(missing)}", ".env")


def _read_config(path, default=None):
    if default is not None and not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ContractError("CONFIG_ERROR", f"{path.name} is missing or is not valid JSON", path.name)


def _save_ledger(path, ledger):
    """Write to a temporary file first, so a crash cannot leave half a ledger."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(ledger, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, path)


def _write_evidence(evidence, evidence_dir):
    text = json.dumps(evidence, indent=2, ensure_ascii=False)
    for name in SECRET_VARS:  # a second safeguard: secrets should never get this far
        if os.environ.get(name):
            text = text.replace(os.environ[name], "[REDACTED]")
    folder = evidence_dir / "runs"
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{datetime.now():%Y%m%d-%H%M%S}_{evidence.get('meeting_id', 'unknown')}"
    path, number = folder / f"{stem}.json", 2
    while path.exists():
        path, number = folder / f"{stem}-{number}.json", number + 1
    path.write_text(text + "\n", encoding="utf-8")
    return path


def main():
    parser = argparse.ArgumentParser(description="Create Trello cards from a meeting transcript.")
    parser.add_argument("input_path")
    parser.add_argument("--dry-run", action="store_true", help="extract and validate only; never call Trello")
    parser.error = lambda message: parser.exit(1, f"ERROR: {message}\n")  # 2 is reserved for duplicates
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")
    return run(args.input_path, args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
