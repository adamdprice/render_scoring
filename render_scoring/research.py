"""Company research: HubSpot + Apollo + public pages. OpenAI still only classifies."""

from __future__ import annotations

import re
import urllib.error
import urllib.request
from html.parser import HTMLParser
from typing import Any

from render_scoring.apollo import ApolloClient, ApolloError
from render_scoring.entity import assess_entity_confidence
from render_scoring.industry import assign_target_industry
from render_scoring.scoring import tier_from_scale


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self._chunks: list[str] = []
        self._skip = False

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript"}:
            self._skip = True

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript"}:
            self._skip = False

    def handle_data(self, data):
        if not self._skip:
            text = data.strip()
            if text:
                self._chunks.append(text)

    def text(self) -> str:
        return " ".join(self._chunks)


def fetch_public_text(url: str, limit: int = 6000) -> dict:
    """Fetch a public page and return plain text. Failures are recorded, not raised."""
    cleaned = (url or "").strip()
    if cleaned and not cleaned.startswith(("http://", "https://")):
        cleaned = "https://" + cleaned
    if not cleaned:
        return {"url": "", "text": "", "status": "missing_url"}
    request = urllib.request.Request(
        cleaned,
        method="GET",
        headers={"User-Agent": "RenderScoringResearch/1.0 (+https://thegrowtharchitect.co.uk)"},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            raw = response.read(250_000)
            charset = response.headers.get_content_charset() or "utf-8"
            html = raw.decode(charset, errors="ignore")
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ValueError) as error:
        return {"url": cleaned, "text": "", "status": f"fetch_failed:{error.__class__.__name__}"}
    parser = _TextExtractor()
    try:
        parser.feed(html)
    except Exception:  # noqa: BLE001 — malformed HTML still yields partial text
        text = re.sub(r"<[^>]+>", " ", html)
        return {"url": cleaned, "text": " ".join(text.split())[:limit], "status": "ok_partial"}
    return {"url": cleaned, "text": parser.text()[:limit], "status": "ok"}


def research_company(
    company_props: dict,
    facts: dict,
    apollo: ApolloClient | None,
    *,
    fetch_public: bool = True,
) -> dict[str, Any]:
    """Build the evidence package used for company classification."""
    name = company_props.get("name") or ""
    domain = company_props.get("domain") or ""
    website = company_props.get("website") or ""
    industry = company_props.get("industry") or ""
    description = (company_props.get("description") or "")[:4000]
    about_us = (company_props.get("about_us") or "")[:2000]
    employees = facts.get("employees")
    revenue = facts.get("annual_revenue")
    review_flags: list[str] = []
    sources: list[str] = ["hubspot"]

    apollo_org: dict | None = None
    if apollo is not None:
        try:
            if domain:
                apollo_org = apollo.enrich_by_domain(domain, name or None)
            if not apollo_org or not apollo_org.get("matched"):
                matches = apollo.search_by_name(name) if name else []
                apollo_org = matches[0] if matches else None
                if apollo_org:
                    review_flags.append("apollo_matched_by_name")
            if apollo_org and apollo_org.get("matched"):
                sources.append("apollo")
            else:
                review_flags.append("apollo_no_match")
                apollo_org = None
        except ApolloError as error:
            review_flags.append(f"apollo_error:{error}")
            apollo_org = None

    entity = assess_entity_confidence(
        hubspot_name=name,
        hubspot_domain=domain,
        apollo_org=apollo_org,
    )
    review_flags.extend(entity["review_flags"])
    if apollo_org and not entity["apollo_ok"]:
        # Do not trust scale or description from a mismatched Apollo organisation.
        review_flags.append("apollo_match_rejected")
        if "apollo" in sources:
            sources.remove("apollo")
        apollo_org = None

    if apollo_org:
        industry = apollo_org.get("industry") or industry
        if apollo_org.get("description"):
            description = apollo_org["description"]
        if apollo_org.get("domain") and not domain:
            domain = apollo_org["domain"]
        if apollo_org.get("website") and not website:
            website = apollo_org["website"]

    public_pages: list[dict] = []
    needs_public = fetch_public and (
        not description
        or not about_us
        or apollo_org is None
        or "apollo_no_match" in review_flags
        or employees is None
        or entity["unresolved_entity"]
    )
    if needs_public and (website or domain):
        target = website or f"https://{domain}"
        home = fetch_public_text(target)
        public_pages.append(home)
        if home.get("status", "").startswith("ok"):
            sources.append("public_web")
            about = fetch_public_text(_about_url(target))
            if about.get("text"):
                public_pages.append(about)
        else:
            review_flags.append("public_fetch_failed")

    public_text = " ".join(page.get("text") or "" for page in public_pages)[:8000]

    scale = _choose_scale(employees, revenue, apollo_org, review_flags)
    tier = tier_from_scale(scale["employees"], scale["annual_revenue"]) or "Unverified"
    if scale["employees"] and not scale["annual_revenue"] and tier == "T5":
        review_flags.append("t5_from_employees_only")
    if scale["source"] == "parent":
        review_flags.append("tier_from_parent_group_scale")
    elif scale["source"] == "apollo":
        review_flags.append("tier_from_apollo_scale")
    elif scale["source"] == "hubspot" and tier != "Unverified":
        review_flags.append("tier_from_crm_scale")

    blob = " ".join(
        part
        for part in (
            name,
            industry,
            description,
            about_us,
            public_text,
            (apollo_org or {}).get("description") or "",
        )
        if part
    )
    target_industry = assign_target_industry(industry, blob)

    evidence = {
        "name": name,
        "domain": domain,
        "website": website,
        "industry": industry,
        "country": company_props.get("country") or (apollo_org or {}).get("country") or "",
        "description": description,
        "about_us": about_us,
        "public_page_text": public_text[:4000],
        "employees": scale["employees"],
        "annual_revenue": scale["annual_revenue"],
        "scale_source": scale["source"],
        "parent_name": scale.get("parent_name") or "",
        "apollo": {
            "matched": bool(apollo_org),
            "apollo_id": (apollo_org or {}).get("apollo_id"),
            "name": (apollo_org or {}).get("name") or "",
            "domain": (apollo_org or {}).get("domain") or "",
            "employees": (apollo_org or {}).get("employees"),
            "annual_revenue": (apollo_org or {}).get("annual_revenue"),
            "parent_name": (apollo_org or {}).get("parent_name") or "",
        },
        "sources": sources,
        "revenue_note": "Revenue compared with GBP thresholds. Confirm currency when Apollo or CRM currency is unknown.",
        "crm_type": company_props.get("type") or "",
        "blacklisted": company_props.get("blacklisted") == "Yes" or company_props.get("manual_blacklist") == "Yes",
        "authoritative_client": bool(facts.get("existing_client")),
        "entity_confidence": "ok" if entity["ok"] else "unresolved",
        "policy": {
            "parent_scale": "Use parent group employees/revenue for a subsidiary, site, or division.",
            "t5_without_revenue": "Employee count alone may establish T5.",
            "entity_match": "Reject Apollo matches when HubSpot name or domain clearly disagrees.",
        },
    }
    if entity["unresolved_entity"]:
        tier = "Unverified"
        review_flags.append("entity_qa_hold")
    summary_parts = [
        f"sources={','.join(sources)}",
        f"scale_source={scale['source']}",
        f"employees={scale['employees']}",
        f"revenue={scale['annual_revenue']}",
        f"tier={tier}",
        f"target_industry={target_industry or 'unassigned'}",
        f"entity_confidence={evidence['entity_confidence']}",
    ]
    if scale.get("parent_name"):
        summary_parts.append(f"parent={scale['parent_name']}")
    if apollo_org and apollo_org.get("apollo_id"):
        summary_parts.append(f"apollo_id={apollo_org['apollo_id']}")
    for page in public_pages:
        if page.get("url"):
            summary_parts.append(f"url={page['url']} ({page.get('status')})")

    return {
        "evidence": evidence,
        "employees": scale["employees"],
        "annual_revenue": scale["annual_revenue"],
        "company_tier": tier,
        "target_industry": target_industry,
        "review_flags": list(dict.fromkeys(review_flags)),
        "evidence_summary": "; ".join(summary_parts)[:60000],
        "public_pages": public_pages,
        "apollo_org": apollo_org,
        "unresolved_entity": entity["unresolved_entity"],
    }


def _choose_scale(employees, revenue, apollo_org: dict | None, review_flags: list[str]) -> dict:
    if apollo_org:
        parent_name = apollo_org.get("parent_name") or ""
        parent_employees = apollo_org.get("parent_employees")
        parent_revenue = apollo_org.get("parent_revenue")
        # Mark 2026-10-22: subsidiary, site, or division uses the parent group size.
        if parent_name and (parent_employees or parent_revenue):
            return {
                "employees": parent_employees,
                "annual_revenue": parent_revenue,
                "source": "parent",
                "parent_name": parent_name,
            }
        if apollo_org.get("employees") or apollo_org.get("annual_revenue"):
            return {
                "employees": apollo_org.get("employees") or employees,
                "annual_revenue": apollo_org.get("annual_revenue") or revenue,
                "source": "apollo",
                "parent_name": parent_name,
            }
        if parent_name and not (parent_employees or parent_revenue):
            review_flags.append("parent_known_without_scale")
    if employees or revenue:
        return {
            "employees": employees,
            "annual_revenue": revenue,
            "source": "hubspot",
            "parent_name": (apollo_org or {}).get("parent_name") or "",
        }
    return {"employees": None, "annual_revenue": None, "source": "none", "parent_name": ""}


def _about_url(url: str) -> str:
    base = url.rstrip("/")
    if base.endswith("/about") or base.endswith("/about-us"):
        return base
    return base + "/about"
