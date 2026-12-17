"""Dashboard: a real local HTTP server, a fake LLM and a mocked Trello. No internet."""
import http.client
import json
import os
import threading
import time

import pytest

from src import dashboard, integration
from tests.test_integration import llm, trello, VALID  # noqa: F401  (pytest fixtures)

RECORD = VALID.read_text(encoding="utf-8")


@pytest.fixture
def board(tmp_path):
    return dashboard.Dashboard(evidence_dir=tmp_path / "evidence", omi_dir=tmp_path / "omi",
                               upload_dir=tmp_path / "uploads", webhook_port=1)


@pytest.fixture
def server(board):
    httpd = dashboard.ThreadingHTTPServer(("127.0.0.1", 0), None)
    port = httpd.server_address[1]
    httpd.RequestHandlerClass = dashboard.make_handler(board, port)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield port
    httpd.shutdown()
    httpd.server_close()


def call(port, method, path, body=None, headers=None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    headers = {"Host": f"127.0.0.1:{port}", **(headers or {})}
    connection.request(method, path, body=body, headers=headers)
    response = connection.getresponse()
    data = response.read()
    return response.status, (json.loads(data) if response.getheader("Content-Type") == "application/json" else data)


def upload(port, live=False, record=RECORD, headers=None):
    body = json.dumps({"record": record, "live": live})
    return call(port, "POST", "/api/upload", body, {"Content-Type": "application/json", **(headers or {})})


def test_page_and_status_load(server):
    status, page = call(server, "GET", "/")
    assert status == 200 and b"Meeting notes to Trello" in page
    status, body = call(server, "GET", "/api/status")
    assert status == 200 and body["webhook"] == "down"  # nothing listens on port 1


def test_dry_run_upload_shows_items_and_sends_nothing(server, board, trello, llm):
    status, body = upload(server)
    assert status == 200 and body["exit_code"] == 0
    run = body["run"]
    assert (run["source"], run["status"], run["dry_run"]) == ("upload", "success", True)
    assert [item["list"] for item in run["items"]] == ["todo", "todo", "review", "review", "decisions"]
    assert run["transcript"][1] == {"speaker": "Maya", "text": "Daniel, can you send them a status update by Wednesday?"}
    assert run["cards"] == [] and trello.cards == []
    assert not (board.evidence_dir / "processed.json").exists()  # a dry run never writes the ledger


def test_live_upload_lists_the_created_cards_with_links(server, trello, llm):
    run = upload(server, live=True)[1]["run"]
    assert len(trello.cards) == 5 and len(run["cards"]) == 5
    assert run["cards"][0] == {"id": "card-1", "name": "Send Northwind a status update",
                               "url": "https://trello.com/c/card-1", "key": "escalation-2026-12-14 / task-1",
                               "list": "todo"}


def test_duplicate_upload_shows_the_cards_from_the_first_run(server, trello, llm):
    upload(server, live=True)
    body = upload(server, live=True)[1]
    assert body["exit_code"] == 2 and body["run"]["error_code"] == "DUPLICATE_SOURCE"
    assert body["run"]["from_earlier_run"] and len(body["run"]["cards"]) == 5
    assert len(trello.cards) == 5 and len(llm.calls) == 1


def test_invalid_upload_reports_the_input_error(server, llm):
    record = json.dumps({"meeting_id": "bad-1", "started_at": "2026-12-14T10:00:00+01:00"})
    run = upload(server, record=record)[1]["run"]
    assert run["error_code"] == "INPUT_MISSING_FIELD" and llm.calls == []


def test_runs_lists_newest_first_and_opens_each(server, trello, llm):
    upload(server)
    upload(server, record="not json")
    runs = call(server, "GET", "/api/runs")[1]["runs"]
    assert [run["error_code"] for run in runs] == ["INPUT_UNREADABLE", None]
    status, detail = call(server, "GET", f"/api/runs/{runs[1]['id']}")
    assert status == 200 and len(detail["items"]) == 5


def test_omi_record_without_evidence_shows_as_waiting(server, board):
    board.omi_dir.mkdir(parents=True)
    record = {**json.loads(RECORD), "meeting_id": "omi-abc"}
    (board.omi_dir / "omi-abc.json").write_text(json.dumps(record))
    runs = call(server, "GET", "/api/runs")[1]["runs"]
    assert [(run["status"], run["source"], run["meeting_id"]) for run in runs] == [("waiting", "omi", "omi-abc")]
    assert runs[0]["transcript"][0]["speaker"] == "Maya"


def test_omi_record_with_newer_evidence_is_not_waiting(server, board, trello, llm):
    board.omi_dir.mkdir(parents=True)
    path = board.omi_dir / "omi-abc.json"
    path.write_text(json.dumps({**json.loads(RECORD), "meeting_id": "omi-abc"}))
    old = time.time() - 60
    os.utime(path, (old, old))
    integration.run(path, dry_run=True, evidence_dir=board.evidence_dir)
    runs = call(server, "GET", "/api/runs")[1]["runs"]
    assert [(run["status"], run["source"]) for run in runs] == [("success", "omi")]


@pytest.mark.parametrize("run_id", ["../processed", "..%2Fprocessed", "x", "20261214-100000_a/../../b"])
def test_run_ids_cannot_leave_the_runs_folder(server, run_id):
    assert call(server, "GET", f"/api/runs/{run_id}")[0] == 404


def test_requests_for_another_host_are_refused(server):
    assert call(server, "GET", "/api/runs", headers={"Host": "evil.example:80"})[0] == 403


def test_upload_from_another_site_is_refused(server, llm):
    assert upload(server, headers={"Origin": "https://evil.example"})[0] == 403
    status, _ = call(server, "POST", "/api/upload", "record=x", {"Content-Type": "application/x-www-form-urlencoded"})
    assert status == 415 and llm.calls == []
