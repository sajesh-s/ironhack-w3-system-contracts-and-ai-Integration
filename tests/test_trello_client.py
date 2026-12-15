import json

import pytest
import requests
import responses

from src.input_validation import ContractError
from src.trello_client import API, TrelloClient

KEY = "demo-001 / task-1"
CARD = {"name": "Test the fix", "idList": "L1", "desc": f"Owner: Priya Nair\nsource: {KEY}"}
CARDS = f"{API}/cards"
LIST = f"{API}/lists/L1/cards"


@pytest.fixture
def waits():
    return []


@pytest.fixture
def client(waits):
    return TrelloClient("secret-key", "secret-token", {"todo": "L1"}, {}, sleep=waits.append)


def code_for(client, card=CARD):
    with pytest.raises(ContractError) as caught:
        client.create_card(card, KEY)
    return caught.value.code


@responses.activate
def test_created_first_time_and_log_has_no_secrets(client):
    responses.post(CARDS, json={"id": "c1"})
    assert client.create_card(CARD, KEY)["id"] == "c1"
    assert json.loads(responses.calls[0].request.body) == CARD
    assert "secret" not in json.dumps(client.log)


@responses.activate
def test_three_attempts_then_unavailable(client, waits):
    responses.post(CARDS, status=503)
    responses.get(LIST, json=[])
    assert code_for(client) == "DEST_UNAVAILABLE"
    assert waits == [1, 2]
    assert sum(call.request.method == "POST" for call in responses.calls) == 3


@responses.activate
def test_timeout_after_trello_saved_the_card_makes_no_duplicate(client):
    responses.post(CARDS, body=requests.Timeout("https://x?token=secret-token"))
    responses.get(LIST, json=[
        {"id": "other", "desc": "source: demo-001 / task-10"}, {"id": "c1", "desc": CARD["desc"]},
    ])
    assert client.create_card(CARD, KEY)["id"] == "c1"
    assert sum(call.request.method == "POST" for call in responses.calls) == 1
    assert "secret" not in json.dumps(client.log)


@responses.activate
def test_failed_lookup_never_posts_again(client):
    responses.post(CARDS, status=500)
    responses.get(LIST, status=500)
    assert code_for(client) == "DEST_UNAVAILABLE"
    assert sum(call.request.method == "POST" for call in responses.calls) == 1


@responses.activate
def test_rate_limit_waits_as_told(client, waits):
    responses.post(CARDS, status=429, headers={"Retry-After": "7"})
    responses.post(CARDS, json={"id": "c1"})
    responses.get(LIST, json=[])
    assert client.create_card(CARD, KEY)["id"] == "c1"
    assert waits == [7]


@responses.activate
@pytest.mark.parametrize("status, code", [(401, "DEST_AUTH_FAILED"), (403, "DEST_AUTH_FAILED"), (400, "DEST_REJECTED")])
def test_other_4xx_is_not_retried(client, waits, status, code):
    responses.post(CARDS, status=status)
    assert code_for(client) == code
    assert waits == [] and len(responses.calls) == 1


@responses.activate
def test_card_that_breaks_the_contract_is_never_sent(client):
    assert code_for(client, {**CARD, "desc": "no trace line"}) == "DEST_REJECTED"
    assert code_for(client, {**CARD, "name": "a" * 121}) == "DEST_REJECTED"
    assert len(responses.calls) == 0
