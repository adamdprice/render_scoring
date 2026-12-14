"""Assign Render target industry from Apollo industry labels and company keywords."""

from __future__ import annotations

import re

AEROSPACE_INDUSTRIES = {
    "aerospace & defence",
    "aerospace & defense",
    "aviation & aerospace",
    "defence & space",
    "defense & space",
    "airlines/aviation",
    "airlines / aviation",
    "space",
    "defense and space",
    "aerospace and defense",
    "aerospace and defence",
    # HubSpot industry enum values
    "defense_space",
    "aviation_aerospace",
    "airlines_aviation",
    "aerospace_defense",
    "aerospace_defence",
}

MANUFACTURING_INDUSTRIES = {
    "engineering",
    "manufacturing",
    "industrial manufacturing",
    "machinery",
    "mechanical or industrial engineering",
    "mechanical_or_industrial_engineering",
    "industrial_automation",
    "machinery",
}

DEFENCE_KEYWORDS = [
    "defence",
    "defense",
    "military",
    "mission systems",
    "combat systems",
    "electronic warfare",
    "radar",
    "isr",
    "c4isr",
    "tactical communications",
    "weapons systems",
    "missile",
    "air defence",
    "air defense",
    "counter-uas",
    "military vehicles",
    "naval systems",
    "sensors",
    "optronics",
]

AEROSPACE_KEYWORDS = [
    "aerospace",
    "aircraft",
    "aerostructures",
    "avionics",
    "propulsion",
    "engines",
    "turbines",
    "flight systems",
    "flight controls",
    "landing gear",
    "actuation",
    "composites",
    "uav",
    "uas",
    "unmanned systems",
]

SPACE_KEYWORDS = [
    "spacecraft",
    "space systems",
    "satellite",
    "satellites",
    "launch systems",
    "space technology",
    "satellite communications",
    "payload",
]

AVIATION_KEYWORDS = [
    "aviation",
    "commercial aviation",
    "aircraft manufacturer",
    "aircraft systems",
    "aircraft interiors",
    "cabin systems",
    "mro",
    "ground support equipment",
    "aviation technology",
    "aviation safety",
    "air traffic management",
]

AERO_KEYWORDS = DEFENCE_KEYWORDS + AEROSPACE_KEYWORDS + SPACE_KEYWORDS + AVIATION_KEYWORDS


def assign_target_industry(industry: str | None, text: str | None) -> str | None:
    """Return Aerospace, Manufacturing, or None.

    Industry alone is not enough. Aerospace needs a matching industry label or
    an aerospace, defence, space, or aviation keyword in the company text.
    """
    industry_text = (industry or "").strip().lower().replace("&", "and")
    industry_key = industry_text.replace(" ", "_").replace("/", "_").replace("-", "_")
    blob = f"{industry_text} {(text or '').lower()}"
    if (
        industry_text in AEROSPACE_INDUSTRIES
        or industry_key in AEROSPACE_INDUSTRIES
        or _contains_any(blob, AERO_KEYWORDS)
    ):
        return "Aerospace"
    if (
        industry_text in MANUFACTURING_INDUSTRIES
        or industry_key in MANUFACTURING_INDUSTRIES
        or _contains_any(blob, ["engineering", "manufacturing", "industrial"])
    ):
        # Broad engineering/manufacturing without aero keywords.
        if not _contains_any(blob, AERO_KEYWORDS):
            return "Manufacturing"
        return "Aerospace"
    return None


def product_marketing_is_buyer(job_title: str | None) -> bool:
    """Mark 2026-10-22: Product Marketing is a buyer, including with finance/HR etc."""
    title = (job_title or "").lower()
    return "product marketing" in title


def _contains_any(text: str, keywords: list[str]) -> bool:
    for keyword in keywords:
        if " " in keyword or "-" in keyword:
            if keyword in text:
                return True
        else:
            if re.search(rf"\b{re.escape(keyword)}\b", text):
                return True
    return False
