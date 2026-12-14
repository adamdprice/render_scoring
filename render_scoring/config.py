"""Load configuration from the environment, with a local data.env fallback."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def load_local_env() -> None:
    path = Path(__file__).resolve().parents[1] / "data.env"
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        text = line.strip()
        if not text or text.startswith("#") or "=" not in text:
            continue
        key, value = text.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())
    if os.environ.get("chat_api_key") and not os.environ.get("OPENAI_API_KEY"):
        os.environ["OPENAI_API_KEY"] = os.environ["chat_api_key"]
    if os.environ.get("hubspot_api_key") and not os.environ.get("HUBSPOT_ACCESS_TOKEN"):
        os.environ["HUBSPOT_ACCESS_TOKEN"] = os.environ["hubspot_api_key"]
    if os.environ.get("apollo api key") and not os.environ.get("APOLLO_API_KEY"):
        os.environ["APOLLO_API_KEY"] = os.environ["apollo api key"]
    if os.environ.get("apollo_api_key") and not os.environ.get("APOLLO_API_KEY"):
        os.environ["APOLLO_API_KEY"] = os.environ["apollo_api_key"]


@dataclass
class Settings:
    hubspot_token: str
    openai_api_key: str
    openai_model: str
    apollo_api_key: str
    read_only: bool
    cache_path: str
    active_reply_days: int
    fetch_public: bool
    admin_password: str
    prompts_path: str
    history_path: str

    @classmethod
    def from_env(cls) -> "Settings":
        load_local_env()
        read_only = os.environ.get("RENDER_READ_ONLY", "true").strip().lower() in {"1", "true", "yes"}
        fetch_public = os.environ.get("RENDER_FETCH_PUBLIC", "true").strip().lower() in {
            "1",
            "true",
            "yes",
        }
        cache_path = os.environ.get("RENDER_CACHE_PATH", "data/classification_cache.sqlite")
        cache_parent = Path(cache_path).resolve().parent
        return cls(
            hubspot_token=os.environ.get("HUBSPOT_ACCESS_TOKEN", ""),
            openai_api_key=os.environ.get("OPENAI_API_KEY", ""),
            openai_model=os.environ.get("OPENAI_MODEL", "gpt-4.1"),
            apollo_api_key=os.environ.get("APOLLO_API_KEY", ""),
            read_only=read_only,
            cache_path=cache_path,
            active_reply_days=int(os.environ.get("RENDER_ACTIVE_REPLY_DAYS", "90")),
            fetch_public=fetch_public,
            admin_password=os.environ.get("RENDER_ADMIN_PASSWORD", ""),
            prompts_path=os.environ.get("RENDER_PROMPTS_PATH", str(cache_parent / "prompts")),
            history_path=os.environ.get(
                "RENDER_HISTORY_PATH", str(cache_parent / "scoring_history.sqlite")
            ),
        )
