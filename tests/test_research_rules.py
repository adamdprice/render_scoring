from render_scoring.eligibility import EligibilityInput, format_eligibility_reasons, sequence_eligibility
from render_scoring.entity import assess_entity_confidence, names_compatible
from render_scoring.industry import assign_target_industry, product_marketing_is_buyer
from render_scoring.research import _choose_scale
from render_scoring.scoring import ScoreInput, score_contact, tier_from_scale


def test_product_marketing_is_always_a_buyer():
    assert product_marketing_is_buyer("Product Marketing Manager")
    assert product_marketing_is_buyer("Director of Product Marketing, Finance & Risk")
    assert product_marketing_is_buyer("Global Product Marketing Director, Lead for Financial Services")
    assert not product_marketing_is_buyer("Finance Director")


def test_target_industry_from_keywords_and_labels():
    assert assign_target_industry("Aviation & Aerospace", "aircraft systems") == "Aerospace"
    assert assign_target_industry("Software", "counter-UAS radar mission systems") == "Aerospace"
    assert assign_target_industry("Manufacturing", "industrial pumps and valves") == "Manufacturing"
    assert assign_target_industry("Retail", "clothing store") is None


def test_employees_alone_can_be_t5():
    assert tier_from_scale(28, None) == "T5"
    assert tier_from_scale(None, None) is None


def test_parent_scale_preferred_for_subsidiary():
    flags = []
    scale = _choose_scale(
        7,
        None,
        {
            "parent_name": "Safran",
            "parent_employees": 80000,
            "parent_revenue": 20_000_000_000,
            "employees": 7,
            "annual_revenue": None,
        },
        flags,
    )
    assert scale["source"] == "parent"
    assert scale["employees"] == 80000
    assert scale["annual_revenue"] == 20_000_000_000


def test_public_procurement_follows_oct_rules_without_hard_zero():
    result = score_contact(
        ScoreInput(
            company_priority="Public Procurement",
            render_fit="A",
            company_tier="T1",
            persona_fit="A",
            seniority="Director",
        )
    )
    # 0 + 15 + 30 + 15 + 20 = 80, but PP is not Priority A/B so gate is P3 → 59.
    assert result.final_score == 59
    assert result.gate == "p3"
    assert result.zero_reasons == []


def test_entity_rejects_apollo_name_mismatch():
    assert not names_compatible("Aerojet Rocketdyne", "Rocket Pro")
    result = assess_entity_confidence(
        hubspot_name="Aerojet Rocketdyne",
        hubspot_domain="rocket.com",
        apollo_org={"matched": True, "name": "Rocket Pro", "domain": "rocketpro.com"},
    )
    assert result["unresolved_entity"] is True
    assert "entity_name_mismatch" in result["review_flags"]
    assert result["apollo_ok"] is False


def test_blank_company_name_is_unresolved():
    result = assess_entity_confidence(
        hubspot_name="",
        hubspot_domain="mds.lmco.com",
        apollo_org=None,
    )
    assert result["unresolved_entity"] is True
    assert "blank_company_name" in result["review_flags"]


def test_compatible_safran_names_pass():
    assert names_compatible("Safran", "Safran Aircraft Engines")
    result = assess_entity_confidence(
        hubspot_name="Safran",
        hubspot_domain="safran-group.com",
        apollo_org={"matched": True, "name": "Safran SA", "domain": "safran-group.com"},
    )
    assert result["ok"] is True


def test_approved_company_gate_does_not_need_contact_approval():
    # Mirrors runner rule: company Yes + not from model → gate approved.
    eligibility, reasons = sequence_eligibility(
        EligibilityInput(in_sequence=False, gate_approved=True)
    )
    assert eligibility == "Eligible"
    assert reasons == []


def test_unresolved_entity_routes_to_hold_qa():
    eligibility, reasons = sequence_eligibility(
        EligibilityInput(in_sequence=False, gate_approved=True, unresolved_entity=True)
    )
    assert eligibility == "Hold — QA"
    assert reasons == ["entity_qa"]
    assert "identity" in format_eligibility_reasons(reasons).lower()
