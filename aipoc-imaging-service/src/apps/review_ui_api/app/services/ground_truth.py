"""Read page_ground_truth for the landing flag and the imaging comparison."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Literal

from app.core.schemas import ImagingPageResult, PageGroundTruth, PageSequenceLabel
from app.services import backend

logger = logging.getLogger("review_ui.ground_truth")

# "skipped": no Skipped answer any more; an old one is an empty cell.
_EMPTY = {"", "na", "n/a", "not found", "not available", "skipped"}

# Which ground truth the screens show: the latest value, whoever wrote it, or
# each page's latest spreadsheet load with manual edits hidden.
GroundTruthSource = Literal["latest", "bulk_upload"]



# Codeable, Non Codeable, Non-Codeable, NonCodeable, non_codeable, Codable …
_CODEABLE = re.compile(r"\b(?:(non)[\s_-]*)?code?able\b", re.IGNORECASE)


def spell_codeable(value: str | None) -> str | None:
    """Codable / Non-Codable, however a sheet, an older run, or an older
    ground-truth row spelled it. Blank and NA stay empty."""
    text = clean_label(value)
    if text is None:
        return None
    return _CODEABLE.sub(lambda m: "Non-Codable" if m.group(1) else "Codable", text)


def clean_label(value: str | None) -> str | None:
    """Blank and NA are an empty ground-truth cell."""
    text = (value or "").strip()
    if text.casefold() in _EMPTY:
        return None
    return text


def yes_no_label(value: str | None) -> str | None:
    """Member name, DOB, member id, and provider signature are only Yes or No, or
    Skipped."""
    raw = (value or "").strip().casefold()
    # Not Found (nothing on the page) is its own answer, not No and not empty.
    if raw == "not found":
        return "Not Found"
    text = clean_label(value)
    if text is None:
        return None
    folded = text.casefold()
    if folded == "skipped":
        return "Skipped"
    if folded in {"yes", "y", "true"}:
        return "Yes"
    if folded in {"no", "n", "false"}:
        return "No"
    return None


def member_label(value: str | None) -> str | None:
    """Member name, DOB and member id: Yes / No / Not Found. Skipped and an empty cell
    (blank, NA, NULL) are stored as Not Found; Provider Signature keeps
    Skipped (``yes_no_label``)."""
    label = yes_no_label(value)
    return "Not Found" if label in (None, "Skipped") else label


def invoice_label(value: str | None, page_type: str | None) -> str | None:
    """Is Invoice; Page Type Invoice makes it Yes."""
    if re.match(r"\s*invoice\b", page_type or "", re.IGNORECASE):
        return "Yes"
    return clean_label(value)


def signature_label(value: str | None) -> str | None:
    """Provider Signature: Yes / No; Skipped is No."""
    if (value or "").strip().casefold() == "skipped":
        return "No"
    return yes_no_label(value)


_SIGNER_NUMBER = re.compile(r"(?:^|(?<=\s))\d+\.\s+")


def credentials_label(value: str | None) -> str:
    """Provider Credentials: the credentials, or Not Found. Blank, NA,
    NULL and Skipped are stored as Not Found. Several signers' numbered lines ("1. MD" /
    "2. NP", as the pipeline shows them) are stored as one list: "MD, NP"; a Not Found line
    is dropped and a repeat is kept once."""
    return signer_list(value) or "Not Found"


def signer_list(value: str | None) -> str | None:
    """Several signers' numbered lines ("1. Dr A" / "2. Dr B", "1. MD 2. NP") as one list
    "Dr A, Dr B"; Not Found / Skipped lines dropped, a repeat kept once; None when empty."""
    text = no_skip_label(value)
    if text is None:
        return None
    parts = [p.strip(" ,;|") for line in text.splitlines() for p in _SIGNER_NUMBER.split(line)]
    kept: list[str] = []
    for part in parts:
        if part and clean_label(part) is not None and part.casefold() != "skipped" and part not in kept:
            kept.append(part)
    return ", ".join(kept) if kept else None


def no_skip_label(value: str | None) -> str | None:
    """Provider name / credentials: a value, or empty; Skipped is empty."""
    text = clean_label(value)
    return None if text is not None and text.casefold() == "skipped" else text


# is_visible, rendering_provider, provider_signature, member_id, and provider_credentials are read
# through to_jsonb so a database created before the column existed returns
# NULL instead of failing the whole lookup.


LABEL_COLUMNS = (
    "member_name", "member_dob", "member_id", "dos_from", "dos_to",
    "encounter_type", "page_type", "codeable",
    "blank_page", "junk_page", "is_invoice", "page_sequence", "rotation",
    "is_visible", "rendering_provider", "provider_signature", "provider_credentials",
    "page_subtype", "provider_specialty", "encounter_label", "tilt", "quality",
    "mirrored", "printed_or_handwritten", "is_duplicate", "handwritten_pct", "note_section",
)


def charts_with_ground_truth(
                             charts: list[str] | None = None) -> set[str]:
    """Chart folder names with at least one page that has a ground-truth value. ``charts``: only these (Cosmos asks
    each chart's own partition instead of scanning every chart's ground truth; 2027-01-02)."""
    try:
        if charts is not None:
            return set(backend.cosmos().ground_truth_page_counts_for(charts))
        return backend.cosmos().charts_with_ground_truth()
    except Exception as exc:
        logger.warning("ground_truth chart lookup failed: %s", exc)
        return set()


def ground_truth_page_counts(
                             charts: list[str] | None = None) -> dict[str, int]:
    """Pages with a ground-truth value, per chart. ``charts``: only
    these (see charts_with_ground_truth)."""
    try:
        if charts is not None:
            return backend.cosmos().ground_truth_page_counts_for(charts)
        counter = getattr(backend.cosmos(), "ground_truth_page_counts", None)
        return counter() if counter else {}
    except Exception as exc:
        logger.warning("ground_truth page count failed: %s", exc)
        return {}


def _page_id(file_name: str) -> int | None:
    stem = Path(file_name).stem
    if stem.isdigit() and int(stem) > 0:
        return int(stem)
    return None


def ground_truth_by_page(
    chart_name: str,
) -> dict[int, PageGroundTruth]:
    if not chart_name:
        return {}
    try:
        return backend.cosmos().ground_truth_by_page(chart_name)
    except Exception as exc:
        logger.warning("ground_truth page lookup failed: %s", exc)
        return {}


def _with_review(truth: PageGroundTruth, reviews: dict[int, tuple[str | None, str | None, str | None]]) -> PageGroundTruth:
    hit = reviews.get(truth.pageNumber)
    if not hit:
        return truth
    return truth.model_copy(update={"reviewedBy": hit[0], "reviewedAt": hit[1], "bulkUploadedAt": hit[2]})


def _ground_truth_from_row(row: tuple) -> PageGroundTruth:
    return PageGroundTruth(
        pageNumber=int(row[0]),
        sourcePageId=row[1],
        memberName=row[2],
        memberDob=row[3],
        dosFrom=row[4],
        dosTo=row[5],
        encounterType=row[6],
        pageType=row[7],
        codeable=spell_codeable(row[8]),
        blankPage=row[9],
        junkPage=row[10],
        isInvoice=row[11],
        pageSequence=row[12],
        rotation=row[13],
        isVisible=row[14],
        renderingProvider=row[15] if len(row) > 15 else None,
        providerSignature=row[16] if len(row) > 16 else None,
        memberId=row[17] if len(row) > 17 else None,
        providerCredentials=row[18] if len(row) > 18 else None,
        pageSubtype=row[19] if len(row) > 19 else None,
        specialty=row[20] if len(row) > 20 else None,
        encounterLabel=row[21] if len(row) > 21 else None,
        tilt=row[22] if len(row) > 22 else None,
        quality=row[23] if len(row) > 23 else None,
        mirrored=row[24] if len(row) > 24 else None,
        printedOrHandwritten=row[25] if len(row) > 25 else None,
        isDuplicate=row[26] if len(row) > 26 else None,
        handwrittenPct=row[27] if len(row) > 27 else None,
        noteSection=row[28] if len(row) > 28 else None,
    )


def _chart_name(folder_id: str) -> str:
    name = (folder_id or "").strip()
    if not name or "/" in name or "\\" in name or name in {".", ".."}:
        raise ValueError("invalid chart name")
    return name


# The page_ground_truth columns a manual save sets, in _UPSERT's parameter order.
_MANUAL_COLUMNS = (
    "member_name", "member_dob", "member_id", "dos_from", "dos_to",
    "encounter_type", "page_type", "codeable",
    "blank_page", "junk_page", "is_invoice",
    "rotation", "is_visible",
    "rendering_provider", "provider_signature", "provider_credentials",
    "page_subtype", "provider_specialty",
    "encounter_label", "tilt", "quality",
    "mirrored", "printed_or_handwritten", "is_duplicate", "handwritten_pct", "note_section",
)


def upsert_page_ground_truth(
    folder_id: str,
    body: PageGroundTruth,
    *,
    user_id: int | None = None,
) -> PageGroundTruth:
    """Insert or update the ground-truth row for one chart page.

    A later manual save of the same page hits the same
    ``(chart_name, page_number)`` key. Columns this screen does not edit
    (page sequence, deleted level, source path) are left as they are.
    The save is also appended to page_ground_truth_entry as a manual_entry. ``user_id``
    (the signed-in user) is stored on both.
    """
    chart = _chart_name(folder_id)
    if body.pageNumber < 1:
        raise ValueError("invalid page number")
    params = (
        chart,
        body.pageNumber,
        clean_label(body.sourcePageId),
        member_label(body.memberName),
        member_label(body.memberDob),
        member_label(body.memberId),
        clean_label(body.dosFrom),
        clean_label(body.dosTo),
        clean_label(body.encounterType),
        clean_label(body.pageType),
        spell_codeable(body.codeable),
        clean_label(body.blankPage),
        clean_label(body.junkPage),
        invoice_label(body.isInvoice, body.encounterType or body.pageType),
        clean_label(body.rotation),
        clean_label(body.isVisible),
        signer_list(body.renderingProvider),
        signature_label(body.providerSignature),
        credentials_label(body.providerCredentials),
        clean_label(body.pageSubtype),
        clean_label(body.specialty),
        clean_label(body.encounterLabel),
        clean_label(body.tilt),
        clean_label(body.quality),
        clean_label(body.mirrored),
        clean_label(body.printedOrHandwritten),
        clean_label(body.isDuplicate),
        clean_label(body.handwrittenPct),
        clean_label(body.noteSection),
    )
    values = dict(zip(_MANUAL_COLUMNS, params[3:]))
    return backend.cosmos().upsert_page_ground_truth(chart, body.pageNumber, params[2], values, user_id)


def save_page_sequences(
    folder_id: str,
    pages: list[PageSequenceLabel],
    *,
    user_id: int | None = None,
) -> dict[int, PageGroundTruth]:
    """Set the ground-truth actual sequence of each page in ``pages``; other labels on
    those pages are left as they are. Each page's change is a manual_entry.
    Returns every ground-truth page of the chart, by page number."""
    chart = _chart_name(folder_id)
    for page in pages:
        if page.pageNumber < 1:
            raise ValueError("invalid page number")
        # : any value is saved; the screen warns when it is
        # not a whole number or J1, J2 … (it is then not scored).
    sequences = [(page.pageNumber, clean_label(page.sourcePageId), clean_label(page.pageSequence)) for page in pages]
    backend.cosmos().save_page_sequences(chart, sequences, user_id)
    return ground_truth_by_page(chart)


def _ground_truth_from_labels(
    page_number: int, source_page_id: str | None, labels: dict
) -> PageGroundTruth:
    def get(column: str) -> str | None:
        value = labels.get(column)
        return None if value is None else str(value)

    return PageGroundTruth(
        pageNumber=int(page_number),
        sourcePageId=source_page_id,
        memberName=get("member_name"),
        memberDob=get("member_dob"),
        memberId=get("member_id"),
        dosFrom=get("dos_from"),
        dosTo=get("dos_to"),
        encounterType=get("encounter_type"),
        pageType=get("page_type"),
        codeable=spell_codeable(get("codeable")),
        blankPage=get("blank_page"),
        junkPage=get("junk_page"),
        isInvoice=get("is_invoice"),
        pageSequence=get("page_sequence"),
        rotation=get("rotation"),
        isVisible=get("is_visible"),
        renderingProvider=get("rendering_provider"),
        providerSignature=get("provider_signature"),
        providerCredentials=get("provider_credentials"),
        pageSubtype=get("page_subtype"),
        specialty=get("provider_specialty"),
        encounterLabel=get("encounter_label"),
        tilt=get("tilt"),
        quality=get("quality"),
        mirrored=get("mirrored"),
        printedOrHandwritten=get("printed_or_handwritten"),
        isDuplicate=get("is_duplicate"),
        handwrittenPct=get("handwritten_pct"),
        noteSection=get("note_section"),
    )


def ground_truth_charts() -> list[str]:
    """Every chart with at least one ground-truth page."""
    return backend.cosmos().ground_truth_charts()


def ground_truth_labels(
    chart_names: list[str],
    source: GroundTruthSource = "latest",
) -> list[tuple[str, int, dict]]:
    """(chart, page number, labels keyed by page_ground_truth column) for the
    given charts: the latest values, or each page's latest bulk upload."""
    return backend.cosmos().ground_truth_labels(chart_names, source)


def bulk_ground_truth(
    pages: list[ImagingPageResult],
    chart_name: str,
) -> list[ImagingPageResult]:
    """Each page's ground truth as of its latest bulk upload; a page with no
    bulk upload shows none, so manual edits are hidden."""
    if (not chart_name):
        return pages
    try:
        bulk = backend.cosmos().latest_bulk_labels([chart_name])
    except Exception as exc:
        logger.warning("page_ground_truth_entry lookup failed: %s", exc)
        return pages
    out: list[ImagingPageResult] = []
    for page in pages:
        number = _page_id(page.fileName)
        hit = bulk.get((chart_name, number)) if number is not None else None
        truth = (
            _ground_truth_from_labels(number, hit[0].get("source_page_id"), hit[0])
            if hit
            else None
        )
        out.append(page.model_copy(update={"groundTruth": truth}))
    return out


def attach_ground_truth(
    pages: list[ImagingPageResult],
    chart_name: str,
) -> list[ImagingPageResult]:
    """Match each page file stem (1.jpg / 1.png / 1.tif) to ground-truth Id."""
    by_page = ground_truth_by_page(chart_name)
    if not by_page:
        return pages
    attached: list[ImagingPageResult] = []
    for page in pages:
        number = _page_id(page.fileName)
        hit = by_page.get(number) if number is not None else None
        if hit is None:
            attached.append(page)
        else:
            attached.append(page.model_copy(update={"groundTruth": hit}))
    return attached
