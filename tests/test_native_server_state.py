"""The server shows its native library state and keys saved renders on it.

User direction, 2026-11-11: the server runs on native code. A missing library
gives a clear error and status, with no silent Python fallback. A change in
the native code alone must render saved previews and thumbnails again.
"""

from __future__ import annotations

import json
import logging
import subprocess
import sys
from http import HTTPStatus
from pathlib import Path

import numpy as np
import pytest

from nkcolor import native_core
from nkcolor_webui import app, launcher, prepared_image
from nkcolor_webui.output_edit import OutputRenderer, OutputSettings
from nkcolor_webui.routes.primitives import HttpRequest, request_error_status
from nkcolor_webui.routes.status import get as status_get

from test_status_routes import FakeState, static_root  # noqa: F401 (pytest fixture)

WEBUI = Path(__file__).resolve().parents[1]
NKCOLOR_SRC = WEBUI.parent / "nkcolor" / "src"


@pytest.fixture
def no_library(monkeypatch, tmp_path):
    monkeypatch.setattr(native_core, "NATIVE_ROOT", tmp_path)
    monkeypatch.delenv(native_core.TEST_REFERENCE_ENV, raising=False)
    monkeypatch.delenv(native_core.DISABLE_ENV, raising=False)
    native_core.reset_for_tests()
    yield tmp_path
    native_core.reset_for_tests()


@pytest.fixture
def fresh_build(monkeypatch):
    monkeypatch.setattr(prepared_image, "_BUILD", None)
    yield
    prepared_image._BUILD = None


@pytest.fixture
def library():
    """The loaded library. A missing library fails the test, unless the test
    run selects the Python references; then the test skips."""
    load = native_core.native_load()
    if load.core is None:
        if native_core._test_reference_allowed():
            pytest.skip("the test run selects the Python references")
        pytest.fail(native_core.unavailable_message(load))
    return load


def _fake_load(sha256):
    real = native_core.native_load()
    return lambda: native_core.NativeLoad(real.core, real.path, real.error, sha256)


# --- The saved-render key -----------------------------------------------------------


def test_a_native_library_change_changes_the_render_build(monkeypatch, fresh_build):
    monkeypatch.setattr(native_core, "native_load", _fake_load("a" * 64))
    first = prepared_image.render_build()
    assert prepared_image.render_build() == first
    prepared_image._BUILD = None
    monkeypatch.setattr(native_core, "native_load", _fake_load("b" * 64))
    second = prepared_image.render_build()
    assert second != first
    prepared_image._BUILD = None
    monkeypatch.setattr(native_core, "native_load", _fake_load("a" * 64))
    assert prepared_image.render_build() == first


def test_a_native_library_change_changes_the_saved_render_key(monkeypatch, fresh_build):
    payload = {"cms": True, "geometry": {"autocrop": True}}
    record = {"path": "/roll/frame.tiff", "size": 10, "mtime_ns": 1}
    monkeypatch.setattr(native_core, "native_load", _fake_load("a" * 64))
    first = prepared_image.PreparedImageStore.render_key(payload, True, record)
    prepared_image._BUILD = None
    monkeypatch.setattr(native_core, "native_load", _fake_load("c" * 64))
    second = prepared_image.PreparedImageStore.render_key(payload, True, record)
    assert first != second


def test_the_render_build_hashes_the_real_library_file(fresh_build, library):
    load = library
    parts = dict(prepared_image.native_build_parts())
    assert parts["nkcolor-native"] == native_core.file_sha256(load.path) == load.sha256


def test_an_nkscan_extension_change_changes_the_render_build(monkeypatch, fresh_build, tmp_path):
    extension = tmp_path / "nkscan.abi3.so"
    extension.write_bytes(b"first build")
    monkeypatch.setattr(prepared_image, "_nkscan_extension_files", lambda: [extension])
    first = prepared_image.render_build()
    assert ("nkscan/nkscan.abi3.so", native_core.file_sha256(extension)) in prepared_image.native_build_parts()
    extension.write_bytes(b"second build")
    prepared_image._BUILD = None
    assert prepared_image.render_build() != first


def test_the_render_build_names_a_missing_library(no_library, fresh_build):
    parts = dict(prepared_image.native_build_parts())
    assert parts["nkcolor-native"].startswith("missing: ")
    assert len(prepared_image.render_build()) == 16


def test_a_selected_python_reference_changes_the_saved_render_key(monkeypatch):
    payload = {"cms": True}
    record = {"path": "/roll/frame.tiff", "size": 10, "mtime_ns": 1}
    native_key = prepared_image.PreparedImageStore.render_key(payload, True, record)
    monkeypatch.setattr(prepared_image, "selected_python_reference", lambda: ("test_inexact",))
    assert prepared_image.PreparedImageStore.render_key(payload, True, record) != native_key


def test_the_browser_webassembly_hash_follows_the_file(monkeypatch, tmp_path):
    wasm = tmp_path / "nkcolor-native.wasm"
    monkeypatch.setattr(prepared_image, "BROWSER_NATIVE", wasm)
    assert prepared_image.browser_native_sha256() is None
    wasm.write_bytes(b"\0asm first")
    first = prepared_image.browser_native_sha256()
    assert first == native_core.file_sha256(wasm)
    wasm.write_bytes(b"\0asm second build")
    assert prepared_image.browser_native_sha256() not in (None, first)


# --- The status report ----------------------------------------------------------


def test_the_status_reports_the_native_library(static_root, monkeypatch, library):  # noqa: F811
    import nkcolor_webui.services.export_service as export_service

    monkeypatch.setattr(export_service, "imagecodecs", None)
    request = HttpRequest.from_target("GET", "/api/status")
    body = json.loads(status_get(request, FakeState(), static_root=static_root, token="").body)
    native = body["native"]
    load = native_core.native_load()
    assert native["loaded"] is (load.core is not None)
    assert native["path"] == (None if load.path is None else str(load.path))
    assert native["sha256"] == load.sha256
    assert native["core_version"] == native_core.CORE_VERSION
    assert set(native["steps"]) == set(native_core.native_steps())
    assert native["steps"]["light_conversion"]["implementation"] == "native"
    assert native["steps"]["rgb16_to_rgb8"]["implementation"] == "native"
    assert native["browser_webassembly_sha256"] == prepared_image.browser_native_sha256()


def test_the_status_reports_a_missing_library(static_root, monkeypatch, no_library):  # noqa: F811
    import nkcolor_webui.services.export_service as export_service

    monkeypatch.setattr(export_service, "imagecodecs", None)
    request = HttpRequest.from_target("GET", "/api/status")
    body = json.loads(status_get(request, FakeState(), static_root=static_root, token="").body)
    native = body["native"]
    assert native["loaded"] is False and "is not in" in native["error"]
    assert {step["implementation"] for step in native["steps"].values()} == {"unavailable"}


def test_a_missing_library_answers_503_with_its_reason(no_library):
    with pytest.raises(native_core.NativeCoreUnavailable) as raised:
        native_core.get_native_core("rgb16_to_rgb8")
    assert request_error_status(raised.value) == HTTPStatus.SERVICE_UNAVAILABLE
    assert request_error_status(ValueError("bad")) == HTTPStatus.BAD_REQUEST
    assert request_error_status(RuntimeError("other")) == HTTPStatus.INTERNAL_SERVER_ERROR


def test_a_missing_library_stops_the_output_edits_but_not_the_import(no_library):
    renderer = OutputRenderer()
    image = np.full((4, 4, 3), 30000, dtype=np.uint16)
    with pytest.raises(native_core.NativeCoreUnavailable):
        renderer.apply(image, OutputSettings.from_mapping({"brightness": 10}))
    assert np.array_equal(OutputRenderer(backend=None).apply(image, OutputSettings.from_mapping({})), image)


def test_the_server_modules_import_without_the_library(tmp_path):
    env = {"PYTHONPATH": f"{WEBUI / 'src'}:{NKCOLOR_SRC}", native_core.DISABLE_ENV: "1",
           "PATH": "/usr/bin:/bin", "HOME": str(tmp_path)}
    result = subprocess.run(
        [sys.executable, "-c", (
            "import nkcolor_webui.app, nkcolor_webui.launcher\n"
            "from nkcolor import native_core\n"
            "assert native_core.native_status()['loaded'] is False\n"
        )],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stderr


# --- The launcher -------------------------------------------------------------------


def test_the_launcher_logs_a_missing_library_and_ignores_the_test_switch(
        no_library, monkeypatch, caplog, capsys):
    monkeypatch.setattr(native_core, "_test_reference_env_allowed", True)
    monkeypatch.setenv(native_core.TEST_REFERENCE_ENV, "1")
    with caplog.at_level(logging.INFO, logger="nkcolor.launcher"):
        assert launcher.report_native_library() is None
    messages = [record.getMessage() for record in caplog.records]
    assert any(m.startswith("The server ignores the environment variable") for m in messages)
    assert any(m.startswith("The native processing library did not load.") for m in messages)
    assert "Error: The native processing library did not load." in capsys.readouterr().out
    with pytest.raises(native_core.NativeCoreUnavailable):
        native_core.get_native_core("cms")


def test_the_launcher_logs_the_loaded_library(monkeypatch, caplog, library):
    monkeypatch.setattr(native_core, "_test_reference_env_allowed", True)
    monkeypatch.delenv(native_core.TEST_REFERENCE_ENV, raising=False)
    with caplog.at_level(logging.INFO, logger="nkcolor.launcher"):
        native = launcher.report_native_library()
    load = native_core.native_load()
    assert native is load.core is not None
    assert f"The native library {load.path} is loaded. Its SHA-256 is {load.sha256}" in caplog.text


# --- The Python reference setting ---------------------------------------------------


@pytest.fixture
def inexact_step():
    native_core.register_step("test_inexact", "A test step whose Rust code is not exact.", exact=False)
    yield "test_inexact"
    native_core._STEPS.pop("test_inexact", None)
    native_core.set_python_reference_selector(None)


def test_the_preference_keeps_only_inexact_steps(inexact_step):
    saved = app.sanitize_shared_state({
        "schema": app.SHARED_STATE_SCHEMA,
        "preferences": {"pythonReference": [inexact_step, "cms", "unknown", 3]},
    })
    assert saved["preferences"]["pythonReference"] == [inexact_step]
    exact_only = app.sanitize_shared_state({
        "schema": app.SHARED_STATE_SCHEMA, "preferences": {"pythonReference": ["cms"]},
    })
    assert "pythonReference" not in exact_only["preferences"]


def test_the_preference_selects_the_python_reference_of_an_inexact_step(inexact_step, tmp_path, library):
    state = app.State(None, str(tmp_path / "missing-nkscan"), tmp_path / "data", open_library_project=False)
    try:
        assert native_core.get_native_core(inexact_step) is not None
        state.update_shared_ui_state({
            "author": "test",
            "state": {"schema": app.SHARED_STATE_SCHEMA,
                      "preferences": {"pythonReference": [inexact_step, "cms"]}},
        })
        assert state.python_reference_steps() == (inexact_step,)
        assert native_core.get_native_core(inexact_step) is None
        assert native_core.get_native_core("cms") is not None
        assert native_core.step_implementation(inexact_step) == "python-setting"
    finally:
        state.close()
