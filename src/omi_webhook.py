"""Webhook receiver for Omi's "conversation created" trigger.

python -m src.omi_webhook [--port 8787] [--dry-run]

Omi POSTs each finished conversation to  https://<public-host>/omi/<OMI_WEBHOOK_SECRET>?uid=<omi user id>.
Omi does not sign its requests, so the long secret in the path is the only proof the call is ours.

The handler answers quickly: it converts the payload with the Omi adapter, saves the record to
input/private/omi/ and queues it. One worker thread runs the existing pipeline on each record in
turn, so two runs never write the ledger at the same time.
"""
import argparse
import hmac
import json
import os
import queue
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from dotenv import load_dotenv

from src import integration, omi_adapter
from src.input_validation import ContractError

MAX_BODY = 1_000_000  # bytes; a long conversation is far smaller
MIN_SECRET = 32


class Receiver:
    """Everything the HTTP handler needs, so tests can build one without a real server."""

    def __init__(self, secret, user_name, timezone, uid=None, dry_run=False,
                 output_dir=omi_adapter.OUTPUT_DIR, evidence_dir=integration.ROOT / "evidence"):
        self.secret, self.uid, self.dry_run = secret, uid, dry_run
        self.user_name, self.timezone = user_name, timezone
        self.output_dir, self.evidence_dir = output_dir, evidence_dir
        self.jobs = queue.Queue()

    def accepts(self, path):
        """True when the path is /omi/<secret> and, if OMI_UID is set, ?uid= matches it."""
        parts = urlsplit(path)
        if not hmac.compare_digest(parts.path.encode(), f"/omi/{self.secret}".encode()):
            return False
        if self.uid is None:
            return True
        given = parse_qs(parts.query).get("uid", [""])[0]
        return hmac.compare_digest(given.encode(), self.uid.encode())

    def receive(self, body):
        """Return (HTTP status, JSON reply) for one payload. Never runs the pipeline itself."""
        try:
            conversation = json.loads(body.decode("utf-8"))
            record = omi_adapter.to_record(conversation, self.user_name, self.timezone)
        except (UnicodeDecodeError, ValueError):
            return self._reject(ContractError("OMI_UNREADABLE", "the body is not UTF-8 JSON", "body"))
        except ContractError as error:
            return self._reject(error)
        except omi_adapter.Skipped as skipped:
            print(f"SKIPPED {skipped.code}: {skipped.message}")
            return 200, {"status": "skipped", "reason": skipped.code}
        path = omi_adapter.write_record(record, self.output_dir)
        self.jobs.put(path)
        print(f"Queued {record['meeting_id']}")
        return 200, {"status": "queued"}

    def _reject(self, error):
        print(error, file=sys.stderr)
        evidence = {"input_file": "omi-webhook", "dry_run": self.dry_run, "status": "failed",
                    "error_code": error.code, "error": str(error)}
        integration._write_evidence(evidence, self.evidence_dir)
        return 400, {"status": "rejected", "error_code": error.code}

    def work(self):
        """Worker loop: run the pipeline on each queued record, one at a time."""
        while True:
            path = self.jobs.get()
            try:
                integration.run(path, dry_run=self.dry_run, evidence_dir=self.evidence_dir)
            except Exception as error:  # keep the worker alive; run() already writes evidence
                print(f"ERROR: pipeline crashed on {path.name} ({type(error).__name__})", file=sys.stderr)
            finally:
                self.jobs.task_done()


def make_handler(receiver):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/health":
                return self._reply(200, {"status": "ok"})
            return self._reply(404, {"status": "not found"})

        def do_POST(self):
            if not receiver.accepts(self.path):
                return self._reply(404, {"status": "not found"})  # same answer as any unknown path
            try:
                length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                return self._reply(411, {"status": "length required"})
            if length < 0 or length > MAX_BODY:
                return self._reply(413, {"status": "too large"})
            self._reply(*receiver.receive(self.rfile.read(length)))

        def _reply(self, status, body):
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, format, *args):
            # The default log prints the request line, which contains the secret. Print only
            # the method and status code; error messages can also quote the request line.
            status = args[1] if format.startswith('"%s"') and len(args) > 1 else "error"
            print(f"{getattr(self, 'command', None) or '?'} -> {status}", file=sys.stderr)

    return Handler


def load_receiver(dry_run):
    secret = os.environ.get("OMI_WEBHOOK_SECRET", "")
    if len(secret) < MIN_SECRET or not secret.replace("-", "").replace("_", "").isalnum():
        raise ContractError("CONFIG_ERROR", f"OMI_WEBHOOK_SECRET must be at least {MIN_SECRET} letters, digits, '-' or '_'",
                            "OMI_WEBHOOK_SECRET")
    user_name, timezone = omi_adapter.load_settings()
    uid = os.environ.get("OMI_UID", "").strip() or None
    return Receiver(secret, user_name, timezone, uid=uid, dry_run=dry_run)


def main():
    parser = argparse.ArgumentParser(description="Receive Omi conversations and send them through the pipeline.")
    parser.add_argument("--host", default="127.0.0.1", help="default 127.0.0.1: only a local tunnel can reach it")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--dry-run", action="store_true", help="extract and validate only; never call Trello")
    parser.error = lambda message: parser.exit(1, f"ERROR: {message}\n")
    args = parser.parse_args()
    sys.stdout.reconfigure(line_buffering=True)  # show each line at once, also when logging to a file
    load_dotenv(integration.ROOT / ".env")
    try:
        receiver = load_receiver(args.dry_run)
    except ContractError as error:
        print(error, file=sys.stderr)
        return 1
    threading.Thread(target=receiver.work, daemon=True).start()
    server = ThreadingHTTPServer((args.host, args.port), make_handler(receiver))
    mode = "dry run, no Trello" if args.dry_run else "live, creates Trello cards"
    print(f"Listening on http://{args.host}:{args.port}/omi/<secret> ({mode}). Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
