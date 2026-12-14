"""Small HubSpot client. Writes are limited to the Render property allowlist."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from render_scoring.properties import (
    COMPANY_GROUP,
    COMPANY_READ_PROPERTIES,
    COMPANY_WRITE_PROPERTIES,
    CONTACT_GROUP,
    CONTACT_READ_PROPERTIES,
    CONTACT_WRITE_PROPERTIES,
    company_property_definitions,
    contact_property_definitions,
)

API_ROOT = "https://api.hubapi.com"


class HubSpotError(RuntimeError):
    def __init__(self, status: int, body: str, path: str):
        super().__init__(f"HubSpot {status} {path}: {body[:500]}")
        self.status = status
        self.body = body
        self.path = path


class HubSpotClient:
    def __init__(self, token: str):
        self._token = token

    def _request(self, method: str, path: str, payload: dict | None = None) -> Any:
        data = None if payload is None else json.dumps(payload).encode()
        request = urllib.request.Request(
            API_ROOT + path,
            data=data,
            method=method,
            headers={
                "Authorization": f"Bearer {self._token}",
                "Content-Type": "application/json",
            },
        )
        for attempt in range(5):
            try:
                with urllib.request.urlopen(request, timeout=60) as response:
                    raw = response.read().decode()
                    return json.loads(raw) if raw else {}
            except urllib.error.HTTPError as error:
                body = error.read().decode()
                if error.code == 429 and attempt < 4:
                    time.sleep(2 ** attempt)
                    continue
                raise HubSpotError(error.code, body, path) from error
        raise HubSpotError(429, "rate limited", path)

    def token_scopes(self) -> list[str]:
        data = self._request(
            "POST",
            "/oauth/v2/private-apps/get/access-token-info",
            {"tokenKey": self._token},
        )
        return sorted(data.get("scopes") or [])

    def get_contact(self, contact_id: str) -> dict:
        query = urllib.parse.urlencode({"properties": ",".join(CONTACT_READ_PROPERTIES)})
        return self._request("GET", f"/crm/v3/objects/contacts/{contact_id}?{query}")

    def get_company(self, company_id: str) -> dict:
        query = urllib.parse.urlencode({"properties": ",".join(COMPANY_READ_PROPERTIES)})
        return self._request("GET", f"/crm/v3/objects/companies/{company_id}?{query}")

    def contact_companies(self, contact_id: str) -> list[dict]:
        data = self._request("GET", f"/crm/v4/objects/contacts/{contact_id}/associations/companies")
        return data.get("results") or []

    def contact_deals(self, contact_id: str) -> list[dict]:
        data = self._request("GET", f"/crm/v4/objects/contacts/{contact_id}/associations/deals")
        deal_ids = [str(row["toObjectId"]) for row in data.get("results") or []]
        if not deal_ids:
            return []
        batch = self._request(
            "POST",
            "/crm/v3/objects/deals/batch/read",
            {
                "properties": ["dealname", "dealstage", "hs_is_closed"],
                "inputs": [{"id": deal_id} for deal_id in deal_ids[:100]],
            },
        )
        return batch.get("results") or []

    def search_score_requests(self, after: str | None = None) -> dict:
        payload: dict[str, Any] = {
            "filterGroups": [
                {
                    "filters": [
                        {
                            "propertyName": "render_score_requested",
                            "operator": "EQ",
                            "value": "Yes",
                        }
                    ]
                }
            ],
            "properties": ["email", "render_score_requested"],
            "limit": 100,
        }
        if after:
            payload["after"] = after
        return self._request("POST", "/crm/v3/objects/contacts/search", payload)

    def update_contact(self, contact_id: str, properties: dict[str, str]) -> dict:
        self._guard(properties, CONTACT_WRITE_PROPERTIES, "contact")
        return self._request(
            "PATCH",
            f"/crm/v3/objects/contacts/{contact_id}",
            {"properties": properties},
        )

    def update_company(self, company_id: str, properties: dict[str, str]) -> dict:
        self._guard(properties, COMPANY_WRITE_PROPERTIES, "company")
        return self._request(
            "PATCH",
            f"/crm/v3/objects/companies/{company_id}",
            {"properties": properties},
        )

    def batch_read(self, object_type: str, record_ids: list[str], properties: list[str]) -> tuple[dict[str, dict], list]:
        found: dict[str, dict] = {}
        errors: list = []
        for start in range(0, len(record_ids), 100):
            chunk = record_ids[start : start + 100]
            result = self._request(
                "POST",
                f"/crm/v3/objects/{object_type}/batch/read",
                {"properties": properties, "inputs": [{"id": record_id} for record_id in chunk]},
            )
            for row in result.get("results") or []:
                found[str(row.get("id"))] = row.get("properties") or {}
            errors.extend(result.get("errors") or [])
            if start and start % 2000 == 0:
                print(f"read {object_type} {start}", flush=True)
            time.sleep(0.12)
        return found, errors

    def batch_contact_deal_ids(self, contact_ids: list[str]) -> dict[str, list[str]]:
        deals: dict[str, list[str]] = {}
        for start in range(0, len(contact_ids), 100):
            chunk = contact_ids[start : start + 100]
            result = self._request(
                "POST",
                "/crm/v4/associations/contacts/deals/batch/read",
                {"inputs": [{"id": contact_id} for contact_id in chunk]},
            )
            for row in result.get("results") or []:
                from_id = str((row.get("from") or {}).get("id"))
                deals[from_id] = [str(item.get("toObjectId")) for item in row.get("to") or []]
            if start and start % 2000 == 0:
                print(f"read contact deals {start}", flush=True)
            time.sleep(0.12)
        return deals

    def batch_update_contacts(self, inputs: list[dict]) -> int:
        return self._batch_update("contacts", inputs, CONTACT_WRITE_PROPERTIES)

    def batch_update_companies(self, inputs: list[dict]) -> int:
        return self._batch_update("companies", inputs, COMPANY_WRITE_PROPERTIES)

    def _batch_update(self, object_type: str, inputs: list[dict], allowlist: set[str]) -> int:
        written = 0
        for start in range(0, len(inputs), 100):
            chunk = inputs[start : start + 100]
            for item in chunk:
                self._guard(item["properties"], allowlist, object_type)
            result = self._request(
                "POST",
                f"/crm/v3/objects/{object_type}/batch/update",
                {"inputs": chunk},
            )
            if result.get("errors") or result.get("numErrors"):
                raise HubSpotError(400, json.dumps(result)[:800], f"batch {object_type}")
            written += len(chunk)
            if written % 2000 == 0:
                print(f"wrote {object_type} {written}", flush=True)
            time.sleep(0.12)
        return written

    def create_scoring_properties(self) -> list[str]:
        created: list[str] = []
        self._ensure_group("contacts", CONTACT_GROUP, "Render scoring")
        self._ensure_group("companies", COMPANY_GROUP, "Render scoring")
        for definition in contact_property_definitions():
            created.extend(self._ensure_property("contacts", definition))
        for definition in company_property_definitions():
            definition = dict(definition)
            definition["groupName"] = COMPANY_GROUP
            created.extend(self._ensure_property("companies", definition))
        return created

    def _ensure_group(self, object_type: str, name: str, label: str) -> None:
        try:
            self._request(
                "POST",
                f"/crm/v3/properties/{object_type}/groups",
                {"name": name, "label": label, "displayOrder": -1},
            )
        except HubSpotError as error:
            exists = error.status == 409 or "already exists" in error.body.lower() or "GROUP_EXISTS" in error.body
            if not exists:
                raise

    def _ensure_property(self, object_type: str, definition: dict) -> list[str]:
        name = definition["name"]
        try:
            self._request("GET", f"/crm/v3/properties/{object_type}/{name}")
            return []
        except HubSpotError as error:
            if error.status != 404:
                raise
        self._request("POST", f"/crm/v3/properties/{object_type}", definition)
        return [f"{object_type}.{name}"]

    @staticmethod
    def _guard(properties: dict[str, str], allowlist: set[str], object_type: str) -> None:
        blocked = sorted(set(properties) - allowlist)
        if blocked:
            raise ValueError(f"Refusing to write {object_type} properties: {', '.join(blocked)}")
