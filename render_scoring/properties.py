"""HubSpot property definitions the service is allowed to create and write."""

from __future__ import annotations

CONTACT_GROUP = "render_scoring"
COMPANY_GROUP = "render_scoring"

def _options(pairs: list[tuple[str, str]]) -> list[dict]:
    return [
        {"label": label, "value": value, "displayOrder": index, "hidden": False}
        for index, (label, value) in enumerate(pairs)
    ]


YES_NO = _options([("Yes", "Yes"), ("No", "No")])
PRIORITY_BAND = _options(
    [("P1", "P1"), ("P2", "P2"), ("P3", "P3"), ("Zero / QA", "Zero / QA")]
)
ELIGIBILITY = _options(
    [
        ("Eligible", "Eligible"),
        ("Hold", "Hold"),
        ("Human Follow-up", "Human Follow-up"),
        ("Do Not Enrol", "Do Not Enrol"),
        ("Hold — QA", "Hold — QA"),
        ("Review", "Review"),
    ]
)
FIT = _options([("A", "A"), ("B", "B"), ("C", "C"), ("D", "D")])
COMPANY_PRIORITY = _options(
    [
        ("A", "A"),
        ("B", "B"),
        ("C", "C"),
        ("D", "D"),
        ("Existing/Former Client", "Existing/Former Client"),
        ("Public Procurement", "Public Procurement"),
        ("Partner", "Partner"),
    ]
)
TIER = _options(
    [
        ("T1 - Enterprise / Strategic", "T1"),
        ("T2 - Large Enterprise", "T2"),
        ("T3 - Mid-Market", "T3"),
        ("T4 - SME / Specialist", "T4"),
        ("T5 - Small / Micro", "T5"),
        ("Unverified", "Unverified"),
    ]
)
SENIORITY = _options(
    [
        ("Director", "Director"),
        ("Head", "Head"),
        ("VP", "VP"),
        ("C-suite", "C-suite"),
        ("Manager", "Manager"),
        ("Executive / Specialist", "Executive / Specialist"),
        ("Other", "Other"),
    ]
)
COMMERCIAL = _options(
    [
        ("Standard", "Standard"),
        ("Existing/Former Client", "Existing/Former Client"),
        ("Partner", "Partner"),
        ("Public Procurement", "Public Procurement"),
        ("Disqualified", "Disqualified"),
        ("Unknown", "Unknown"),
    ]
)
GATE = _options(
    [("P1", "p1"), ("P2", "p2"), ("P3", "p3"), ("Zero / QA", "zero")]
)
TARGET_INDUSTRY = _options(
    [("Aerospace", "Aerospace"), ("Manufacturing", "Manufacturing")]
)

CONTACT_READ_PROPERTIES = [
    "email",
    "firstname",
    "lastname",
    "jobtitle",
    "company",
    "lifecyclestage",
    "hs_lead_status",
    "hs_email_optout",
    "hs_email_hard_bounce_reason",
    "hs_email_bad_address",
    "hs_sequences_is_enrolled",
    "current_sequence_status",
    "hs_sales_email_last_replied",
    "had_meeting",
    "proposal_sent",
    "do_not_send_marketing",
    "flags",
    "part_of_a_blacklisted_company",
    "zb_status",
    "render_score_requested",
    "render_contact_score",
    "render_persona_fit",
    "render_seniority",
    "render_classifications_approved",
    "render_score_explanation",
    "render_sequence_eligibility",
    "render_eligibility_reason",
    "render_priority",
    "render_target_industry",
]

COMPANY_READ_PROPERTIES = [
    "name",
    "domain",
    "website",
    "description",
    "about_us",
    "industry",
    "numberofemployees",
    "annualrevenue",
    "country",
    "type",
    "blacklisted",
    "manual_blacklist",
    "hs_lead_status",
    "linkedin_company_page",
    "render_company_priority",
    "render_fit_grade",
    "render_company_tier",
    "render_commercial_status",
    "render_company_explanation",
    "render_classifications_approved",
    "render_evidence_summary",
    "render_target_industry",
]

CONTACT_WRITE_PROPERTIES = {
    "render_score_requested",
    "render_contact_score",
    "render_base_score",
    "render_priority",
    "render_sequence_eligibility",
    "render_eligibility_reason",
    "render_score_explanation",
    "render_review_flags",
    "render_last_scored_at",
    "render_rule_version",
    "render_persona_fit",
    "render_seniority",
    "render_gate",
    "render_classifications_approved",
    "render_component_breakdown",
    "render_target_industry",
}

COMPANY_WRITE_PROPERTIES = {
    "render_company_priority",
    "render_fit_grade",
    "render_company_tier",
    "render_commercial_status",
    "render_company_explanation",
    "render_review_flags",
    "render_evidence_summary",
    "render_last_classified_at",
    "render_classification_version",
    "render_classifications_approved",
    "render_target_industry",
}


def contact_property_definitions() -> list[dict]:
    return [
        _enum("render_score_requested", "Render score requested", "Set to Yes to queue this contact for scoring.", YES_NO),
        _number("render_contact_score", "Render Contact Score", "Final 0–100 contact score after the approved gate."),
        _number("render_base_score", "Render base score", "Rounded component total before the priority gate."),
        _enum("render_priority", "Render Priority", "P1, P2, P3, or Zero / QA.", PRIORITY_BAND),
        _enum("render_sequence_eligibility", "Render sequence eligibility", "Whether this contact may enter ordinary cold outreach.", ELIGIBILITY),
        _textarea(
            "render_eligibility_reason",
            "Render eligibility reason",
            "Why this contact is Eligible, Hold, Review, Human Follow-up, or Do Not Enrol.",
        ),
        _textarea("render_score_explanation", "Render score explanation", "Component points, gate, and classification note."),
        _textarea("render_review_flags", "Render review flags", "Reasons a person should review this score."),
        _datetime("render_last_scored_at", "Render last scored", "When the scoring service last assessed this contact."),
        _text("render_rule_version", "Render rule version", "Scoring rule version that produced the current score."),
        _enum("render_persona_fit", "Render persona fit", "A core buyer, B influencer, C situational, or D non-target.", FIT),
        _enum("render_seniority", "Render seniority", "Seniority used in the contact score.", SENIORITY),
        _enum("render_gate", "Render score gate", "Priority gate applied to the base score.", GATE),
        _enum("render_classifications_approved", "Render classifications approved", "Yes only after a person has accepted the persona classification.", YES_NO),
        _textarea("render_component_breakdown", "Render component breakdown", "Points for priority, fit, persona, seniority, and tier."),
        _enum("render_target_industry", "Render target industry", "Aerospace or Manufacturing from the Apollo industry filter.", TARGET_INDUSTRY),
    ]


def company_property_definitions() -> list[dict]:
    return [
        _enum("render_company_priority", "Render company priority", "Whether Render should pursue this company.", COMPANY_PRIORITY),
        _enum("render_fit_grade", "Render fit grade", "Relevance of this company to Render services.", FIT),
        _enum("render_company_tier", "Render company tier", "Scale tier from employees or annual revenue.", TIER),
        _enum("render_commercial_status", "Render commercial status", "Client, partner, procurement, disqualified, or standard.", COMMERCIAL),
        _textarea("render_company_explanation", "Render company explanation", "Why this company is or is not relevant to Render."),
        _textarea("render_review_flags", "Render review flags", "Company classification issues to review."),
        _textarea("render_evidence_summary", "Render evidence summary", "Evidence used for the company classification."),
        _datetime("render_last_classified_at", "Render last classified", "When the company classification was last produced."),
        _text("render_classification_version", "Render classification version", "Prompt and rule version for the company classification."),
        _enum("render_classifications_approved", "Render classifications approved", "Yes only after a person has accepted fit and priority.", YES_NO),
        _enum("render_target_industry", "Render target industry", "Aerospace or Manufacturing from the Apollo industry filter.", TARGET_INDUSTRY),
    ]


def _enum(name: str, label: str, description: str, options: list[dict]) -> dict:
    return {
        "name": name,
        "label": label,
        "description": description,
        "type": "enumeration",
        "fieldType": "select",
        "groupName": CONTACT_GROUP,
        "options": options,
    }


def _number(name: str, label: str, description: str) -> dict:
    return {
        "name": name,
        "label": label,
        "description": description,
        "type": "number",
        "fieldType": "number",
        "groupName": CONTACT_GROUP,
    }


def _text(name: str, label: str, description: str) -> dict:
    return {
        "name": name,
        "label": label,
        "description": description,
        "type": "string",
        "fieldType": "text",
        "groupName": CONTACT_GROUP,
    }


def _textarea(name: str, label: str, description: str) -> dict:
    return {
        "name": name,
        "label": label,
        "description": description,
        "type": "string",
        "fieldType": "textarea",
        "groupName": CONTACT_GROUP,
    }


def _datetime(name: str, label: str, description: str) -> dict:
    return {
        "name": name,
        "label": label,
        "description": description,
        "type": "datetime",
        "fieldType": "date",
        "groupName": CONTACT_GROUP,
    }
