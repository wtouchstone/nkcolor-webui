"""One reader decides whether an image carries complete Nikon evidence.

Reported defect: the sidebar marked complete scans with the warning glyph, and
Pre-calibration said "Open a scan with complete Nikon capture data." after the
user selected another image.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from browser_harness import CHROME, running_blank_browser

from nkcolor_webui.nikon_evidence import (
    GENERIC_METER_WARNING,
    INCOMPLETE_METER_WARNING,
    nikon_evidence,
    nikon_monochrome,
    nikon_note,
)


STATIC = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "static"
MODULE = STATIC / "nikon-evidence.js"

pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")


@pytest.fixture(scope="module")
def browser():
    with running_blank_browser(profile_prefix="nkcolor-nikon-evidence-") as page:
        page.evaluate(f"(0, eval)({json.dumps(MODULE.read_text())})")
        yield page


def test_the_server_reads_one_answer_for_every_capture():
    builder = {"scanner": {"model": "LS-8000 ED"}, "nikon_builder": {}}
    metered = {"scanner": {"model": "LS-8000 ED"}, "meter": {"method": "nikon-negative"}}
    generic = {"scanner": {"model": "LS-8000 ED"}, "meter": {"method": "average"}}
    other = {"scanner": {"model": "Epson V850"}}

    assert nikon_evidence(builder) == (True, None)
    assert nikon_evidence(metered) == (True, None)
    assert nikon_evidence(generic) == (False, GENERIC_METER_WARNING)
    available, warning = nikon_evidence(other)
    assert available is False
    assert "Epson V850" in warning


def test_a_pipeline_without_nikon_scan_output_is_marked_not_validated():
    """User direction, 2026-11-13: black and white is ported from Nikon's code
    but never compared with Nikon Scan output, so it is marked not validated."""
    colour = {"scanner": {"model": "LS-50 ED"}, "meter": {"method": "nikon-negative"}}
    mono = {"scanner": {"model": "LS-50 ED"}, "meter": {"method": "nikon-monochrome-negative"}}
    generic = {"scanner": {"model": "LS-50 ED"}, "meter": {"method": "average"}}

    assert nikon_note(colour) is None
    assert nikon_note(generic) is None
    assert nikon_evidence(mono) == (True, None)
    assert "LS-50/LS-5000 black and white negative" in nikon_note(mono)
    assert "not been compared with Nikon Scan output" in nikon_note(mono)


def test_a_capture_with_a_short_meter_pass_has_no_exact_nikon_path():
    """User report, 2026-11-18: a meter pass cut to 140 of 558 lines made
    the frame fail with "native meter percentiles failed with status 2"."""
    def manifest(complete):
        return {
            "scanner": {"model": "LS-8000 ED"},
            "meter": {"method": "nikon-negative", "passes": [
                {"number": 1, "complete": True}, {"number": 2, "complete": complete},
            ]},
        }

    assert nikon_evidence(manifest(True)) == (True, None)
    assert nikon_evidence(manifest(False)) == (False, INCOMPLETE_METER_WARNING)


def test_only_an_exact_black_and_white_capture_is_monochrome():
    """User report, 2026-11-17: "these should be monochrome". The flag tells
    the browser to leave the frame to the server's Grayscale mix."""
    mono = {"scanner": {"model": "LS-50 ED"}, "meter": {"method": "nikon-monochrome-negative"}}
    colour = {"scanner": {"model": "LS-50 ED"}, "meter": {"method": "nikon-negative"}}
    generic = {"scanner": {"model": "LS-50 ED"}, "meter": {"method": "average"}}
    assert nikon_monochrome(mono) is True
    assert nikon_monochrome(colour) is False
    assert nikon_monochrome(generic) is False
    assert nikon_monochrome(None) is False


def test_the_browser_never_marks_a_complete_capture(browser):
    result = browser.evaluate(
        """
        (()=>{
          const {captureProblem,exactNikonAvailable,captureHasExactNikon}=
            globalThis.NkcolorNikonEvidence;
          const complete={id:'a',process:'negative',nikon_available:true,
            warning:'stale text',cache_error:null};
          const emulated={id:'b',process:'negative',nikon_available:false,
            warning:'This capture used the generic meter.',cache_error:null};
          const cached={id:'c',process:'negative',nikon_available:true,
            warning:null,cache_error:'Preview fallback'};
          const broken={id:'d',process:'unreadable',nikon_available:false,
            warning:'Could not read',cache_error:null};
          const worked={id:'e',process:'negative',nikon_available:true,
            warning:null,cache_error:null,
            render_warning:"Could not calibrate frame, falling back to Nikon inversion"};
          const items=[complete,emulated,cached,broken];
          return {
            complete:captureProblem(complete),
            emulated:captureProblem(emulated),
            cached:captureProblem(cached),
            broken:captureProblem(broken),
            missing:captureProblem(null),
            worked:captureProblem(worked),
            exact:[complete,emulated].map(exactNikonAvailable),
            byId:['a','b','missing'].map(id=>captureHasExactNikon(items,id)),
          };
        })()
        """
    )

    # A complete capture carries no Nikon mark, even with old warning text.
    assert result["complete"] == {"kind": "", "text": ""}
    assert result["emulated"]["kind"] == "nikon"
    # A preview problem is its own kind, not a Nikon one.
    assert result["cached"] == {"kind": "cache", "text": "Preview fallback"}
    assert result["broken"]["kind"] == "unreadable"
    assert result["missing"] == {"kind": "", "text": ""}
    # A problem the render worked around marks the frame, which still renders
    assert result["worked"] == {
        "kind": "render",
        "text": "Could not calibrate frame, falling back to Nikon inversion",
    }
    assert result["exact"] == [True, False]
    assert result["byId"] == [True, False, False]
