"""Company identity confidence checks before trusting Apollo / new labels."""

from __future__ import annotations

import re

_LEGAL_SUFFIXES = {
    "inc",
    "incorporated",
    "ltd",
    "limited",
    "llc",
    "llp",
    "plc",
    "corp",
    "corporation",
    "co",
    "company",
    "group",
    "sa",
    "sas",
    "gmbh",
    "ag",
    "bv",
    "nv",
    "pty",
    "pvt",
    "holdings",
}


def clean_domain(value: str | None) -> str:
    text = (value or "").strip().lower()
    text = text.replace("https://", "").replace("http://", "").replace("www.", "")
    return text.split("/")[0].strip()


def name_tokens(value: str | None) -> set[str]:
    text = (value or "").lower()
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    tokens = {part for part in text.split() if part and part not in _LEGAL_SUFFIXES and len(part) > 1}
    return tokens


def names_compatible(hubspot_name: str | None, apollo_name: str | None) -> bool:
    left = name_tokens(hubspot_name)
    right = name_tokens(apollo_name)
    if not left or not right:
        return True
    if left & right:
        return True
    left_join = " ".join(sorted(left))
    right_join = " ".join(sorted(right))
    return left_join in right_join or right_join in left_join


def domains_compatible(hubspot_domain: str | None, apollo_domain: str | None) -> bool:
    left = clean_domain(hubspot_domain)
    right = clean_domain(apollo_domain)
    if not left or not right:
        return True
    if left == right:
        return True
    return left.endswith("." + right) or right.endswith("." + left)


def assess_entity_confidence(
    *,
    hubspot_name: str | None,
    hubspot_domain: str | None,
    apollo_org: dict | None,
) -> dict:
    """Return whether company identity is safe to score as resolved."""
    flags: list[str] = []
    name = (hubspot_name or "").strip()
    domain = clean_domain(hubspot_domain)

    if not name:
        flags.append("blank_company_name")
    if not domain and not name:
        flags.append("missing_company_identity")

    apollo_ok = True
    if apollo_org and apollo_org.get("matched"):
        apollo_name = apollo_org.get("name") or ""
        apollo_domain = apollo_org.get("domain") or ""
        if name and apollo_name and not names_compatible(name, apollo_name):
            flags.append("entity_name_mismatch")
            apollo_ok = False
        if domain and apollo_domain and not domains_compatible(domain, apollo_domain):
            flags.append("entity_domain_mismatch")
            apollo_ok = False

    unresolved = bool(
        {"blank_company_name", "missing_company_identity", "entity_name_mismatch", "entity_domain_mismatch"}
        & set(flags)
    )
    return {
        "ok": not unresolved,
        "unresolved_entity": unresolved,
        "apollo_ok": apollo_ok,
        "review_flags": flags,
    }
