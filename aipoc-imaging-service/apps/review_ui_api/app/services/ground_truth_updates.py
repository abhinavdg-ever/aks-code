"""Who last updated each ground-truth tab of a chart, and when (2026-10-28, user).

Page Details and Sequencing read page_ground_truth_entry (a sequence-only save counts for
Sequencing alone); Encounter reads encounter_review; Rejection Rules reads
chart_ground_truth. A tab no one has saved by hand shows the chart's latest spreadsheet
load: "Last Updated By Bulk Upload on X".

``missing`` lists what the review still lacks (2026-10-29, user), warned about before the
chart is marked Reviewed: pages with no Page Details labels, pages with no sequence, no
encounters saved, no member decision.
"""

from __future__ import annotations

from app.core.schemas import ChartGroundTruthUpdates
from app.services import backend
from app.services.ground_truth import _chart_name

def ground_truth_updates(
    folder_id: str
) -> ChartGroundTruthUpdates:
    chart = _chart_name(folder_id)
    return backend.cosmos().ground_truth_updates(chart)
