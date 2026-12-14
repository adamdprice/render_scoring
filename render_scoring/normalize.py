"""Map workbook labels and HubSpot option values onto the scoring vocabulary."""

from __future__ import annotations

PRIORITY_ALIASES = {
    "A": "A",
    "B": "B",
    "C": "C",
    "D": "D",
    "Existing/Former Client": "Existing/Former Client",
    "Existing_Former_Client": "Existing/Former Client",
    "Public Procurement": "Public Procurement",
    "Public_Procurement": "Public Procurement",
    "Partner": "Partner",
}
FIT_ALIASES = {"A": "A", "B": "B", "C": "C", "D": "D"}
PERSONA_ALIASES = {"A": "A", "B": "B", "C": "C", "D": "D"}
TIER_ALIASES = {
    "T1": "T1",
    "T2": "T2",
    "T3": "T3",
    "T4": "T4",
    "T5": "T5",
    "Unverified": "Unverified",
    "T1 - Enterprise / Strategic": "T1",
    "T2 - Large Enterprise": "T2",
    "T3 - Mid-Market": "T3",
    "T4 - SME / Specialist": "T4",
    "T5 - Small / Micro": "T5",
}
SENIORITY_ALIASES = {
    "Director": "Director",
    "Head": "Head",
    "Head of": "Head",
    "VP": "VP",
    "C-suite": "C-suite",
    "C-suite / EVP": "C-suite",
    "Manager": "Manager",
    "Executive / Specialist": "Executive / Specialist",
    "Executive_Specialist": "Executive / Specialist",
    "Other": "Other",
}


def _canonical(value: str | None, aliases: dict[str, str]) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if text in aliases:
        return aliases[text]
    first = text.split(" ")[0]
    if first in aliases:
        return aliases[first]
    return None


def canonical_priority(value: str | None) -> str | None:
    return _canonical(value, PRIORITY_ALIASES)


def canonical_fit(value: str | None) -> str | None:
    return _canonical(value, FIT_ALIASES)


def canonical_persona(value: str | None) -> str | None:
    return _canonical(value, PERSONA_ALIASES)


def canonical_tier(value: str | None) -> str | None:
    return _canonical(value, TIER_ALIASES)


def canonical_seniority(value: str | None) -> str | None:
    return _canonical(value, SENIORITY_ALIASES)
