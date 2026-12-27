import cv2
import numpy as np
import pytest

from nkcolor.nikon.edit import EditSettings
from nkcolor_webui.app import (
    CropPreviewCache,
    EditorPreviewCache,
    FullBaseCache,
    render_edited_thumbnail,
    render_export_pixels,
)
from nkcolor_webui.output_edit import OutputRenderer, OutputSettings
from nkcolor_webui.services.export_service import _ExportProfile


class RecoveryEditor:
    """Make recovery visible while recording every recovery-bound handoff."""

    full_source_shape = (80, 100, 3)

    def __init__(self):
        self.calls = []
        self.output_calls = []
        self.released_full_source = 0

    @staticmethod
    def _value(settings) -> int:
        return 42000 if settings.highlight_recovery else 65535

    def render_preview_inversion(self, settings, quality="editor", recovery_bounds=None, max_pixels=None):
        self.calls.append(("responsive", settings.highlight_recovery, recovery_bounds, quality, max_pixels))
        image = np.full((16, 20, 3), self._value(settings), dtype=np.uint16)
        return image, {"render_ms": 1.0, "final_exposures": [1, 1, 1]}

    @staticmethod
    def apply_drag_stage(image, settings):
        settings.enhancement.require_drag_implemented()
        return image

    @staticmethod
    def apply_dee_stage(image, settings):
        settings.enhancement.require_dee_implemented()
        return image

    @staticmethod
    def apply_cms_stage(image, _settings):
        return image

    def render_preview_base(self, settings, quality="editor", recovery_bounds=None, max_pixels=None):
        return self.render_preview_inversion(
            settings, quality=quality, recovery_bounds=recovery_bounds, max_pixels=max_pixels
        )

    def render_full_base(self, settings, recovery_bounds=None, progress=None):
        self.calls.append(("full", settings.highlight_recovery, recovery_bounds))
        image = np.full(self.full_source_shape, self._value(settings), dtype=np.uint16)
        return image, {
            "render_ms": 1.0,
            "final_exposures": [1, 1, 1],
            "timings_ms": {"inversion": 3.5},
        }

    def render_post_cms(self, settings, quality="thumbnail", recovery_bounds=None, max_pixels=None):
        self.calls.append(("thumbnail", settings.highlight_recovery, recovery_bounds))
        image = np.full((16, 20, 3), self._value(settings), dtype=np.uint16)
        return image, {"render_ms": 1.0}

    def release_full_source(self):
        self.released_full_source += 1



DETECTED_CROP = (0.1, 0.2, 0.9, 0.8)


def payload(enabled: bool):
    return {
        "cms": False,
        "highlight_recovery": enabled,
        "geometry": {
            "quarter_turns": 0,
            "autocrop": True,
            "crop_modified": False,
            "crop": [0, 0, 1, 1],
        },
    }


def test_recovery_changes_responsive_and_full_detail_previews():
    editor = RecoveryEditor()
    responsive = EditorPreviewCache(editor, DETECTED_CROP)
    exact_jpeg, _ = responsive.get(payload(False), apply_output=True)
    recovered_jpeg, _ = responsive.get(payload(True), apply_output=True)

    full = FullBaseCache(editor, DETECTED_CROP)
    crop = CropPreviewCache(editor, full)
    exact_base, exact_full_jpeg, _ = full.get(payload(False))
    recovered_base, recovered_full_jpeg, _ = full.get(payload(True))
    exact_crop_jpeg, _ = crop.get(payload(False))
    recovered_crop_jpeg, _ = crop.get(payload(True))

    assert exact_jpeg != recovered_jpeg
    assert not np.array_equal(exact_base, recovered_base)
    assert exact_full_jpeg != recovered_full_jpeg
    assert exact_crop_jpeg != recovered_crop_jpeg
    assert all(np.allclose(call[2], DETECTED_CROP) for call in editor.calls)


def test_full_detail_reuses_the_full_color_base_for_output_only_edits():
    editor = RecoveryEditor()
    full = FullBaseCache(editor, DETECTED_CROP)
    first = payload(False)
    second = payload(False)
    first["output"] = {"saturation": 0.0}
    second["output"] = {"saturation": 0.6}

    assert full.get(first)[0] is full.get(second)[0]
    assert [call[0] for call in editor.calls].count("full") == 1
    assert editor.released_full_source == 1


def test_edit_preview_resolution_selects_a_smaller_prepared_source():
    editor = RecoveryEditor()
    responsive = EditorPreviewCache(editor, DETECTED_CROP)
    request = payload(False)
    request["edit_preview_pixels"] = 600

    responsive.get(request, apply_output=False)

    assert editor.calls[-1][0] == "responsive"
    assert editor.calls[-1][3] == "editor"
    assert editor.calls[-1][4] == 600


def test_responsive_stage_cache_invalidates_only_dependent_work():
    editor = RecoveryEditor()
    cache = EditorPreviewCache(editor, DETECTED_CROP)
    initial = payload(False)
    initial["output"] = {"saturation": 0.0}
    cache.get(initial, apply_output=True)

    crop_only = payload(False)
    crop_only["output"] = {"saturation": 0.0}
    crop_only["geometry"]["crop"] = [0.2, 0.2, 0.8, 0.8]
    cache.get(crop_only, apply_output=True)
    assert [call[0] for call in editor.calls] == ["responsive"]

    output_only = payload(False)
    output_only["output"] = {"saturation": 0.5}
    cache.get(output_only, apply_output=True)
    assert [call[0] for call in editor.calls].count("responsive") == 1

    precalibration = payload(False)
    precalibration["matrix"] = [[1, 0.1, 0], [0, 1, 0], [0, 0, 1]]
    cache.get(precalibration, apply_output=True)
    assert [call[0] for call in editor.calls].count("responsive") == 2


def test_recovery_changes_saved_edited_thumbnail():
    editor = RecoveryEditor()
    exact = render_edited_thumbnail(editor, payload(False), DETECTED_CROP, "thumbnail")
    recovered = render_edited_thumbnail(editor, payload(True), DETECTED_CROP, "thumbnail")

    exact_image = cv2.imdecode(np.frombuffer(exact, np.uint8), cv2.IMREAD_COLOR)
    recovered_image = cv2.imdecode(np.frombuffer(recovered, np.uint8), cv2.IMREAD_COLOR)
    assert float(recovered_image.mean()) < float(exact_image.mean())
    assert editor.calls[-1][:2] == ("thumbnail", True)
    assert np.allclose(editor.calls[-1][2], DETECTED_CROP)


@pytest.mark.parametrize("bit_depth, dtype", [(8, np.uint8), (16, np.uint16)])
def test_recovery_reaches_every_export_bit_depth(bit_depth, dtype):
    editor = RecoveryEditor()
    exact = render_export_pixels(editor, payload(False), DETECTED_CROP, bit_depth)
    recovered = render_export_pixels(editor, payload(True), DETECTED_CROP, bit_depth)

    assert exact.dtype == dtype
    assert recovered.dtype == dtype
    assert float(recovered.mean()) < float(exact.mean())
    assert editor.calls[-1][:2] == ("full", True)
    assert np.allclose(editor.calls[-1][2], DETECTED_CROP)


def test_export_uses_the_public_output_interface_with_exact_pixels():
    editor = RecoveryEditor()
    request = payload(False)
    request["geometry"]["autocrop"] = False
    request["geometry"]["crop_modified"] = True
    request["output"] = {
        "brightness": 0.2,
        "contrast": -0.15,
        "balance": [0.1, -0.2, 0.3],
    }
    settings = OutputSettings.from_edit(request)
    base = np.full(editor.full_source_shape, 65535, dtype=np.uint16)
    expected = OutputRenderer(backend=None).apply(base, settings)

    actual = render_export_pixels(editor, request, (0, 0, 1, 1), 16)

    # The output-edit stage runs after the editor, not inside it.
    assert np.array_equal(actual, expected)
    assert not hasattr(editor, "apply_output")


def test_export_applies_output_without_a_second_full_frame_array():
    editor = RecoveryEditor()
    request = payload(False)
    request["geometry"]["autocrop"] = False
    request["geometry"]["crop_modified"] = True
    request["output"] = {"brightness": 0.2}
    rendered = np.full(editor.full_source_shape, 65535, dtype=np.uint16)
    editor.render_full_base = lambda *args, **kwargs: (
        rendered,
        {"render_ms": 1.0, "final_exposures": [1, 1, 1]},
    )

    actual = render_export_pixels(editor, request, (0, 0, 1, 1), 16)

    assert np.shares_memory(actual, rendered)


def test_export_pixel_profile_has_each_render_stage_without_changing_pixels():
    editor = RecoveryEditor()
    request = payload(False)
    request["geometry"]["autocrop"] = False
    request["geometry"]["crop_modified"] = True
    expected = render_export_pixels(editor, request, (0, 0, 1, 1), 16)
    profile = _ExportProfile()

    actual = render_export_pixels(
        editor,
        request,
        (0, 0, 1, 1),
        16,
        profile=profile,
    )

    assert np.array_equal(actual, expected)
    assert set(profile.snapshot()) >= {
        "settings",
        "recovery_bounds",
        "base_render",
        "base_inversion",
        "output_prepare",
        "output_apply",
        "geometry",
        "bit_depth",
    }


def test_recovery_is_part_of_the_saved_frame_and_batch_snapshot():
    saved_edits = (
        __import__("pathlib").Path(__file__).resolve().parents[1]
        / "src/nkcolor_webui/static/features/saved-edit-state.js"
    ).read_text(encoding="utf-8")

    assert "highlight_recovery: this.state.highlight_recovery" in saved_edits
    assert "highlight_recovery_knee" in saved_edits
    assert "const snapshot = this.frameSnapshot()" in saved_edits
    assert "for (const key of this._selection)" in saved_edits


def test_hdr_mobius_shoulder_knee_controls_separation_and_matches_native():
    base = np.full((8, 8, 3), 65535, dtype=np.uint16)
    scale = np.ones((8, 8), dtype=np.float32)
    # Create a highlight ramp from 1.0 to 1.3 across rows
    scale[4:, :] = 1.12
    scale[6:, :] = 1.25
    settings = OutputSettings.from_mapping({})

    py_renderer = OutputRenderer(backend=None)
    native_renderer = OutputRenderer()
    out_90_py = py_renderer.apply_hdr(base, scale, settings, knee=0.90)
    out_90_rs = native_renderer.apply_hdr(base, scale, settings, knee=0.90)
    out_70_py = py_renderer.apply_hdr(base, scale, settings, knee=0.70)
    out_70_rs = native_renderer.apply_hdr(base, scale, settings, knee=0.70)

    assert np.array_equal(out_90_py, out_90_rs)
    assert np.array_equal(out_70_py, out_70_rs)
    # Lower knee gives wider separation between scale=1.0 and scale=1.25.
    sep_90 = int(out_90_rs[7, 0, 0]) - int(out_90_rs[0, 0, 0])
    sep_70 = int(out_70_rs[7, 0, 0]) - int(out_70_rs[0, 0, 0])
    assert sep_70 > sep_90 > 0

