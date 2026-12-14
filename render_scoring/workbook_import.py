"""Copy workbook scores into HubSpot without calling OpenAI."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from render_scoring import RULE_VERSION
from render_scoring.normalize import (
    canonical_fit,
    canonical_persona,
    canonical_priority,
    canonical_seniority,
    canonical_tier,
)
from render_scoring.eligibility import EligibilityInput, sequence_eligibility
from render_scoring.runner import _facts
from render_scoring.scoring import ScoreInput, score_contact

LIVE_CONTACT_PROPERTIES = [
    "lifecyclestage",
    "hs_lead_status",
    "hs_email_optout",
    "hs_email_hard_bounce_reason",
    "hs_email_bad_address",
    "hs_sequences_is_enrolled",
    "current_sequence_status",
    "hs_sales_email_last_replied",
    "had_meeting",
    "proposal_sent",
    "do_not_send_marketing",
    "flags",
    "part_of_a_blacklisted_company",
    "zb_status",
]
LIVE_COMPANY_PROPERTIES = ["blacklisted", "manual_blacklist", "type"]

DEFAULT_WORKBOOK = (
    "RenderMedia_HubSpot_SINGLE_CONTACT_SCORE_DEFINITIVE_RAILWAY_2026-10-07.numbers"
)
IMPORT_VERSION = f"{RULE_VERSION}|workbook-2026-10-07"


@dataclass
class WorkbookContact:
    contact_id: str
    company_id: str | None
    score: int
    explanation: str
    review_queue: str
    company_priority: str
    render_fit: str
    company_tier: str
    persona_fit: str
    seniority: str
    disqualified: bool


def load_workbook(path: Path) -> list[WorkbookContact]:
    from numbers_parser import Document

    document = Document(str(path))
    table = document.sheets[0].tables[0]
    rows: list[WorkbookContact] = []
    for index in range(1, table.num_rows):
        explanation = str(table.cell(index, 8).value or "")
        rows.append(
            WorkbookContact(
                contact_id=_record_id(table.cell(index, 0).value),
                company_id=_record_id(table.cell(index, 4).value),
                score=int(float(table.cell(index, 5).value)),
                explanation=explanation,
                review_queue=str(table.cell(index, 7).value or ""),
                company_priority=canonical_priority(table.cell(index, 9).value) or "",
                render_fit=canonical_fit(table.cell(index, 10).value) or "",
                company_tier=canonical_tier(table.cell(index, 11).value) or "",
                persona_fit=canonical_persona(table.cell(index, 12).value) or "",
                seniority=canonical_seniority(table.cell(index, 13).value) or "",
                disqualified=explanation.startswith("Hard exclusion"),
            )
        )
    return rows


def contact_properties(row: WorkbookContact, scored_at: str) -> dict[str, str]:
    result = score_contact(
        ScoreInput(
            company_priority=row.company_priority,
            render_fit=row.render_fit,
            company_tier=row.company_tier,
            persona_fit=row.persona_fit,
            seniority=row.seniority,
            disqualified=row.disqualified,
            zero_public_procurement=False,
            legacy_hard_zeros=True,
        )
    )
    if result.final_score != row.score:
        raise ValueError(
            f"Contact {row.contact_id} workbook score {row.score} does not match calculated {result.final_score}"
        )
    flags = ["imported_from_workbook"]
    if row.review_queue:
        flags.append(row.review_queue)
    explanation = row.explanation
    if result.explanation:
        explanation = f"{row.explanation} Calculated: {result.explanation}"
    return {
        "render_contact_score": str(result.final_score),
        "render_base_score": str(result.base_score),
        "render_priority": result.priority_band or "",
        "render_gate": result.gate or "",
        "render_persona_fit": row.persona_fit,
        "render_seniority": row.seniority,
        "render_score_explanation": explanation[:60000],
        "render_review_flags": "; ".join(flags)[:60000],
        "render_component_breakdown": ", ".join(
            f"{name}={value}" for name, value in result.components.items()
        ),
        "render_last_scored_at": scored_at,
        "render_rule_version": IMPORT_VERSION,
        "render_classifications_approved": "Yes",
    }


def company_properties(row: WorkbookContact, scored_at: str) -> dict[str, str]:
    commercial = row.company_priority if row.company_priority in {
        "Existing/Former Client",
        "Partner",
        "Public Procurement",
    } else "Standard"
    return {
        "render_company_priority": row.company_priority,
        "render_fit_grade": row.render_fit,
        "render_company_tier": row.company_tier,
        "render_commercial_status": commercial,
        "render_company_explanation": "Imported from the 7 October 2026 scoring workbook.",
        "render_last_classified_at": scored_at,
        "render_classification_version": IMPORT_VERSION,
        "render_classifications_approved": "Yes",
    }


def build_updates(rows: list[WorkbookContact], scored_at: str) -> tuple[list[dict], list[dict], int]:
    contacts = []
    companies: dict[str, dict] = {}
    missing_company = 0
    for row in rows:
        if not row.contact_id:
            continue
        contacts.append({"id": row.contact_id, "properties": contact_properties(row, scored_at)})
        if not row.company_id:
            missing_company += 1
            continue
        companies.setdefault(
            row.company_id,
            {"id": row.company_id, "properties": company_properties(row, scored_at)},
        )
    return contacts, list(companies.values()), missing_company


def apply_eligibility(
    contacts: list[dict],
    rows_by_id: dict[str, WorkbookContact],
    contact_properties_by_id: dict[str, dict],
    company_properties_by_id: dict[str, dict],
    open_deals_by_contact: dict[str, bool],
    reply_days: int,
) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in contacts:
        row = rows_by_id[item["id"]]
        live_contact = contact_properties_by_id.get(item["id"]) or {}
        live_company = company_properties_by_id.get(row.company_id or "") or {}
        deals = [{"properties": {"hs_is_closed": "false"}}] if open_deals_by_contact.get(item["id"]) else []
        facts = _facts(live_contact, live_company, deals, False, reply_days)
        eligibility, _reasons = sequence_eligibility(
            EligibilityInput(
                in_sequence=facts["in_sequence"],
                opted_out=facts["opted_out"],
                hard_bounce=facts["hard_bounce"],
                do_not_contact=facts["do_not_contact"],
                persona_d=row.persona_fit == "D",
                disqualified=facts["disqualified"] or row.disqualified or row.render_fit == "D" or row.company_priority == "D",
                existing_client=facts["existing_client"] or row.company_priority == "Existing/Former Client",
                partner=facts["partner"] or row.company_priority == "Partner",
                active_reply=facts["active_reply"],
                meeting_or_proposal=facts["meeting_or_proposal"],
                open_deal=facts["open_deal"],
                unresolved_entity=row.company_tier == "Unverified",
                association_conflict=False,
                missing_critical=not row.company_id,
                public_procurement=row.company_priority == "Public Procurement",
                gate_approved=True,
            )
        )
        item["properties"]["render_sequence_eligibility"] = eligibility
        counts[eligibility] = counts.get(eligibility, 0) + 1
    return counts


def import_workbook(path: Path, client, read_only: bool, reply_days: int = 90) -> dict:
    rows = load_workbook(path)
    scored_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    contacts, companies, missing_company = build_updates(rows, scored_at)
    summary = {
        "contacts": len(contacts),
        "companies": len(companies),
        "contacts_without_company_id": missing_company,
        "read_only": read_only,
        "openai_calls": 0,
    }
    if read_only:
        summary["write"] = "skipped_read_only"
        print(json.dumps(summary))
        return summary

    contact_ids = [item["id"] for item in contacts]
    company_ids = [item["id"] for item in companies]
    print("reading live eligibility", flush=True)
    live_contacts, contact_errors = client.batch_read("contacts", contact_ids, LIVE_CONTACT_PROPERTIES)
    live_companies, company_errors = client.batch_read("companies", company_ids, LIVE_COMPANY_PROPERTIES)
    deal_ids_by_contact = client.batch_contact_deal_ids(contact_ids)
    unique_deal_ids = sorted({deal_id for ids in deal_ids_by_contact.values() for deal_id in ids})
    live_deals, _deal_errors = client.batch_read("deals", unique_deal_ids, ["hs_is_closed"]) if unique_deal_ids else ({}, [])
    open_deal_ids = {deal_id for deal_id, props in live_deals.items() if props.get("hs_is_closed") == "false"}
    open_deals_by_contact = {
        contact_id: any(deal_id in open_deal_ids for deal_id in deal_ids)
        for contact_id, deal_ids in deal_ids_by_contact.items()
    }
    found_contacts = [item for item in contacts if item["id"] in live_contacts]
    found_companies = [item for item in companies if item["id"] in live_companies]
    summary["eligibility"] = apply_eligibility(
        found_contacts,
        {row.contact_id: row for row in rows if row.contact_id},
        live_contacts,
        live_companies,
        open_deals_by_contact,
        reply_days,
    )
    summary["contacts_missing_in_hubspot"] = len(contact_errors)
    summary["companies_missing_in_hubspot"] = len(company_errors)
    print(json.dumps({key: summary[key] for key in ("eligibility", "contacts_missing_in_hubspot", "companies_missing_in_hubspot")}))
    summary["companies_written"] = client.batch_update_companies(found_companies)
    summary["contacts_written"] = client.batch_update_contacts(found_contacts)
    summary["write"] = "updated"
    print(json.dumps(summary))
    return summary


def _record_id(value) -> str | None:
    if value in (None, ""):
        return None
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, int):
        return str(value)
    text = str(value).strip()
    if text.endswith(".0"):
        text = text[:-2]
    return text or None
