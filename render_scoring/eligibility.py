"""Outreach eligibility. This never changes the fit score."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class EligibilityInput:
    in_sequence: bool | None
    opted_out: bool = False
    hard_bounce: bool = False
    do_not_contact: bool = False
    persona_d: bool = False
    disqualified: bool = False
    existing_client: bool = False
    partner: bool = False
    active_reply: bool = False
    meeting_or_proposal: bool = False
    open_deal: bool = False
    unresolved_entity: bool = False
    association_conflict: bool = False
    missing_critical: bool = False
    public_procurement: bool = False
    gate_approved: bool = False


REASON_LABELS = {
    "suppression": "Opt-out, hard bounce, or do-not-contact",
    "reviewed_do_not_enrol": "Persona D, blacklist/disqualified, client, or partner",
    "active_conversation": "Reply, meeting, or open deal",
    "currently_in_sequence": "Already in a sequence",
    "entity_qa": "Company identity or association needs QA",
    "needs_review": "Missing info, unknown sequence status, public procurement, or unapproved labels",
    "public_procurement": "Public procurement route",
    "unapproved_company_labels": "Company classifications not approved yet",
}


def sequence_eligibility(inputs: EligibilityInput) -> tuple[str, list[str]]:
    if inputs.opted_out or inputs.hard_bounce or inputs.do_not_contact:
        return "Do Not Enrol", ["suppression"]
    if inputs.persona_d or inputs.disqualified or inputs.existing_client or inputs.partner:
        return "Do Not Enrol", ["reviewed_do_not_enrol"]
    if inputs.active_reply or inputs.meeting_or_proposal or inputs.open_deal:
        return "Human Follow-up", ["active_conversation"]
    if inputs.in_sequence is True:
        return "Hold", ["currently_in_sequence"]
    if inputs.unresolved_entity or inputs.association_conflict:
        return "Hold — QA", ["entity_qa"]
    if inputs.public_procurement:
        return "Review", ["public_procurement"]
    if not inputs.gate_approved:
        return "Review", ["unapproved_company_labels"]
    if inputs.missing_critical or inputs.in_sequence is None:
        return "Review", ["needs_review"]
    return "Eligible", []


def format_eligibility_reasons(reasons: list[str]) -> str:
    if not reasons:
        return "Passed outreach checks"
    return "; ".join(REASON_LABELS.get(reason, reason) for reason in reasons)
