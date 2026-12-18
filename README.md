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

The bundled happy-path transcript is dated 21 December 2026, so its example deadlines resolve to 22–24 December 2026. The saved sample evidence below records an earlier run dated 14 December 2026; its card due dates are historical.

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
| `evidence/pytest_output.txt`, `evidence/screenshots/` | Saved test output and screenshots |
| `evidence/processed.sample.json` | Example of the duplicate ledger after the happy path; the code never reads it |
| `src/omi_adapter.py` | Omi conversation → transcript record |
| `src/omi_webhook.py` | Receives Omi webhooks, queues records, runs the pipeline |
| `src/dashboard.py`, `src/dashboard.html` | Local demo dashboard: live feed and upload |
| `examples/omi_conversation.json` | Synthetic Omi webhook payload |
| `presentation/meeting-notes-to-trello-demo-flow.pptx` | The 2-slide demo deck: the flow, then the hand-off to the live demo |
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

## Proof of a real run

On 15 December 2026, `python -m src.integration examples/input_valid.json` ran against gpt-4o-mini and a real Trello board. The transcript is synthetic.

| What | File |
|---|---|
| The LLM's raw answer, unedited. It contains no secrets because the transcript is synthetic | [`examples/llm_response.json`](examples/llm_response.json) |
| The run's evidence: input check, fields sent to the LLM, raw answer, validation, resolved items, every Trello request and response (no key or token) | [`evidence/runs/samples/success_happy_path.json`](evidence/runs/samples/success_happy_path.json) |
| Trello's response for one created card (task 3, with the `missing-owner` label) | [`examples/output_record.json`](examples/output_record.json) |
| The second run of the same command: `DUPLICATE_SOURCE`, no new cards | [`evidence/runs/samples/duplicate_source.json`](evidence/runs/samples/duplicate_source.json) |

The dashboard view of that run: transcript, the five items the LLM found, and the five cards created from them.

![Dashboard showing the transcript, action items and Trello cards of the happy-path run](evidence/screenshots/dashboard_happy_path.png)

## Success criteria and results

| Success criterion | Result | Proof |
|---|---|---|
| Tests pass with no network access | 145 passed | [`evidence/pytest_output.txt`](evidence/pytest_output.txt) |
| The happy path creates cards in the right lists, each with a trace line | 5 cards: 2 in To do, 2 in Needs review, 1 in Decisions; every description ends with `source: escalation-2026-12-14 / …` | `success_happy_path.json` |
| A missing owner is never guessed | "Someone should check…" → owner missing, `missing-owner` label, Needs review | `success_happy_path.json`, task 3 |
| A vague due date is never guessed | "next week" → due date missing, `missing-due-date` label, Needs review | `success_happy_path.json`, task 4 |
| "I'll do it" makes the speaker the owner | "I'll reproduce…" said by Priya → owner Priya Nair | `success_happy_path.json`, task 2 |
| Dates are worked out by code from the meeting date | "by Wednesday" → Wed 16 Dec 17:00, "tomorrow" → Tue 15 Dec 17:00 (meeting on Mon 14 Dec) | `success_happy_path.json` |
| Each failure stops with its error code and leaves evidence | `INPUT_MISSING_FIELD`, `INPUT_INVALID_TYPE`, `LLM_INVALID_JSON`, `LLM_MISSING_FIELD`, `DEST_UNAVAILABLE`, `DUPLICATE_SOURCE` | `evidence/runs/samples/` |
| No invalid result ever reaches Trello | Every LLM failure test asserts that no card was sent | `test_invalid_llm_result_never_reaches_trello` |
| A half-finished run resumes without duplicates | Failure on card 3 of 5, rerun → 5 cards in total, no second LLM call | `test_failure_on_card_three_then_rerun_resumes` |
| A timeout after Trello saved the card makes no duplicate | The trace-line lookup finds the card before retrying | `test_timeout_after_trello_saved_the_card_makes_no_duplicate` |
| A fresh clone runs with only the setup commands | Clean install, 145 passed, dry run of `input_valid.json` succeeded, first run not a duplicate | Checked on 16 Dec |

**Found on real data.** With real Omi conversations, gpt-4o-mini once returned the text `"null"` instead of JSON `null` for a missing owner. Output validation rejected the whole answer with `LLM_UNGROUNDED_VALUE`, so nothing reached Trello. The cause was the prompt's example, which showed `"... or null"` in quotes; after fixing the example, the same conversations passed. Those runs' evidence stays private because it contains a real conversation.

## Test output

```text
$ pytest -q
........................................................................ [ 49%]
........................................................................ [ 99%]
.                                                                        [100%]
145 passed in 15.27s
```

The full list of tests is in [`evidence/pytest_output.txt`](evidence/pytest_output.txt).
