"""Run / Batch defaults for charts whose path has no RunN / BatchN segment."""

from __future__ import annotations

import logging
from typing import Optional

logger = logging.getLogger("review_ui.chart_run_batch")


# Paths with no RunN / BatchN segment store and display these.
DEFAULT_RUN_ID = "Test"
DEFAULT_BATCH_ID = "Test"


def with_run_batch_default(
    run_id: Optional[str],
    batch_id: Optional[str],
) -> tuple[str, str]:
    """Fill a missing run or batch. ``Run1`` / ``B1`` are kept; blanks become Test."""
    return (
        (run_id or "").strip() or DEFAULT_RUN_ID,
        (batch_id or "").strip() or DEFAULT_BATCH_ID,
    )


