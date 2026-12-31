import pytest

from exports.stock_adjustments import export_csv

ADJUSTMENTS = [
    {"adjusted_at": "2026-03-02T09:00:00", "sku": "SKU-1", "warehouse": "LHR", "delta": -2, "reason": "damaged"},
    {"adjusted_at": "2026-03-17T14:30:00", "sku": "SKU-2", "warehouse": "LHR", "delta": 5, "reason": "recount"},
    {"adjusted_at": "2026-04-01T08:00:00", "sku": "SKU-1", "warehouse": "AMS", "delta": 1, "reason": "recount"},
]


def test_ac_1_1_one_row_per_adjustment_of_the_month():
    lines = export_csv(ADJUSTMENTS, "2026-03").splitlines()
    assert lines[0] == "adjusted_at,sku,warehouse,delta,reason"
    assert len(lines) == 1 + 2


def test_ac_1_1_other_months_are_left_out():
    assert "2026-04-01" not in export_csv(ADJUSTMENTS, "2026-03")


def test_ac_1_1_a_month_is_a_year_and_a_month():
    with pytest.raises(ValueError):
        export_csv(ADJUSTMENTS, "2026-3")
