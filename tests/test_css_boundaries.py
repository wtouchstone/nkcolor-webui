"""Checks for the proposed split of the browser stylesheet."""

from __future__ import annotations

from collections import Counter
import hashlib
import json
from pathlib import Path
import re

import pytest

from browser_harness import CHROME, running_blank_browser


STATIC = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "static"
STYLE_PARTS = (
    "variables.css",
    "layout.css",
    "components.css",
    "feature-scan.css",
    "feature-precalibration.css",
    "feature-edit.css",
    "responsive.css",
    "layout-overrides.css",
    "components-overrides.css",
    "feature-scan-overrides.css",
    "feature-precalibration-overrides.css",
    "feature-edit-overrides.css",
    "feature-export.css",
    "feature-preferences.css",
    "responsive-overrides.css",
)
STYLES = STATIC / "styles"
INDEX = STATIC / "index.html"

EXPECTED_STYLE_HASHES = {
    # 2026-10-02: the Pre-calibration panel gained the sunlight conversion toggle,
    # then the roll film base and slope-match section.
    # 2026-10-05: the "Not exact" tag left the highlight recovery control.
    # 2026-10-09: "Process roll previews on this device" moved to Preferences;
    # the LCH Hue graph gained Nikon's background, range button, and width;
    # Preferences gained the preview speed table.
    # 2026-10-09 (interface rules): neutral greys; one shared single-line slider
    # row; LCH channel buttons; hue parts in theme colours; histogram readout;
    # one scroll bar in Preferences; folder list error line; the Nikon
    # enhancement fieldset style left index.html; Calibrate Multi-line CCD.
    # 2026-10-09: Curves midpoint triangles; Digital DEE controls enabled.
    # 2026-10-27: banding left Pre-calibration; the Scan panel gained Banding
    # correction and Calibrate banding.
    # 2026-10-29: Basic adjustments became HSL: a Hue/Saturation/Luminance
    # choice and eight color sliders with part tracks (25 new rules).
    # 2026-10-29: Pre-calibration gained Analyze grey scale and its chart
    # (8 new rules), then lost the slope match controls it replaces.
    (1280, 900): {
        "scan": "e882852249579add32b49bed02dff271813c3ac7ad53c6086f5642b02b51f5c6",
        "precalibration": "adc97219dd667bf247b2ba85ca0d8f0ea2c0d52d15d5cabec90594973c0117ec",
        "edit": "ae0ce18c8dc3ca4f57a445504db2a68acd9b81d430b944d1d88b00c3fdfbc9ee",
        "export": "ddd6289f8a8ba68a0aba32b3ad4001fbab4998c0e4fe09cab247ebf1fa3cd8b0",
        "viewer": "1e916992d67eacb74e9cbbadf2eb02da203caed981eeb536e38a90d55f94e054",
    },
    (780, 700): {
        "scan": "5b96de3bef342732d9c74e573fc3318c9c587b21ab8454ab1fe9a07166127cb4",
        "precalibration": "ee3869ac1f994f1b7fe7b1162be352c8bb1aff47dae3733ebb860a1d1b166fa9",
        "edit": "149c7cbd4f7f592b6921ffedac89b360644db1ccd85fab7dac2bda00966c6744",
        "export": "675ca2fa9fd34d39a76d7d5fb95f775c80fb3901510b9ab279a3dee6e62efdaa",
        "viewer": "b186ab6db431c4d129200f9a62da05082f3ed01172ab20f55d77884e577ff67e",
    },
}

pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")


def _rules(source: str):
    """Return exact top-level rules without comments or separator whitespace."""

    source = re.sub(r"/\*.*?\*/", "", source, flags=re.DOTALL)
    rules = []
    start = 0
    depth = 0
    quote = None
    escaped = False
    for index, character in enumerate(source):
        if quote:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == quote:
                quote = None
            continue
        if character in "'\"":
            quote = character
        elif character == "{":
            depth += 1
        elif character == "}":
            depth -= 1
            if depth == 0:
                rule = source[start : index + 1].strip()
                if rule:
                    rules.append(rule)
                start = index + 1
    assert depth == 0
    return rules


def _combined_styles():
    return "\n".join((STYLES / name).read_text() for name in STYLE_PARTS)


def test_live_stylesheet_loads_each_split_part_in_the_verified_order():
    imports = re.findall(r'@import url\("([^"]+)"\);', (STYLES / "index.css").read_text())

    assert imports == list(STYLE_PARTS)
    assert 'href="/static/styles/index.css"' in INDEX.read_text()
    assert 'href="/static/style.css"' not in INDEX.read_text()


def test_legacy_stylesheet_is_retired():
    assert not (STATIC / "style.css").exists()


def test_split_contains_611_unique_rules():
    # 2026-10-05: +2 rules hide the spinner arrows on the frame card's scan index;
    # +1 rule makes the hidden attribute win over every display rule.
    # 2026-10-09: -2 rules for the old sidebar roll-preview toggle; the hue
    # graph's one gradient rule became 6 rules (background, range, width);
    # +3 rules for the Preferences preview speed table; the hue graph's
    # Nikon parts replaced its text controls (8 rules in place of 6).
    # 2026-10-09 (interface rules): +3 shared slider row, +1 scrub cursor in a
    # row, +4 segmented control, +10 hue part colours, +5 histogram readout,
    # +1 Preferences open layout, +1 folder list error; -9 old per-panel
    # slider layouts (edit 6, matrix 1, analog gain 2); +1 enhancement
    # fieldset (was an inline style), +1 disabled select passes the pointer
    # to its label. Net +18.
    # 2026-10-29: +12 for the frame light toggle (6 shared, 2 per card list)
    # and the hover text host of a disabled button (2).
    # 2026-10-30: +3: the light toggle became one of two caption badges
    # (5 shared badge rules and 2 chart colours in place of 4 light rules).
    # 2026-10-30: +8 for the chart target view (3 layout, 5 outlines).
    # 2026-10-30: +29 for "Identify test charts": the card hover label (2),
    # the popout (14), and its guides, patches, and delete controls (13).
    # 2026-10-30: +1: the pressed state of "Identify test charts" and the
    # test chart correction switch.
    # 2026-10-30: -1: four corners replace the level guides in the test
    # chart popout (no warp layer: -2 +1; guide line, pending guide, and
    # handle became the hint, corner outline, and corner handle).
    # 2026-11-06: +6: no text selection on a slider row (2) and plain
    # disabled sliders and switches (4).
    # 2026-11-10: net 0: the shared curve reference lines (2) replace the
    # density reference line and its hue graph rule (2).
    proposed = Counter(_rules(_combined_styles()))

    assert sum(proposed.values()) == 611
    assert len(proposed) == 611
    assert set(proposed.values()) == {1}
    assert all((STYLES / name).read_text().strip() for name in STYLE_PARTS)


@pytest.mark.parametrize(
    ("name", "forbidden"),
    [
        ("feature-scan.css", ("precalibration", "#edit", ".edit-", "export", "preference")),
        ("feature-scan-overrides.css", ("precalibration", "#edit", ".edit-", "export", "preference")),
        ("feature-precalibration.css", (".scan-", "#scan", "#edit", ".edit-", "export", "preference")),
        ("feature-precalibration-overrides.css", (".scan-", "#scan", "#edit", ".edit-", "export", "preference")),
        ("feature-edit.css", ("precalibration", ".scan-", "#scan", "export", "preference")),
        ("feature-edit-overrides.css", ("precalibration", ".scan-", "#scan", "export", "preference")),
        ("feature-export.css", ("precalibration", ".scan-", "#scan", "#edit", ".edit-", "preference")),
        ("feature-preferences.css", ("precalibration", ".scan-", "#scan", "export")),
    ],
)
def test_feature_styles_do_not_reach_into_another_feature(name, forbidden):
    selectors = [rule.split("{", 1)[0].lower() for rule in _rules((STYLES / name).read_text())]

    assert not [selector for selector in selectors if any(token in selector for token in forbidden)]


def test_variable_and_responsive_files_have_one_role_each():
    variables = _rules((STYLES / "variables.css").read_text())
    responsive = _rules(
        (STYLES / "responsive.css").read_text()
        + (STYLES / "responsive-overrides.css").read_text()
    )

    assert [rule.split("{", 1)[0].strip() for rule in variables] == [":root"]
    assert all(rule.lstrip().startswith("@media") for rule in responsive)


def _computed_snapshot(page, css: str, width: int, height: int):
    page.call(
        "Emulation.setDeviceMetricsOverride",
        {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": False},
    )
    glyphs = (STATIC / "glyphs.js").read_text()
    return page.evaluate(
        f"""
        (() => {{
          const parsed = new DOMParser().parseFromString(
            {json.dumps(INDEX.read_text())}, 'text/html'
          );
          parsed.querySelectorAll('script,link[rel="stylesheet"]').forEach(node => node.remove());
          document.head.replaceChildren();
          document.body.replaceChildren(...Array.from(parsed.body.childNodes, node => node.cloneNode(true)));
          document.body.className = '';
          const styles = document.createElement('style');
          styles.textContent = {json.dumps(css)};
          const noMotion = document.createElement('style');
          noMotion.textContent = '*,*::before,*::after{{animation:none!important;transition:none!important}}';
          document.head.append(styles, noMotion);
          {glyphs}
          NkcolorGlyphs.apply(document);

          const byId = id => document.getElementById(id);
          byId('preCalibrationPanel').append(byId('preCalibration'));
          byId('analysisRectangleViewer').classList.remove('hidden');
          byId('preview').setAttribute('src', 'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==');
          byId('viewer').classList.add('crop-editing');
          byId('levelOverlay').classList.add('active');
          byId('toneCurvePlot').classList.add('hue-mode');
          byId('preferencesDialog').setAttribute('open', '');
          byId('folderDialog').setAttribute('open', '');

          const add = (parent, name, className, text = '') => {{
            const node = document.createElement(name);node.className = className;node.textContent = text;
            parent.append(node);return node;
          }};
          const scanCard=add(byId('scanFrameGrid'),'article','scan-frame-card selected');
          const scanImage=add(scanCard,'div','scan-frame-image');
          add(scanImage,'span','scan-frame-state','Queued');
          add(scanCard,'div','scan-frame-controls');
          const editCard=add(byId('editFrameList'),'article','edit-frame-card active batch-selected preparing');
          add(editCard,'div','edit-frame-placeholder preparing','…');
          add(editCard,'button','edit-frame-select selected');
          const precalCard=add(byId('preCalibrationGrid'),'article','precalibration-card active');
          add(precalCard,'div','precalibration-placeholder unreadable','!');
          add(precalCard,'span','nikon-warning','!');
          const exportResult=add(byId('exportResults'),'div','export-result');
          add(exportResult,'span','','frame-01.tiff');add(exportResult,'span','','Done');
          const preferenceRow=add(byId('preferenceModuleList'),'div','preference-row');
          add(preferenceRow,'label','','Curves');add(preferenceRow,'span','');

          const properties = [
            'display','position','width','height','minWidth','minHeight','gridTemplateColumns',
            'gridColumn','gridRow','paddingTop','paddingRight','paddingBottom','paddingLeft',
            'marginTop','marginRight','marginBottom','marginLeft','borderTopWidth',
            'borderTopColor','borderRadius','backgroundColor','color','fontSize','fontWeight',
            'lineHeight','overflowX','overflowY','scrollbarGutter','cursor','objectFit',
            'pointerEvents','opacity','visibility','gap','alignItems','justifyContent','content',
          ];
          const read = (element, pseudo = null) => {{
            const style = getComputedStyle(element, pseudo);
            const box = element.getBoundingClientRect();
            return {{
              style: Object.fromEntries(properties.map(name => [name, style[name]])),
              box: [Math.round(box.width * 100) / 100, Math.round(box.height * 100) / 100],
            }};
          }};
          const capture = mode => {{
            const main = byId('mainLayout');
            main.className = `${{mode}}-mode`;
            for (const name of ['scan','precalibration','edit','export']) {{
              const panel = name === 'precalibration' ? byId('preCalibrationPanel') : byId(`${{name}}Panel`);
              if (panel) panel.classList.toggle('active', name === mode);
            }}
            document.body.classList.toggle('viewer-only', mode === 'viewer');
            return Array.from(document.body.querySelectorAll('*')).map((element, index) => {{
              const value = {{key:`${{index}}:${{element.localName}}#${{element.id}}.${{element.className.baseVal || element.className}}`,normal:read(element)}};
              for (const pseudo of ['::before','::after']) {{
                const computed = getComputedStyle(element, pseudo);
                if (computed.content !== 'none') value[pseudo] = read(element, pseudo);
              }}
              return value;
            }});
          }};
          return Object.fromEntries(['scan','precalibration','edit','export','viewer'].map(mode => [mode,capture(mode)]));
        }})()
        """
    )


@pytest.mark.parametrize(("width", "height"), [(1280, 900), (780, 700)])
def test_split_styles_match_stable_computed_style_hashes(width, height):
    with running_blank_browser(profile_prefix="nkcolor-css-boundary-") as page:
        snapshots = _computed_snapshot(page, _combined_styles(), width, height)

    hashes = {
        mode: hashlib.sha256(
            json.dumps(snapshot, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        for mode, snapshot in snapshots.items()
    }
    assert hashes == EXPECTED_STYLE_HASHES[(width, height)]
