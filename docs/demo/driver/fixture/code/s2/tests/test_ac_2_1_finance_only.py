import pytest

from exports.access import Forbidden, export_for

ROWS = [{"adjusted_at": "2026-03-02T09:00:00", "sku": "SKU-1", "warehouse": "LHR", "delta": -2, "reason": "damaged"}]


def test_ac_2_1_outside_finance_gets_403_and_nothing():
    with pytest.raises(Forbidden) as refused:
        export_for({"name": "sam", "roles": ["warehouse"]}, ROWS, "2026-03")
    assert refused.value.status == 403


def test_ac_2_1_finance_may_export():
    assert "SKU-1" in export_for({"name": "fatima", "roles": ["finance"]}, ROWS, "2026-03")
