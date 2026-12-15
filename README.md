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

All other codes are in `contracts.md`.
