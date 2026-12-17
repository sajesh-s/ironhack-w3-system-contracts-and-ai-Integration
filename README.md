# Meeting Notes → Trello

Action items from support escalation calls get lost: nobody writes them down, owners are unclear and deadlines are forgotten. This tool reads a meeting transcript, uses an LLM to extract decisions and tasks, checks the result, and creates one Trello card per item.

**Main rule:** a missing owner or due date is never guessed. The card goes to **Needs Review** with a label that says what is missing.

## Flow

```mermaid
flowchart TD
    A[Transcript JSON] --> B{1. Input valid?}
    B -- no --> X[Stop: error + evidence]
    B -- yes --> C{2. Already processed?}
    C -- complete --> X
    C -- in progress --> G
    C -- new --> D[3-4. Send title, participants, transcript to the LLM]
    D --> E{5. LLM result valid and found in the transcript?}
    E -- no --> X
    E -- yes --> F[6. Code resolves owner, date, list, labels]
    F --> G[7. Create Trello cards, record each one]
    G -- still failing after 3 attempts --> X
    G --> H[8. Save evidence]
```

**Trust boundaries:** the input file, the LLM response and the Trello response are all untrusted until code has checked them.

## Setup

You need Python 3.11 or later, an OpenAI API key and a Trello account.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Then, in Trello:

1. Create a board with the lists **To Do**, **Needs Review** and **Decisions**.
2. Create the labels `missing-owner` and `missing-due-date`.
3. Get an API key and token from Trello's Power-Up admin page.
4. Open your board in the browser, add `.json` to the end of its URL, and copy the list and label IDs.

Put all values in `.env`. Never commit that file.

| Variable | Value |
|---|---|
| `OPENAI_API_KEY`, `LLM_MODEL` | OpenAI key and model name |
| `TRELLO_API_KEY`, `TRELLO_TOKEN` | Trello credentials |
| `TRELLO_LIST_TODO_ID`, `TRELLO_LIST_REVIEW_ID`, `TRELLO_LIST_DECISIONS_ID` | List IDs |
| `TRELLO_LABEL_MISSING_OWNER_ID`, `TRELLO_LABEL_MISSING_DUE_ID` | Label IDs |

People who can own a task are listed in `config/people.json`.

## Run

```bash
python -m src.integration examples/input_valid.json --dry-run   # LLM and checks only
python -m src.integration examples/input_valid.json             # creates the cards
python -m src.integration examples/input_invalid.json           # failure: missing transcript
pytest -q                                                       # tests, no network or keys needed
```

Exit codes: `0` success, `1` error, `2` meeting already processed. Every run writes a file to `evidence/runs/`.

To process the same meeting again, delete its cards in Trello and its entry in `evidence/processed.json`.

## Omi webhook (second source)

Omi can send each finished conversation here. The webhook turns it into the same transcript record and runs the same pipeline, so every rule above still applies.

1. Add to `.env`:

   | Variable | Value |
   |---|---|
   | `OMI_WEBHOOK_SECRET` | At least 32 random letters and digits, e.g. from `python -c "import secrets; print(secrets.token_urlsafe(32))"` |
   | `OMI_USER_NAME` | Your name, used for your own lines (Omi marks them `is_user`) |
   | `OMI_TIMEZONE` | Your IANA time zone, e.g. `Europe/Berlin`, so "tomorrow at 5pm" is local time |
   | `OMI_UID` | Optional: your Omi user ID; other `uid` values are refused |

2. Add your name and the people you talk to in `config/people.json` on your machine, so owners resolve. Do not commit real names.
3. Try it without Omi or Trello:

   ```bash
   python -m src.omi_adapter examples/omi_conversation.json          # writes input/private/omi/omi-conv_7f3a9c21.json
   python -m src.integration input/private/omi/omi-conv_7f3a9c21.json --dry-run
   ```

4. Start the receiver (`--dry-run` first, so nothing reaches Trello):

   ```bash
   python -m src.omi_webhook --dry-run      # listens on 127.0.0.1:8787
   ```

5. Give it a public HTTPS address with a tunnel, for example Cloudflare Tunnel, pointing at `http://127.0.0.1:8787`. Do not open a router port.
6. In the Omi app: Settings → Developer Mode → Developer Settings → **Memory Creation Webhook** = `https://<your-host>/omi/<OMI_WEBHOOK_SECRET>`. Treat this URL like a password.
7. When the dry runs look right, restart without `--dry-run`.

Conversations are saved to `input/private/omi/` (git-ignored). Discarded or empty conversations are skipped. A conversation Omi sends twice creates no new cards.

## Dashboard

A local page for demos: it shows each meeting's transcript, the action items the LLM found and the Trello cards they became. Point at an item to light up the transcript line it was taken from.

```bash
python -m src.dashboard                                    # open http://127.0.0.1:8788
python -m src.dashboard --public-url https://<your-host>   # also checks that the tunnel answers /health
```

- **Live feed:** every run, newest first, from `evidence/runs/`. A conversation Omi has just sent appears as "Received, waiting for the pipeline" and opens by itself. The header shows whether the Omi listener (port 8787) and the tunnel are up. Start `python -m src.omi_webhook` separately.
- **Upload a transcript:** choose a JSON file (sent as it is, so a broken file shows its error code) or type a meeting. "Create Trello cards" is off by default: a dry run. Ticked, it is a normal live run with the ledger, so the same meeting ID cannot create cards twice.

The dashboard listens on `127.0.0.1:8788` only; the tunnel points at port 8787, so it never exposes the dashboard. Uploads are saved to `input/private/uploads/` (git-ignored). It shows real Omi transcripts, so keep it on your own screen.

## Files

| Path | Purpose |
|---|---|
| `agents.md` | Instructions for the coding agent |
| `contracts.md` | Input, LLM and output contracts with examples |
| `prompts/extract_actions.md` | The LLM prompt |
| `src/input_validation.py` | Step 1: load and check the input |
| `src/llm_transform.py` | Step 4: one LLM call |
| `src/output_validation.py` | Steps 5–6: check the LLM result, resolve owners and dates |
| `src/trello_client.py` | Step 7: create cards, retries, duplicate lookup |
| `src/integration.py` | Runs the steps in order, keeps the ledger, writes evidence |
| `examples/` | Valid and invalid example files |
| `evidence/runs/samples/` | Saved evidence |
| `evidence/processed.sample.json` | Example of the duplicate ledger after the happy path; the code never reads it |
| `src/omi_adapter.py` | Omi conversation → transcript record |
| `src/omi_webhook.py` | Receives Omi webhooks, queues records, runs the pipeline |
| `src/dashboard.py`, `src/dashboard.html` | Local demo dashboard: live feed and upload |
| `examples/omi_conversation.json` | Synthetic Omi webhook payload |
| `tests/` | Offline tests |

## Failure handling

| Case | Error code |
|---|---|
| Missing required field | `INPUT_MISSING_FIELD` |
| Invalid input type | `INPUT_INVALID_TYPE` |
| LLM response is not JSON | `LLM_INVALID_JSON` |
| LLM response misses a required field | `LLM_MISSING_FIELD` |
| Trello is unavailable | `DEST_UNAVAILABLE` |
| Meeting already processed | `DUPLICATE_SOURCE` |
| Omi payload unreadable | `OMI_UNREADABLE` |
| Omi payload missing a field | `OMI_MISSING_FIELD` |

All other codes are in `contracts.md`.

## Evidence samples

Every run writes a record to `evidence/runs/` (git-ignored). These copies in `evidence/runs/samples/` are committed:

| File | Result | How it was produced |
|---|---|---|
| `success_happy_path.json` | 5 cards created | Live run of `examples/input_valid.json` with gpt-4o-mini and the real Trello board |
| `duplicate_source.json` | `DUPLICATE_SOURCE`, exit 2 | The same command run a second time |
| `input_missing_field.json` | `INPUT_MISSING_FIELD` | `examples/input_invalid.json` (no `transcript`) |
| `input_invalid_type.json` | `INPUT_INVALID_TYPE` | `examples/input_invalid_type.json` (`participants` is a string) |
| `llm_invalid_json.json` | `LLM_INVALID_JSON` | Real pipeline, fake LLM returning prose plus a cut-off JSON fence |
| `llm_missing_field.json` | `LLM_MISSING_FIELD` | Real pipeline, fake LLM returning `examples/llm_response_invalid.json` (no `owner_spoken`) |
| `dest_unavailable.json` | `DEST_UNAVAILABLE` | Real pipeline, mocked Trello answering HTTP 503: 3 POSTs, with a trace-line lookup before each retry |

The last three use fake settings, so they contain no real keys or board IDs. Their LLM and Trello calls were simulated, the same way the tests do it.
