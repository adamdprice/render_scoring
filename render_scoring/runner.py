"""Score one contact, or every contact flagged Yes."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from render_scoring import RULE_VERSION
from render_scoring.apollo import ApolloClient
from render_scoring.cache import ClassificationCache, evidence_hash
from render_scoring.classify import classify
from render_scoring.eligibility import (
    EligibilityInput,
    format_eligibility_reasons,
    sequence_eligibility,
)
from render_scoring.history import ScoringHistory
from render_scoring.hubspot import HubSpotClient
from render_scoring.industry import assign_target_industry, product_marketing_is_buyer
from render_scoring.normalize import (
    canonical_fit,
    canonical_persona,
    canonical_priority,
    canonical_seniority,
    canonical_tier,
)
from render_scoring.prompts import PromptStore
from render_scoring.research import research_company
from render_scoring.scoring import ScoreInput, score_contact

ACTIVE_SEQUENCE = {"In Progress", "Paused", "Scheduled"}
CUSTOMER_STATUSES = {"Customer", "Lapsed Customer"}
HARD_BOUNCE_ZB = {"invalid", "spamtrap", "do_not_mail"}


def run_queue(client: HubSpotClient, settings, cache: ClassificationCache) -> int:
    processed = 0
    after = None
    while True:
        page = client.search_score_requests(after)
        for row in page.get("results") or []:
            contact_id = row["id"]
            try:
                assess_contact(client, settings, cache, contact_id)
                processed += 1
            except Exception as error:  # noqa: BLE001 — leave the flag set and continue
                _log({"contact_id": contact_id, "status": "error", "error": str(error)})
        next_after = ((page.get("paging") or {}).get("next") or {}).get("after")
        if not next_after:
            return processed
        after = next_after


def assess_contact(client: HubSpotClient, settings, cache: ClassificationCache, contact_id: str) -> dict:
    prompt_store = PromptStore(settings.prompts_path)
    history = ScoringHistory(settings.history_path)
    active_prompt = prompt_store.active()
    prompt_version = str(active_prompt.get("prompt_version") or "unknown")

    contact = client.get_contact(contact_id)
    contact_props = contact.get("properties") or {}
    company_id, association_conflict = _choose_company(client.contact_companies(contact_id))
    company_props: dict = {}
    if company_id:
        company_props = (client.get_company(company_id).get("properties") or {})
    deals = client.contact_deals(contact_id)

    facts = _facts(contact_props, company_props, deals, association_conflict, settings.active_reply_days)
    openai_calls: list[dict] = []
    company_classification, company_from_model = _company_classification(
        settings, cache, company_id, company_props, facts, prompt_store, prompt_version, openai_calls
    )
    contact_classification, contact_from_model = _contact_classification(
        settings,
        cache,
        contact_id,
        contact_props,
        company_props,
        company_classification,
        prompt_store,
        prompt_version,
        openai_calls,
    )
    result = _combine(
        contact_id,
        company_id,
        contact_props,
        company_props,
        facts,
        company_classification,
        contact_classification,
        company_from_model,
        contact_from_model,
        prompt_version,
    )
    result["log"]["read_only"] = settings.read_only
    result["log"]["prompt_version"] = prompt_version
    result["log"]["openai"] = openai_calls
    _persist_history(
        history,
        settings,
        contact_id,
        company_id,
        contact_props,
        company_props,
        company_from_model,
        result,
        openai_calls,
        prompt_version,
    )
    for call in openai_calls:
        history.record_usage(
            {
                "contact_id": contact_id,
                "company_id": company_id,
                "task": call.get("task"),
                "model": call.get("model"),
                "prompt_tokens": call.get("prompt_tokens"),
                "completion_tokens": call.get("completion_tokens"),
                "total_tokens": call.get("total_tokens"),
                "cache_hit": call.get("cache_hit"),
                "prompt_version": prompt_version,
            }
        )
    _log(result["log"])
    if settings.read_only:
        result["log"]["write"] = "skipped_read_only"
        return result

    if company_id and result["company_properties"]:
        client.update_company(company_id, result["company_properties"])
    if result["contact_properties"]:
        client.update_contact(contact_id, result["contact_properties"])
    result["log"]["write"] = "updated"
    return result


def _combine(
    contact_id,
    company_id,
    contact_props,
    company_props,
    facts,
    company,
    contact,
    company_from_model,
    contact_from_model,
    prompt_version: str = "",
) -> dict:
    priority = company.get("company_priority")
    fit = company.get("render_fit")
    tier = company.get("company_tier")
    persona = contact.get("persona_fit") if contact.get("persona_known", True) else None
    seniority = contact.get("seniority") if contact.get("seniority_known", True) else None
    if facts["existing_client"]:
        priority = "Existing/Former Client"
    elif facts["partner"]:
        priority = "Partner"
    unresolved_entity = (
        bool(facts["unresolved_entity"])
        or bool(company.get("unresolved_entity"))
        or tier == "Unverified"
        or "entity_qa_hold" in (company.get("review_flags") or [])
    )
    scored = score_contact(
        ScoreInput(
            company_priority=priority,
            render_fit=fit,
            company_tier=tier,
            persona_fit=persona,
            seniority=seniority,
            # Blacklist / lead status affect eligibility only — not the fit score.
            disqualified=False,
            unresolved_entity=unresolved_entity,
            zero_public_procurement=False,
        ),
        config=active_prompt.get("scoring_config"),
    )
    # Company approval gates enrolment. Reused approved company labels must not
    # raise gate_not_approved when only the contact persona was newly classified.
    gate_approved = (
        not company_from_model
        and company_props.get("render_classifications_approved") == "Yes"
    )
    public_procurement = priority == "Public Procurement"
    eligibility, eligibility_reasons = sequence_eligibility(
        EligibilityInput(
            in_sequence=facts["in_sequence"],
            opted_out=facts["opted_out"],
            hard_bounce=facts["hard_bounce"],
            do_not_contact=facts["do_not_contact"],
            persona_d=persona == "D",
            disqualified=facts["disqualified"],
            existing_client=facts["existing_client"] or priority == "Existing/Former Client",
            partner=facts["partner"] or priority == "Partner",
            active_reply=facts["active_reply"],
            meeting_or_proposal=facts["meeting_or_proposal"],
            open_deal=facts["open_deal"],
            unresolved_entity=unresolved_entity or facts["association_conflict"],
            association_conflict=facts["association_conflict"],
            missing_critical=not contact_props.get("email") or not company_id or not scored.scored,
            public_procurement=public_procurement,
            gate_approved=gate_approved,
        )
    )
    eligibility_reason = format_eligibility_reasons(eligibility_reasons)
    review_flags = list(scored.review_flags)
    review_flags.extend(company.get("review_flags") or [])
    review_flags.extend(contact.get("review_flags") or [])
    if company.get("evidence_scope") == "unclear":
        review_flags.append("unclear_entity_scope")
    if public_procurement:
        review_flags.append("public_procurement_review")
    if company_from_model and not gate_approved:
        review_flags.append("gate_not_approved")
    review_flags = list(dict.fromkeys(flag for flag in review_flags if flag))

    explanation_parts = [scored.explanation]
    if company.get("explanation"):
        explanation_parts.append(str(company["explanation"]))
    if contact.get("explanation"):
        explanation_parts.append(str(contact["explanation"]))
    explanation = " ".join(part for part in explanation_parts if part)[:60000]
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    version = f"{RULE_VERSION}|{prompt_version or 'unknown'}"
    target_industry = company.get("target_industry") or contact_props.get("render_target_industry")

    contact_properties = {
        "render_score_requested": "No",
        "render_sequence_eligibility": eligibility,
        "render_eligibility_reason": eligibility_reason,
        "render_score_explanation": explanation or "Review required.",
        "render_review_flags": "; ".join(review_flags)[:60000],
        "render_last_scored_at": now,
        "render_rule_version": version,
    }
    if scored.scored:
        contact_properties.update(
            {
                "render_contact_score": str(scored.final_score),
                "render_base_score": str(scored.base_score),
                "render_priority": scored.priority_band,
                "render_gate": scored.gate,
                "render_component_breakdown": _breakdown(scored.components),
            }
        )
    if persona:
        contact_properties["render_persona_fit"] = persona
    if seniority:
        contact_properties["render_seniority"] = seniority
    if target_industry:
        contact_properties["render_target_industry"] = target_industry
    if contact_props.get("render_classifications_approved") != "Yes":
        contact_properties["render_classifications_approved"] = "No"

    company_properties = {}
    if company_from_model:
        company_properties = {
            "render_company_priority": priority or "",
            "render_fit_grade": fit or "",
            "render_company_tier": tier or "",
            "render_commercial_status": company.get("commercial_status") or "Unknown",
            "render_company_explanation": str(company.get("explanation") or "")[:60000],
            "render_review_flags": "; ".join(company.get("review_flags") or [])[:60000],
            "render_evidence_summary": str(company.get("evidence_summary") or "")[:60000],
            "render_last_classified_at": now,
            "render_classification_version": version,
            "render_classifications_approved": "No",
        }
    if target_industry and company_props.get("render_target_industry") != target_industry:
        company_properties["render_target_industry"] = target_industry
    company_properties = {key: value for key, value in company_properties.items() if value != ""}

    previous = {
        "render_contact_score": contact_props.get("render_contact_score"),
        "render_priority": contact_props.get("render_priority"),
        "render_sequence_eligibility": contact_props.get("render_sequence_eligibility"),
    }
    log = {
        "contact_id": contact_id,
        "company_id": company_id,
        "status": "scored" if scored.scored else "review",
        "final_score": scored.final_score,
        "base_score": scored.base_score,
        "gate": scored.gate,
        "priority": scored.priority_band,
        "eligibility": eligibility,
        "eligibility_reasons": eligibility_reasons,
        "eligibility_reason": eligibility_reason,
        "review_flags": review_flags,
        "target_industry": target_industry,
        "rule_version": version,
        "previous": previous,
    }
    return {
        "log": log,
        "contact_properties": contact_properties,
        "company_properties": company_properties,
        "score": scored,
        "eligibility": eligibility,
    }


def _company_classification(
    settings, cache, company_id, props, facts, prompt_store, prompt_version, openai_calls
) -> tuple[dict, bool]:
    stored_priority = canonical_priority(props.get("render_company_priority"))
    stored_fit = canonical_fit(props.get("render_fit_grade"))
    stored_tier = canonical_tier(props.get("render_company_tier"))
    if props.get("render_classifications_approved") == "Yes" and stored_priority and stored_fit and stored_tier:
        target_industry = props.get("render_target_industry") or None
        if not target_industry:
            blob = " ".join(
                part
                for part in (
                    props.get("name") or "",
                    props.get("industry") or "",
                    props.get("description") or "",
                    props.get("about_us") or "",
                    props.get("render_company_explanation") or "",
                    props.get("render_evidence_summary") or "",
                )
                if part
            )
            target_industry = assign_target_industry(props.get("industry"), blob)
        return {
            "company_priority": stored_priority,
            "render_fit": stored_fit,
            "company_tier": stored_tier,
            "commercial_status": props.get("render_commercial_status") or "Standard",
            "explanation": props.get("render_company_explanation") or "",
            "evidence_summary": props.get("render_evidence_summary") or "",
            "target_industry": target_industry,
            "review_flags": [],
            "evidence_scope": "company",
        }, False
    if not company_id:
        return {
            "company_priority": None,
            "render_fit": None,
            "company_tier": "Unverified",
            "commercial_status": "Unknown",
            "explanation": "No associated company.",
            "evidence_summary": "",
            "target_industry": None,
            "review_flags": ["missing_company"],
            "evidence_scope": "unclear",
        }, False

    apollo = ApolloClient(settings.apollo_api_key) if settings.apollo_api_key else None
    researched = research_company(
        props,
        facts,
        apollo,
        fetch_public=settings.fetch_public,
    )
    evidence = researched["evidence"]
    cache_key = f"company:{company_id}:{prompt_version}:{settings.openai_model}:{evidence_hash(evidence)}"
    classified = cache.get(cache_key)
    if classified is None:
        result = classify(
            settings.openai_api_key,
            settings.openai_model,
            "company",
            json.dumps(evidence),
            prompt_store=prompt_store,
        )
        classified = result.labels
        cache.put(cache_key, classified)
        openai_calls.append(
            {
                "task": "company",
                "model": result.model,
                "cache_hit": False,
                **result.usage,
            }
        )
    else:
        openai_calls.append(
            {
                "task": "company",
                "model": settings.openai_model,
                "cache_hit": True,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
            }
        )

    tier = researched["company_tier"] or classified.get("company_tier") or "Unverified"
    classified["company_tier"] = tier
    flags = list(classified.get("review_flags") or [])
    flags.extend(researched.get("review_flags") or [])
    classified["review_flags"] = list(dict.fromkeys(flags))
    classified["evidence_summary"] = researched.get("evidence_summary") or classified.get("evidence_summary") or ""
    classified["target_industry"] = researched.get("target_industry")
    classified["evidence_scope"] = classified.get("evidence_scope") or "company"
    classified["unresolved_entity"] = bool(researched.get("unresolved_entity"))
    if classified["unresolved_entity"]:
        classified["company_tier"] = "Unverified"
        classified["evidence_scope"] = "unclear"

    if facts["existing_client"]:
        classified["commercial_status"] = "Existing/Former Client"
        classified["company_priority"] = "Existing/Former Client"
    elif facts["disqualified"]:
        classified["commercial_status"] = "Disqualified"
    elif facts["partner"]:
        classified["commercial_status"] = "Partner"
        classified["company_priority"] = "Partner"
    elif classified.get("company_priority") == "Public Procurement":
        classified["commercial_status"] = "Public Procurement"
    return classified, True


def _contact_classification(
    settings,
    cache,
    contact_id,
    props,
    company_props,
    company,
    prompt_store,
    prompt_version,
    openai_calls,
) -> tuple[dict, bool]:
    stored_persona = canonical_persona(props.get("render_persona_fit"))
    stored_seniority = canonical_seniority(props.get("render_seniority"))
    if props.get("render_classifications_approved") == "Yes" and stored_persona and stored_seniority:
        return {
            "persona_fit": stored_persona,
            "seniority": stored_seniority,
            "persona_known": True,
            "seniority_known": True,
            "explanation": "",
            "review_flags": [],
        }, False
    evidence = {
        "job_title": props.get("jobtitle") or "",
        "company": company_props.get("name") or props.get("company") or "",
        "sector": company.get("sector") or company_props.get("industry") or "",
        "company_explanation": company.get("explanation") or "",
        "target_industry": company.get("target_industry") or "",
        "policy": {
            "product_marketing": "A title containing Product Marketing is persona A.",
        },
    }
    if not evidence["job_title"]:
        return {
            "persona_fit": None,
            "seniority": None,
            "persona_known": False,
            "seniority_known": False,
            "explanation": "Job title is missing.",
            "review_flags": ["missing_job_title"],
        }, False
    cache_key = f"contact:{contact_id}:{prompt_version}:{settings.openai_model}:{evidence_hash(evidence)}"
    classified = cache.get(cache_key)
    if classified is None:
        result = classify(
            settings.openai_api_key,
            settings.openai_model,
            "contact",
            json.dumps(evidence),
            prompt_store=prompt_store,
        )
        classified = result.labels
        cache.put(cache_key, classified)
        openai_calls.append(
            {
                "task": "contact",
                "model": result.model,
                "cache_hit": False,
                **result.usage,
            }
        )
    else:
        openai_calls.append(
            {
                "task": "contact",
                "model": settings.openai_model,
                "cache_hit": True,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
            }
        )
    if product_marketing_is_buyer(evidence["job_title"]):
        classified["persona_fit"] = "A"
        classified["persona_known"] = True
        flags = list(classified.get("review_flags") or [])
        flags.append("persona_forced_product_marketing_buyer")
        classified["review_flags"] = flags
    return classified, True


def _persist_history(
    history: ScoringHistory,
    settings,
    contact_id,
    company_id,
    contact_props,
    company_props,
    company_from_model,
    result: dict,
    openai_calls: list,
    prompt_version: str,
) -> None:
    log = result.get("log") or {}
    scored = result.get("score")
    first = (contact_props.get("firstname") or "").strip()
    last = (contact_props.get("lastname") or "").strip()
    name = (first + " " + last).strip() or contact_props.get("email") or contact_id
    history.record_run(
        {
            "contact_id": contact_id,
            "company_id": company_id,
            "contact_name": name,
            "company_name": company_props.get("name") or contact_props.get("company") or "",
            "jobtitle": contact_props.get("jobtitle") or "",
            "path": "unclassified_company" if company_from_model else "approved_company",
            "prompt_version": prompt_version,
            "rule_version": log.get("rule_version"),
            "final_score": log.get("final_score"),
            "base_score": log.get("base_score"),
            "gate": log.get("gate"),
            "priority_band": log.get("priority"),
            "eligibility": log.get("eligibility"),
            "eligibility_reason": log.get("eligibility_reason"),
            "target_industry": log.get("target_industry"),
            "review_flags": "; ".join(log.get("review_flags") or []),
            "components": getattr(scored, "components", None) or {},
            "labels": {
                "company_priority": (result.get("company_properties") or {}).get("render_company_priority"),
                "render_fit": (result.get("company_properties") or {}).get("render_fit_grade"),
                "company_tier": (result.get("company_properties") or {}).get("render_company_tier"),
                "persona_fit": (result.get("contact_properties") or {}).get("render_persona_fit"),
                "seniority": (result.get("contact_properties") or {}).get("render_seniority"),
            },
            "inputs": {
                "email": contact_props.get("email"),
                "domain": company_props.get("domain"),
                "employees": company_props.get("numberofemployees"),
                "revenue": company_props.get("annualrevenue"),
                "industry": company_props.get("industry"),
            },
            "openai": openai_calls,
            "read_only": settings.read_only,
            "status": log.get("status"),
        }
    )


def _facts(contact, company, deals, association_conflict, reply_days: int) -> dict:
    flags = set(_split_multi(contact.get("flags")))
    employees = _int_or_none(company.get("numberofemployees"))
    revenue = _float_or_none(company.get("annualrevenue"))
    sequence_status = contact.get("current_sequence_status")
    enrolled = contact.get("hs_sequences_is_enrolled")
    if sequence_status in ACTIVE_SEQUENCE or enrolled == "true":
        in_sequence = True
    elif enrolled == "false":
        in_sequence = False
    else:
        in_sequence = None
    blacklist = company.get("blacklisted") == "Yes" or company.get("manual_blacklist") == "Yes"
    blacklist = blacklist or contact.get("part_of_a_blacklisted_company") == "Yes"
    blacklist = blacklist or "Blacklist" in flags or "Lead Status Disqualified" in flags
    lead_status = contact.get("hs_lead_status") or ""
    disqualified = blacklist or lead_status == "UNQUALIFIED"
    existing_client = lead_status in CUSTOMER_STATUSES or contact.get("lifecyclestage") == "customer"
    return {
        "employees": employees,
        "annual_revenue": revenue,
        "in_sequence": in_sequence,
        "opted_out": contact.get("hs_email_optout") == "true" or bool(contact.get("do_not_send_marketing")),
        "hard_bounce": bool(contact.get("hs_email_hard_bounce_reason"))
        or contact.get("hs_email_bad_address") == "true"
        or (contact.get("zb_status") or "") in HARD_BOUNCE_ZB
        or "Bounced" in flags,
        "do_not_contact": bool(contact.get("do_not_send_marketing")),
        "disqualified": disqualified,
        "existing_client": existing_client,
        "partner": (company.get("type") or "") == "PARTNER",
        "active_reply": _is_recent(contact.get("hs_sales_email_last_replied"), reply_days),
        "meeting_or_proposal": contact.get("had_meeting") == "Yes" or contact.get("proposal_sent") == "Yes",
        "open_deal": any((deal.get("properties") or {}).get("hs_is_closed") == "false" for deal in deals),
        "unresolved_entity": False,
        "association_conflict": association_conflict,
    }


def _choose_company(associations: list[dict]) -> tuple[str | None, bool]:
    if not associations:
        return None, False
    if len(associations) == 1:
        return str(associations[0]["toObjectId"]), False
    primary = []
    for row in associations:
        types = row.get("associationTypes") or []
        if any(item.get("typeId") == 1 or item.get("label") == "Primary" for item in types):
            primary.append(row)
    if len(primary) == 1:
        return str(primary[0]["toObjectId"]), False
    return None, True


def _breakdown(components: dict) -> str:
    return ", ".join(f"{name}={value}" for name, value in components.items())


def _split_multi(value: str | None) -> list[str]:
    if not value:
        return []
    return [part.strip() for part in str(value).split(";") if part.strip()]


def _int_or_none(value) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _float_or_none(value) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _is_recent(value, days: int) -> bool:
    if not value:
        return False
    text = str(value).strip()
    try:
        if text.isdigit():
            moment = datetime.fromtimestamp(int(text) / 1000, tz=timezone.utc)
        else:
            moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return False
    return moment >= datetime.now(timezone.utc) - timedelta(days=days)


def _log(payload: dict) -> None:
    print(json.dumps(payload, default=str), flush=True)
