# Render scoring service

Railway scores HubSpot contacts whose **Render score requested** field is Yes.

For a company that is not already approved, the service:

1. Reads the HubSpot company and contact.
2. Enriches the company from Apollo (organisation enrichment, with name search as fallback).
3. Opens the company website and About page when HubSpot or Apollo evidence is thin.
4. Asks OpenAI only for labels: company priority, fit, tier proposal, persona, and seniority.
5. Calculates the 0–100 score in code from the fixed weights and gates.
6. Writes only Render properties back.

It does not send email, and it does not enrol or unenrol sequences.

## Scoring policy (aligned to 7 Oct SCORE RULES / client review)

- **Priority D / Fit D** do **not** hard-zero the fit score. They fall through the normal gates (usually P3, capped at 59).
- **Public Procurement** is scored with 0 priority points and routed via eligibility / Review — it does **not** hard-zero the fit score.
- **Persona D** still hard-zeros (Oct guide: irrelevant persona exclude).
- **Blacklist / suppression / client / partner** change **eligibility**, not the numeric fit score.
- **Entity QA:** Apollo matches that disagree with the HubSpot company name/domain, or blank company names, are held as **Hold — QA** (tier Unverified) until identity is fixed.
- **Approval gate:** reused companies with `render_classifications_approved = Yes` do not raise `gate_not_approved` just because the contact persona was newly classified.
- **Render eligibility reason** explains why a contact is Eligible / Hold / Review / etc.
- A **subsidiary, site, or division** uses the **parent group** employee count and revenue when Apollo returns them.
- **Employee count alone** may establish **T5** when revenue is missing.
- A title containing **Product Marketing** is persona **A**, including when it also mentions finance, procurement, HR, or training.
- **Render target industry** is set to Aerospace or Manufacturing from the Apollo industry filter (industry labels plus defence, aerospace, space, and aviation keywords).

Approved workbook classifications are reused without calling OpenAI or Apollo.

After deploy, run `python -m render_scoring create-properties` so HubSpot gets `render_eligibility_reason`.

## Environment

Set these in Railway. Do not commit `data.env`.

| Variable | Purpose |
| --- | --- |
| `HUBSPOT_ACCESS_TOKEN` | Private-app token for the EU portal |
| `OPENAI_API_KEY` | Client OpenAI key |
| `OPENAI_MODEL` | Default `gpt-4.1` |
| `APOLLO_API_KEY` | Client Apollo key with Organisation Enrichment and Organisation Search |
| `RENDER_READ_ONLY` | Default `true`. Set `false` only after a pilot |
| `RENDER_FETCH_PUBLIC` | Default `true`. Set `false` to skip public website fetches |
| `RENDER_CACHE_PATH` | Default `data/classification_cache.sqlite`. Mount a Railway volume at `data` |
| `RENDER_ACTIVE_REPLY_DAYS` | Default `90` |

Locally, `data.env` may contain `hubspot_api_key`, `chat_api_key`, and `apollo api key`. Those names are read only when the variables above are absent.

## HubSpot scopes

- `crm.objects.contacts.read` / `write`
- `crm.objects.companies.read` / `write`
- `crm.schemas.contacts.read` / `write`
- `crm.schemas.companies.read` / `write`
- `crm.objects.deals.read`

## Commands

```bash
python -m render_scoring scopes
python -m render_scoring create-properties
python -m render_scoring score --contact-id 36203
python -m render_scoring run
python -m render_scoring admin
python -m render_scoring import-workbook
```

### Admin UI

Password-protected Basic Auth (`admin` / `RENDER_ADMIN_PASSWORD`):

- Export / import / activate / revert the full classification prompt document
- Search per-contact scoring history with breakdowns
- Token usage reporting

Score point weights stay in code (not editable in the UI).

### Railway

- **Admin service** (always on): `python -m render_scoring admin`
- **Cron scorer** (every 15 minutes): `python -m render_scoring run`
- Mount a volume at `data` for prompt history, score history, and cache
- Set `APOLLO_API_KEY`, `RENDER_ADMIN_PASSWORD`, and usually `RENDER_READ_ONLY=false` after pilot

## Move to the client Railway account

1. Create the project from this folder in the client's Railway account.
2. Add the environment variables above with the client's keys.
3. Add a volume mounted at `data` if classifications should be cached between runs.
4. Leave `RENDER_READ_ONLY=true` for the first runs.
5. Set `RENDER_READ_ONLY=false` after the dry-run report is accepted.
