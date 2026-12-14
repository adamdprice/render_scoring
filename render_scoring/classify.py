"""OpenAI classification. The model proposes labels. It does not score."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any

from render_scoring.prompts import (
    DEFAULT_COMPANY_INSTRUCTION,
    DEFAULT_CONTACT_INSTRUCTION,
    DEFAULT_SYSTEM_PROMPT,
    PromptStore,
)

COMPANY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "sector": {"type": "string"},
        "archetype": {"type": "string"},
        "products_and_technologies": {"type": "string"},
        "evidence_scope": {"type": "string", "enum": ["company", "group", "unclear"]},
        "company_tier": {"type": "string", "enum": ["T1", "T2", "T3", "T4", "T5", "Unverified"]},
        "render_fit": {"type": "string", "enum": ["A", "B", "C", "D"]},
        "company_priority": {
            "type": "string",
            "enum": ["A", "B", "C", "D", "Existing/Former Client", "Public Procurement", "Partner"],
        },
        "commercial_status": {
            "type": "string",
            "enum": ["Standard", "Existing/Former Client", "Partner", "Public Procurement", "Disqualified", "Unknown"],
        },
        "explanation": {"type": "string"},
        "evidence_summary": {"type": "string"},
        "missing_information": {"type": "array", "items": {"type": "string"}},
        "review_flags": {"type": "array", "items": {"type": "string"}},
    },
    "required": [
        "sector",
        "archetype",
        "products_and_technologies",
        "evidence_scope",
        "company_tier",
        "render_fit",
        "company_priority",
        "commercial_status",
        "explanation",
        "evidence_summary",
        "missing_information",
        "review_flags",
    ],
}

CONTACT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "persona_fit": {"type": "string", "enum": ["A", "B", "C", "D"]},
        "seniority": {
            "type": "string",
            "enum": ["Director", "Head", "VP", "C-suite", "Manager", "Executive / Specialist", "Other"],
        },
        "persona_known": {"type": "boolean"},
        "seniority_known": {"type": "boolean"},
        "explanation": {"type": "string"},
        "review_flags": {"type": "array", "items": {"type": "string"}},
    },
    "required": [
        "persona_fit",
        "seniority",
        "persona_known",
        "seniority_known",
        "explanation",
        "review_flags",
    ],
}

# Kept for tests / fallbacks. Live runs prefer PromptStore.active().
SYSTEM_PROMPT = DEFAULT_SYSTEM_PROMPT


@dataclass
class ClassifyResult:
    labels: dict
    prompt_version: str
    usage: dict = field(default_factory=dict)
    model: str = ""


class OpenAIError(RuntimeError):
    pass


def classify(
    api_key: str,
    model: str,
    task: str,
    evidence: str,
    *,
    prompt_store: PromptStore | None = None,
) -> ClassifyResult:
    pack = prompt_store.active() if prompt_store is not None else {
        "system_prompt": SYSTEM_PROMPT,
        "company_instruction": DEFAULT_COMPANY_INSTRUCTION,
        "contact_instruction": DEFAULT_CONTACT_INSTRUCTION,
        "prompt_version": "builtin",
    }
    schema = COMPANY_SCHEMA if task == "company" else CONTACT_SCHEMA
    name = "company_classification" if task == "company" else "contact_classification"
    instruction = (
        pack.get("company_instruction") or DEFAULT_COMPANY_INSTRUCTION
        if task == "company"
        else pack.get("contact_instruction") or DEFAULT_CONTACT_INSTRUCTION
    )
    system_prompt = pack.get("system_prompt") or SYSTEM_PROMPT
    payload = {
        "model": model,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": instruction + "\n\n" + evidence},
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": name, "strict": True, "schema": schema},
        },
    }
    request = urllib.request.Request(
        "https://api.openai.com/v1/chat/completions",
        data=json.dumps(payload).encode(),
        method="POST",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            body = json.loads(response.read().decode())
    except urllib.error.HTTPError as error:
        detail = error.read().decode()[:800]
        raise OpenAIError(f"OpenAI {error.code}: {detail}") from error
    content = body["choices"][0]["message"]["content"]
    usage = body.get("usage") or {}
    return ClassifyResult(
        labels=json.loads(content),
        prompt_version=str(pack.get("prompt_version") or "unknown"),
        usage={
            "prompt_tokens": int(usage.get("prompt_tokens") or 0),
            "completion_tokens": int(usage.get("completion_tokens") or 0),
            "total_tokens": int(usage.get("total_tokens") or 0),
        },
        model=model,
    )
