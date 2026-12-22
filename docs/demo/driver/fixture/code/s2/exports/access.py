"""Who may export stock adjustments (INVENTORY-F1, S-2)."""
from __future__ import annotations

from collections.abc import Iterable, Mapping

from exports.stock_adjustments import export_csv

FINANCE = "finance"


class Forbidden(Exception):
    """The caller is outside finance: the answer is 403 and nothing is exported."""

    status = 403


def export_for(user: Mapping[str, object], adjustments: Iterable[Mapping[str, object]], month: str) -> str:
    if FINANCE not in set(user.get("roles") or ()):  # type: ignore[arg-type]
        raise Forbidden("only finance may export stock adjustments")
    return export_csv(adjustments, month)
