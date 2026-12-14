from render_scoring.history import ScoringHistory
from render_scoring.prompts import PromptStore
from render_scoring.scoring import ScoreInput, score_contact


def test_prompt_export_import_and_revert(tmp_path):
    store = PromptStore(tmp_path / "prompts")
    active = store.active()
    assert "Render Media" in active["system_prompt"]
    exported = store.export_markdown()
    imported = store.import_pack(
        exported.replace("Aerospace and Defence", "Aerospace and Defence (updated)"),
        notes="test import",
        activate=True,
    )
    assert "updated" in store.active()["system_prompt"]
    versions = store.list_versions()
    assert len(versions) >= 2
    older = next(v for v in versions if not v["active"])
    store.activate(older["file"])
    assert "updated" not in store.active()["system_prompt"]
    assert imported["notes"] == "test import"


def test_scoring_history_and_usage(tmp_path):
    history = ScoringHistory(tmp_path / "history.sqlite")
    history.record_run(
        {
            "contact_id": "1",
            "company_id": "2",
            "contact_name": "Ada",
            "company_name": "Safran",
            "jobtitle": "Marketing Director",
            "final_score": 96,
            "priority_band": "P1",
            "eligibility": "Eligible",
            "eligibility_reason": "Passed outreach checks",
            "prompt_version": "t",
            "rule_version": "r",
            "components": {"persona_fit": 30},
        }
    )
    history.record_usage(
        {
            "contact_id": "1",
            "task": "contact",
            "model": "gpt-4.1",
            "prompt_tokens": 100,
            "completion_tokens": 50,
            "total_tokens": 150,
            "cache_hit": False,
            "prompt_version": "t",
        }
    )
    rows = history.search_runs(query="Ada")
    assert len(rows) == 1
    assert rows[0]["final_score"] == 96
    summary = history.usage_summary(30)
    assert summary["total_tokens"] == 150
    assert summary["calls"] == 1


def test_prompt_scoring_metrics_round_trip(tmp_path):
    store = PromptStore(tmp_path / "prompts")
    exported = store.export_markdown()
    assert "## Scoring metrics" in exported
    assert '"priority_points"' in exported

    updated_md = exported.replace('"A": 30', '"A": 35').replace('"p1_min": 80', '"p1_min": 85')
    store.import_pack(updated_md, notes="bumped persona A and p1_min", activate=True)
    cfg = store.active()["scoring_config"]
    assert cfg["persona_points"]["A"] == 35
    assert cfg["p1_min"] == 85

    result = score_contact(
        ScoreInput(
            company_priority="A",
            render_fit="B",
            company_tier="T4",
            persona_fit="A",
            seniority="Manager",
        ),
        config=cfg,
    )
    # 20 + 10 + 35 + 10.5 + 12 = 87.5 -> 88
    assert result.base_score == 88
    assert result.final_score == 88
    assert result.priority_band == "P1"
