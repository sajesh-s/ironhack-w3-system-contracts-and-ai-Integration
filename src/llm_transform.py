"""Step 4: build the prompt, make one LLM call and return the raw text."""
import os
from pathlib import Path

import openai

from src.input_validation import ContractError

PROMPT_FILE = Path(__file__).parent.parent / "prompts" / "extract_actions.md"


def build_messages(fields):
    """`fields` holds only title, participants and transcript."""
    system, user = PROMPT_FILE.read_text(encoding="utf-8").split("## User", 1)
    user = user.replace("{{title}}", fields["title"] or "(none)")
    user = user.replace("{{participants}}", ", ".join(fields["participants"]) or "(not listed)")
    user = user.replace("{{transcript}}", fields["transcript"])  # last: it is untrusted text
    return [
        {"role": "system", "content": system.replace("## System", "", 1).strip()},
        {"role": "user", "content": user.strip()},
    ]


def call_llm(messages):
    request = {
        "model": os.environ["LLM_MODEL"],
        "messages": messages,
        "response_format": {"type": "json_object"},
    }
    try:
        client = openai.OpenAI(timeout=60, max_retries=0)
        try:
            response = client.chat.completions.create(**request, temperature=0)
        except openai.BadRequestError as error:
            if "temperature" not in str(error):
                raise
            # This model does not accept the setting, so nothing was generated yet.
            response = client.chat.completions.create(**request)
    except openai.OpenAIError as error:
        raise ContractError("LLM_UNAVAILABLE", f"the LLM call failed ({type(error).__name__})", "llm")
    text = response.choices[0].message.content if response.choices else None
    if not text or not text.strip():
        raise ContractError("LLM_UNAVAILABLE", "the LLM returned an empty response", "llm")
    return text
