"""The encounter grouping the pipeline stages in ``<chart>/staging/continuity.json``.

The ``encounter_type`` stage appends ``encounters`` (one entry per encounter: its pages,
page family, DOS and the one decision its pages carry). Doc Summary builds from it; a
chart without it (older runs, Production Mode without the workspace) falls back to
deriving encounters from ``document_seq``. Production Mode reads the same grouping from
``encounter_type_results`` (:func:`load_encounters_from_db`).
"""

from __future__ import annotations

import logging

from app.core.schemas import StagedEncounter

logger = logging.getLogger(__name__)


# encounter_type_results.encounter_type -> the label review-ui shows.
_LABELS = {
    "outpatient_f2f": "Outpatient (F2F)",
    "outpatient_tele": "Outpatient (Tele)",
    "inpatient": "Inpatient",
    "home": "Home",
    "not_applicable": "",  # 2026-11-02 (user): not a visit document -> blank
}


def load_encounters_from_db(folder_id: str) -> list[StagedEncounter]:
    """Production Mode: the encounter grouping from ``encounter_type_results`` (its
    ``encounter_seq`` and decision columns); [] when the columns are missing or the
    database cannot be read (logged, never raises)."""
    from app.services import backend

    try:
        return backend.cosmos().encounters(folder_id, _LABELS)
    except Exception as exc:
        logger.warning("encounter grouping unreadable for %s: %s", folder_id, exc)
        return []
