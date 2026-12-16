# System contracts: Meeting Notes → Trello

The rules below match `agents.md` §3. If one file changes, change the other in the same commit.

## 1. Input contract

**Source system:** meeting transcript files, synthetic data only.
**Format:** one UTF-8 JSON object per file, path given on the command line.

| Field | Type | Required | Rule |
|---|---|---|---|
| `meeting_id` | string | yes | 3–64 characters, `[A-Za-z0-9_-]` only |
| `started_at` | string | yes | ISO 8601 date-time with timezone |
| `transcript` | string | yes | Not empty; max 50,000 characters; every non-empty line is `Speaker: text` |
| `title` | string | no | Max 200 characters |
| `participants` | list of strings | no | Each a non-empty name |

Unknown extra fields are ignored and logged as a warning.

| Rejected when | Error code |
|---|---|
| File cannot be read as a JSON object | `INPUT_UNREADABLE` |
| Required field missing | `INPUT_MISSING_FIELD` |
| Wrong type | `INPUT_INVALID_TYPE` |
| Right type, but breaks a rule above | `INPUT_INVALID_VALUE` |

### Valid example (`examples/input_valid.json`)

```json
{
  "meeting_id": "escalation-2026-12-14",
  "started_at": "2026-12-14T10:00:00+01:00",
  "title": "Northwind Retail escalation call",
  "participants": [
    "Maya",
    "Daniel",
    "Priya"
  ],
  "transcript": "Maya: Northwind Retail is still blocked. Their order exports have failed since the last release.\nMaya: Daniel, can you send them a status update by Wednesday?\nDaniel: Yes, no problem.\nPriya: I'll reproduce the export failure in staging tomorrow.\nMaya: Someone should check whether other customers are affected by Thursday.\nMaya: Priya, please also update the escalation runbook next week.\nPriya: Sure.\nMaya: We've decided to keep the export service on the previous version until the fix is tested."
}
```

| Transcript item | Expected list | Why |
|---|---|---|
| Daniel: status update by Wednesday | To Do | Known owner, due 16 December at 17:00 |
| Priya: "I'll reproduce…" tomorrow | To Do | "I" is the speaker, due 15 December at 17:00 |
| "Someone should check…" by Thursday | Needs Review | Nobody is named: `missing-owner` |
| Priya: runbook "next week" | Needs Review | Vague date: `missing-due-date` |
| Keep the previous version | Decisions | The group agreed it; nobody has to act |

### Invalid example (`examples/input_invalid.json`)

```json
{
  "meeting_id": "escalation-missing-transcript",
  "started_at": "2026-12-14T10:00:00+01:00",
  "title": "Northwind Retail escalation call",
  "participants": [
    "Maya",
    "Daniel",
    "Priya"
  ]
}
```

Result:

```
ERROR INPUT_MISSING_FIELD: required field 'transcript' is missing (field/card: transcript)
```

## 2. LLM contract

**Task:** extract decisions and action items from the transcript. Nothing else.
**Context sent:** `title`, `participants`, `transcript`.
**Output format:** one JSON object with exactly two keys.

| Field | Type | Rule |
|---|---|---|
| `decisions[].text` | string | Max 120 characters |
| `decisions[].source_quote` | string | Word for word from one transcript line, without the speaker label |
| `tasks[].title` | string | Max 120 characters, starts with a verb |
| `tasks[].owner_spoken` | string or null | Exactly as spoken; "I" stays "I" |
| `tasks[].due_spoken` | string or null | Exactly as spoken; never a calculated date |
| `tasks[].source_quote` | string | Same rule as for decisions |

**Must not invent:** owners or due dates. **If the source lacks them:** `null`.
**If there are no items:** `{"decisions": [], "tasks": []}`.

| Rejected when | Error code |
|---|---|
| Not valid JSON | `LLM_INVALID_JSON` |
| Required key missing, or `decisions`/`tasks` is not a list | `LLM_MISSING_FIELD` |
| Wrong type, empty string, or text too long | `LLM_INVALID_VALUE` |
| Quote not found in the transcript | `LLM_UNGROUNDED_QUOTE` |
| Owner or due date not found in the transcript, or "I" not in the task's own quote | `LLM_UNGROUNDED_VALUE` |
| Extra keys | `LLM_SCHEMA_VIOLATION` |
| The call itself fails | `LLM_UNAVAILABLE` |

### Valid example

The result expected for the valid transcript above. It is written by hand; wording can differ in a real run.

```json
{
  "tasks": [
    {
      "title": "Send Northwind a status update",
      "owner_spoken": "Daniel",
      "due_spoken": "by Wednesday",
      "source_quote": "Daniel, can you send them a status update by Wednesday?"
    },
    {
      "title": "Reproduce the export failure in staging",
      "owner_spoken": "I",
      "due_spoken": "tomorrow",
      "source_quote": "I'll reproduce the export failure in staging tomorrow."
    },
    {
      "title": "Check whether other customers are affected",
      "owner_spoken": null,
      "due_spoken": "by Thursday",
      "source_quote": "Someone should check whether other customers are affected by Thursday."
    },
    {
      "title": "Update the escalation runbook",
      "owner_spoken": "Priya",
      "due_spoken": "next week",
      "source_quote": "Priya, please also update the escalation runbook next week."
    }
  ],
  "decisions": [
    {
      "text": "Keep the export service on the previous version until the fix is tested",
      "source_quote": "We've decided to keep the export service on the previous version until the fix is tested."
    }
  ]
}
```

### Rejected example

```json
{
  "decisions": [],
  "tasks": [
    {
      "title": "Send Northwind a status update",
      "due_spoken": "by Wednesday",
      "source_quote": "Daniel, can you send them a status update by Wednesday?"
    }
  ]
}
```

Rejected with `LLM_MISSING_FIELD`: the task has no `owner_spoken` key. An unknown owner must be `null`, not left out. Nothing is sent to Trello.

## 3. Output contract

**Destination system:** Trello.
**Request:** `POST https://api.trello.com/1/cards`, with `key` and `token` from environment variables.

| Field | Type | Required | Rule |
|---|---|---|---|
| `name` | string | yes | Task title or decision text, max 120 characters |
| `idList` | string | yes | To Do, Needs Review or Decisions list ID |
| `desc` | string | yes | Owner (tasks only), source quote, then the trace line last |
| `due` | ISO date-time | no | Only when resolved by code; 17:00 if no time was spoken |
| `idLabels` | list | no | `missing-owner` and/or `missing-due-date` label IDs |

**Traceability:** the last line of `desc` is `source: <meeting_id> / <task|decision>-<n>`.

| Failure | Error code |
|---|---|
| Missing environment variable, or broken `people.json` or ledger | `CONFIG_ERROR` |
| Meeting already processed | `DUPLICATE_SOURCE` |
| 401 or 403 | `DEST_AUTH_FAILED` |
| Other 4xx except 429, or a card that breaks this contract | `DEST_REJECTED` |
| Still failing after 3 attempts | `DEST_UNAVAILABLE` |

### Valid example

```json
{
  "name": "Update the escalation runbook",
  "idList": "<needs-review-list-id>",
  "desc": "Owner: Priya Nair\nQuote: \"Priya, please also update the escalation runbook next week.\"\nsource: escalation-2026-12-14 / task-4",
  "idLabels": [
    "<missing-due-date-label-id>"
  ]
}
```

### Rejected example

```json
{
  "name": "Update the escalation runbook",
  "idList": "<needs-review-list-id>",
  "desc": "Owner: Priya Nair\nQuote: \"Priya, please also update the escalation runbook next week.\"",
  "idLabels": [
    "<missing-due-date-label-id>"
  ]
}
```

Blocked before sending: the trace line is missing, so the card could not be linked to its meeting.

## 4. Omi source contract

**Source system:** Omi's "conversation created" webhook. **Receiver:** `src/omi_webhook.py`, path `/omi/<OMI_WEBHOOK_SECRET>`, optional `?uid=` check against `OMI_UID`.
**Adapter:** `src/omi_adapter.py` turns the conversation into the input record of section 1. The record is then validated exactly like a file.

| Record field | Built from |
|---|---|
| `meeting_id` | `omi-` + Omi `id`; characters outside `[A-Za-z0-9_-]` become `-`; max 64 |
| `started_at` | `started_at` (else `created_at`), converted to `OMI_TIMEZONE` |
| `transcript` | `Speaker: text` per turn; same-speaker segments joined |
| speaker | `is_user` → `OMI_USER_NAME`; else `speaker_name`; else `Speaker <speakerId + 1>` |
| `title` | `structured.title`, max 200 |
| `participants` | Speakers in order of first appearance |

| Case | Result | HTTP |
|---|---|---|
| Wrong path or `uid` | Not found | 404 |
| Body not a UTF-8 JSON object | `OMI_UNREADABLE` | 400 |
| `id`, `transcript_segments` or start time missing or unusable | `OMI_MISSING_FIELD` | 400 |
| `discarded: true` | Skipped, `OMI_DISCARDED` | 200 |
| No spoken text | Skipped, `OMI_NO_SPEECH` | 200 |
| Body over 1 MB | Refused | 413 |
| Valid | Saved to `input/private/omi/`, queued | 200 |

A conversation sent twice is stopped by the ledger as `DUPLICATE_SOURCE`.

### Example (`examples/omi_conversation.json`, synthetic)

With `OMI_USER_NAME=Maya` and `OMI_TIMEZONE=Europe/Berlin`, the payload becomes:

```json
{
  "meeting_id": "omi-conv_7f3a9c21",
  "started_at": "2026-12-14T10:00:00+01:00",
  "participants": ["Maya", "Daniel", "Speaker 3"],
  "transcript": "Maya: Northwind Retail is still blocked. Their order exports have failed since the last release. Daniel, can you send them a status update by Wednesday?\nDaniel: Yes, no problem.\nSpeaker 3: I'll reproduce the export failure in staging tomorrow.",
  "title": "Northwind Retail escalation call"
}
```

"Speaker 3" is not in `config/people.json`, so that task goes to **Needs Review** with `missing-owner`.
