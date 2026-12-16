"""Omi webhook receiver: a real local HTTP server, a fake LLM and a mocked Trello. No internet."""
import http.client
import json
import socket
import threading
from zoneinfo import ZoneInfo

import pytest

from src import integration, omi_webhook
from src.input_validation import ContractError
from tests.test_integration import llm, trello  # noqa: F401  (pytest fixtures)

SECRET = "s" * 40
EXAMPLE = (integration.ROOT / "examples" / "omi_conversation.json").read_bytes()

# What the fake LLM answers for the example conversation (written by hand).
REPLY = {
    "tasks": [
        {"title": "Send Northwind a status update", "owner_spoken": "Daniel", "due_spoken": "by Wednesday",
         "source_quote": "Daniel, can you send them a status update by Wednesday?"},
        {"title": "Reproduce the export failure in staging", "owner_spoken": "I", "due_spoken": "tomorrow",
         "source_quote": "I'll reproduce the export failure in staging tomorrow."},
    ],
    "decisions": [],
}


@pytest.fixture
def receiver(tmp_path):
    return omi_webhook.Receiver(SECRET, "Maya", ZoneInfo("Europe/Berlin"), uid="user-1",
                                output_dir=tmp_path / "omi", evidence_dir=tmp_path / "evidence")


@pytest.fixture
def server(receiver):
    httpd = omi_webhook.ThreadingHTTPServer(("127.0.0.1", 0), omi_webhook.make_handler(receiver))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_address[1]
    httpd.shutdown()
    httpd.server_close()


def post(port, path, body=EXAMPLE):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    connection.request("POST", path, body=body, headers={"Content-Type": "application/json"})
    response = connection.getresponse()
    return response.status, json.loads(response.read() or b"{}")


def drain(receiver):
    """Run the queued pipeline jobs in this thread, as the worker would."""
    while not receiver.jobs.empty():
        integration.run(receiver.jobs.get(), dry_run=receiver.dry_run, evidence_dir=receiver.evidence_dir)


def test_conversation_is_queued_then_becomes_trello_cards(server, receiver, trello, llm):
    llm.reply = json.dumps(REPLY)
    assert post(server, f"/omi/{SECRET}?uid=user-1") == (200, {"status": "queued"})
    assert llm.calls == []  # the reply is sent before the pipeline runs
    drain(receiver)
    assert [(card["name"], card["idList"]) for card in trello.cards] == [
        ("Send Northwind a status update", "todo"),
        ("Reproduce the export failure in staging", "review"),  # "Speaker 3" is not in people.json
    ]
    assert all(card["desc"].endswith(f"source: omi-conv_7f3a9c21 / task-{n}") for n, card in
               enumerate(trello.cards, start=1))


def test_omi_sending_the_same_conversation_twice_creates_no_duplicates(server, receiver, trello, llm):
    llm.reply = json.dumps(REPLY)
    post(server, f"/omi/{SECRET}?uid=user-1")
    post(server, f"/omi/{SECRET}?uid=user-1")
    drain(receiver)
    assert len(trello.cards) == 2 and len(llm.calls) == 1


@pytest.mark.parametrize("path", [
    "/omi/wrong-secret?uid=user-1",
    f"/omi/{SECRET}x?uid=user-1",
    f"/omi/{SECRET}?uid=someone-else",
    f"/omi/{SECRET}",
    "/",
])
def test_wrong_secret_or_uid_looks_like_an_unknown_page(server, receiver, path):
    assert post(server, path) == (404, {"status": "not found"})
    assert receiver.jobs.empty()


def test_uid_is_optional_when_not_configured(tmp_path):
    receiver = omi_webhook.Receiver(SECRET, "Maya", ZoneInfo("UTC"), output_dir=tmp_path)
    assert receiver.accepts(f"/omi/{SECRET}?uid=anything")
    assert not receiver.accepts("/omi/other")


def test_discarded_conversation_is_skipped(server, receiver):
    body = json.loads(EXAMPLE)
    body["discarded"] = True
    assert post(server, f"/omi/{SECRET}?uid=user-1", json.dumps(body).encode()) == (
        200, {"status": "skipped", "reason": "OMI_DISCARDED"})
    assert receiver.jobs.empty()


@pytest.mark.parametrize("body, code", [
    (b"not json", "OMI_UNREADABLE"),
    (b"\xff\xfe", "OMI_UNREADABLE"),
    (b"[]", "OMI_UNREADABLE"),
    (b'{"transcript_segments": []}', "OMI_MISSING_FIELD"),
])
def test_broken_payload_is_rejected_with_evidence(server, receiver, body, code):
    assert post(server, f"/omi/{SECRET}?uid=user-1", body) == (400, {"status": "rejected", "error_code": code})
    assert receiver.jobs.empty()
    [evidence] = (receiver.evidence_dir / "runs").iterdir()
    assert json.loads(evidence.read_text())["error_code"] == code


def test_oversized_body_is_refused(server, receiver):
    # Only the headers are sent: the server must refuse before reading the body.
    with socket.create_connection(("127.0.0.1", server), timeout=5) as raw:
        raw.sendall(f"POST /omi/{SECRET}?uid=user-1 HTTP/1.1\r\nHost: x\r\n"
                    f"Content-Length: {omi_webhook.MAX_BODY + 1}\r\n\r\n".encode())
        assert raw.recv(1024).startswith(b"HTTP/1.0 413")
    assert receiver.jobs.empty()


def test_health_check_needs_no_secret(server):
    connection = http.client.HTTPConnection("127.0.0.1", server, timeout=5)
    connection.request("GET", "/health")
    assert connection.getresponse().status == 200


def test_secret_never_appears_in_the_server_log(server, capsys):
    post(server, f"/omi/{SECRET}?uid=user-1", b"not json")
    with socket.create_connection(("127.0.0.1", server), timeout=5) as raw:  # a malformed request line
        raw.sendall(f"POST /omi/{SECRET} HTTP/9.9 broken\r\n\r\n".encode())
        raw.recv(1024)
    output = capsys.readouterr()
    assert SECRET not in output.out + output.err


def test_dry_run_receiver_never_calls_trello(tmp_path, trello, llm):
    llm.reply = json.dumps(REPLY)
    receiver = omi_webhook.Receiver(SECRET, "Maya", ZoneInfo("Europe/Berlin"), dry_run=True,
                                    output_dir=tmp_path / "omi", evidence_dir=tmp_path / "evidence")
    receiver.receive(EXAMPLE)
    drain(receiver)
    assert trello.posts == 0 and not (tmp_path / "evidence" / "processed.json").exists()


@pytest.mark.parametrize("secret", ["", "short", "x" * 31, "x" * 40 + "/../"])
def test_weak_or_unsafe_secret_is_a_config_error(monkeypatch, secret):
    monkeypatch.setenv("OMI_WEBHOOK_SECRET", secret)
    monkeypatch.setenv("OMI_USER_NAME", "Maya")
    monkeypatch.setenv("OMI_TIMEZONE", "Europe/Berlin")
    with pytest.raises(ContractError) as error:
        omi_webhook.load_receiver(dry_run=True)
    assert error.value.code == "CONFIG_ERROR"


def test_good_settings_build_a_receiver(monkeypatch):
    monkeypatch.setenv("OMI_WEBHOOK_SECRET", SECRET)
    monkeypatch.setenv("OMI_USER_NAME", "Maya")
    monkeypatch.setenv("OMI_TIMEZONE", "Europe/Berlin")
    monkeypatch.setenv("OMI_UID", "")
    receiver = omi_webhook.load_receiver(dry_run=False)
    assert receiver.uid is None and receiver.user_name == "Maya"
