"""Deterministic contact score.

The language model must not calculate this. Weights and gates reproduce the
7 October 2026 definitive workbook for all 26,130 snapshot rows.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

PRIORITY_POINTS = {
    "A": 20,
    "B": 15,
    "C": 8,
    "D": 0,
    "Public Procurement": 0,
    "Partner": 0,
    "Existing/Former Client": 0,
}
FIT_POINTS = {"A": 15, "B": 10, "C": 5, "D": 0}
PERSONA_POINTS = {"A": 30, "B": 22, "C": 12, "D": 0}
SENIORITY_POINTS = {
    "Director": 15,
    "Head": 15,
    "VP": 15,
    "C-suite": 15,
    "Manager": 10.5,
    "Executive / Specialist": 4.5,
    "Other": 4.5,
}
TIER_POINTS = {"T1": 20, "T2": 20, "T3": 16, "T4": 12, "T5": 8, "Unverified": 0}

# P1 seniority in the workbook includes Manager. It excludes Executive / Specialist and Other.
P1_SENIORITY = {"Director", "Head", "VP", "C-suite", "Manager"}

# Live score zeros match the client ChatGPT / SCORE RULES reading used for
# ongoing scoring: Persona D and unresolved entity only. Priority D, Fit D,
# Public Procurement, clients, partners, and blacklist do not zero the fit
# score — they use gates (usually P3) and/or sequence eligibility.
HARD_ZERO_PRIORITIES: set[str] = set()
HARD_ZERO_FITS: set[str] = set()
HARD_ZERO_PERSONAS = {"D"}

# Historical Excel snapshot zeros (workbook import / parity only).
LEGACY_HARD_ZERO_PRIORITIES = {"Existing/Former Client", "Partner", "D"}
LEGACY_HARD_ZERO_FITS = {"D"}

DEFAULT_SCORING_CONFIG: dict[str, object] = {
    "priority_points": dict(PRIORITY_POINTS),
    "fit_points": dict(FIT_POINTS),
    "persona_points": dict(PERSONA_POINTS),
    "seniority_points": dict(SENIORITY_POINTS),
    "tier_points": dict(TIER_POINTS),
    "p1_seniority": sorted(P1_SENIORITY),
    "hard_zero_priorities": sorted(HARD_ZERO_PRIORITIES),
    "hard_zero_fits": sorted(HARD_ZERO_FITS),
    "hard_zero_personas": sorted(HARD_ZERO_PERSONAS),
    "p1_min": 80,
    "p2_min": 60,
    "p2_max": 79,
    "p3_max": 59,
}


def normalize_scoring_config(raw: dict | None) -> dict[str, object]:
    """Merge a partial or imported scoring config over defaults and validate types."""
    merged: dict[str, object] = {
        "priority_points": dict(PRIORITY_POINTS),
        "fit_points": dict(FIT_POINTS),
        "persona_points": dict(PERSONA_POINTS),
        "seniority_points": dict(SENIORITY_POINTS),
        "tier_points": dict(TIER_POINTS),
        "p1_seniority": sorted(P1_SENIORITY),
        "hard_zero_priorities": sorted(HARD_ZERO_PRIORITIES),
        "hard_zero_fits": sorted(HARD_ZERO_FITS),
        "hard_zero_personas": sorted(HARD_ZERO_PERSONAS),
        "p1_min": 80,
        "p2_min": 60,
        "p2_max": 79,
        "p3_max": 59,
    }
    if not raw:
        return merged
    if not isinstance(raw, dict):
        raise ValueError("scoring_config must be a JSON object")

    for map_key in (
        "priority_points",
        "fit_points",
        "persona_points",
        "seniority_points",
        "tier_points",
    ):
        if map_key in raw and raw[map_key] is not None:
            if not isinstance(raw[map_key], dict):
                raise ValueError(f"{map_key} must be an object of label -> number")
            base_map = dict(merged[map_key])  # type: ignore[arg-type]
            for k, v in raw[map_key].items():
                if not isinstance(v, (int, float)) or isinstance(v, bool):
                    raise ValueError(f"{map_key}.{k} must be a number")
                base_map[str(k)] = float(v) if isinstance(v, float) and not v.is_integer() else int(v)
            merged[map_key] = base_map

    for list_key in ("p1_seniority", "hard_zero_priorities", "hard_zero_fits", "hard_zero_personas"):
        if list_key in raw and raw[list_key] is not None:
            if not isinstance(raw[list_key], list):
                raise ValueError(f"{list_key} must be a list of strings")
            merged[list_key] = [str(item) for item in raw[list_key]]

    for int_key in ("p1_min", "p2_min", "p2_max", "p3_max"):
        if int_key in raw and raw[int_key] is not None:
            val = raw[int_key]
            if not isinstance(val, int) or isinstance(val, bool):
                raise ValueError(f"{int_key} must be an integer")
            merged[int_key] = val

    return merged


def round_half_up(value: float) -> int:
    return int(math.floor(value + 0.5))


def tier_from_scale(employees: int | None, annual_revenue: float | None) -> str | None:
    """Highest tier supported by a credible employee count or annual revenue.

    Revenue is compared with the brief's pound thresholds. Missing figures are
    ignored. Zero is treated as missing, not as a small company.
    """
    candidates: list[str] = []
    if employees is not None and employees > 0:
        if employees >= 10000:
            candidates.append("T1")
        elif employees >= 2000:
            candidates.append("T2")
        elif employees >= 500:
            candidates.append("T3")
        elif employees >= 50:
            candidates.append("T4")
        else:
            candidates.append("T5")
    if annual_revenue is not None and annual_revenue > 0:
        if annual_revenue >= 2_000_000_000:
            candidates.append("T1")
        elif annual_revenue >= 500_000_000:
            candidates.append("T2")
        elif annual_revenue >= 100_000_000:
            candidates.append("T3")
        elif annual_revenue >= 10_000_000:
            candidates.append("T4")
        else:
            candidates.append("T5")
    if not candidates:
        return None
    order = {"T1": 0, "T2": 1, "T3": 2, "T4": 3, "T5": 4}
    return min(candidates, key=lambda tier: order[tier])


@dataclass
class ScoreInput:
    company_priority: str | None
    render_fit: str | None
    company_tier: str | None
    persona_fit: str | None
    seniority: str | None
    disqualified: bool = False
    unresolved_entity: bool = False
    # Kept for workbook parity tests. Live scoring defaults to False so Public
    # Procurement follows Oct SCORE RULES (points + gate), not a hard zero.
    zero_public_procurement: bool = False
    # When True, apply the Excel snapshot hard zeros (clients, partners,
    # Priority D, Fit D, and disqualified). Used only by workbook import.
    legacy_hard_zeros: bool = False


@dataclass
class ScoreResult:
    base_score: int | None
    final_score: int | None
    gate: str | None
    priority_band: str | None
    components: dict[str, float] = field(default_factory=dict)
    zero_reasons: list[str] = field(default_factory=list)
    review_flags: list[str] = field(default_factory=list)
    explanation: str = ""

    @property
    def scored(self) -> bool:
        return self.final_score is not None


def score_contact(inputs: ScoreInput, config: dict | None = None) -> ScoreResult:
    cfg = normalize_scoring_config(config)
    priority_points: dict[str, float] = cfg["priority_points"]  # type: ignore[assignment]
    fit_points: dict[str, float] = cfg["fit_points"]  # type: ignore[assignment]
    persona_points: dict[str, float] = cfg["persona_points"]  # type: ignore[assignment]
    seniority_points: dict[str, float] = cfg["seniority_points"]  # type: ignore[assignment]
    tier_points: dict[str, float] = cfg["tier_points"]  # type: ignore[assignment]
    p1_seniority = set(cfg["p1_seniority"])  # type: ignore[arg-type]
    hard_zero_priorities = set(cfg["hard_zero_priorities"])  # type: ignore[arg-type]
    hard_zero_fits = set(cfg["hard_zero_fits"])  # type: ignore[arg-type]
    hard_zero_personas = set(cfg["hard_zero_personas"])  # type: ignore[arg-type]
    p1_min: int = cfg["p1_min"]  # type: ignore[assignment]
    p2_min: int = cfg["p2_min"]  # type: ignore[assignment]
    p2_max: int = cfg["p2_max"]  # type: ignore[assignment]
    p3_max: int = cfg["p3_max"]  # type: ignore[assignment]

    missing = [
        name
        for name, value in (
            ("company_priority", inputs.company_priority),
            ("render_fit", inputs.render_fit),
            ("company_tier", inputs.company_tier),
            ("persona_fit", inputs.persona_fit),
            ("seniority", inputs.seniority),
        )
        if not value
    ]
    if missing:
        return ScoreResult(
            base_score=None,
            final_score=None,
            gate=None,
            priority_band=None,
            review_flags=[f"missing_{name}" for name in missing],
            explanation="Score not calculated. Required classification is missing.",
        )

    unknown = []
    if inputs.company_priority not in priority_points:
        unknown.append("company_priority")
    if inputs.render_fit not in fit_points:
        unknown.append("render_fit")
    if inputs.company_tier not in tier_points:
        unknown.append("company_tier")
    if inputs.persona_fit not in persona_points:
        unknown.append("persona_fit")
    if inputs.seniority not in seniority_points:
        unknown.append("seniority")
    if unknown:
        return ScoreResult(
            base_score=None,
            final_score=None,
            gate=None,
            priority_band=None,
            review_flags=[f"unrecognised_{name}" for name in unknown],
            explanation="Score not calculated. A classification value is not in the approved list.",
        )

    components = {
        "company_priority": priority_points[inputs.company_priority],
        "render_fit": fit_points[inputs.render_fit],
        "persona_fit": persona_points[inputs.persona_fit],
        "seniority": seniority_points[inputs.seniority],
        "company_tier": tier_points[inputs.company_tier],
    }
    base = round_half_up(sum(components.values()))
    zero_priorities = LEGACY_HARD_ZERO_PRIORITIES if inputs.legacy_hard_zeros else hard_zero_priorities
    zero_fits = LEGACY_HARD_ZERO_FITS if inputs.legacy_hard_zeros else hard_zero_fits
    zero_reasons: list[str] = []
    if inputs.company_priority in zero_priorities:
        zero_reasons.append(f"priority_{inputs.company_priority}")
    if inputs.zero_public_procurement and inputs.company_priority == "Public Procurement":
        zero_reasons.append("priority_Public Procurement")
    if inputs.render_fit in zero_fits:
        zero_reasons.append("fit_D")
    if inputs.persona_fit in hard_zero_personas:
        zero_reasons.append("persona_D")
    if inputs.company_tier == "Unverified" or inputs.unresolved_entity:
        zero_reasons.append("unverified_entity")
    if inputs.legacy_hard_zeros and inputs.disqualified:
        zero_reasons.append("confirmed_disqualification")

    if zero_reasons:
        final = 0
        gate = "zero"
    elif (
        inputs.company_priority == "A"
        and inputs.render_fit in {"A", "B"}
        and inputs.persona_fit == "A"
        and inputs.seniority in p1_seniority
    ):
        final = max(p1_min, base)
        gate = "p1"
    elif (
        inputs.company_priority in {"A", "B"}
        and inputs.render_fit in {"A", "B"}
        and inputs.persona_fit in {"A", "B"}
    ):
        final = min(p2_max, max(p2_min, base))
        gate = "p2"
    else:
        final = min(p3_max, base)
        gate = "p3"

    if final == 0:
        band = "Zero / QA"
    elif final >= p1_min:
        band = "P1"
    elif final >= p2_min:
        band = "P2"
    else:
        band = "P3"

    explanation = (
        f"Base {base} = priority {inputs.company_priority} ({components['company_priority']}) "
        f"+ fit {inputs.render_fit} ({components['render_fit']}) "
        f"+ persona {inputs.persona_fit} ({components['persona_fit']}) "
        f"+ seniority {inputs.seniority} ({components['seniority']}) "
        f"+ tier {inputs.company_tier} ({components['company_tier']}). "
        f"Gate {gate}: final {final}."
    )
    if zero_reasons:
        explanation += " Zero override: " + ", ".join(zero_reasons) + "."
    return ScoreResult(
        base_score=base,
        final_score=final,
        gate=gate,
        priority_band=band,
        components=components,
        zero_reasons=zero_reasons,
        explanation=explanation,
    )
