"""Password-protected admin for prompt packs, scoring history, and token usage."""

from __future__ import annotations

import json
import os
import secrets
from pathlib import Path
from typing import Optional
from urllib.parse import quote

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from render_scoring.cache import ClassificationCache
from render_scoring.config import Settings
from render_scoring.history import ScoringHistory
from render_scoring.hubspot import HubSpotClient
from render_scoring.prompts import PromptStore
from render_scoring.runner import assess_contact, run_queue

security = HTTPBasic()
app = FastAPI(title="Render scoring admin")


def _settings() -> Settings:
    return Settings.from_env()


def _auth(credentials: HTTPBasicCredentials = Depends(security)) -> str:
    settings = _settings()
    expected = settings.admin_password or os.environ.get("RENDER_ADMIN_PASSWORD", "")
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="Set RENDER_ADMIN_PASSWORD before using the admin UI.",
        )
    user_ok = secrets.compare_digest(credentials.username, "admin")
    pass_ok = secrets.compare_digest(credentials.password, expected)
    if not (user_ok and pass_ok):
        raise HTTPException(
            status_code=401,
            detail="Unauthorized",
            headers={"WWW-Authenticate": "Basic"},
        )
    return credentials.username


def _page(title: str, body: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{title}</title>
<style>
  body {{ font-family: Georgia, serif; margin: 0; background: #f6f4ef; color: #1a1a1a; }}
  header, main {{ max-width: 980px; margin: 0 auto; padding: 20px; }}
  header {{ display: flex; gap: 16px; flex-wrap: wrap; align-items: baseline; border-bottom: 1px solid #d9d9d9; }}
  a {{ color: #0b3d2e; }}
  .card {{ background: #fff; border: 1px solid #d9d9d9; padding: 16px; margin: 16px 0; }}
  table {{ width: 100%; border-collapse: collapse; font-family: system-ui, sans-serif; font-size: 14px; }}
  th, td {{ border: 1px solid #d9d9d9; padding: 8px; text-align: left; vertical-align: top; }}
  th {{ background: #f0eee8; }}
  textarea, input[type=text], input[type=file] {{ width: 100%; box-sizing: border-box; }}
  textarea {{ min-height: 280px; font-family: ui-monospace, monospace; font-size: 13px; }}
  .muted {{ color: #5c5c5c; }}
  .row {{ display: flex; gap: 12px; flex-wrap: wrap; }}
  button, .btn {{ background: #0b3d2e; color: #fff; border: 0; padding: 8px 12px; cursor: pointer; text-decoration: none; display: inline-block; }}
  pre {{ white-space: pre-wrap; word-break: break-word; background: #fcfcfa; padding: 12px; border: 1px solid #d9d9d9; }}
</style>
</head>
<body>
<header>
  <strong>Render scoring admin</strong>
  <a href="/">Home</a>
  <a href="/prompts">Prompts</a>
  <a href="/history">Scoring history</a>
  <a href="/usage">Token usage</a>
</header>
<main>
{body}
</main>
</body>
</html>"""


@app.get("/", response_class=HTMLResponse)
def home(_: str = Depends(_auth)):
    settings = _settings()
    store = PromptStore(settings.prompts_path)
    active = store.active()
    history = ScoringHistory(settings.history_path)
    usage = history.usage_summary(30)
    body = f"""
    <h1>Admin</h1>
    <p class="muted">Score maths stay in code. This UI manages the classification prompt document, run history, and token usage.</p>
    <div class="row">
      <div class="card" style="flex:1"><h3>Active prompt</h3><p>{_esc(active.get('prompt_version'))}</p><p class="muted">{_esc(active.get('notes') or '')}</p></div>
      <div class="card" style="flex:1"><h3>Tokens (30 days)</h3><p>{usage['total_tokens']:,} total</p><p class="muted">{usage['calls']} calls · {usage['cache_hits']} cache hits</p></div>
      <div class="card" style="flex:1"><h3>Mode</h3><p>read_only={settings.read_only}</p><p class="muted">Apollo={'yes' if settings.apollo_api_key else 'no'}</p></div>
    </div>
    <div class="card">
      <h3>Score one contact (uses current settings / read_only flag)</h3>
      <form method="post" action="/score-one">
        <input type="text" name="contact_id" placeholder="HubSpot contact ID" required />
        <p><button type="submit">Run</button></p>
      </form>
    </div>
    """
    return _page("Render scoring admin", body)


@app.get("/prompts", response_class=HTMLResponse)
def prompts_page(_: str = Depends(_auth)):
    settings = _settings()
    store = PromptStore(settings.prompts_path)
    active = store.active()
    versions = store.list_versions()
    rows = "".join(
        f"<tr><td>{_esc(v['prompt_version'])}</td><td>{_esc(v['created_at'])}</td>"
        f"<td>{_esc(v['notes'])}</td><td>{'active' if v['active'] else ''}</td>"
        f"<td><a href='/prompts/export?file={quote(v['file'])}'>Export</a> · "
        f"<a href='/prompts/activate?file={quote(v['file'])}'>Activate</a></td></tr>"
        for v in versions
    )
    body = f"""
    <h1>Prompt documents</h1>
    <div class="card">
      <h3>Active version: {_esc(active.get('prompt_version'))}</h3>
      <p class="muted">{_esc(active.get('notes') or '')}</p>
      <p><a class="btn" href="/prompts/export">Export active</a></p>
      <h4>System prompt</h4>
      <pre>{_esc(active.get('system_prompt') or '')}</pre>
      <h4>Scoring metrics</h4>
      <pre>{_esc(json.dumps(active.get('scoring_config') or {}, indent=2))}</pre>
    </div>
    <div class="card">
      <h3>Import updated prompt</h3>
      <p class="muted">Upload the exported markdown/JSON after editing offline. Creates a new history version. Tick activate to make it live.</p>
      <form method="post" action="/prompts/import" enctype="multipart/form-data">
        <p><input type="file" name="file" required /></p>
        <p><input type="text" name="notes" placeholder="Notes for this version" /></p>
        <p><label><input type="checkbox" name="activate" value="1" /> Activate immediately</label></p>
        <button type="submit">Import</button>
      </form>
    </div>
    <div class="card">
      <h3>Prompt history</h3>
      <table>
        <thead><tr><th>Version</th><th>Created</th><th>Notes</th><th>Status</th><th></th></tr></thead>
        <tbody>{rows or '<tr><td colspan="5">No versions yet</td></tr>'}</tbody>
      </table>
    </div>
    """
    return _page("Prompts", body)


@app.get("/prompts/export")
def export_prompt(file: Optional[str] = None, _: str = Depends(_auth)):
    settings = _settings()
    store = PromptStore(settings.prompts_path)
    pack = store.get_version(file) if file else store.active()
    content = store.export_markdown(pack)
    filename = f"render_prompt_{pack.get('prompt_version', 'active')}.md"
    return Response(
        content,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/prompts/import")
async def import_prompt(
    file: UploadFile = File(...),
    notes: str = Form(""),
    activate: Optional[str] = Form(None),
    _: str = Depends(_auth),
):
    settings = _settings()
    store = PromptStore(settings.prompts_path)
    raw = (await file.read()).decode("utf-8")
    try:
        store.import_pack(raw, notes=notes, activate=bool(activate))
    except (ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail=f"Invalid prompt pack: {exc}") from exc
    return RedirectResponse("/prompts", status_code=303)


@app.get("/prompts/activate")
def activate_prompt(file: str, _: str = Depends(_auth)):
    settings = _settings()
    store = PromptStore(settings.prompts_path)
    store.activate(file)
    return RedirectResponse("/prompts", status_code=303)


@app.get("/history", response_class=HTMLResponse)
def history_page(q: str = "", _: str = Depends(_auth)):
    settings = _settings()
    history = ScoringHistory(settings.history_path)
    rows = history.search_runs(query=q, limit=100)
    table = "".join(
        f"<tr><td><a href='/history/{row['id']}'>{row['id']}</a></td>"
        f"<td>{_esc(row['created_at'])}</td>"
        f"<td>{_esc(row['contact_name'])}<br><span class='muted'>{_esc(row['contact_id'])}</span></td>"
        f"<td>{_esc(row['company_name'])}</td>"
        f"<td>{_esc(row['final_score'])} {_esc(row['priority_band'])}</td>"
        f"<td>{_esc(row['eligibility'])}</td>"
        f"<td>{_esc(row['prompt_version'])}</td></tr>"
        for row in rows
    )
    body = f"""
    <h1>Scoring history</h1>
    <div class="card">
      <form method="get" action="/history">
        <input type="text" name="q" value="{_esc(q)}" placeholder="Search contact, company, title, ID" />
        <p><button type="submit">Search</button></p>
      </form>
    </div>
    <div class="card">
      <table>
        <thead><tr><th>ID</th><th>When</th><th>Contact</th><th>Company</th><th>Score</th><th>Eligibility</th><th>Prompt</th></tr></thead>
        <tbody>{table or '<tr><td colspan="7">No runs yet</td></tr>'}</tbody>
      </table>
    </div>
    """
    return _page("Scoring history", body)


@app.get("/history/{run_id}", response_class=HTMLResponse)
def history_detail(run_id: int, _: str = Depends(_auth)):
    settings = _settings()
    history = ScoringHistory(settings.history_path)
    row = history.get_run(run_id)
    if not row:
        raise HTTPException(404, "Run not found")
    body = f"""
    <h1>Run {run_id}</h1>
    <div class="card">
      <p><strong>{_esc(row['contact_name'])}</strong> · {_esc(row['jobtitle'])}</p>
      <p class="muted">{_esc(row['company_name'])} · contact {_esc(row['contact_id'])} · company {_esc(row['company_id'])}</p>
      <p>Score {_esc(row['final_score'])} ({_esc(row['priority_band'])}) · base {_esc(row['base_score'])} · gate {_esc(row['gate'])}</p>
      <p>Eligibility {_esc(row['eligibility'])} — {_esc(row['eligibility_reason'])}</p>
      <p>Prompt {_esc(row['prompt_version'])} · rules {_esc(row['rule_version'])}</p>
      <p>Flags: {_esc(row['review_flags'])}</p>
    </div>
    <div class="card"><h3>Components</h3><pre>{_esc(row['components_json'])}</pre></div>
    <div class="card"><h3>Labels</h3><pre>{_esc(row['labels_json'])}</pre></div>
    <div class="card"><h3>Inputs</h3><pre>{_esc(row['inputs_json'])}</pre></div>
    <div class="card"><h3>OpenAI calls</h3><pre>{_esc(row['openai_json'])}</pre></div>
    """
    return _page(f"Run {run_id}", body)


@app.get("/usage", response_class=HTMLResponse)
def usage_page(days: int = 30, _: str = Depends(_auth)):
    settings = _settings()
    history = ScoringHistory(settings.history_path)
    summary = history.usage_summary(days)
    by_task = "".join(
        f"<tr><td>{_esc(row['task'])}</td><td>{row['calls']}</td><td>{row['total_tokens']:,}</td><td>{row['cache_hits']}</td></tr>"
        for row in summary["by_task"]
    )
    by_day = "".join(
        f"<tr><td>{_esc(row['day'])}</td><td>{row['calls']}</td><td>{row['total_tokens']:,}</td></tr>"
        for row in summary["by_day"]
    )
    body = f"""
    <h1>Token usage</h1>
    <div class="card">
      <p>Last {days} days: <strong>{summary['total_tokens']:,}</strong> tokens across {summary['calls']} calls ({summary['cache_hits']} cache hits).</p>
      <p class="muted">Prompt {summary['prompt_tokens']:,} · completion {summary['completion_tokens']:,}</p>
    </div>
    <div class="card">
      <h3>By task</h3>
      <table><thead><tr><th>Task</th><th>Calls</th><th>Tokens</th><th>Cache hits</th></tr></thead>
      <tbody>{by_task or '<tr><td colspan="4">None</td></tr>'}</tbody></table>
    </div>
    <div class="card">
      <h3>By day</h3>
      <table><thead><tr><th>Day</th><th>Calls</th><th>Tokens</th></tr></thead>
      <tbody>{by_day or '<tr><td colspan="3">None</td></tr>'}</tbody></table>
    </div>
    """
    return _page("Token usage", body)


@app.post("/score-one", response_class=HTMLResponse)
def score_one(contact_id: str = Form(...), _: str = Depends(_auth)):
    settings = _settings()
    if not settings.hubspot_token:
        raise HTTPException(500, "HUBSPOT_ACCESS_TOKEN missing")
    client = HubSpotClient(settings.hubspot_token)
    cache = ClassificationCache(settings.cache_path)
    result = assess_contact(client, settings, cache, contact_id.strip())
    log = result.get("log") or {}
    body = f"""
    <h1>Scored { _esc(contact_id) }</h1>
    <div class="card">
      <pre>{_esc(str(log))}</pre>
      <p><a href="/history?q={quote(contact_id.strip())}">Open in history</a></p>
    </div>
    """
    return _page("Score one", body)


@app.post("/internal/run")
def internal_run(request: Request):
    """Optional cron trigger. Requires header X-Render-Cron-Secret."""
    expected = os.environ.get("RENDER_CRON_SECRET", "")
    provided = request.headers.get("X-Render-Cron-Secret", "")
    if not expected or not secrets.compare_digest(provided, expected):
        raise HTTPException(401, "Unauthorized")
    settings = _settings()
    client = HubSpotClient(settings.hubspot_token)
    cache = ClassificationCache(settings.cache_path)
    processed = run_queue(client, settings, cache)
    return {"processed": processed, "read_only": settings.read_only}


def _esc(value) -> str:
    text = "" if value is None else str(value)
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def create_app() -> FastAPI:
    return app
