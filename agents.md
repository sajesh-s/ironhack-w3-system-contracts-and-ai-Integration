# agents.md: Meeting Notes → Trello

Instructions for any coding agent working in this repository. Read this file fully before changing anything. If an instruction here conflicts with a request, stop and ask the human.

---

## 1. Project purpose

Ironhack Project 1: System Contracts and AI Integration.

Action items from meetings get lost: nobody writes them down, owners are unclear and deadlines are forgotten. This integration reads a meeting transcript, uses an LLM to extract **decisions, tasks, owners and due dates**, validates the result, and creates one Trello card per item.

The main goal is **clear contracts between systems**. The LLM is one component inside the pipeline. It does not control the workflow.

**Main contract rule:** a missing owner or due date is never guessed. The task is still created, in the **Needs review** list, labelled with what is missing.

---

## 2. Active scope

Build exactly this pipeline:

```
transcript JSON file
  → 1. load + validate input        (input_validation.py)
  → 2. check the ledger: new, resume or duplicate  (integration.py)
  → 3. select fields for the LLM    (integration.py)
  → 4. one LLM call: extract items  (llm_transform.py)
  → 5. validate LLM output          (output_validation.py)
  → 6. resolve owners + dates, choose list  (output_validation.py, deterministic)
  → 7. POST cards to Trello, record each one  (trello_client.py, integration.py)
  → 8. write evidence file          (integration.py)
```

### Who does what

| Work | Owner |
|---|---|
| Extract decisions, tasks, spoken owner, spoken due date, source quote | **LLM** |
| `meeting_id`, card keys, duplicate detection | Code |
| Resolving "I" to the speaker, and matching a spoken owner to a known person | Code (`config/people.json`) |
| Turning "next Friday" into a date, using `started_at` as the reference | Code (`dateparser`) |
| Choosing the Trello list and labels | Code |
| Retries, error messages, evidence | Code |

Never move a "Code" responsibility into the prompt.

### Second source: Omi webhook

Omi conversations enter the same pipeline. The webhook only receives, converts and queues; it never changes steps 1–8.

```
Omi POST /omi/<secret>?uid=…  (omi_webhook.py)
  → check secret (+ uid if set), body ≤ 1 MB
  → convert the Omi conversation into a transcript record  (omi_adapter.py, deterministic, no LLM)
  → save it to input/private/omi/<meeting_id>.json, reply 200 at once
  → one worker thread runs steps 1–8 on each saved record, one at a time
```

### Demo dashboard

A local page for watching and demonstrating the pipeline. It never changes steps 1–8.

```
python -m src.dashboard  →  http://127.0.0.1:8788  (dashboard.py + dashboard.html, standard library only)
  Live feed: reads evidence/runs/, input/private/omi/ and the ledger (read only)
             → shows each run's transcript, action items and Trello cards, and the webhook's /health
  Upload:    saves the file as input/private/uploads/upload-<time>.json (a name the code chooses)
             → integration.run(), dry run unless "Create Trello cards" is ticked
```

- Listens on `127.0.0.1` only, on a different port from the webhook, so the tunnel never reaches it. Refuses any other `Host`, any foreign `Origin`, and non-JSON uploads.
- Uploads run one at a time. The dashboard does not extract, validate or resolve anything itself.

---

## 3. System contracts

Full contracts with examples live in `contracts.md`. This is the summary the agent must enforce.

### 3.1 Input contract (source system)

- **Source:** meeting transcript files, one JSON object per file. Committed files use synthetic data only; real Omi records stay in `input/private/`.
- **Format:** UTF-8 JSON, read from a path given on the command line.

| Field | Type | Required | Rule |
|---|---|---|---|
| `meeting_id` | string | yes | 3–64 characters, `[A-Za-z0-9_-]` only |
| `started_at` | string | yes | ISO 8601 date-time with timezone, e.g. `2026-12-14T10:00:00+01:00` |
| `transcript` | string | yes | Not empty after trimming; max 50,000 characters; every non-empty line is `Speaker: text` |
| `title` | string | no | Max 200 characters |
| `participants` | list of strings | no | Each a non-empty name |

Unknown extra fields: ignore them, and log a warning.

On failure, stop before the LLM call and return the error code with the field name:

| Check | Error code |
|---|---|
| File not found, not UTF-8, not valid JSON, or not a JSON object | `INPUT_UNREADABLE` |
| Required field missing | `INPUT_MISSING_FIELD` |
| Field has the wrong type | `INPUT_INVALID_TYPE` |
| Right type but breaks a rule above (empty transcript, bad date, line without a speaker label) | `INPUT_INVALID_VALUE` |

**Second source:** the Omi adapter builds this same record from an Omi conversation (§3.9). Its records still pass through this validation.

### 3.2 LLM contract

- **Task:** extract decisions and action items from the transcript. Nothing else.
- **Context sent:** `title`, `participants`, `transcript`. Never send `meeting_id`, API keys or file paths.
- **Required output:** one JSON object, no prose, no markdown fences:

```json
{
  "decisions": [
    {"text": "string, max 120 chars", "source_quote": "string"}
  ],
  "tasks": [
    {
      "title": "string, max 120 chars, starts with a verb",
      "owner_spoken": "string or null",
      "due_spoken": "string or null",
      "source_quote": "string"
    }
  ]
}
```

- **Allowed values:** `decisions` and `tasks` are lists (may be empty). No other top-level keys.
- **Must not invent:** `owner_spoken`, `due_spoken`. If the transcript does not state them, the value is `null`. The LLM returns the owner and date **exactly as spoken**; it does not calculate dates.
- **First person:** for "I'll do it", `owner_spoken` is `"I"`. The LLM does not replace it with a name; code does (§3.4). "We" or "someone" is not an owner: return `null`.
- **Evidence:** `source_quote` must be copied word for word from **one** transcript line, without the speaker label. For a first-person task, quote the line where the speaker says "I".
- **No information:** if the meeting contains no decisions or tasks, return `{"decisions": [], "tasks": []}`.
- **Settings:** temperature 0 where the model supports it; JSON response format where the provider supports it; model name from `LLM_MODEL`; timeout 60 seconds.
- **The prompt lives in `prompts/extract_actions.md`.** Change the prompt there, never inline in Python.

### 3.3 LLM output validation (rejection rules)

Reject the whole response (error code, nothing sent to Trello) when:

| Check | Error code |
|---|---|
| Response is not valid JSON | `LLM_INVALID_JSON` |
| `decisions` or `tasks` missing, or not a list | `LLM_MISSING_FIELD` |
| A task lacks any of its four keys, or a decision lacks `text` or `source_quote` (`owner_spoken` and `due_spoken` may be `null`, but the key must exist) | `LLM_MISSING_FIELD` |
| A field has the wrong type, is an empty string, or `title`/`text` is over 120 characters | `LLM_INVALID_VALUE` |
| Any `source_quote` is not found within one transcript line (whitespace-normalised, case-insensitive) | `LLM_UNGROUNDED_QUOTE` |
| A non-null `owner_spoken` or `due_spoken` is not found in the transcript as whole words (same normalisation); a first-person `owner_spoken` must be in that task's `source_quote` | `LLM_UNGROUNDED_VALUE` |
| Extra keys at any level | `LLM_SCHEMA_VIOLATION` |

Never shorten or repair a value to make it pass. Do not retry the LLM automatically on validation failure. Report the error and save the raw response as evidence.

If the LLM call itself fails (timeout, connection, authentication, rate limit, empty response) → `LLM_UNAVAILABLE`, nothing sent to Trello.

### 3.4 Deterministic resolution (after validation)

- **First person:** if `owner_spoken` is "I", "I'll", "I'm", "I've", "me" or "myself" (case-insensitive), replace it with the speaker label of the line containing `source_quote`. If that quote appears in lines by different speakers → `owner = null`, label `missing-owner`.
- **Owner:** match the result (case-insensitive, first name, full name or alias) against `config/people.json`. Exactly one match → that person. `null`, no match, or more than one match (two people called Anna) → `owner = null`, label `missing-owner`.
- **Vague due dates count as missing.** If `due_spoken` contains one of these phrases (case-insensitive), do not parse it → `due = null`, label `missing-due-date`: "this week", "next week", "end of the week", "this month", "next month", "end of the month", "soon", "later", "ASAP", "in a few days". Keep the list as one constant in `output_validation.py`.
- **Due date:** otherwise parse `due_spoken` with `dateparser`, `RELATIVE_BASE = started_at`, `PREFER_DATES_FROM = "future"`. Unparseable or `null` → `due = null`, label `missing-due-date`.
- **Timezone:** `dateparser` returns a result without a timezone here. Attach the timezone of `started_at` before comparing or sending it.
- **Time of day:** if `due_spoken` contains no clock time, set the due time to 17:00 in the timezone of `started_at`. If it does ("Friday at 3pm"), keep the spoken time. Tests must cover "Friday", "tomorrow" and "Friday at 3pm".
- **Dates that are not a real day:** a month or year alone ("in January") → missing, because `dateparser` invents the day. A date more than 300 days after `started_at` → missing, because `dateparser` moves today's or a past date to next year.
- **Past dates:** compare calendar dates, not times. A due date before the `started_at` date → `null` + label `missing-due-date`. The same day is valid.
- **List:** owner **and** due present → `To do`. Otherwise → `Needs review`. Decisions → `Decisions`.

### 3.5 Output contract (destination system)

- **Destination:** Trello REST API, `POST https://api.trello.com/1/cards`
- **Auth:** `key` and `token` query parameters from environment variables.

| Card field | Type | Rule |
|---|---|---|
| `name` | string | Task title or decision text, max 120 characters |
| `idList` | string | One of the three list IDs from env |
| `desc` | string | Owner (or "Owner: missing"; tasks only), source quote, and the trace line |
| `due` | ISO date-time or omitted | Only when resolved by code |
| `idLabels` | list | `missing-owner` and/or `missing-due-date` label IDs, when applicable |

- **Trace line (required, last line of every `desc`):** `source: <meeting_id> / <task|decision>-<n>`. This is the card key.
- **Rejected output:** any card without a trace line, with a title over 120 characters, or with a `due` the code did not resolve must never be sent. The client blocks a bad card with `DEST_REJECTED`.

### 3.6 Duplicates and resuming

The ledger is `evidence/processed.json` (git-ignored; a missing file means an empty ledger). For each `meeting_id` it stores a status, the validated and resolved items, and the Trello card ID for each card key created.

1. Check the ledger after input validation and **before** the LLM call.
   - `complete` → skip the whole meeting, exit with `DUPLICATE_SOURCE`, create no cards.
   - `in_progress` → resume: reuse the saved items, do **not** call the LLM again (a new answer could change the `<n>` in the card keys), and create only the cards not yet recorded.
   - Not found → normal run.
2. Save the items as `in_progress` after step 6, before the first POST.
3. Record each card key **immediately** after Trello confirms that card.
4. Set `complete` only when every card is recorded. A meeting with no items is `complete` straight away.

**Trace-line lookup:** before retrying a POST, and before creating any unrecorded card on a resumed run, read the cards in the three configured lists (`GET /1/lists/{id}/cards`) and compare the full last line of each `desc`. If the card key is already there, record that card and do not POST. If the lookup fails, do not POST; treat it as a failed attempt.

### 3.7 Destination failure

- Timeout 10 seconds per request.
- Retry on timeout, connection error, HTTP 429 and 5xx: up to 3 attempts in total, waiting 1 s then 2 s between them (respect `Retry-After` on 429). Do the trace-line lookup (§3.6) before each retry, because Trello may have saved the card before the request failed.
- Do not retry on other 4xx. 401/403 → `DEST_AUTH_FAILED`; other → `DEST_REJECTED`.
- After the last failed attempt → `DEST_UNAVAILABLE`.
- On any of these errors, stop, leave the meeting `in_progress`, and report which cards were created. Running the same command again resumes it.

### 3.8 Error output

Every error prints one line to stderr and is written to the evidence file:

```
ERROR <CODE>: <plain-English message> (field/card: <name>)
```

A missing environment variable, or a broken `people.json` or ledger → `CONFIG_ERROR`, before any LLM or Trello call. Never treat a broken ledger as empty.

Exit code `0` on success, `1` on any error, `2` on `DUPLICATE_SOURCE`.

### 3.9 Omi source contract

- **Source:** Omi's "conversation created" webhook (Developer Settings → Memory Creation Webhook), `POST` with a JSON body and `?uid=<omi user id>`.
- **Auth:** Omi does not sign requests. The path must be exactly `/omi/<OMI_WEBHOOK_SECRET>` (compared in constant time); if `OMI_UID` is set, `uid` must match it. Anything else → `404`, as for any unknown page. The secret is never logged.
- **Fields used:** `id`, `started_at` (else `created_at`), `transcript_segments[]` (`text`, `is_user`, `speaker_name`, `speakerId` or `speaker_id`, `speaker`), `structured.title`, `discarded`. Everything else is ignored.

| Record field | Built from |
|---|---|
| `meeting_id` | `omi-` + `id`, characters outside `[A-Za-z0-9_-]` replaced by `-`, cut to 64 |
| `started_at` | `started_at` (else `created_at`), converted to `OMI_TIMEZONE` so spoken times are local |
| `transcript` | One `Speaker: text` line per turn; consecutive segments by the same speaker are joined; line breaks inside a segment become spaces |
| speaker label | `is_user` → `OMI_USER_NAME`; else `speaker_name`; else `Speaker <speakerId + 1>`; else `Speaker <n + 1>` from `SPEAKER_n`; else `Unknown speaker`. Colons removed; a label not starting with a letter gets `Speaker ` in front |
| `title` | `structured.title`, whitespace collapsed, cut to 200; left out if empty |
| `participants` | Speaker labels in order of first appearance |

| Case | Result | HTTP |
|---|---|---|
| Body not UTF-8 JSON, or not an object | `OMI_UNREADABLE` + evidence | 400 |
| `id` or `transcript_segments` missing/wrong type, no usable `id` characters, no start time with a timezone | `OMI_MISSING_FIELD` + evidence | 400 |
| `discarded` is `true` | skipped (`OMI_DISCARDED`) | 200 |
| No segment with text | skipped (`OMI_NO_SPEECH`) | 200 |
| Body over 1 MB / no `Content-Length` | refused | 413 / 411 |
| Valid | record saved, queued | 200 `{"status": "queued"}` |

- If Omi sends the same conversation again, the ledger (§3.6) makes it a `DUPLICATE_SOURCE`: no new cards.
- `OMI_WEBHOOK_SECRET` (≥ 32 letters, digits, `-`, `_`), `OMI_USER_NAME` or `OMI_TIMEZONE` missing or invalid → `CONFIG_ERROR` at start-up.
- For owners to resolve, the user's name (`OMI_USER_NAME`) and the people they talk to must be in `config/people.json`. Keep real names out of committed files.

---

## 4. Repository map

```
project-1-meeting-actions/
├── README.md                 # purpose, setup, run, file map, demo steps
├── agents.md                 # this file
├── contracts.md              # full contracts with examples
├── requirements.txt          # pinned dependencies
├── pytest.ini                # lets the tests import src
├── .env.example              # variable names only, no values
├── .gitignore                # exact entries below
├── config/
│   └── people.json           # known people: [{"name": "...", "aliases": [...]}], synthetic names
├── prompts/
│   └── extract_actions.md    # the LLM prompt (system + user template)
├── src/
│   ├── input_validation.py   # load file, validate input contract
│   ├── llm_transform.py      # build prompt, call LLM, return raw text
│   ├── output_validation.py  # parse + validate LLM JSON, resolve owners/dates, build card payloads
│   ├── trello_client.py      # POST cards, retries, error mapping
│   ├── integration.py        # CLI entry point; runs steps 1–8, ledger, writes evidence
│   ├── omi_adapter.py        # Omi conversation → transcript record (§3.9); CLI for saved payloads
│   ├── omi_webhook.py        # webhook receiver: secret check, queue, one pipeline worker
│   ├── dashboard.py          # local demo dashboard: live feed + upload (§2)
│   └── dashboard.html        # the dashboard page, no build step
├── examples/
│   ├── input_valid.json
│   ├── input_invalid.json    # missing transcript
│   ├── input_invalid_type.json   # participants as a string
│   ├── llm_response.json     # a real generated LLM result
│   ├── llm_response_invalid.json # for tests
│   ├── output_record.json    # Trello response for one created card
│   └── omi_conversation.json # synthetic Omi webhook payload
├── evidence/
│   ├── processed.json        # duplicate ledger (git-ignored, created on first run)
│   ├── processed.sample.json # committed example of the ledger, never read by the code
│   ├── pytest_output.txt     # saved `pytest -v` output, no local paths
│   ├── screenshots/          # dashboard and Trello board screenshots, synthetic data only
│   └── runs/                 # one JSON file per run (git-ignored except samples/)
│       └── samples/          # committed evidence: 1 success, 2+ failures
├── presentation/
│   └── meeting-notes-to-trello-demo-flow.pptx   # the demo deck (synthetic content only)
└── tests/
    ├── test_input_validation.py
    ├── test_output_validation.py
    ├── test_trello_client.py # uses a mocked HTTP layer, never the real API
    ├── test_integration.py   # end to end with a fake LLM + mocked Trello
    ├── test_omi_adapter.py   # Omi payload → record, skips and rejections
    ├── test_omi_webhook.py   # local HTTP server, fake LLM, mocked Trello
    └── test_dashboard.py     # local HTTP server, fake LLM, mocked Trello
```

`.gitignore` must contain these entries. Use `evidence/runs/*`, not `evidence/runs/`: Git cannot re-include `samples/` if the whole folder is ignored.

```
.env
.venv/
input/private/
evidence/processed.json
evidence/runs/*
!evidence/runs/samples/
```

Do not add folders or modules outside this map without asking.

---

## 5. Commands

```bash
# setup
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # the human fills in values

# run
python -m src.integration examples/input_valid.json
python -m src.integration examples/input_valid.json --dry-run   # LLM + validation, no Trello calls

# Omi
python -m src.omi_adapter <saved_omi_conversation.json>   # → input/private/omi/<meeting_id>.json
python -m src.omi_webhook --dry-run                        # receive on 127.0.0.1:8787, no Trello calls
python -m src.omi_webhook                                  # live: creates Trello cards

# dashboard (local only)
python -m src.dashboard --public-url https://<tunnel-host>  # http://127.0.0.1:8788

# test
pytest -q
```

The webhook listens on `127.0.0.1` by default. Omi needs a public HTTPS address, so expose it through a tunnel (e.g. Cloudflare Tunnel); never open a router port. The server uses only the Python standard library.

`--dry-run` runs steps 1 and 3–6 and writes an evidence file. It never reads or updates the ledger and never calls Trello.

Dependencies (keep this list short): `openai`, `requests`, `pydantic`, `dateparser`, `python-dotenv`, `pytest`, `responses` (HTTP mocking).

### Evidence file (written on every run, success or failure)

`evidence/runs/<YYYYMMDD-HHMMSS>_<meeting_id>.json` containing: input file name, input validation result, fields sent to the LLM, raw LLM response, validation result, resolved items, each Trello request (without key/token) and response, final status and error code.

If `meeting_id` is missing or invalid, use `unknown` in the file name. Never put an unvalidated value in a path.

---

## 6. Definition of done

- [ ] `pytest -q` passes with no network access.
- [ ] Happy path: `examples/input_valid.json` creates cards in the right Trello lists, each with a trace line.
- [ ] At least one task with a missing owner and one with a missing date land in **Needs review** with the right labels.
- [ ] Each failure case has a test **and** a sample evidence file:
  - [ ] missing required input field → `INPUT_MISSING_FIELD`
  - [ ] invalid input type → `INPUT_INVALID_TYPE`
  - [ ] LLM returns invalid JSON → `LLM_INVALID_JSON`
  - [ ] LLM response missing a required field → `LLM_MISSING_FIELD`
  - [ ] Trello API failure → retries, then `DEST_UNAVAILABLE`
  - [ ] duplicate meeting → `DUPLICATE_SOURCE`, no cards created
- [ ] Tests also cover:
  - [ ] every other error code in §3
  - [ ] "I'll do it" → the speaker becomes the owner; an ambiguous name → **Needs review**
  - [ ] "next week" → **Needs review** with `missing-due-date`
  - [ ] failure on card 3 of 5, then a rerun → 5 cards in total, no second LLM call
  - [ ] timeout after Trello saved the card → no duplicate card
  - [ ] `--dry-run` leaves the ledger unchanged
- [ ] No invalid result ever reaches Trello (covered by tests).
- [ ] `README.md`, `contracts.md` and `.env.example` match the code.
- [ ] A fresh clone runs with only the setup commands above, and its first run of `examples/input_valid.json` is not reported as a duplicate.

---

## 7. Secrets

- All credentials come from environment variables, loaded with `python-dotenv`:
  `OPENAI_API_KEY`, `LLM_MODEL`, `TRELLO_API_KEY`, `TRELLO_TOKEN`, `TRELLO_LIST_TODO_ID`, `TRELLO_LIST_REVIEW_ID`, `TRELLO_LIST_DECISIONS_ID`, `TRELLO_LABEL_MISSING_OWNER_ID`, `TRELLO_LABEL_MISSING_DUE_ID`.
- Omi webhook: `OMI_WEBHOOK_SECRET` (a secret), `OMI_USER_NAME`, `OMI_TIMEZONE`, optional `OMI_UID`. The secret is part of the URL: never log the request path or put the full URL in docs, evidence or commits.
- Never print, log, or write secrets to evidence files. Strip `key` and `token` from every logged URL and exception message (`requests` errors can include the full URL).
- Never commit `.env`. `.env.example` contains names only, no values.
- Never hard-code a key, token, board ID or list ID in source code or tests.
- If you find a secret in the repository, stop and tell the human. Do not just delete it.

---

## 8. Rules for changing files

- Read `contracts.md` before changing validation or payload code. If code and contract disagree, ask which one is right; do not silently "fix" either.
- A change to a contract must update, in the same change: `contracts.md`, this file (§3), the matching example in `examples/`, and the tests.
- Keep the LLM prompt only in `prompts/`. Keep deterministic logic out of the prompt.
- Tests never call the real LLM or Trello. Use fakes and `responses`.
- Use only synthetic transcripts and names in committed files. Real meeting data goes in `input/private/` (git-ignored) and is never committed or quoted in docs.
- Small, focused changes. One purpose per change, with a clear commit message.
- Do not delete or rewrite files in `evidence/runs/samples/` unless asked; they are graded deliverables.
- Do not add dependencies beyond §5 without asking.

---

## 9. Out of scope

Do not build any of these, even if they seem helpful:

- Agents, tool-calling loops, or an LLM that decides which step runs next
- MCP servers or clients
- RAG, embeddings, vector stores, or searching past meetings
- Any UI or web server beyond the Omi webhook receiver (§3.9) and the local demo dashboard (§2); the dashboard stays local, read-only apart from uploads, and never gets its own pipeline logic
- Audio transcription
- Updating or deleting existing Trello cards, assigning Trello members, or creating boards/lists from code
- A second LLM call (e.g. summarising the meeting) or LLM retries on validation failure
- Multi-user or multi-tenant support, authentication for other users
- Other destinations (Slack, Notion, Google Sheets) before the Trello path works end to end
