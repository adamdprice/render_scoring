"""Command line entry point.

    python -m render_scoring create-properties
    python -m render_scoring score --contact-id 36203
    python -m render_scoring run
    python -m render_scoring admin
    python -m render_scoring import-workbook
"""

from __future__ import annotations

import argparse
import os
import sys

from pathlib import Path

from render_scoring.cache import ClassificationCache
from render_scoring.config import Settings
from render_scoring.hubspot import HubSpotClient
from render_scoring.prompts import PromptStore
from render_scoring.runner import assess_contact, run_queue
from render_scoring.workbook_import import DEFAULT_WORKBOOK, import_workbook


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render Media contact scoring")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("create-properties", help="Create missing Render score properties")
    sub.add_parser("scopes", help="Print the private-app scopes on the current token")
    score = sub.add_parser("score", help="Score one contact")
    score.add_argument("--contact-id", required=True)
    sub.add_parser("run", help="Score every contact whose Render score requested field is Yes")
    admin = sub.add_parser("admin", help="Run the password-protected admin UI")
    admin.add_argument("--host", default="0.0.0.0")
    admin.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8080")))
    workbook = sub.add_parser(
        "import-workbook",
        help="Copy existing workbook scores into HubSpot without calling OpenAI",
    )
    workbook.add_argument("--workbook", default=DEFAULT_WORKBOOK)
    args = parser.parse_args(argv)
    settings = Settings.from_env()
    if args.command == "admin":
        PromptStore(settings.prompts_path)  # seed default pack if missing
        import uvicorn

        uvicorn.run(
            "render_scoring.admin_app:app",
            host=args.host,
            port=args.port,
            reload=False,
        )
        return 0
    if args.command == "import-workbook":
        if settings.read_only:
            print("read_only=true; HubSpot records will not be updated")
        elif not settings.hubspot_token:
            print("HUBSPOT_ACCESS_TOKEN is not set", file=sys.stderr)
            return 1
        client = None if settings.read_only else HubSpotClient(settings.hubspot_token)
        import_workbook(Path(args.workbook), client, settings.read_only, settings.active_reply_days)
        return 0
    if not settings.hubspot_token:
        print("HUBSPOT_ACCESS_TOKEN is not set", file=sys.stderr)
        return 1
    client = HubSpotClient(settings.hubspot_token)
    if args.command == "scopes":
        for scope in client.token_scopes():
            print(scope)
        return 0
    if args.command == "create-properties":
        created = client.create_scoring_properties()
        if created:
            print("created")
            for name in created:
                print(name)
        else:
            print("properties already exist")
        return 0
    if not settings.openai_api_key:
        print("OPENAI_API_KEY is not set", file=sys.stderr)
        return 1
    cache = ClassificationCache(settings.cache_path)
    if settings.read_only:
        print("read_only=true; HubSpot records will not be updated")
    if args.command == "score":
        assess_contact(client, settings, cache, args.contact_id)
        return 0
    processed = run_queue(client, settings, cache)
    print(f"processed={processed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
