from render_scoring.eligibility import EligibilityInput, sequence_eligibility
from render_scoring.scoring import ScoreInput, score_contact, tier_from_scale


def score(**kwargs):
    return score_contact(ScoreInput(**kwargs))


def test_brief_examples():
    ideal = score(
        company_priority="A",
        render_fit="A",
        persona_fit="A",
        seniority="Director",
        company_tier="T1",
    )
    assert ideal.final_score == 100
    assert ideal.priority_band == "P1"

    specialist = score(
        company_priority="A",
        render_fit="A",
        persona_fit="A",
        seniority="Director",
        company_tier="T4",
    )
    assert specialist.final_score == 92
    assert specialist.priority_band == "P1"

    manager = score(
        company_priority="A",
        render_fit="A",
        persona_fit="A",
        seniority="Manager",
        company_tier="T1",
    )
    assert manager.base_score == 96
    assert manager.final_score == 96


def test_gates_and_zero_overrides():
    capped = score(
        company_priority="C",
        render_fit="B",
        persona_fit="A",
        seniority="Director",
        company_tier="T5",
    )
    assert capped.base_score == 71
    assert capped.final_score == 59
    assert capped.gate == "p3"

    clamped = score(
        company_priority="B",
        render_fit="B",
        persona_fit="A",
        seniority="Director",
        company_tier="T4",
    )
    assert clamped.base_score == 82
    assert clamped.final_score == 79
    assert clamped.gate == "p2"

    not_senior = score(
        company_priority="A",
        render_fit="A",
        persona_fit="A",
        seniority="Executive / Specialist",
        company_tier="T1",
    )
    assert not_senior.base_score == 90
    assert not_senior.final_score == 79
    assert not_senior.gate == "p2"

    # Public Procurement: 0 priority points, then normal gate (not a hard zero).
    procurement = score(
        company_priority="Public Procurement",
        render_fit="C",
        persona_fit="A",
        seniority="Other",
        company_tier="T4",
    )
    assert procurement.final_score == 52
    assert procurement.gate == "p3"

    # Optional legacy override still available for experiments.
    procurement_forced_zero = score(
        company_priority="Public Procurement",
        render_fit="C",
        persona_fit="A",
        seniority="Other",
        company_tier="T4",
        zero_public_procurement=True,
    )
    assert procurement_forced_zero.final_score == 0

    # Existing/Former Client: 0 priority points; keep fit via P3, not hard zero.
    client = score(
        company_priority="Existing/Former Client",
        render_fit="A",
        persona_fit="A",
        seniority="Head",
        company_tier="T1",
    )
    assert client.base_score == 80
    assert client.final_score == 59
    assert client.gate == "p3"

    # Priority D / Fit D: P3 cap, not hard zero (Oct SCORE RULES).
    priority_fit_d = score(
        company_priority="D",
        render_fit="D",
        persona_fit="A",
        seniority="Director",
        company_tier="T1",
    )
    assert priority_fit_d.base_score == 65
    assert priority_fit_d.final_score == 59
    assert priority_fit_d.gate == "p3"

    # Persona D remains a hard zero per the Oct guide.
    assert score(
        company_priority="A",
        render_fit="A",
        persona_fit="D",
        seniority="Director",
        company_tier="T1",
    ).final_score == 0

    # Blacklist / disqualified must not erase the fit score.
    blacklisted = score(
        company_priority="A",
        render_fit="A",
        persona_fit="A",
        seniority="Director",
        company_tier="T1",
        disqualified=True,
    )
    assert blacklisted.final_score == 100
    assert blacklisted.gate == "p1"

    assert score(
        company_priority="C",
        render_fit="B",
        persona_fit="A",
        seniority="Manager",
        company_tier="Unverified",
    ).final_score == 0


def test_missing_seniority_is_not_scored_as_other():
    result = score(
        company_priority="A",
        render_fit="A",
        persona_fit="A",
        seniority=None,
        company_tier="T1",
    )
    assert result.final_score is None
    assert "missing_seniority" in result.review_flags


def test_tier_uses_the_highest_supported_scale():
    assert tier_from_scale(10000, 1_000_000_000) == "T1"
    assert tier_from_scale(40, 600_000_000) == "T2"
    assert tier_from_scale(None, None) is None
    assert tier_from_scale(0, 0) is None


def test_sequence_status_does_not_change_eligibility_order():
    held = sequence_eligibility(EligibilityInput(in_sequence=True, gate_approved=True))
    assert held == ("Hold", ["currently_in_sequence"])
    follow_up = sequence_eligibility(
        EligibilityInput(in_sequence=True, active_reply=True, gate_approved=True)
    )
    assert follow_up[0] == "Human Follow-up"
    blocked = sequence_eligibility(
        EligibilityInput(in_sequence=False, opted_out=True, gate_approved=True)
    )
    assert blocked[0] == "Do Not Enrol"
    proposed = sequence_eligibility(EligibilityInput(in_sequence=False, gate_approved=False))
    assert proposed[0] == "Review"


def test_workbook_import_uses_the_stored_score_without_openai():
    from render_scoring.workbook_import import WorkbookContact, build_updates

    rows = [
        WorkbookContact(
            contact_id="36203",
            company_id="4808734170",
            score=0,
            explanation="Hard exclusion or existing client relationship.",
            review_queue="Not marked in sequence in workbook snapshot",
            company_priority="Existing/Former Client",
            render_fit="A",
            company_tier="T1",
            persona_fit="A",
            seniority="Head",
            disqualified=True,
        )
    ]
    contacts, companies, missing = build_updates(rows, "2026-10-14T00:00:00.000000Z")
    assert missing == 0
    assert contacts[0]["properties"]["render_contact_score"] == "0"
    assert contacts[0]["properties"]["render_classifications_approved"] == "Yes"
    assert "email" not in contacts[0]["properties"]
    assert companies[0]["properties"]["render_company_priority"] == "Existing/Former Client"
    assert companies[0]["properties"]["render_classifications_approved"] == "Yes"


def test_import_eligibility_uses_live_client_status_without_changing_score():
    from render_scoring.workbook_import import WorkbookContact, apply_eligibility, contact_properties

    row = WorkbookContact(
        contact_id="36203",
        company_id="4808734170",
        score=0,
        explanation="Hard exclusion or existing client relationship.",
        review_queue="",
        company_priority="Existing/Former Client",
        render_fit="A",
        company_tier="T1",
        persona_fit="A",
        seniority="Head",
        disqualified=True,
    )
    item = {"id": row.contact_id, "properties": contact_properties(row, "2026-10-14T00:00:00.000000Z")}
    counts = apply_eligibility(
        [item],
        {row.contact_id: row},
        {row.contact_id: {"lifecyclestage": "customer", "hs_sequences_is_enrolled": "false"}},
        {row.company_id: {"blacklisted": "Yes"}},
        {},
        90,
    )
    assert item["properties"]["render_contact_score"] == "0"
    assert item["properties"]["render_sequence_eligibility"] == "Do Not Enrol"
    assert counts["Do Not Enrol"] == 1


def test_write_allowlist_rejects_identity_fields():
    from render_scoring.hubspot import HubSpotClient

    try:
        HubSpotClient._guard({"email": "a@b.com"}, {"render_contact_score"}, "contact")
    except ValueError as error:
        assert "email" in str(error)
    else:
        raise AssertionError("identity field was not blocked")
