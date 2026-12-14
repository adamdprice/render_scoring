import math
from pathlib import Path

import pytest

from render_scoring.normalize import (
    canonical_fit,
    canonical_persona,
    canonical_priority,
    canonical_seniority,
    canonical_tier,
)
from render_scoring.scoring import ScoreInput, score_contact

WORKBOOK = Path(__file__).resolve().parents[1] / (
    "RenderMedia_HubSpot_SINGLE_CONTACT_SCORE_DEFINITIVE_RAILWAY_2026-10-07.numbers"
)


def test_workbook_parity():
    numbers_parser = pytest.importorskip("numbers_parser")
    if not WORKBOOK.exists():
        pytest.skip("definitive workbook is not in the project folder")
    document = numbers_parser.Document(str(WORKBOOK))
    table = document.sheets[0].tables[0]
    mismatches = 0
    for row in range(1, table.num_rows):
        expected = float(table.cell(row, 5).value)
        explanation = str(table.cell(row, 8).value or "")
        result = score_contact(
            ScoreInput(
                company_priority=canonical_priority(table.cell(row, 9).value),
                render_fit=canonical_fit(table.cell(row, 10).value),
                company_tier=canonical_tier(table.cell(row, 11).value),
                persona_fit=canonical_persona(table.cell(row, 12).value),
                seniority=canonical_seniority(table.cell(row, 13).value),
                disqualified=explanation.startswith("Hard exclusion"),
                zero_public_procurement=False,
                legacy_hard_zeros=True,
            )
        )
        if result.final_score != int(math.floor(expected + 0.5)):
            mismatches += 1
            if mismatches <= 5:
                print(table.cell(row, 0).value, result.final_score, expected)
    assert mismatches == 0
