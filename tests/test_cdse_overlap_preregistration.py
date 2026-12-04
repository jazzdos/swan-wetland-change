"""The CDSE overlap pre-registration in LEARNINGS.md and its floor amendment.

These tests pin the amendment's place and fixed terms and ADR 0018's recorded
answer, so an edit that drops one fails. LEARNINGS.md is append only.
"""

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
LEARNINGS = REPO / "LEARNINGS.md"
ADR_0018 = REPO / "docs" / "decisions" / "0018-cdse-baseline-0510-for-the-2022-gap.md"
HEADING = "## Pre-registered rules (CDSE overlap, 2026-12-04)"
AMENDMENT = "### Amendment (2026-12-04): minimum-sample floor"
PROCESS = (
    "Process. The comparison script and its tests are committed"
    " before the decision run."
)

FIXED_PHRASES = (
    "No overlap data has been measured",
    "did not exist and st-59c8 had not run",
    "Floor (item 1, adopted)",
    "the distinct matched acquisitions those rows come from",
    "The floor is checked before O1 to O3",
    "With fewer than 30 matched rows, or fewer than 10 such acquisitions, the"
    " overlap is inconclusive rather than pass or fail",
    "ADR 0018 records the two counts and the inconclusive result and stays Proposed",
    "O1 to O3 are reported for context only",
    "whether to rerun is Jarrod's decision",
    "This includes a run with no matched rows, which the edge case above counted"
    " as a failure; below the floor that edge case no longer applies.",
    "a rule that cannot be computed does not hold",
    "Clear mask (item 2, declined)",
    "`clear_mask(scl, green, nir, swir16)`",
    "were written in ADR 0018 by st-3c22",
    "The orchestrator recommended adopting them and declining item 2",
    'Jarrod replied "approve recommended" on 2026-12-04',
)

ADR_PHRASES = (
    'Answered 2026-12-04: Jarrod replied "approve recommended"',
    "Item 1 is adopted with the example values, at least 30 matched rows from at"
    " least 10 matched acquisitions",
    "Amendment (2026-12-04): minimum-sample floor",
    "Item 2 is declined",
    "Minimum-sample floor, checked before O1 to O3",
)


def _flat(text: str) -> str:
    return " ".join(text.split())


def _text() -> str:
    return LEARNINGS.read_text(encoding="utf-8")


def _section() -> str:
    text = _text()
    assert HEADING in text, f"LEARNINGS.md has no {HEADING!r} heading"
    start = text.index(HEADING)
    end = text.find("\n## ", start + len(HEADING))
    return text[start:] if end == -1 else text[start:end]


def _amendment() -> str:
    section = _section()
    assert AMENDMENT in section, f"the section has no {AMENDMENT!r} heading"
    start = section.index(AMENDMENT)
    end = section.find("\n### ", start + len(AMENDMENT))
    return section[start:] if end == -1 else section[start:end]


def test_section_and_amendment_are_recorded_once() -> None:
    text = _text()
    assert text.count(HEADING) == 1
    assert text.count(AMENDMENT) == 1
    section = _section()
    assert AMENDMENT in section
    assert section.index(PROCESS) < section.index(AMENDMENT)


def test_amendment_holds_its_fixed_terms() -> None:
    amendment = _flat(_amendment())
    for phrase in FIXED_PHRASES:
        assert phrase in amendment, phrase


def test_adr_0018_records_the_answer_to_both_open_items() -> None:
    adr = _flat(ADR_0018.read_text(encoding="utf-8"))
    for phrase in ADR_PHRASES:
        assert phrase in adr, phrase
    assert adr.index("Open for Jarrod before the decision run") < adr.index(
        "Answered 2026-12-04"
    )
