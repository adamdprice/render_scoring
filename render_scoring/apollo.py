"""Apollo organisation enrichment. Used for scale and identity evidence only."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


class ApolloError(RuntimeError):
    pass


class ApolloClient:
    def __init__(self, api_key: str):
        self._api_key = api_key

    def enrich_by_domain(self, domain: str, name: str | None = None) -> dict | None:
        domain = _clean_domain(domain)
        if not domain:
            return None
        query = {"domain": domain}
        if name:
            query["name"] = name
        data = self._request("GET", "/api/v1/organizations/enrich?" + urllib.parse.urlencode(query))
        return _normalise_org(data.get("organization") or {})

    def search_by_name(self, name: str, per_page: int = 3) -> list[dict]:
        name = (name or "").strip()
        if not name:
            return []
        data = self._request(
            "POST",
            "/api/v1/mixed_companies/search",
            {"q_organization_name": name, "per_page": per_page, "page": 1},
        )
        orgs = data.get("organizations") or data.get("accounts") or []
        return [_normalise_org(item) for item in orgs if item]

    def _request(self, method: str, path: str, payload: dict | None = None) -> Any:
        data = None if payload is None else json.dumps(payload).encode()
        request = urllib.request.Request(
            "https://api.apollo.io" + path,
            data=data,
            method=method,
            headers={
                "Content-Type": "application/json",
                "Cache-Control": "no-cache",
                "x-api-key": self._api_key,
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=45) as response:
                raw = response.read().decode()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as error:
            detail = error.read().decode()[:800]
            raise ApolloError(f"Apollo {error.code}: {detail}") from error


def _normalise_org(org: dict) -> dict:
    parent = org.get("owned_by_organization") or org.get("ultimate_parent_organization") or {}
    if isinstance(parent, dict):
        parent_name = parent.get("name") or ""
        parent_employees = parent.get("estimated_num_employees")
        parent_revenue = parent.get("annual_revenue") or parent.get("organization_revenue")
    else:
        parent_name = ""
        parent_employees = None
        parent_revenue = None
    return {
        "apollo_id": org.get("id"),
        "name": org.get("name") or "",
        "domain": org.get("primary_domain") or _clean_domain(org.get("website_url") or ""),
        "website": org.get("website_url") or "",
        "industry": org.get("industry") or "",
        "description": (org.get("short_description") or org.get("seo_description") or "")[:4000],
        "employees": _int_or_none(org.get("estimated_num_employees")),
        "annual_revenue": _float_or_none(org.get("annual_revenue") or org.get("organization_revenue")),
        "revenue_currency": org.get("annual_revenue_printed") or "",
        "country": (org.get("country") or org.get("organization_headquarters_raw_address") or "")[:200],
        "parent_name": parent_name,
        "parent_employees": _int_or_none(parent_employees),
        "parent_revenue": _float_or_none(parent_revenue),
        "matched": bool(org.get("id") or org.get("name")),
    }


def _clean_domain(value: str) -> str:
    text = (value or "").strip().lower()
    text = text.replace("https://", "").replace("http://", "").replace("www.", "")
    return text.split("/")[0].strip()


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
