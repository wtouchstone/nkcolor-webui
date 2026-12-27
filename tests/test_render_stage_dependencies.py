"""Each Edit change re-runs only its own render stage and the later stages.

User direction 2026-10-09: an output edit (curves, LCH, balance) runs only
after CMS; the CMS toggle does not redo the inversion; a pre-calibration
change redoes the inversion and everything after it.

Regression 2026-10-09: a Nikon hue point is (x, v, w). The output cache key
read every curve point as (x, y), so any hue point made the settled server
preview fail. The key also left out the hue offset, so an offset change could
return the old cached image.
"""

import numpy as np
import pytest

import nkcolor_webui.app as app_module
from nkcolor_webui.app import EditorPreviewCache
from nkcolor_webui.output_edit import OutputSettings


# The output-edit stage runs after nkcolor, in `app.render_output_preview`.
# Each test editor registers itself; the patched stage counts its calls.
_CURRENT = {}


@pytest.fixture(autouse=True)
def count_output_stage(monkeypatch):
    def render_output_preview(base, payload):
        editor = _CURRENT["editor"]
        editor.calls["output"] += 1
        settings = OutputSettings.from_edit(payload)
        editor.output_settings.append((settings.lch_curves[2], settings.hue_offset))
        return np.zeros(base.shape, dtype=np.uint8), {"render_ms": 0.0}

    monkeypatch.setattr(app_module, "render_output_preview", render_output_preview)
    yield
    _CURRENT.clear()


class CountingEditor:
    capture_id = "scan"
    capture_revision = "revision"
    full_source_shape = (4, 5, 3)
    sources = {
        quality: np.full((4, 5, 3), 30000, dtype=np.uint16)
        for quality in ("thumbnail", "editor")
    }

    def __init__(self):
        self.calls = {"inversion": 0, "enhancement": 0, "dee": 0, "cms": 0, "output": 0}
        self.output_settings = []
        _CURRENT["editor"] = self

    def render_preview_inversion(self, settings, quality, recovery_bounds, max_pixels=None):
        self.calls["inversion"] += 1
        return self.sources[quality].copy(), {"render_ms": 1.0, "final_exposures": [1, 1, 1]}

    def apply_drag_stage(self, image, settings):
        self.calls["enhancement"] += 1
        return image

    def apply_dee_stage(self, image, settings):
        self.calls["dee"] += 1
        return image

    def apply_cms_stage(self, image, settings):
        self.calls["cms"] += 1
        return image



def output(**changes):
    value = {"curves": {"master": [[0, 0], [1, 1]]}, "lch": {"hue": [], "hue_offset": 0.0}}
    value.update(changes)
    return value


def test_output_edits_reuse_inversion_enhancement_and_cms():
    editor = CountingEditor()
    cache = EditorPreviewCache(editor)
    edits = [
        output(),
        output(curves={"master": [[0, 0], [0.4, 0.55], [1, 1]]}),
        output(saturation=0.2),
        output(lch={"lightness": [[0, 0], [0.5, 0.6], [1, 1]], "hue": []}),
        output(lch={"hue": [[0.3, 0.2, 0.15], [0.7, -0.1, 0.2]], "hue_offset": 0.0}),
        output(lch={"hue": [[0.3, 0.2, 0.15], [0.7, -0.1, 0.2]], "hue_offset": 0.25}),
    ]
    for edit in edits:
        cache.get({"cms": True, "output": edit}, apply_output=True)
    assert editor.calls == {"inversion": 1, "enhancement": 1, "dee": 1, "cms": 1, "output": 6}
    # The hue offset reached its own render; it did not reuse the last image.
    assert editor.output_settings[-1][1] == 0.25
    assert editor.output_settings[-2][1] == 0.0


def test_repeated_output_edit_is_a_cache_hit():
    editor = CountingEditor()
    cache = EditorPreviewCache(editor)
    edit = output(lch={"hue": [[0.3, 0.2, 0.15]], "hue_offset": 0.1})
    cache.get({"cms": True, "output": edit}, apply_output=True)
    cache.get({"cms": True, "output": edit}, apply_output=True)
    assert editor.calls["output"] == 1


def test_cms_toggle_reuses_the_inversion_and_enhancements():
    editor = CountingEditor()
    cache = EditorPreviewCache(editor)
    for cms in (True, False, True):
        cache.get({"cms": cms, "output": output()}, apply_output=True)
    assert editor.calls["inversion"] == 1
    assert editor.calls["enhancement"] == 1
    assert editor.calls["dee"] == 1
    assert editor.calls["cms"] == 2


def test_enhancement_change_reuses_the_inversion_only():
    editor = CountingEditor()
    cache = EditorPreviewCache(editor)
    cache.get({"cms": True, "output": output()}, apply_output=True)
    cache.get({"cms": True, "enhancement": {"roc": 2}, "output": output()}, apply_output=True)
    assert editor.calls["inversion"] == 1
    assert editor.calls["enhancement"] == 2
    assert editor.calls["cms"] == 2


def test_precalibration_change_redoes_the_inversion_and_later_stages():
    editor = CountingEditor()
    cache = EditorPreviewCache(editor)
    cache.get({"cms": True, "output": output()}, apply_output=True)
    cache.get(
        {"cms": True, "curves": {"red": [[0, 0], [0.5, 0.6], [1, 1]]}, "output": output()},
        apply_output=True,
    )
    assert editor.calls == {"inversion": 2, "enhancement": 2, "dee": 2, "cms": 2, "output": 2}


def test_inversion_balance_change_redoes_the_inversion_and_later_stages():
    """User request, 2026-11-02: a manual colour balance changes Nikon's tables."""
    editor = CountingEditor()
    cache = EditorPreviewCache(editor)
    manual = {"nikon": False, "red": 0.2, "blue": 0.05}
    cache.get({"cms": True, "output": output()}, apply_output=True)
    cache.get({"cms": True, "inversion_balance": manual, "output": output()}, apply_output=True)
    cache.get(
        {"cms": True, "inversion_balance": {**manual, "red": 0.25}, "output": output()},
        apply_output=True,
    )
    assert editor.calls["inversion"] == 3
    # Turning Nikon's balance back on finds the first result again.
    cache.get(
        {"cms": True, "inversion_balance": {**manual, "nikon": True}, "output": output()},
        apply_output=True,
    )
    assert editor.calls["inversion"] == 3


# Full detail follows the same rule (user direction 2026-10-09): it keeps the
# finished result of each stage, so a CMS change re-runs only CMS and a GEM,
# ROC or DEE change starts from the kept inversion.

from nkcolor_webui.app import CropPreviewCache, FullBaseCache  # noqa: E402


class CountingFullEditor:
    capture_revision = "revision"
    full_source_shape = (6, 8, 3)

    def __init__(self, capture_id="scan"):
        self.capture_id = capture_id
        self.sources = {"editor": np.zeros(self.full_source_shape, dtype=np.uint16)}
        self.calls = {"inversion": 0, "enhancement": 0, "cms": 0, "output": 0, "released": 0}
        self.inputs = []
        self.output_settings = []
        _CURRENT["editor"] = self

    def render_full_inversion(self, settings, recovery_bounds=None, progress=None):
        self.calls["inversion"] += 1
        image = np.full(self.full_source_shape, 1000, dtype=np.uint16)
        return image, {"render_ms": 1.0, "final_exposures": [1, 1, 1], "timings_ms": {"inversion": 1.0}}

    def apply_full_enhancements(self, image, settings, progress=None):
        self.calls["enhancement"] += 1
        self.inputs.append(("enhancement", image))
        output = image + np.uint16(settings.enhancement.roc)
        return output, {"enhancement_analysis": 0.0, "enhancement": 0.5}

    def apply_full_cms(self, image, settings, progress=None):
        self.inputs.append(("cms", image))
        if not settings.cms:
            return image, {"cms": 0.0}, 0
        self.calls["cms"] += 1
        return image + np.uint16(7), {"cms": 0.5}, 1

    def release_full_source(self):
        self.calls["released"] += 1


def full(cache, **payload):
    payload.setdefault("output", output())
    return cache.get(payload)


def test_full_detail_cms_change_runs_only_cms():
    editor = CountingFullEditor()
    cache = FullBaseCache(editor, (0.0, 0.0, 1.0, 1.0))
    on = full(cache, cms=True)
    off = full(cache, cms=False)
    again = full(cache, cms=True)
    assert editor.calls["inversion"] == 1
    assert editor.calls["enhancement"] == 1
    assert editor.calls["cms"] == 2
    assert int(on[0][0, 0, 0]) == 1007 and int(off[0][0, 0, 0]) == 1000
    assert int(again[0][0, 0, 0]) == 1007


def test_full_detail_enhancement_change_starts_from_the_kept_inversion():
    editor = CountingFullEditor()
    cache = FullBaseCache(editor, (0.0, 0.0, 1.0, 1.0))
    full(cache, cms=True)
    result = full(cache, cms=True, enhancement={"roc": 3})
    assert editor.calls["inversion"] == 1
    assert editor.calls["enhancement"] == 2
    assert editor.calls["cms"] == 2
    # The kept inversion did not change: each run started from the same array.
    first, second = [image for stage, image in editor.inputs if stage == "enhancement"]
    assert first is second and int(first[0, 0, 0]) == 1000
    assert int(result[0][0, 0, 0]) == 1010


def test_full_detail_output_edit_runs_only_the_output_stage():
    editor = CountingFullEditor()
    base = FullBaseCache(editor, (0.0, 0.0, 1.0, 1.0))
    crop = CropPreviewCache(editor, base)
    for edit in (output(), output(saturation=0.3), output(lch={"hue": [[0.3, 0.2, 0.15]], "hue_offset": 0.1})):
        crop.get({"cms": True, "output": edit})
    assert editor.calls == {"inversion": 1, "enhancement": 1, "cms": 1, "output": 3, "released": 1}


def test_full_detail_precalibration_change_redoes_every_stage():
    editor = CountingFullEditor()
    cache = FullBaseCache(editor, (0.0, 0.0, 1.0, 1.0))
    full(cache, cms=True)
    full(cache, cms=True, curves={"red": [[0, 0], [0.5, 0.6], [1, 1]]})
    assert editor.calls["inversion"] == 2
    assert editor.calls["enhancement"] == 2
    assert editor.calls["cms"] == 2


def test_full_detail_keeps_one_result_per_stage_and_releases_another_image():
    first_editor, second_editor = CountingFullEditor("first"), CountingFullEditor("second")
    first = FullBaseCache(first_editor, (0.0, 0.0, 1.0, 1.0))
    second = FullBaseCache(second_editor, (0.0, 0.0, 1.0, 1.0))
    full(first, cms=True)
    inversion_key, _enhancement_key, cms_key = first._keys({"cms": True, "output": output()})
    assert first.stages["inversion"].get(inversion_key) is not None
    assert first.stages["cms"].get(cms_key) is not None
    full(second, cms=True)
    assert first.stages["inversion"].get(inversion_key) is None
    assert first.stages["cms"].get(cms_key) is None
    # A new pre-calibration replaces, not adds, the kept inversion.
    full(second, cms=True, curves={"red": [[0, 0], [0.5, 0.6], [1, 1]]})
    old_inversion, _old_enhancement, _old_cms = second._keys({"cms": True, "output": output()})
    assert second.stages["inversion"].get(old_inversion) is None
