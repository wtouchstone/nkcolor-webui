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
    # 2026-11-13 (UI audit): the pins were stale since before this date; they
    # now include the viewer toolbar wrap, wider select column, full-row
    # folder and scanner fields, rail caption fix and the other audit rules.
    # 2026-11-13: the Export panel gained the Color space row (RGB or
    # Grayscale). Every element after it moves one index, so every mode's
    # hash changes; the dashed Edit status rule applies only to slides and
    # black and white frames.
    # 2026-11-18: one pre-calibration curve: the test chart correction switch
    # and its "Density to add" chart left the panel, and the density curve
    # gained its source background. Every later element moves, so every
    # mode's hash changes. Then the density curve gained its colour key.
    # Then the five frame lights: "Test charts shot in" left the film
    # settings and Neutralize gained Flash frames and Overcast frames.
    # Then the Edit histogram stays pinned at the top of the Edit bar, with
    # a Log / Linear button (wide layout only); Preferences gained "Show
    # histogram".
    # 2026-11-23: the Pre-calibration panel gained "Picked greys", "Grey
    # dropper" and "Clear picked greys", so every later element moves.
    # 2026-12-10: moved default visible floating help paragraphs into title
    # tooltips across Edit, Export, and Preferences, and set #followSession
    # default to "Follow session".
    # 2026-12-11: added Pre-calibration presets to Preferences and removed the
    # old Stock + development curve-saving form from the Pre-calibration tab;
    # added the Highlight recovery Knee slider under #highlightRecoveryControl.
    (1280, 900): {
        "scan": "4c5b9191f5fc92c2260644dc265d522f23887dfc673c6f475cd35a8459a41a7f",
        "precalibration": "ddabdd3546585f9bf8f7159f5d7f56f2504b80fc81cd84b1cb64f8579325d55e",
        "edit": "51208f77f7dd0d7885693d36fc3d128e7594b9edd07c6f7a63cd7c6cec0436c5",
        "export": "8f18c339a950a01e89aa46620089a67ced9652d99c394088f09a843e9297cfd6",
        "viewer": "ed17c364d09d492b0eafd7133981d75585f6083d61a17e346d6b96cdc8472825",
    },
    (780, 700): {
        "scan": "e26bb76718d70bc268782acbc006c5cc276f653b86557febad2eca29f693404a",
        "precalibration": "e257fc8a8ef38f921f82f12b17ea465fb7baa2e1c9c894993039f4c09e0f38c2",
        "edit": "8df134eded9238b29a665fb374873a9d9e0dc198dce3c341105863cc1ef01bd0",
        "export": "ed0cb3559dea3c1e669f0067633b048e65730597a818d4d6549c0836d74ce4ec",
        "viewer": "b6e35ab39c4ca9ad4c28e037f80b4e0eb9fb3af9bdd1a82dd9dc88bdbcefd5e0",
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


def test_split_contains_644_unique_rules():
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
    # 2026-11-13: 623 rules. The pin said 611 while the stylesheets had 613;
    # the UI audit added 10 (viewer toolbar 3 and its media group, rail
    # caption 1, grading readout 1, label columns 2, log wrap 1, header
    # status 1, dust settings 1). Then +2: the header task name ends in an
    # ellipsis and wraps in the open task list (625). Then +1: the dashed
    # Edit status of a pipeline that is not validated (626).
    # 2026-11-18: -4: one pre-calibration curve. The "Density to add" chart's
    # 8 rules left; the density curve's source background added 4 (622).
    # Then +6: the key under the density curve names each colour (628).
    # Then +5: the flash, overcast and exclude light badge colours and the
    # test chart flag on a card (633). Then +3: the pinned Edit histogram,
    # its scale button and its hover (636).
    # 2026-11-23: +6: the grey dropper's card cursor and pressed button, the
    # hover line and label on the density curve, the picked grey fill and
    # key swatch (642).
    # 2026-12-05: +2: a scanner task row's columns and its status text, so a
    # frame name keeps its width beside long step times (644).
    proposed = Counter(_rules(_combined_styles()))

    assert sum(proposed.values()) == 644
    assert len(proposed) == 644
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
