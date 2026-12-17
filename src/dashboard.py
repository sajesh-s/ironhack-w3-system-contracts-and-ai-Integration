"""Local demo dashboard: watch Omi runs arrive, and upload a transcript by hand.

python -m src.dashboard [--port 8788] [--webhook-port 8787] [--public-url https://omi.example.dev]

It only reads what the pipeline already writes (evidence files, saved records, the ledger) and,
for an upload, saves the file and calls integration.run(): the same steps 1-8 as the command line.
It listens on 127.0.0.1 and on a different port from the webhook, so the tunnel never exposes it.
"""
import argparse
import json
import re
import sys
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import requests
from dotenv import load_dotenv

from src import integration, omi_adapter
from src.input_validation import TRANSCRIPT_LINE

ROOT = integration.ROOT
PAGE = Path(__file__).with_name("dashboard.html")
UPLOAD_DIR = ROOT / "input" / "private" / "uploads"
MAX_BODY = 1_000_000
RUN_ID = re.compile(r"\d{8}-\d{6}_[A-Za-z0-9_-]{1,64}(-\d+)?")
MAX_RUNS = 100


class Dashboard:
    """Reads the pipeline's files and runs uploads. Paths are arguments so tests use tmp folders."""

    def __init__(self, evidence_dir=ROOT / "evidence", omi_dir=omi_adapter.OUTPUT_DIR,
                 upload_dir=UPLOAD_DIR, webhook_port=8787, public_url=None):
        self.evidence_dir, self.omi_dir, self.upload_dir = evidence_dir, omi_dir, upload_dir
        self.webhook_port, self.public_url = webhook_port, public_url
        self.lock = threading.Lock()  # one upload at a time, so two runs never write the ledger together

    # ---- listener status ----------------------------------------------------------------
    def status(self):
        local = _health(f"http://127.0.0.1:{self.webhook_port}/health")
        public = _health(self.public_url.rstrip("/") + "/health") if self.public_url else None
        return {"webhook": local, "public": public, "public_url": self.public_url,
                "webhook_port": self.webhook_port}

    # ---- runs ---------------------------------------------------------------------------
    def runs(self):
        """Newest first: every evidence file, plus Omi records still waiting for the pipeline."""
        folder = self.evidence_dir / "runs"
        files = sorted(folder.glob("*.json"), key=lambda f: f.stat().st_mtime, reverse=True) if folder.exists() else []
        runs = []
        for path in files[:MAX_RUNS]:
            evidence = _read(path)
            if evidence is not None:
                runs.append(self._summary(path, evidence))
        return self._waiting(files) + runs

    def run_detail(self, run_id):
        if not RUN_ID.fullmatch(run_id):
            return None
        path = self.evidence_dir / "runs" / f"{run_id}.json"
        evidence = _read(path) if path.exists() else None
        if evidence is None:
            return None
        detail = self._summary(path, evidence)
        record = self._record(evidence)
        fields = evidence.get("fields_sent_to_llm") or record or {}
        detail.update(
            error=evidence.get("error"),
            warnings=evidence.get("warnings", []),
            participants=fields.get("participants") or [],
            transcript=_lines(fields.get("transcript", "")),
            items=evidence.get("resolved_items") or [],
            cards=self._cards(evidence),
        )
        if not detail["items"] and evidence.get("error_code") == "DUPLICATE_SOURCE":
            detail.update(self._from_ledger(evidence.get("meeting_id")))  # what the first run created
        return detail

    def _summary(self, path, evidence):
        record = self._record(evidence) or {}
        fields = evidence.get("fields_sent_to_llm") or {}
        stem = path.stem
        return {
            "id": stem,
            "time": _time(stem),
            "source": _source(evidence),
            "meeting_id": evidence.get("meeting_id"),
            "title": fields.get("title") or record.get("title"),
            "status": evidence.get("status"),
            "error_code": evidence.get("error_code"),
            "dry_run": evidence.get("dry_run", False),
            "items": len(evidence.get("resolved_items") or []),
            "cards": len(self._cards(evidence)),
        }

    def _waiting(self, evidence_files):
        """Omi records saved after their newest evidence file: received, not yet through the pipeline."""
        if not self.omi_dir.exists():
            return []
        newest = {}
        for path in evidence_files:
            evidence = _read(path) or {}
            name = evidence.get("input_file")
            newest[name] = max(newest.get(name, 0), path.stat().st_mtime)
        waiting = []
        for record_path in self.omi_dir.glob("*.json"):
            arrived = record_path.stat().st_mtime
            if newest.get(record_path.name, 0) < arrived:
                record = _read(record_path) or {}
                waiting.append({
                    "id": None, "time": datetime.fromtimestamp(arrived).isoformat(timespec="seconds"),
                    "source": "omi", "meeting_id": record.get("meeting_id"), "title": record.get("title"),
                    "status": "waiting", "error_code": None, "dry_run": False, "items": 0, "cards": 0,
                    "participants": record.get("participants") or [],
                    "transcript": _lines(record.get("transcript") or ""),
                })
        return sorted(waiting, key=lambda run: run["time"], reverse=True)

    def _record(self, evidence):
        """The saved input record, for runs whose evidence has no transcript (duplicates, failures)."""
        name = evidence.get("input_file") or ""
        if not re.fullmatch(r"[A-Za-z0-9_.-]+\.json", name):
            return None
        for folder in (self.omi_dir, self.upload_dir, ROOT / "examples"):
            path = folder / name
            if path.exists():
                record = _read(path)
                return record if isinstance(record, dict) else None
        return None

    def _cards(self, evidence):
        """Cards Trello confirmed in this run: from each successful POST, then the final card list."""
        cards = {}
        for entry in evidence.get("trello") or []:
            response = entry.get("response")
            if entry.get("method") == "POST" and isinstance(response, dict) and "id" in response:
                key = (response.get("desc") or "").splitlines()[-1:] or [""]
                key = key[0].removeprefix("source: ")
                cards[key] = _card(response["id"], response.get("name"), response.get("shortUrl"))
        for key, card_id in (evidence.get("cards") or {}).items():
            cards.setdefault(key, _card(card_id))
        names = {item["key"]: item for item in evidence.get("resolved_items") or []}
        return [{**card, "key": key, "name": card["name"] or names.get(key, {}).get("name"),
                 "list": names.get(key, {}).get("list")} for key, card in cards.items()]

    def _from_ledger(self, meeting_id):
        ledger = _read(self.evidence_dir / "processed.json") or {}
        entry = ledger.get(meeting_id) if isinstance(ledger, dict) else None
        if not entry:
            return {}
        items = {item["key"]: item for item in entry.get("items", [])}
        cards = [{**_card(card_id, items.get(key, {}).get("name")), "key": key, "list": items.get(key, {}).get("list")}
                 for key, card_id in entry.get("cards", {}).items()]
        return {"items": entry.get("items", []), "cards": cards, "from_earlier_run": True}

    # ---- upload -------------------------------------------------------------------------
    def upload(self, text, live):
        """Save the uploaded record under a name we choose, run the pipeline, return the run."""
        with self.lock:
            self.upload_dir.mkdir(parents=True, exist_ok=True)
            stem, number = f"upload-{datetime.now():%Y%m%d-%H%M%S}", 2
            path = self.upload_dir / f"{stem}.json"
            while path.exists():
                path, number = self.upload_dir / f"{stem}-{number}.json", number + 1
            path.write_text(text, encoding="utf-8")
            exit_code = integration.run(path, dry_run=not live, evidence_dir=self.evidence_dir)
        for evidence_path in sorted((self.evidence_dir / "runs").glob("*.json"),
                                    key=lambda f: f.stat().st_mtime, reverse=True):
            if (_read(evidence_path) or {}).get("input_file") == path.name:
                return {"exit_code": exit_code, "run": self.run_detail(evidence_path.stem)}
        return {"exit_code": exit_code, "run": None}


def _card(card_id, name=None, url=None):
    return {"id": card_id, "name": name, "url": url or f"https://trello.com/c/{card_id}"}


def _source(evidence):
    name = evidence.get("input_file") or ""
    if name.startswith("upload-"):
        return "upload"
    if name == "omi-webhook" or (evidence.get("meeting_id") or "").startswith("omi-"):
        return "omi"
    return "file"


def _time(stem):
    try:
        return datetime.strptime(stem[:15], "%Y%m%d-%H%M%S").isoformat()
    except ValueError:
        return None


def _lines(transcript):
    lines = []
    for line in transcript.splitlines():
        match = TRANSCRIPT_LINE.fullmatch(line)
        if match:
            lines.append({"speaker": match.group(1).strip(), "text": match.group(2).strip()})
        elif line.strip():
            lines.append({"speaker": None, "text": line.strip()})
    return lines


def _read(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _health(url):
    try:  # requests, not urllib: it brings its own certificates for the HTTPS tunnel address
        return "ok" if requests.get(url, timeout=3).status_code == 200 else "down"
    except requests.RequestException:
        return "down"


def make_handler(dashboard, port):
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    allowed_origins = {f"http://{host}" for host in allowed_hosts}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if not self._local():
                return
            if self.path == "/":
                return self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            if self.path == "/api/status":
                return self._json(200, dashboard.status())
            if self.path == "/api/runs":
                return self._json(200, {"runs": dashboard.runs()})
            if self.path.startswith("/api/runs/"):
                detail = dashboard.run_detail(self.path.removeprefix("/api/runs/"))
                return self._json(200, detail) if detail else self._json(404, {"error": "no such run"})
            self._json(404, {"error": "not found"})

        def do_POST(self):
            if not self._local():
                return
            if self.path != "/api/upload":
                return self._json(404, {"error": "not found"})
            # A JSON content type makes a browser on another site ask first, and we never say yes.
            if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                return self._json(415, {"error": "send JSON"})
            origin = self.headers.get("Origin")
            if origin is not None and origin not in allowed_origins:
                return self._json(403, {"error": "forbidden"})
            try:
                length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                return self._json(411, {"error": "length required"})
            if length < 0 or length > MAX_BODY:
                return self._json(413, {"error": "the file is over 1 MB"})
            try:
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                text, live = body["record"], body.get("live") is True
                if not isinstance(text, str):
                    raise ValueError
            except (UnicodeDecodeError, ValueError, KeyError, TypeError):
                return self._json(400, {"error": "expected {\"record\": \"<file text>\", \"live\": true|false}"})
            self._json(200, dashboard.upload(text, live))

        def _local(self):
            """Refuse a request whose Host is not this machine (protects against DNS rebinding)."""
            if self.headers.get("Host") in allowed_hosts:
                return True
            self._json(403, {"error": "forbidden"})
            return False

        def _json(self, status, body):
            self._send(status, json.dumps(body, ensure_ascii=False).encode(), "application/json")

        def _send(self, status, data, content_type):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, format, *args):
            pass  # the page polls every few seconds; a line per request would hide the pipeline output

    return Handler


def main():
    parser = argparse.ArgumentParser(description="Local dashboard for the meeting-notes-to-Trello pipeline.")
    parser.add_argument("--port", type=int, default=8788)
    parser.add_argument("--webhook-port", type=int, default=8787, help="where python -m src.omi_webhook listens")
    parser.add_argument("--public-url", help="the tunnel address, e.g. https://omi.example.dev (checks /health only)")
    parser.error = lambda message: parser.exit(1, f"ERROR: {message}\n")
    args = parser.parse_args()
    sys.stdout.reconfigure(line_buffering=True)
    load_dotenv(ROOT / ".env")
    dashboard = Dashboard(webhook_port=args.webhook_port, public_url=args.public_url)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(dashboard, args.port))
    print(f"Dashboard on http://127.0.0.1:{args.port} (local only). Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
