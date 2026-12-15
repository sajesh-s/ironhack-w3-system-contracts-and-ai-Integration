"""Step 7: send cards to Trello, with retries and a duplicate-safe lookup."""
import time

import requests

from src.input_validation import ContractError

API = "https://api.trello.com/1"
TIMEOUT = 10
WAITS = (1, 2)  # seconds before attempts 2 and 3


class _Temporary(Exception):
    """A failure worth retrying."""

    def __init__(self, reason, retry_after=None):
        super().__init__(reason)
        self.retry_after = retry_after


class TrelloClient:
    def __init__(self, key, token, list_ids, label_ids, sleep=time.sleep):
        self._auth = {"key": key, "token": token}
        self.list_ids, self.label_ids = list_ids, label_ids
        self._sleep = sleep
        self.log = []  # every request and response, without credentials

    def create_card(self, card, item_key, look_first=False):
        """Create one card, or return the existing one that has the same trace line."""
        trace = f"source: {item_key}"
        if card["desc"].splitlines()[-1] != trace or len(card["name"]) > 120:
            raise ContractError("DEST_REJECTED", "the card breaks the output contract and was not sent", item_key)
        for attempt in range(len(WAITS) + 1):
            try:
                if look_first or attempt > 0:
                    existing = self._find(trace, item_key)
                    if existing:
                        return existing
                created = self._request("POST", "/cards", item_key, body=card)
                if not isinstance(created, dict) or "id" not in created:
                    raise _Temporary("unexpected response")
                return created
            except _Temporary as error:
                reason = error
                if attempt < len(WAITS):
                    self._sleep(error.retry_after or WAITS[attempt])
        raise ContractError("DEST_UNAVAILABLE", f"Trello still failed after 3 attempts ({reason})", item_key)

    def _find(self, trace, item_key):
        for list_id in self.list_ids.values():
            for card in self._request("GET", f"/lists/{list_id}/cards", item_key, query={"fields": "name,desc,url"}):
                lines = card.get("desc", "").splitlines()
                if lines and lines[-1].strip() == trace:
                    return card
        return None

    def _request(self, method, path, item_key, query=None, body=None):
        entry = {"method": method, "url": API + path, "body": body}
        self.log.append(entry)
        try:
            response = requests.request(method, API + path, params={**self._auth, **(query or {})},
                                        json=body, timeout=TIMEOUT)
        except requests.RequestException as error:
            # Only the type: the full message can contain the URL with the key and token.
            entry["error"] = type(error).__name__
            raise _Temporary(entry["error"]) from None
        entry["status"] = response.status_code
        if response.status_code in (401, 403):
            raise ContractError("DEST_AUTH_FAILED", "Trello refused the API key or token", item_key)
        if response.status_code == 429 or response.status_code >= 500:
            raise _Temporary(f"HTTP {response.status_code}", _seconds(response.headers.get("Retry-After")))
        if not response.ok:
            raise ContractError("DEST_REJECTED", f"Trello rejected the request (HTTP {response.status_code})", item_key)
        try:
            data = response.json()
        except ValueError:
            raise _Temporary("response was not JSON") from None
        entry["response"] = data if method == "POST" else f"{len(data)} cards read"
        return data


def _seconds(value):
    return int(value) if value and value.isdigit() else None
