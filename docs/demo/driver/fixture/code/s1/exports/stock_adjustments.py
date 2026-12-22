"""A month's stock adjustments as CSV (INVENTORY-F1, S-1)."""
from __future__ import annotations

import csv
import io
from collections.abc import Iterable, Mapping

COLUMNS = ("adjusted_at", "sku", "warehouse", "delta", "reason")


def month_rows(adjustments: Iterable[Mapping[str, object]], month: str) -> list[Mapping[str, object]]:
    """The adjustments of one month (YYYY-MM), in the order they were made."""
    return sorted((a for a in adjustments if str(a["adjusted_at"]).startswith(month)),
                  key=lambda a: str(a["adjusted_at"]))


def export_csv(adjustments: Iterable[Mapping[str, object]], month: str) -> str:
    """One row per adjustment of the month, with a header row."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(COLUMNS)
    for row in month_rows(adjustments, month):
        writer.writerow([row[name] for name in COLUMNS])
    return out.getvalue()
