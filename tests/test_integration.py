"""End to end, with a fake LLM and a mocked Trello. No network access."""
import json

import httpx2
import openai
import pytest
import responses

from src import integration, llm_transform
from src.trello_client import API

EXAMPLES = integration.ROOT / "examples"
VALID = EXAMPLES / "input_valid.json"

# Written by hand for the tests. This is not a generated LLM result.
GOOD = {
    "tasks": [
        {"title": "Send Northwind a status update", "owner_spoken": "Daniel", "due_spoken": "by Wednesday",
         "source_quote": "Daniel, can you send them a status update by Wednesday?"},
        {"title": "Reproduce the export failure in staging", "owner_spoken": "I", "due_spoken": "tomorrow",
         "source_quote": "I'll reproduce the export failure in staging tomorrow."},
        {"title": "Check whether other customers are affected", "owner_spoken": None, "due_spoken": "by Thursday",
         "source_quote": "Someone should check whether other customers are affected by Thursday."},
        {"title": "Update the escalation runbook", "owner_spoken": "Priya", "due_spoken": "next week",
         "source_quote": "Priya, please also update the escalation runbook next week."},
    ],
    "decisions": [
        {"text": "Keep the export service on the previous version until the fix is tested",
         "source_quote": "We've decided to keep the export service on the previous version until the fix is tested."},
    ],
}


class FakeTrello:
    """Keeps cards in memory. `fail_on` is the number of the POST that starts failing."""

    def __init__(self, mock):
        self.cards, self.posts, self.fail_on = [], 0, None
        mock.add_callback("POST", f"{API}/cards", self.post)
        for name in ("todo", "review", "decisions"):
            mock.add_callback("GET", f"{API}/lists/{name}/cards", self.read)

    def post(self, request):
        self.posts += 1
        if self.fail_on and self.posts >= self.fail_on:
            return 503, {}, "down"
        card = {**json.loads(request.body), "id": f"card-{len(self.cards) + 1}"}
        self.cards.append(card)
        return 200, {}, json.dumps(card)

    def read(self, request):
        name = request.url.split("/lists/")[1].split("/")[0]
        return 200, {}, json.dumps([card for card in self.cards if card["idList"] == name])


@pytest.fixture
def trello(monkeypatch):
    for name in (*integration.LLM_VARS, *integration.TRELLO_VARS):
        monkeypatch.setenv(name, f"secret-{name}")
    for name, variable in integration.LIST_VARS.items():
        monkeypatch.setenv(variable, name)
    for name, variable in integration.LABEL_VARS.items():
        monkeypatch.setenv(variable, name)
    monkeypatch.setattr("src.trello_client.WAITS", (0, 0))
    with responses.RequestsMock(assert_all_requests_are_fired=False) as mock:
        yield FakeTrello(mock)


@pytest.fixture
def llm(monkeypatch):
    calls = []

    def fake(messages):
        calls.append(messages)
        return fake.reply

    fake.reply, fake.calls = json.dumps(GOOD), calls
    monkeypatch.setattr(llm_transform, "call_llm", fake)
    return fake


@pytest.fixture
def run(tmp_path):
    def go(path=VALID, **options):
        code = integration.run(path, evidence_dir=tmp_path, **options)
        newest = max((tmp_path / "runs").iterdir(), key=lambda file: file.stat().st_mtime_ns)
        return code, json.loads(newest.read_text())
    go.ledger = tmp_path / "processed.json"
    return go


def test_happy_path_puts_five_cards_in_the_right_lists(trello, llm, run):
    code, evidence = run()
    assert (code, evidence["status"]) == (0, "success")
    assert [card["idList"] for card in trello.cards] == ["todo", "todo", "review", "review", "decisions"]
    assert [card.get("idLabels") for card in trello.cards] == [None, None, ["missing-owner"], ["missing-due-date"], None]
    assert trello.cards[1]["desc"].startswith("Owner: Priya Nair")
    assert all(card["desc"].splitlines()[-1].startswith("source: escalation-demo-2026-12-21 / ") for card in trello.cards)
    assert "secret-" not in json.dumps(evidence)
    assert "escalation-demo-2026-12-21" not in json.dumps(llm.calls)  # meeting_id stays out of the prompt


def test_duplicate_meeting_creates_nothing(trello, llm, run):
    run()
    code, evidence = run()
    assert (code, evidence["error_code"]) == (2, "DUPLICATE_SOURCE")
    assert len(trello.cards) == 5 and len(llm.calls) == 1


def test_failure_on_card_three_then_rerun_resumes(trello, llm, run):
    trello.fail_on = 3
    code, evidence = run()
    assert (code, evidence["error_code"]) == (1, "DEST_UNAVAILABLE")
    assert "2 of 5 cards created" in evidence["error"]
    trello.fail_on = None
    code, evidence = run()
    assert code == 0 and evidence["resumed"]
    assert len(trello.cards) == 5 and len(llm.calls) == 1


@pytest.mark.parametrize("name, error", [
    ("input_invalid.json", "INPUT_MISSING_FIELD"), ("input_invalid_type.json", "INPUT_INVALID_TYPE"),
])
def test_invalid_input_stops_before_the_llm(trello, llm, run, name, error):
    code, evidence = run(EXAMPLES / name)
    assert (code, evidence["error_code"]) == (1, error)
    assert llm.calls == [] and trello.posts == 0


@pytest.mark.parametrize("reply, error", [
    ("Sure! Here are the tasks.", "LLM_INVALID_JSON"),
    ((EXAMPLES / "llm_response_invalid.json").read_text(), "LLM_MISSING_FIELD"),
])
def test_invalid_llm_result_never_reaches_trello(trello, llm, run, reply, error):
    llm.reply = reply
    code, evidence = run()
    assert (code, evidence["error_code"], evidence["raw_llm_response"]) == (1, error, reply)
    assert trello.posts == 0 and not run.ledger.exists()


def test_dry_run_leaves_ledger_and_trello_alone(trello, llm, run):
    code, evidence = run(dry_run=True)
    assert code == 0 and len(evidence["resolved_items"]) == 5
    assert trello.posts == 0 and not run.ledger.exists()


def test_meeting_without_items_is_complete(trello, llm, run):
    llm.reply = '{"decisions": [], "tasks": []}'
    assert run()[0] == 0
    assert json.loads(run.ledger.read_text())["escalation-demo-2026-12-21"]["status"] == "complete"


def test_invalid_meeting_id_is_not_used_in_the_file_name(trello, llm, run, tmp_path):
    path = tmp_path / "bad.json"
    path.write_text(json.dumps({**json.loads(VALID.read_text()), "meeting_id": "../../escape"}))
    assert run(path)[1]["error_code"] == "INPUT_INVALID_VALUE"
    assert [file.name.endswith("_unknown.json") for file in (tmp_path / "runs").iterdir()] == [True]


def test_config_errors(trello, llm, run, monkeypatch):
    run.ledger.write_text("{broken")
    assert run()[1]["error_code"] == "CONFIG_ERROR"
    run.ledger.unlink()
    monkeypatch.delenv("TRELLO_TOKEN")
    code, evidence = run()
    assert evidence["error_code"] == "CONFIG_ERROR" and "TRELLO_TOKEN" in evidence["error"]
    assert llm.calls == []


def fake_openai(monkeypatch, handler):
    real = openai.OpenAI
    client = httpx2.Client(transport=httpx2.MockTransport(handler))
    monkeypatch.setattr(openai, "OpenAI", lambda **options: real(api_key="test", http_client=client, **options))


def reply_with(content):
    message = {"role": "assistant", "content": content}
    return httpx2.Response(200, json={"id": "x", "object": "chat.completion", "created": 0, "model": "m",
                                     "choices": [{"index": 0, "finish_reason": "stop", "message": message}]})


@pytest.mark.parametrize("response", [httpx2.Response(401, json={}), httpx2.Response(429, json={}), reply_with("")])
def test_llm_failure_is_reported_once(trello, run, monkeypatch, response):
    calls = []
    fake_openai(monkeypatch, lambda request: calls.append(request) or response)
    assert run()[1]["error_code"] == "LLM_UNAVAILABLE"
    assert len(calls) == 1 and trello.posts == 0


def test_temperature_is_dropped_when_the_model_refuses_it(trello, run, monkeypatch):
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        if "temperature" in bodies[-1]:
            return httpx2.Response(400, json={"error": {"message": "Unsupported value: 'temperature'"}})
        return reply_with(json.dumps(GOOD))

    fake_openai(monkeypatch, handler)
    assert run()[0] == 0
    assert ["temperature" in body for body in bodies] == [True, False]


def test_wrong_command_exits_with_1(monkeypatch):
    monkeypatch.setattr("sys.argv", ["integration"])
    with pytest.raises(SystemExit) as caught:
        integration.main()
    assert caught.value.code == 1
