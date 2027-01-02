"""Chart confidence for the History list.

The same rule as the frontend's ``confidenceLevel.ts`` (keep the two in step):

*: each counted feature is scored 1-5 from its confidence
  through its table in ``app/data/confidenceScores.json`` (the frontend's copy is identical); the
  page's score is the sum over 5 x features (0-1), weighted (Page Type and Codability 0.5), banded by the page
  zones (High 0.90+, Medium 0.50+, else Low; confidenceScores.json page_zones). The average / penalty rule below is history.

* Features: the accuracy list's seven -- Member Verification (the average of Member Name and
  Member DOB), DOS, Blank / Junk, Page Type, Codability, Provider Signature, Orientation -- each
  from ``imaging_final.confidences``. A Blank / Junk or duplicate page counts Blank / Junk and
  Codability only. High >= 0.80, Medium 0.50-0.80, Low < 0.50.
* Page: the Page Score -- the plain average of the counted features' confidences,
  at least the 20% floor -- is the page's value, and its level is that score banded.
* Chart: the average of its pages' scores, a critical page (CRITICAL_PAGE_TYPES by
  its Final page type) counting twice, banded (High 0.80+, Medium 0.50-0.80, Low under 0.50); was
  the pages' levels weighted High 1.0 / Medium 0.6 / Low 0.
* A page's % is capped by its level: Medium at most 79%, Low at most 49% (LEVEL_CAP).
"""

from __future__ import annotations

import json
import re
from typing import Any, Iterable, Optional

from pathlib import Path

_SCORES = json.loads((Path(__file__).resolve().parents[1] / "data" / "confidenceScores.json").read_text(encoding="utf-8"))
METRIC_SCORES: dict[str, list[list[float]]] = _SCORES["metrics"]
HIGH_AT = float(_SCORES["page_zones"]["high_at"])
LOW_BELOW = float(_SCORES["page_zones"]["medium_at"])
FLOOR = 0.2


def metric_score(key: str, value: float) -> int:
    """A feature's score 1-5 from its confidence (0-1) through its table; 1 under every row."""
    pct = round(float(value) * 10000) / 100
    for lowest, score in METRIC_SCORES.get(key, []):
        if pct >= lowest:
            return int(score)
    return 1


def metric_weight(key: str) -> float:
    """A feature's weight in the page score; 1 when not listed."""
    found = (_SCORES.get("weights") or {}).get(key)
    return float(found) if isinstance(found, (int, float)) else 1.0


def score_level(score: int) -> str:
    """High 5, Medium 4 / 3, Low 2 / 1."""
    return "high" if score >= 5 else "medium" if score >= 3 else "low"
# The % never contradicts the level: Medium at most 79%, Low at most 49%.
LEVEL_CAP = {"high": 1.0, "medium": 0.79, "low": 0.49}

# : a Low page of these Final page types (their family) makes the chart Low, and
# they count twice in its score.
CRITICAL_PAGE_TYPES = ("Discharge Summary", "Operative Note", "Procedure Note")
CHART_WEIGHTS = {"high": 1.0, "medium": 0.6, "low": 0.0}
CRITICAL_WEIGHT = 1.0  # : critical pages no longer x2
JUNK_WEIGHT = 0.5  # : a Junk page counts 0.5

# : a member field with no confidence (not found) reads this; 0.90 since
# , as every Not Found (a DOS with none too).
NOT_FOUND = 0.9
MEMBER_NOT_FOUND = NOT_FOUND
# 2027-01-02 (user: "Not found with found combos ... can't exceed X"): only one of name / DOB found -> at most this.
MEMBER_PARTIAL_CAP = 0.79
# : 5 points off the page's average for each feature below 75%.
PENALTY_BELOW = 0.75
PENALTY_EACH = 0.05
# : Blank / Junk is penalised from below 95% (not 75%).
PENALTY_BELOW_FEATURE = {"blank_junk": 0.95}
FEATURES = ["member", "dos", "blank_junk", "page_type", "codability", "provider", "orientation"]
BLANK_JUNK_FEATURES = {"blank_junk", "codability"}


def page_bucket(value: float, lowest_score: int) -> tuple[str, bool, float]:
    """: (level, very_high, value), no caps. Very High 29+ / 30; High 25+ with no metric
    at 3 or below; Medium 18+ with no metric at 1; Low the rest."""
    zones = _SCORES["page_zones"]
    if value >= zones["very_high_at"]:
        return "high", True, value
    if value >= HIGH_AT and lowest_score >= zones["high_min_score"]:
        return "high", False, value
    if value >= LOW_BELOW and lowest_score >= zones["medium_min_score"]:
        return "medium", False, value
    return "low", False, value


def band(value: float) -> str:
    return "high" if value >= HIGH_AT else "medium" if value >= LOW_BELOW else "low"


# Per-feature cuts (High at, Low below), as the frontend: Orientation High from 90%, Low under 60%
# ; DOS High from 75%; Blank / Junk and Provider Signature High from 99%, Low under 75%. Others: 80% / 50%.
# user; was 95%), Low under 75%. Others: 80% / 50%.
FEATURE_CUTS = {"blank_junk": (0.99, 0.75), "provider": (0.99, 0.75), "orientation": (0.90, 0.60),
                "dos": (0.75, 0.50)}


def band_for(key: str, value: float) -> str:
    """A feature's level: its score's."""
    return score_level(metric_score(key, value))


def _num(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _confidences(value: Any) -> dict[str, Any]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return {}
    return value if isinstance(value, dict) else {}


def is_critical(page_type: Any) -> bool:
    family = str(page_type or "").split(" (")[0].strip().casefold()
    return family in {t.casefold() for t in CRITICAL_PAGE_TYPES}


def is_junk_page(page: dict[str, Any]) -> bool:
    """A page whose Blank / Junk is Yes (Junk), not a Junk / Invoice page."""
    if str(page.get("finalPageType") or page.get("pageType") or "").strip().lower().startswith("invoice"):
        return False
    return bool(re.match(r"\s*yes\s*\(\s*junk", str(page.get("blankOrJunk") or ""), re.IGNORECASE))


def capped_chart_level(level: str, counts: dict[str, int]) -> str:
    """: more than half the pages Low -> Low; fewer than a quarter High -> not High."""
    n = sum(counts.values())
    if not n:
        return level
    if counts["low"] > n / 2:
        return "low"
    if level == "high" and counts["high"] < n / 4:
        return "medium"
    return level


def is_discharge_summary(page_type: Any) -> bool:
    return str(page_type or "").split(" (")[0].strip().lower() == "discharge summary"


def page_level(confidences: Any, blank_junk_or_duplicate: bool,
               measured: Any = None, page_type: Any = None,
               review_fields: Any = None) -> Optional[tuple[str, float, bool]]:
    """(level, mean) of one page, or None when it has no feature with a confidence. ``measured``:
    stage 1's measured confidences, for Orientation when the Final ones lack it (as the
    frontend's fieldValue)."""
    conf = dict(_confidences(confidences))
    orientation = _num(_confidences(measured).get("orientation"))
    if conf.get("orientation") is None and orientation is not None:
        conf["orientation"] = orientation
    values: dict[str, float] = {}
    for key in FEATURES:
        if blank_junk_or_duplicate and key not in BLANK_JUNK_FEATURES:
            continue
        if key == "member":
            # : the average of Name and DOB; one with no confidence (not found) reads
            # MEMBER_NOT_FOUND.
            parts = [MEMBER_NOT_FOUND if v is None else v
                     for v in (_num(conf.get("member_name")), _num(conf.get("member_dob")))]
            # Only on a page the Final stage scored (any confidence of its own).
            value = sum(parts) / len(parts) if any(_num(v) is not None for v in conf.values()) else None
            # 2027-01-02 (user): only one of name / DOB found (the other has no confidence) -> at most MEMBER_PARTIAL_CAP.
            if value is not None and (_num(conf.get("member_name")) is None) != (_num(conf.get("member_dob")) is None):
                value = min(value, MEMBER_PARTIAL_CAP)
            # 2027-01-02 (user): the member LLM answered -- its confidence, Not Found too.
            if _num(conf.get("member_llm")) is not None:
                value = _num(conf.get("member_llm"))
        elif key == "dos":
            # : no DOS (none stored on a scored page) reads NOT_FOUND (0.90).
            value = _num(conf.get(key))
            if value is None and any(_num(v) is not None for v in conf.values()):
                value = NOT_FOUND
        else:
            value = _num(conf.get(key))
        if value is not None:
            # : 4 decimals before banding, as the frontend (round4): 0.79999... is 0.80.
            values[key] = round(value, 4)
            # : the Discharge Summary Codability cap (49%) is undone, as the frontend.
    return _scored(values, page_type)


def _scored(values: dict[str, float], page_type: Any) -> Optional[tuple[str, float, bool]]:
    if not values:
        return None
    # : each feature's score 1-5, the
    # sum over 5 x features is the page's score; its band the level.
    # : weighted -- Page Type and Codability count half (metric_weight).
    # : weighted -- Page Type and Codability count half (metric_weight).
    scores = {k: metric_score(k, v) for k, v in values.items()}
    points = sum(metric_weight(k) * s for k, s in scores.items())
    score = round(points / (5 * sum(metric_weight(k) for k in values)), 4)
    level, _very_high, value = page_bucket(score, min(scores.values()))
    return level, value, is_critical(page_type)


def _found(value: Any) -> bool:
    text = str(value or "").strip().lower()
    return text not in ("", "not found")


def _real_date(value: Any) -> bool:
    return _found(value) and not str(value).strip().startswith("2222")


def view_page_level(page: dict[str, Any]) -> Optional[tuple[str, float, bool]]:
    """One page's (level, score, critical) from a page shaped as the page view sends it
    (ImagingPageResult field names): line for line the frontend's pageConfidence on Final
    (confidenceLevel.ts, finalView.ts), so the History list's chart confidence is the one shown
    inside the chart."""
    final_conf = {k: float(v) for k, v in (page.get("finalConfidences") or {}).items() if _num(v) is not None}
    has_final = page.get("hasFinal") is True
    member_name = page.get("finalMemberName") if has_final else page.get("memberName")
    member_dob = page.get("finalMemberDob") if has_final else page.get("memberDob")
    final_type = page.get("finalPageType")
    duplicate = page.get("isDuplicate") is True
    if str(final_type or page.get("pageType") or "").strip().lower().startswith("invoice"):
        only_bj = duplicate
    else:
        only_bj = duplicate or str(page.get("blankOrJunk") or "").strip().lower().startswith("yes")
    fallback = {"dos": page.get("dosConfidence"), "page_type": page.get("pageTypeConfidence"),
                "blank_junk": page.get("blankJunkConfidence"),
                "orientation": (page.get("measuredConfidences") or {}).get("orientation")}
    values: dict[str, float] = {}
    for key in FEATURES:
        if only_bj and key not in BLANK_JUNK_FEATURES:
            continue
        if key == "member":
            raw = [final_conf.get("member_name"), final_conf.get("member_dob")]
            if not final_conf and all(v is None for v in raw):
                continue
            # 2027-01-02 (user: "let the algo/rerun handle that"): a Not Found field reads what the pipeline stored.
            parts = [_num(raw[0]), _num(raw[1])]
            value: Optional[float] = round(sum(MEMBER_NOT_FOUND if v is None else v for v in parts) / 2, 4)
            if _found(member_name) != _found(member_dob):
                value = min(value, MEMBER_PARTIAL_CAP)
            # 2027-01-02 (user): the member LLM answered -- its confidence, Not Found too.
            if _num(final_conf.get("member_llm")) is not None:
                value = round(float(final_conf["member_llm"]), 4)
        elif key == "dos" and final_conf and not (_real_date(page.get("finalDosFrom")) or _real_date(page.get("dosFrom"))):
            value = NOT_FOUND
        else:
            value = final_conf.get(key)
            if value is None:
                value = _num(fallback.get(key))
            if value is None:
                continue
            value = round(value, 4)
        values[key] = value
    out = _scored(values, final_type)
    # : (level, score, critical, junk) -- a Junk page weighs 0.5 in the chart.
    return None if out is None else (*out, is_junk_page(page))


def nps_level(counts: dict[str, int]) -> dict[str, Any]:
    """{level, value, nps} from High / Medium / Low counts: (High - Low) / n, value (1 + nps) / 2
    with the floor, banded. Pages over their features and charts over their pages alike."""
    n = sum(counts.values())
    nps = (counts["high"] - counts["low"]) / n
    value = round(max(FLOOR, (1 + nps) / 2), 4)
    return {"level": band(value), "value": round(value, 4), "nps": round(nps, 4)}


def chart_level(pages: Iterable[Optional[tuple]]) -> dict[str, Any]:
    """{level, value, reason, counts} of a chart from its pages' (level, value, critical); None =
    a page not scored."""
    counts = {"high": 0, "medium": 0, "low": 0}
    total = weight = 0.0
    for page in pages:
        if page is None:
            continue
        level, critical = page[0], bool(page[2]) if len(page) > 2 else False
        junk = bool(page[3]) if len(page) > 3 else False
        counts[level] += 1
        w = JUNK_WEIGHT if junk else CRITICAL_WEIGHT if critical else 1.0
        # : the page's score (was its level's weight, CHART_WEIGHTS).
        total += float(page[1]) * w
        weight += w
    n = sum(counts.values())
    if not n:
        return {"level": None, "value": None, "reason": None, "counts": counts}
    value = round(max(FLOOR, total / weight), 4)  # rounded first: 80% exactly is High
    # : the level is the score's band, no guardrails.
    level, reason = ("high" if value >= HIGH_AT else "medium" if value >= LOW_BELOW else "low"), ""
    level = capped_chart_level(level, counts)
    return {"level": level, "value": round(value, 4), "reason": reason, "counts": counts}


def for_charts_cosmos(names: list[str]) -> dict[str, dict[str, Any]]:
    from app.services import backend
    from app.store.cosmos import summaries

    found = summaries.current(backend.cosmos(), names)
    out: dict[str, dict[str, Any]] = {}
    for name in names:
        summary = found.get(name)
        if summary is None:
            out[name] = chart_level([])
            continue
        document = summaries.document(summary)
        # The chart view's own pages: scored as the frontend scores them.
        out[name] = chart_level(view_page_level(page.model_dump()) for page in document.pages)
    return out
