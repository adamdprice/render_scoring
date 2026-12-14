"""Build a plain-language HTML report from data/dry_run_results.json."""

from __future__ import annotations

import json
import re
from collections import OrderedDict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "data" / "dry_run_results.json"
OUT = ROOT / "data" / "Render_scoring_dry_run_report.html"

PRIORITY_MEANING = {
    "A": "top company to pursue",
    "B": "good company to pursue",
    "C": "possible, but lower priority",
    "D": "not a company Render should pursue",
    "Public Procurement": "public-sector buying route — kept out of cold enrolment via eligibility",
    "Partner": "partner relationship — blocked from cold enrolment via eligibility",
    "Existing/Former Client": "already a client relationship — blocked from cold enrolment via eligibility",
}
FIT_MEANING = {
    "A": "strongly relevant to Render’s CGI / product-storytelling services",
    "B": "relevant to Render’s services",
    "C": "only partly relevant",
    "D": "not relevant to what Render sells",
}
PERSONA_MEANING = {
    "A": "buyer-side role (marketing, communications, events, BD, sales, product marketing)",
    "B": "adjacent useful role (digital, innovation, product, brand, CX)",
    "C": "technical / programme role that may still have a use case",
    "D": "not a target function (finance, HR, admin, etc.)",
}
SENIORITY_MEANING = {
    "Director": "director-level decision maker",
    "Head": "head-of role",
    "VP": "vice president",
    "C-suite": "executive / C-level",
    "Manager": "manager-level",
    "Executive / Specialist": "specialist or executive title below manager/director target",
    "Other": "known non-target seniority",
}
TIER_MEANING = {
    "T1": "very large company (about 10,000+ employees or £2bn+ revenue)",
    "T2": "large company (about 2,000+ employees or £500m+ revenue)",
    "T3": "mid-large company (about 500+ employees or £100m+ revenue)",
    "T4": "smaller company (about 50+ employees or £10m+ revenue)",
    "T5": "small company below those thresholds",
    "Unverified": "not enough reliable size evidence",
}
FLAG_MEANING = {
    "public_fetch_failed": "the company website could not be opened, so web text was not used",
    "tier_from_apollo_scale": "company size / tier came from Apollo employee or revenue figures",
    "gate_not_approved": "new labels are not yet approved by Render, so enrolment stays in Review",
    "apollo_matched_by_name": "Apollo could not match the domain, so it matched the company by name",
    "apollo_no_match": "Apollo did not find a matching organisation",
    "persona_forced_product_marketing_buyer": "title contains Product Marketing, so persona was forced to A (Mark’s rule)",
    "unclear_entity_scope": "it was unclear whether evidence was about the site, subsidiary, or parent group",
    "public_procurement_review": "flagged as a public procurement route for human review",
    "missing_company": "no linked HubSpot company was found",
}


def esc(value) -> str:
    text = "" if value is None else str(value)
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def nl(text: str) -> str:
    return esc(text).replace("\n", "<br>")


def path_label(path: str) -> str:
    if path == "unclassified_company":
        return "New company research"
    return "Approved company reuse"


def explain_path(path: str) -> str:
    if path == "unclassified_company":
        return (
            "This company did not already have approved Render classifications. "
            "The service gathered HubSpot company fields, looked the company up in Apollo, "
            "tried the website if needed, then asked OpenAI to propose company priority, fit, "
            "tier, and commercial status. After that it classified the contact’s job title and "
            "added up the score in code (OpenAI never chooses the number)."
        )
    return (
        "This company already had approved Render classifications from the earlier spreadsheet import. "
        "Those company labels were reused as-is. OpenAI was only used for the contact’s persona and "
        "seniority if those were not already set. The score was then calculated in code."
    )


def parse_evidence(summary: str) -> dict[str, str]:
    out: dict[str, str] = {}
    if not summary:
        return out
    for part in summary.split(";"):
        part = part.strip()
        if "=" in part:
            key, value = part.split("=", 1)
            out[key.strip()] = value.strip()
    return out


def source_list(path: str, item: dict, cprops: dict, evidence: dict) -> list[str]:
    lines = [
        f"HubSpot company name: {item.get('company') or '—'}",
        f"HubSpot domain: {item.get('domain') or '—'}",
        f"HubSpot industry field: {item.get('industry') or '(blank)'}",
        f"HubSpot employees: {item.get('employees') or '(blank)'}",
        f"HubSpot revenue: {item.get('revenue') or '(blank)'}",
    ]
    if path == "unclassified_company":
        sources = evidence.get("sources", "hubspot")
        lines.append(f"Evidence sources combined for classification: {sources}")
        if evidence.get("employees"):
            lines.append(
                f"Employee count used for tier: {evidence['employees']} "
                f"(scale source: {evidence.get('scale_source', 'unknown')})"
            )
        if evidence.get("revenue"):
            lines.append(
                f"Revenue used for tier: {evidence['revenue']} "
                f"(scale source: {evidence.get('scale_source', 'unknown')})"
            )
        if evidence.get("apollo_id"):
            lines.append(f"Apollo organisation matched (id {evidence['apollo_id']})")
        if evidence.get("url"):
            lines.append(f"Website checked: {evidence['url']}")
        lines.append("OpenAI read that evidence package and proposed company labels (not the numeric score)")
    else:
        lines.append(
            "Company priority / fit / tier came from the already-approved HubSpot company record "
            f"(priority {item.get('priority') or '—'}, fit {item.get('fit') or '—'}, "
            f"tier {item.get('tier') or '—'})"
        )
        lines.append("No new Apollo company research was needed for this company")
    return lines


def flag_sentences(flags) -> list[str]:
    out = []
    for flag in flags or []:
        meaning = FLAG_MEANING.get(flag)
        if meaning:
            out.append(f"{flag}: {meaning}")
        else:
            out.append(str(flag))
    return out


def explain_gate(gate, band, score, base, priority, fit, persona, seniority, zero) -> list[str]:
    lines = []
    if zero:
        lines.append(
            f"A hard zero override was applied ({', '.join(zero)}), so the final score became 0 "
            f"even though the added-up base was {base}."
        )
        lines.append(f"Priority band: {band}.")
        return lines

    lines.append(
        f"Code first added the five point values to a base score of {base}."
    )
    if gate == "p1":
        lines.append(
            "Gate P1 applied because company priority is A, fit is A or B, persona is A, "
            f"and seniority is one of Director / Head / VP / C-suite / Manager "
            f"(this contact: {seniority})."
        )
        lines.append(
            f"Under the P1 gate the final score is at least 80. Result: final score {score} ({band})."
        )
    elif gate == "p2":
        lines.append(
            "Gate P2 applied because company priority is A or B, fit is A or B, and persona is A or B, "
            "but the contact did not fully meet the stricter P1 seniority / persona combination."
        )
        lines.append(
            f"Under the P2 gate the final score is kept between 60 and 79. Result: final score {score} ({band})."
        )
    elif gate == "p3":
        lines.append(
            "Gate P3 applied because the company/contact mix did not meet P1 or P2 rules "
            f"(priority {priority}, fit {fit}, persona {persona}, seniority {seniority})."
        )
        lines.append(
            f"Under the P3 gate the final score is capped at 59. Result: final score {score} ({band})."
        )
    else:
        lines.append(f"Gate {gate} produced final score {score} ({band}).")
    return lines


def explain_eligibility(eligibility, reasons, flags) -> list[str]:
    lines = []
    reason_text = ", ".join(reasons or []) or "no extra reason listed"
    if eligibility == "Review":
        lines.append(
            f"Sequence eligibility would be Review ({reason_text}). "
            "That means Render should look at the labels before enrolment."
        )
        if "gate_not_approved" in (flags or []):
            lines.append(
                "Because Render classifications approved would be No, new research stays in Review "
                "until someone at Render marks the company/contact classifications as approved."
            )
    elif eligibility == "Do Not Enrol":
        lines.append(
            f"Sequence eligibility would be Do Not Enrol ({reason_text}). "
            "The contact would not be put into the outreach sequence on this score."
        )
    elif eligibility == "Eligible":
        lines.append(
            f"Sequence eligibility would be Eligible ({reason_text}). "
            "Subject to Render’s enrolment process, this contact could enter the sequence."
        )
    else:
        lines.append(f"Sequence eligibility would be {eligibility} ({reason_text}).")
    return lines


def company_field_rows(cprops: dict) -> list[tuple[str, str]]:
    labels = {
        "render_company_priority": "Render company priority",
        "render_fit_grade": "Render fit grade",
        "render_company_tier": "Render company tier",
        "render_commercial_status": "Render commercial status",
        "render_company_explanation": "Render company explanation",
        "render_review_flags": "Render review flags",
        "render_evidence_summary": "Render evidence summary",
        "render_last_classified_at": "Render last classified",
        "render_classification_version": "Render classification version",
        "render_classifications_approved": "Render classifications approved",
        "render_target_industry": "Render target industry",
    }
    rows = []
    for key, label in labels.items():
        value = cprops.get(key)
        if value in (None, ""):
            continue
        rows.append((label, str(value)))
    if not rows:
        rows.append(
            (
                "(no company field changes proposed)",
                "Company labels were already approved. Only target industry is added when it was missing.",
            )
        )
    return rows


def contact_field_rows(props: dict) -> list[tuple[str, str]]:
    labels = {
        "render_score_requested": "Render score requested",
        "render_contact_score": "Render Contact Score",
        "render_base_score": "Render base score",
        "render_priority": "Render Priority",
        "render_gate": "Render score gate",
        "render_sequence_eligibility": "Render sequence eligibility",
        "render_eligibility_reason": "Render eligibility reason",
        "render_persona_fit": "Render persona fit",
        "render_seniority": "Render seniority",
        "render_target_industry": "Render target industry",
        "render_score_explanation": "Render score explanation",
        "render_review_flags": "Render review flags",
        "render_component_breakdown": "Render component breakdown",
        "render_classifications_approved": "Render classifications approved",
        "render_last_scored_at": "Render last scored",
        "render_rule_version": "Render rule version",
    }
    rows = []
    for key, label in labels.items():
        value = props.get(key)
        if value in (None, ""):
            continue
        rows.append((label, str(value)))
    return rows


def table_html(rows: list[tuple[str, str]]) -> str:
    body = "".join(
        f"<tr><td class='field'>{esc(label)}</td><td class='value'>{nl(value)}</td></tr>"
        for label, value in rows
    )
    if not body:
        body = "<tr><td colspan='2'>None</td></tr>"
    return (
        "<table>"
        "<thead><tr><th>Field</th><th>Value that would be written</th></tr></thead>"
        f"<tbody>{body}</tbody>"
        "</table>"
    )


def outcome_card(
    title: str,
    value,
    meaning: str,
    points,
    sourced_from: str,
) -> str:
    points_bit = f"<p class='pts'><strong>Points:</strong> {esc(points)}</p>" if points is not None else ""
    return f"""
      <div class="outcome">
        <h5>{esc(title)} → <span>{esc(value)}</span></h5>
        <p><strong>Meaning:</strong> {esc(meaning)}</p>
        <p><strong>Where this came from:</strong> {esc(sourced_from)}</p>
        {points_bit}
      </div>
    """


def render_contact(result: dict, path: str, fallback_priority, fallback_fit, fallback_tier) -> str:
    item = result["input"]
    log = result.get("log") or {}
    props = result.get("contact_properties") or {}
    cprops = result.get("company_properties") or {}
    comps = result.get("components") or {}
    zero = result.get("zero_reasons") or []
    evidence = parse_evidence(cprops.get("render_evidence_summary") or "")

    persona = props.get("render_persona_fit") or "—"
    seniority = props.get("render_seniority") or "—"
    priority = cprops.get("render_company_priority") or item.get("priority") or fallback_priority
    fit = cprops.get("render_fit_grade") or item.get("fit") or fallback_fit
    tier = cprops.get("render_company_tier") or item.get("tier") or fallback_tier
    commercial = cprops.get("render_commercial_status") or "—"
    score = log.get("final_score")
    base = log.get("base_score")
    gate = log.get("gate")
    band = log.get("priority")
    eligibility = log.get("eligibility")
    flags = log.get("review_flags") or []
    industry = log.get("target_industry") or "—"

    if path == "unclassified_company":
        company_source = (
            "New research for this company: HubSpot fields"
            + (", Apollo" if "apollo" in evidence.get("sources", "") else "")
            + (", website text" if "public" in evidence.get("sources", "") else "")
            + ", then OpenAI proposed the company labels"
        )
        if evidence.get("scale_source") == "apollo":
            tier_source = (
                f"Apollo scale figures (employees={evidence.get('employees', '—')}, "
                f"revenue={evidence.get('revenue', '—')}); OpenAI / code assigned tier {tier}"
            )
        else:
            tier_source = company_source
        priority_source = company_source
        fit_source = company_source
    else:
        company_source = (
            "Already approved on the HubSpot company record from the earlier spreadsheet import "
            "(no new Apollo/OpenAI company research)"
        )
        priority_source = company_source
        fit_source = company_source
        tier_source = company_source

    persona_source = (
        f"HubSpot job title “{item.get('jobtitle') or '—'}”, classified by OpenAI into a persona grade"
    )
    if "persona_forced_product_marketing_buyer" in flags:
        persona_source += "; then forced to A because the title includes Product Marketing (Mark’s rule)"
    seniority_source = (
        f"HubSpot job title “{item.get('jobtitle') or '—'}”, classified by OpenAI into a seniority label"
    )

    industry_source = (
        "Chosen from HubSpot / Apollo industry text using Render’s Aerospace vs Manufacturing keyword rules"
    )

    outcomes = [
        outcome_card(
            "Company priority",
            priority,
            PRIORITY_MEANING.get(str(priority), "company pursuit grade"),
            comps.get("company_priority"),
            priority_source,
        ),
        outcome_card(
            "Render fit",
            fit,
            FIT_MEANING.get(str(fit), "relevance of the company to Render’s services"),
            comps.get("render_fit"),
            fit_source,
        ),
        outcome_card(
            "Company tier",
            tier,
            TIER_MEANING.get(str(tier), "company size band"),
            comps.get("company_tier"),
            tier_source,
        ),
        outcome_card(
            "Persona",
            persona,
            PERSONA_MEANING.get(str(persona), "how well the person’s role matches a buyer"),
            comps.get("persona_fit"),
            persona_source,
        ),
        outcome_card(
            "Seniority",
            seniority,
            SENIORITY_MEANING.get(str(seniority), "how senior the person is"),
            comps.get("seniority"),
            seniority_source,
        ),
    ]

    add_up = (
        f"{comps.get('company_priority', 0)} + {comps.get('render_fit', 0)} + "
        f"{comps.get('persona_fit', 0)} + {comps.get('seniority', 0)} + "
        f"{comps.get('company_tier', 0)} = base {base}"
        if comps
        else f"Base score {base}"
    )

    gate_lines = explain_gate(gate, band, score, base, priority, fit, persona, seniority, zero)
    eligibility_lines = explain_eligibility(eligibility, log.get("eligibility_reasons"), flags)
    flag_lines = flag_sentences(flags)

    commercial_html = ""
    if commercial not in ("—", None, ""):
        commercial_html = (
            f"<p><strong>Commercial status:</strong> {esc(commercial)}. "
            "This is a separate label from priority/fit (for example Standard vs Public Procurement).</p>"
        )

    company_why = cprops.get("render_company_explanation") or ""
    company_why_html = (
        f"<div class='why'><h5>Why the company was labelled this way</h5><p>{nl(company_why)}</p></div>"
        if company_why
        else ""
    )

    full_explanation = props.get("render_score_explanation") or result.get("explanation") or ""
    full_explanation_html = (
        f"<div class='why'><h5>Full stored explanation text</h5><p>{nl(full_explanation)}</p></div>"
        if full_explanation
        else ""
    )

    return f"""
        <article class="contact">
          <h3>Contact: {esc(item.get('name') or '(no name)')}</h3>
          <p class="meta">
            HubSpot contact ID {esc(item['contact_id'])} ·
            job title <em>{esc(item.get('jobtitle') or '—')}</em> ·
            email <em>{esc(item.get('email') or '—')}</em>
          </p>

          <h4>Full scoring breakdown</h4>
          <p class="intro">
            OpenAI only suggests labels. The numeric score is always calculated in code from fixed points.
          </p>
          {''.join(outcomes)}
          {commercial_html}
          <p><strong>Target industry:</strong> {esc(industry)}. <em>Source:</em> {esc(industry_source)}.</p>
          {company_why_html}

          <div class="math">
            <h5>How the number was calculated</h5>
            <p><strong>1. Add the points:</strong> {esc(add_up)}</p>
            <ol>{''.join(f'<li>{esc(line)}</li>' for line in gate_lines)}</ol>
            <ol start="{len(gate_lines) + 2}">{''.join(f'<li>{esc(line)}</li>' for line in eligibility_lines)}</ol>
          </div>

          <p class="scoreline"><strong>Result:</strong> score {esc(score)} · {esc(band)} · eligibility {esc(eligibility)}</p>
          <p><strong>Eligibility reason:</strong> {esc((log.get('eligibility_reason') or '—'))}</p>
          <div class="flags">
            <strong>Review flags:</strong>
            <ul>{''.join(f'<li>{esc(line)}</li>' for line in flag_lines) if flag_lines else '<li>None</li>'}</ul>
          </div>
          {full_explanation_html}

          <h4>Contact fields that would be updated</h4>
          {table_html(contact_field_rows(props))}
        </article>
    """


def main() -> None:
    results = json.loads(RESULTS.read_text())
    groups: OrderedDict[str, list] = OrderedDict()
    for result in results:
        groups.setdefault(result["input"]["company_id"], []).append(result)

    sections = []
    toc_items = []
    new_research = 0
    reuse = 0
    bands = {"P1": 0, "P2": 0, "P3": 0, "Zero / QA": 0}
    for result in results:
        band = (result.get("log") or {}).get("priority") or "Zero / QA"
        bands[band] = bands.get(band, 0) + 1

    for index, (company_id, items) in enumerate(groups.items(), 1):
        first = items[0]
        item = first["input"]
        cprops = first.get("company_properties") or {}
        log = first.get("log") or {}
        path = item["path"]
        if path == "unclassified_company":
            new_research += 1
        else:
            reuse += 1

        company_name = item.get("company") or "(no company name on record)"
        company_priority = cprops.get("render_company_priority") or item.get("priority") or "—"
        company_fit = cprops.get("render_fit_grade") or item.get("fit") or "—"
        company_tier = cprops.get("render_company_tier") or item.get("tier") or "—"
        commercial = cprops.get("render_commercial_status") or "—"
        target_industry = log.get("target_industry") or cprops.get("render_target_industry") or "—"
        evidence = parse_evidence(cprops.get("render_evidence_summary") or "")
        company_explanation = cprops.get("render_company_explanation") or ""
        company_flags = cprops.get("render_review_flags") or ""

        used = source_list(path, item, cprops, evidence)

        conclusion_bits = [
            f"Priority <strong>{esc(company_priority)}</strong> — {esc(PRIORITY_MEANING.get(str(company_priority), 'pursuit grade'))}",
            f"Fit <strong>{esc(company_fit)}</strong> — {esc(FIT_MEANING.get(str(company_fit), 'service relevance'))}",
            f"Tier <strong>{esc(company_tier)}</strong> — {esc(TIER_MEANING.get(str(company_tier), 'size band'))}",
            f"Commercial status <strong>{esc(commercial)}</strong>",
            f"Target industry <strong>{esc(target_industry)}</strong>",
        ]

        explanation_html = ""
        if company_explanation:
            explanation_html = (
                "<div class='why'><h4>Full company explanation from the model</h4>"
                f"<p>{nl(company_explanation)}</p></div>"
            )
        flags_html = ""
        if company_flags:
            flag_items = flag_sentences(re.split(r"[;|]", company_flags))
            flags_html = (
                "<p><strong>Company review flags:</strong></p><ul>"
                + "".join(f"<li>{esc(line)}</li>" for line in flag_items)
                + "</ul>"
            )

        contact_html = "".join(
            render_contact(result, path, company_priority, company_fit, company_tier) for result in items
        )
        contact_word = "contacts" if len(items) != 1 else "contact"

        toc_items.append(
            f"<li><a href='#company-{index}'>{esc(company_name)}</a> "
            f"<span>({len(items)} {contact_word} · {esc(path_label(path))})</span></li>"
        )

        sections.append(
            f"""
    <section class="company" id="company-{index}">
      <header>
        <p class="eyebrow">Record group {index} of {len(groups)}</p>
        <h2>{esc(company_name)}</h2>
        <p class="meta">HubSpot company ID {esc(company_id)} · {esc(path_label(path))} · {len(items)} {contact_word} in this dry run</p>
      </header>

      <div class="box">
        <h3>What this path means</h3>
        <p>{esc(explain_path(path))}</p>
      </div>

      <div class="box">
        <h3>Information used about the company</h3>
        <ul>{''.join(f'<li>{esc(line)}</li>' for line in used)}</ul>
      </div>

      <div class="box">
        <h3>Company conclusions</h3>
        <ul>{''.join(f'<li>{bit}</li>' for bit in conclusion_bits)}</ul>
        {explanation_html}
        {flags_html}
      </div>

      <div class="box">
        <h3>Company fields that would be updated</h3>
        {table_html(company_field_rows(cprops))}
        <p class="note">This was a read-only dry run. Nothing was written to HubSpot.</p>
      </div>

      <h3 class="contacts-heading">Associated {contact_word} in this dry run</h3>
      {contact_html}
    </section>
            """
        )

    band_line = (
        f"{bands.get('P1', 0)} would be P1, {bands.get('P2', 0)} would be P2, "
        f"{bands.get('P3', 0)} would be P3, {bands.get('Zero / QA', 0)} would be Zero / QA"
    )

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Render scoring dry run — unscored sample</title>
<style>
  :root {{
    --ink: #1a1a1a;
    --muted: #5c5c5c;
    --line: #d9d9d9;
    --bg: #f7f5f1;
    --card: #ffffff;
    --accent: #0b3d2e;
    --soft: #e8f0ec;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    font-family: "Source Serif 4", "Iowan Old Style", Palatino, "Book Antiqua", Georgia, serif;
    color: var(--ink);
    background: var(--bg);
    line-height: 1.55;
  }}
  .wrap {{ max-width: 960px; margin: 0 auto; padding: 40px 20px 80px; }}
  h1 {{ font-size: 2rem; line-height: 1.15; margin: 0 0 12px; color: var(--accent); }}
  h2 {{ font-size: 1.55rem; margin: 0 0 8px; }}
  h3 {{ font-size: 1.15rem; margin: 0 0 8px; }}
  h4 {{ font-size: 1.02rem; margin: 18px 0 8px; }}
  h5 {{ font-size: 0.98rem; margin: 0 0 6px; font-family: "IBM Plex Sans", "Segoe UI", sans-serif; }}
  h5 span {{ color: var(--accent); }}
  p {{ margin: 0 0 10px; }}
  .lede {{ color: var(--muted); font-size: 1.05rem; margin-bottom: 24px; }}
  .summary, .toc, .company {{
    background: var(--card);
    border: 1px solid var(--line);
    padding: 18px 20px;
    margin-bottom: 28px;
  }}
  .company {{ padding: 28px 24px; margin-bottom: 36px; }}
  .summary ul, .box ul, .contact ol, .flags ul, .math ol {{ margin: 8px 0 0; padding-left: 1.2rem; }}
  .summary li, .box li, .contact li, .flags li, .math li {{ margin: 4px 0; }}
  .toc {{ background: var(--soft); }}
  .toc ol {{ margin: 8px 0 0; padding-left: 1.3rem; }}
  .toc li {{ margin: 6px 0; }}
  .toc a {{ color: var(--accent); }}
  .toc span {{ color: var(--muted); font-size: 0.92rem; }}
  .eyebrow {{
    text-transform: uppercase;
    letter-spacing: 0.06em;
    font-size: 0.75rem;
    color: var(--muted);
    margin: 0 0 6px;
    font-family: "IBM Plex Sans", "Segoe UI", sans-serif;
  }}
  .meta {{
    color: var(--muted);
    font-size: 0.95rem;
    margin-bottom: 16px;
    font-family: "IBM Plex Sans", "Segoe UI", sans-serif;
  }}
  .box {{ border-top: 1px solid var(--line); padding: 14px 0; }}
  table {{
    width: 100%;
    border-collapse: collapse;
    table-layout: fixed;
    font-family: "IBM Plex Sans", "Segoe UI", sans-serif;
    font-size: 0.92rem;
    margin-top: 8px;
  }}
  th, td {{
    border: 1px solid var(--line);
    padding: 10px 12px;
    text-align: left;
    vertical-align: top;
  }}
  th {{ background: #f0eee8; }}
  td.field {{ width: 28%; font-weight: 600; word-break: break-word; }}
  td.value {{
    width: 72%;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    word-break: break-word;
  }}
  .contact {{
    border: 1px solid var(--line);
    padding: 16px;
    margin: 14px 0 0;
    background: #fcfcfa;
  }}
  .contacts-heading {{ margin-top: 22px; }}
  .intro {{ color: var(--muted); }}
  .outcome {{
    border: 1px solid var(--line);
    background: #fff;
    padding: 12px 14px;
    margin: 10px 0;
  }}
  .pts {{ margin-bottom: 0; }}
  .math {{
    border-left: 3px solid var(--accent);
    padding: 8px 0 8px 14px;
    margin: 14px 0;
    background: var(--soft);
  }}
  .why {{
    margin: 12px 0;
    padding: 12px 14px;
    background: #fff;
    border: 1px solid var(--line);
  }}
  .scoreline {{ margin-top: 12px; }}
  .flags {{ color: var(--ink); }}
  .note {{ color: var(--muted); font-size: 0.9rem; margin-top: 10px; }}
  footer {{
    color: var(--muted);
    font-size: 0.85rem;
    font-family: "IBM Plex Sans", "Segoe UI", sans-serif;
  }}
</style>
</head>
<body>
  <div class="wrap">
    <h1>Render scoring dry run</h1>
    <p class="lede">
      Read-only sample of unscored HubSpot contacts.
      Nothing was written back to HubSpot. Each company is shown first, then each contact with a full
      breakdown of where every label came from and how the score was calculated.
    </p>

    <div class="summary">
      <h3>Sample at a glance</h3>
      <ul>
        <li><strong>22 contacts</strong> assessed from about 22,872 unscored contacts in the portal</li>
        <li><strong>{new_research}</strong> companies needed new research (Apollo + OpenAI)</li>
        <li><strong>{reuse}</strong> companies already had approved classifications (labels reused)</li>
        <li>Results across contacts: {esc(band_line)}</li>
        <li>New classifications stay unapproved until Render sets <em>Render classifications approved</em> to Yes</li>
      </ul>
    </div>

    <div class="toc">
      <h3>Jump to a company</h3>
      <ol>{''.join(toc_items)}</ol>
    </div>

    {''.join(sections)}

    <footer>
      Generated from local read-only dry run · rule version 2026-12-03.v2 · prompt version 2026-11-04.v1 · no HubSpot writes · table values shown in full
    </footer>
  </div>
</body>
</html>
"""
    OUT.write_text(html)
    print(f"wrote {OUT} ({OUT.stat().st_size} bytes, {len(groups)} companies)")


if __name__ == "__main__":
    main()
