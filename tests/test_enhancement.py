"""Digital enhancement settings reach the implemented render stages."""

from pathlib import Path

import numpy as np
from nkcolor.nikon import EditSettings
from nkcolor_webui.app import EditorPreviewCache


def test_settings_model_two_processors_and_explicit_dee_enable():
    settings = EditSettings.from_mapping(
        {
            "enhancement": {
                "gem": 1,
                "roc": 2,
                "dee": {
                    "enabled": True,
                    "shadow": 3,
                    "highlight": 4,
                    "threshold": 0,
                },
            }
        }
    )
    assert settings.enhancement.cache_key() == (1, 2, (True, 3, 4, 0))


def test_preview_cache_keeps_enhancement_settings_for_its_own_stage():
    cache = object.__new__(EditorPreviewCache)
    cache.editor = type(
        "Editor",
        (),
        {
            "capture_id": "scan",
            "capture_revision": "revision",
            "sources": {"editor": type("Pixels", (), {"shape": (4, 5, 3)})()},
        },
    )()
    settings_payload, _inversion, drag, dee, _cms, _encoded = cache.cache_keys(
        {"enhancement": {"roc": 3}}, False
    )
    assert settings_payload["enhancement"]["roc"] == 3
    assert (drag.gem, drag.roc) == (0, 3)
    assert dee.settings == (False, 0, 0, 0)


def test_active_enhancement_settings_are_available_to_rendering():
    settings = EditSettings.from_mapping({"enhancement": {"roc": 3}})
    assert settings.enhancement.require_implemented() is None


def test_cms_change_reuses_cached_inversion_and_enhancement():
    class Editor:
        capture_id = "scan"
        capture_revision = "revision"
        full_source_shape = (4, 5, 3)
        sources = {"editor": np.zeros(full_source_shape, dtype=np.uint16)}

        def __init__(self):
            self.calls = {"inversion": 0, "enhancement": 0, "cms": 0}

        def render_preview_inversion(self, settings, quality, recovery_bounds):
            self.calls["inversion"] += 1
            return self.sources[quality], {"render_ms": 1.0, "final_exposures": [1, 1, 1]}

        def apply_drag_stage(self, image, settings):
            self.calls["enhancement"] += 1
            settings.enhancement.require_drag_implemented()
            return image

        def apply_dee_stage(self, image, settings):
            settings.enhancement.require_dee_implemented()
            return image

        def apply_cms_stage(self, image, settings):
            self.calls["cms"] += 1
            return image

    editor = Editor()
    cache = EditorPreviewCache(editor)
    cache.get({"cms": False}, apply_output=False)
    cache.get({"cms": True}, apply_output=False)
    assert editor.calls == {"inversion": 1, "enhancement": 1, "cms": 2}


UNVERIFIED_CONTROL_IDS = {
    "roc": ("enhancementRoc", "enhancementRocValue"),
    "gem": ("enhancementGem", "enhancementGemValue"),
}
DEE_SLIDER_IDS = (
    "enhancementDeeShadow", "enhancementDeeShadowValue",
    "enhancementDeeHighlight", "enhancementDeeHighlightValue",
    "enhancementDeeThreshold", "enhancementDeeThresholdValue",
)


def _index_html() -> str:
    return (
        Path(__file__).resolve().parents[1]
        / "src/nkcolor_webui/static/index.html"
    ).read_text(encoding="utf-8")


def test_enhancement_controls_follow_the_dll_verification():
    """Only processors that pass the A/B test against DRAGNKL1.dll are live.

    DEE matches the DLL exactly, so its checkbox is live and its sliders
    follow the checkbox. ROC and GEM stay inside a disabled fieldset with the
    approved hover reason.
    """
    import re

    from nkcolor.nikon.enhancement import VERIFIED_PROCESSORS

    assert VERIFIED_PROCESSORS == frozenset({"dee"})
    html = _index_html()
    fieldset = re.search(
        r'<fieldset id="nikonEnhancementProcessors"([^>]*)>(.*?)</fieldset>', html, re.S
    )
    assert fieldset is not None
    attributes, body = fieldset.groups()
    assert re.search(r"\bdisabled\b", attributes)
    reason = "Unavailable. Its output does not match Nikon Scan yet. A test against Nikon's original DLL gave different pixels."
    assert reason in attributes
    for processor, controls in UNVERIFIED_CONTROL_IDS.items():
        assert processor not in VERIFIED_PROCESSORS
        for control in controls:
            tag = re.search(rf'<input id="{control}"[^>]*>', body)
            assert tag is not None, control
            assert re.search(r"\bdisabled\b", tag.group(0)), control
            assert reason in tag.group(0), control
    assert 'id="enhancementDee' not in body
    assert 'id="editorDustRemoval"' not in body
    checkbox = re.search(r'<label class="toggle"><input id="enhancementDeeEnabled"([^>]*)>', html)
    assert checkbox is not None
    assert "disabled" not in checkbox.group(1)
    for control in DEE_SLIDER_IDS:
        assert re.search(rf'<input id="{control}"[^>]*\bdisabled\b', html), control


def test_enhancement_stage_never_changes_the_cached_input(monkeypatch):
    """A slider change must not edit the cached inversion image in place."""
    from nkcolor.nikon import enhancement
    from nkcolor.nikon.edit import NikonEditSession
    from nkcolor_webui.file_editor import FileEditSession

    monkeypatch.setattr(enhancement, "VERIFIED_PROCESSORS", frozenset({"roc", "gem", "dee"}))
    generator = np.random.default_rng(3)
    cached = generator.integers(0, 65536, size=(40, 52, 3), dtype=np.uint16)
    original = cached.copy()
    for stage_owner in (NikonEditSession, FileEditSession):
        for mapping in (
            {"roc": 6},
            {"gem": 2},
            {"dee": {"enabled": True, "shadow": 40, "highlight": 20, "threshold": 9}},
        ):
            settings = EditSettings.from_mapping({"enhancement": mapping})
            output = stage_owner.apply_drag_stage(cached, settings)
            output = stage_owner.apply_dee_stage(output, settings)
            assert np.count_nonzero(output != cached)
            np.testing.assert_array_equal(cached, original)


def test_unverified_enhancement_leaves_rendered_pixels_unchanged():
    from nkcolor.nikon import dee
    from nkcolor.nikon.edit import NikonEditSession

    image = np.random.default_rng(5).integers(0, 65536, size=(40, 48, 3), dtype=np.uint16)
    roc_gem = EditSettings.from_mapping({"enhancement": {"gem": 4, "roc": 10}})
    output = NikonEditSession.apply_dee_stage(NikonEditSession.apply_drag_stage(image, roc_gem), roc_gem)
    np.testing.assert_array_equal(output, image)
    assert roc_gem.enhancement.active_names() == ()

    with_dee = EditSettings.from_mapping({
        "enhancement": {"gem": 4, "roc": 10,
                        "dee": {"enabled": True, "shadow": 60, "highlight": 30, "threshold": 90}},
    })
    output = NikonEditSession.apply_dee_stage(NikonEditSession.apply_drag_stage(image, with_dee), with_dee)
    np.testing.assert_array_equal(output, dee.apply(image, with_dee.enhancement.dee))
    assert with_dee.enhancement.active_names() == ("Digital DEE",)


def test_dust_control_starts_disabled_with_its_reason_beside_it():
    import re

    html = _index_html()
    control = re.search(
        r'<label id="editorDustRemovalControl" title="([^"]+)">IR Dust Removal'
        # 2026-10-09: the select carries its label's hover text too.
        r'<select id="editorDustRemoval" disabled title="\1">.*?</select></label>\s*'
        r'<p id="editorDustRemovalHelp" class="field-help">([^<]+)</p>',
        html,
        re.S,
    )
    assert control is not None
    title, help_text = control.groups()
    assert "infrared" in title
    assert "After scan" in help_text
