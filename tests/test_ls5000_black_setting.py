"""The LS-5000 black setting for LS-8000 scans (user request, 2026-11-10)."""

from __future__ import annotations

import copy
import json
from types import SimpleNamespace

import numpy as np

from nkcolor_webui import app
from nkcolor_webui.render.dependencies import PrecalibrationKey, SourceKey
from nkcolor_webui.routes import project as project_routes
from nkcolor_webui.routes.primitives import HttpRequest
from nkcolor_webui.routes.status import get as status_get

from test_project import _frame_edits, _scan_state, _write_packed
from test_project_routes import FakeProjectState
from test_render_dependencies import BASE_PAYLOAD
from test_status_routes import FakeState, static_root  # noqa: F401 (pytest fixture)

CLIP = {"clip": True, "channel_mix": False}
CLIP_AND_MIX = {"clip": True, "channel_mix": True}
OFF = {"clip": False, "channel_mix": False}


def _saved(**defaults):
    return {"preferences": {"defaults": defaults}}


def test_the_preference_default_is_off_and_keeps_what_the_browser_saves():
    assert app.DEFAULT_PREFERENCES["defaults"]["ls5000BlackClip"] is False
    assert app.DEFAULT_PREFERENCES["defaults"]["ls5000ChannelMix"] is False
    empty = app.sanitize_shared_state({"preferences": {}})["preferences"]["defaults"]
    assert empty["ls5000BlackClip"] is False and empty["ls5000ChannelMix"] is False
    kept = app.sanitize_shared_state({"preferences": {"defaults": {
        "ls5000BlackClip": True, "ls5000ChannelMix": True,
    }}})["preferences"]["defaults"]
    assert kept["ls5000BlackClip"] is True and kept["ls5000ChannelMix"] is True
    # Only a real true turns a default on
    loose = app.sanitize_shared_state({"preferences": {"defaults": {
        "ls5000BlackClip": "yes", "ls5000ChannelMix": 1,
    }}})["preferences"]["defaults"]
    assert loose["ls5000BlackClip"] is False and loose["ls5000ChannelMix"] is False


def test_an_image_with_no_saved_choice_takes_the_default():
    payload = {}
    app._resolve_ls5000_black(payload, _saved(ls5000BlackClip=True, ls5000ChannelMix=True))
    assert payload["ls5000_black"] == "clip-and-mix"
    payload = {}
    app._resolve_ls5000_black(payload, _saved(ls5000BlackClip=True))
    assert payload["ls5000_black"] == "clip"
    # Off stays out of the payload, so other images keep their cache keys
    payload = {"cms": False}
    app._resolve_ls5000_black(payload, _saved())
    assert payload == {"cms": False}


def test_an_image_with_a_saved_choice_keeps_it():
    payload = {"ls5000_black": copy.deepcopy(OFF)}
    app._resolve_ls5000_black(payload, _saved(ls5000BlackClip=True))
    assert "ls5000_black" not in payload
    payload = {"ls5000_black": copy.deepcopy(CLIP)}
    app._resolve_ls5000_black(payload, _saved())
    assert payload["ls5000_black"] == "clip"


def _set_defaults(state, **defaults):
    saved = state.shared_state_service.snapshot().to_mapping()["state"]
    saved["preferences"] = {**saved.get("preferences", {}), "defaults": defaults}
    state.shared_state_service.replace(saved, author="test", sanitize=False)


def test_every_new_scan_takes_the_default_and_earlier_scans_keep_theirs(tmp_path):
    state, roll = _scan_state(tmp_path)
    first, second = roll / "frame-01.tiff", roll / "frame-02.tiff"
    for image in (first, second):
        _write_packed(image)

    off_id = state.register_capture(first, image=first, frame=0, scanner_result=True)
    _set_defaults(state, ls5000BlackClip=True, ls5000ChannelMix=True)
    on_id = state.register_capture(second, image=second, frame=1, scanner_result=True)

    edits = _frame_edits(state)
    assert edits[f"capture:{off_id}"]["ls5000_black"] == OFF
    assert edits[f"capture:{on_id}"]["ls5000_black"] == CLIP_AND_MIX
    state.close()


def test_a_saved_choice_round_trips_through_the_shared_state(tmp_path):
    state = app.State(None, "missing-nkscan", tmp_path, open_library_project=False)
    sent = {"frame_edits": {"capture:a": {"ls5000_black": copy.deepcopy(CLIP_AND_MIX)}}}
    result = state.update_shared_ui_state({
        "author": "browser",
        "state": {"schema": app.SHARED_STATE_SCHEMA, **sent},
    })
    assert result["state"]["frame_edits"]["capture:a"]["ls5000_black"] == CLIP_AND_MIX
    assert state.shared_ui_state()["state"]["frame_edits"]["capture:a"]["ls5000_black"] == CLIP_AND_MIX
    state.close()


def _keys(payload):
    source = SourceKey("capture", "raw", "thumbnail")
    return PrecalibrationKey.from_payload(source, payload)


def test_the_render_key_changes_only_when_the_setting_is_on():
    base = copy.deepcopy(BASE_PAYLOAD)
    assert _keys(base) == _keys({**base, "ls5000_black": None})
    assert _keys(base) == _keys({**base, "ls5000_black": OFF})
    assert _keys(base) != _keys({**base, "ls5000_black": CLIP})
    assert _keys({**base, "ls5000_black": CLIP}) != _keys({**base, "ls5000_black": CLIP_AND_MIX})


def test_the_preview_cache_passes_the_setting_to_the_render():
    editor = SimpleNamespace(
        sources={"thumbnail": np.zeros((4, 4, 3), np.uint16)},
        full_source_shape=(4, 4, 3),
        _source_path="frame.tiff",
    )
    cache = app.EditorPreviewCache(editor)
    payload = {**copy.deepcopy(BASE_PAYLOAD), "edit_preview_pixels": 1000}
    off = cache.cache_keys(payload, True)
    on = cache.cache_keys({**payload, "ls5000_black": CLIP_AND_MIX}, True)
    assert "ls5000_black" not in off[0]
    assert on[0]["ls5000_black"] == "clip-and-mix"
    assert off[1] != on[1]


def test_the_selection_says_whether_the_setting_applies():
    state = FakeProjectState()
    request = HttpRequest.from_target("POST", "/api/library/select", {"id": "frame-a"})
    body = json.loads(project_routes.post(request, state).body)
    assert body["ls5000_black_available"] is False
    state.editor = SimpleNamespace(cms_supported=True, ls5000_black_applies=True)
    body = json.loads(project_routes.post(request, state).body)
    assert body["ls5000_black_available"] is True


def test_the_status_says_whether_the_setting_applies(static_root, monkeypatch):  # noqa: F811
    import nkcolor_webui.services.export_service as export_service

    monkeypatch.setattr(export_service, "imagecodecs", None)
    state = FakeState()
    request = HttpRequest.from_target("GET", "/api/status")
    body = json.loads(status_get(request, state, static_root=static_root, token="").body)
    assert body["ls5000_black_available"] is False
    state.editor = SimpleNamespace(cms_supported=True, ls5000_black_applies=True)
    body = json.loads(status_get(request, state, static_root=static_root, token="").body)
    assert body["ls5000_black_available"] is True


def test_the_inversion_tab_and_preferences_have_the_controls():
    from pathlib import Path

    static = Path(app.__file__).resolve().parent / "static"
    html = (static / "index.html").read_text()
    javascript = (static / "app.js").read_text()
    inversion = html[html.index('id="inversionSection"'):html.index('id="dustRemovalSection"')]
    assert '<div id="ls5000BlackSection" class="hidden">' in inversion
    assert 'id="ls5000BlackClip" type="checkbox"' in inversion
    assert 'id="ls5000ChannelMix" type="checkbox"' in inversion
    # User request, 2026-11-11: the name and the hover text, no help paragraph
    tip = "Nikon Scan prevents the LS-8000 from ever rendering true black, unlike other Nikon scanners."
    assert f'<label class="toggle" title="{tip}"><input id="ls5000BlackClip" type="checkbox"><span>LS-8000 black point fix</span></label>' in inversion
    assert "field-help" not in inversion[inversion.index('id="ls5000BlackSection"'):inversion.index('id="ls5000ChannelMix"') + 200]
    defaults = html[html.index("Default Edit Settings</h2>"):]
    defaults = defaults[:defaults.index("</section>")]
    assert 'id="preferenceDefaultLs5000BlackClip" type="checkbox"' in defaults
    assert f'<label class="toggle" title="{tip}"><input id="preferenceDefaultLs5000BlackClip" type="checkbox"><span>LS-8000 black point fix</span></label>' in defaults
    assert 'id="preferenceDefaultLs5000ChannelMix" type="checkbox"' in defaults
    for name in ("ls5000BlackSection", "ls5000BlackClip", "ls5000ChannelMix", "ls5000ChannelMixControl"):
        assert f"{name}:$('{name}')" in javascript
    assert "defaultLs5000BlackClip:$('preferenceDefaultLs5000BlackClip')" in javascript
    assert (
        "ls5000_black:{clip:preferences?.defaults?.ls5000BlackClip===true,"
        "channel_mix:preferences?.defaults?.ls5000ChannelMix===true}"
    ) in javascript
