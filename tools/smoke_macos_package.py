#!/usr/bin/env python3
"""Start the packaged macOS server and verify its public HTTP boundary."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def _free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def _request(url: str, value=None) -> tuple[int, bytes, str]:
    body = None if value is None else json.dumps(value).encode("utf-8")
    request = Request(
        url,
        data=body,
        headers={} if body is None else {"Content-Type": "application/json"},
    )
    try:
        with urlopen(request, timeout=3) as response:
            return response.status, response.read(), response.headers.get_content_type()
    except HTTPError as error:
        return error.code, error.read(), error.headers.get_content_type()


def smoke(executable: Path) -> None:
    executable = executable.resolve()
    if not executable.is_file():
        raise FileNotFoundError(executable)
    port = _free_port()
    with tempfile.TemporaryDirectory(prefix="nkcolor-macos-smoke-") as temporary:
        root = Path(temporary)
        environment = dict(os.environ)
        environment["NKCOLOR_CRASH_LOG"] = str(root / "server.log")
        process = subprocess.Popen(
            [
                str(executable),
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--token",
                "none",
                "--data-folder",
                str(root / "data"),
                "--no-browser",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            env=environment,
        )
        base = f"http://127.0.0.1:{port}"
        try:
            deadline = time.monotonic() + 30
            while True:
                if process.poll() is not None:
                    output = "" if process.stdout is None else process.stdout.read()
                    raise RuntimeError(f"packaged server stopped during startup\n{output}")
                try:
                    status, body, content_type = _request(base + "/api/status")
                    if status == 200:
                        break
                except OSError:
                    pass
                if time.monotonic() >= deadline:
                    raise TimeoutError("packaged server did not become ready")
                time.sleep(0.1)

            payload = json.loads(body)
            if content_type != "application/json" or "library" not in payload:
                raise AssertionError("status response has the wrong contract")

            status, body, content_type = _request(base + "/static/api-models.js")
            if status != 200 or content_type != "text/javascript":
                raise AssertionError("browser API models are not packaged")
            if b"serializeScanSettings" not in body:
                raise AssertionError("the packaged browser models are stale")

            for asset, marker in (
                ("api-client.js", b"class ApiClient"),
                ("latest-request.js", b"class LatestRequest"),
                ("browser-resources.js", b"class WorkerPool"),
                ("browser-state.js", b"class AppStore"),
                ("frame-card.js", b"class FrameCard"),
                ("image-thumbnail.js", b"class ImageThumbnail"),
                ("curve-editor.js", b"class CurveEditor"),
                ("histogram-view.js", b"class HistogramView"),
                ("range-control.js", b"class RangeControl"),
                ("scrub-number.js", b"class ScrubNumber"),
                ("rectangle-tool.js", b"class RectangleTool"),
                ("image-viewport.js", b"class ImageViewport"),
                ("features/preferences.js", b"class PreferencesFeature"),
                ("features/export.js", b"class ExportFeature"),
                ("features/edit.js", b"class EditFeature"),
                ("features/edit-preview.js", b"class EditPreviewFeature"),
                ("features/edit-render.js", b"class EditRenderFeature"),
                ("features/edit-color.js", b"class EditColorFeature"),
                ("features/saved-edit-state.js", b"class SavedEditState"),
                ("features/session-document.js", b"class SessionDocumentSection"),
                ("features/workspace-state.js", b"class WorkspaceStateController"),
                ("features/frame-list-coordinator.js", b"class FrameListCoordinator"),
                ("features/application-startup.js", b"class ApplicationStartupController"),
                ("features/scan-workspace.js", b"class ScanWorkspaceCoordinator"),
                ("features/edit-workspace.js", b"class EditWorkspaceCoordinator"),
                ("features/edit-pixels.js", b"class EditPixelsFeature"),
                ("features/edit-viewport.js", b"class EditViewportFeature"),
                ("features/edit-geometry.js", b"class EditGeometryFeature"),
                ("features/frame-library.js", b"class FrameLibraryFeature"),
                ("features/precalibration-client.js", b"class PrecalibrationClientRenderer"),
                ("features/precalibration.js", b"class PrecalibrationFeature"),
                ("features/roll-negative.js", b"class RollNegativeFeature"),
                ("features/project.js", b"class ProjectFeature"),
                ("features/scan.js", b"class ScanFeature"),
                ("features/scan-frames.js", b"class ScanFrameListFeature"),
                ("features/session.js", b"class SessionFeature"),
                ("features/shell.js", b"class ShellFeature"),
            ):
                status, body, content_type = _request(base + "/static/" + asset)
                if status != 200 or content_type != "text/javascript":
                    raise AssertionError(f"browser foundation asset is unavailable: {asset}")
                if marker not in body:
                    raise AssertionError(f"browser foundation asset is stale: {asset}")
            for asset in (
                "styles/index.css",
                "styles/variables.css",
                "styles/layout.css",
                "styles/components.css",
                "styles/feature-scan.css",
                "styles/feature-precalibration.css",
                "styles/feature-edit.css",
                "styles/feature-export.css",
                "styles/feature-preferences.css",
                "styles/responsive.css",
                "styles/layout-overrides.css",
                "styles/components-overrides.css",
                "styles/feature-scan-overrides.css",
                "styles/feature-precalibration-overrides.css",
                "styles/feature-edit-overrides.css",
                "styles/responsive-overrides.css",
            ):
                status, body, content_type = _request(base + "/static/" + asset)
                if status != 200 or content_type != "text/css" or not body:
                    raise AssertionError(f"browser stylesheet asset is unavailable: {asset}")

            status, body, content_type = _request(base + "/api/folders")
            if status != 200 or content_type != "application/json":
                raise AssertionError("the packaged project routes are unavailable")
            if "path" not in json.loads(body):
                raise AssertionError("the folder response has the wrong contract")

            status, body, content_type = _request(base + "/api/presets", [])
            if status != 400 or content_type != "application/json":
                raise AssertionError("a malformed JSON request did not return 400")
            if json.loads(body).get("error") != "request must be an object":
                raise AssertionError("the malformed-request response has the wrong shape")

            status, body, content_type = _request(base + "/api/raw-negative.jpg", {})
            if status != 500 or content_type != "application/json" or "error" not in json.loads(body):
                raise AssertionError("an unexpected route failure did not return 500")

            status, body, content_type = _request(base + "/api/export", {"items": []})
            if status != 400 or content_type != "application/json":
                raise AssertionError("the packaged export route is unavailable")
            if json.loads(body).get("error") != "select at least one image to export":
                raise AssertionError("the export validation response has the wrong shape")
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "executable",
        nargs="?",
        type=Path,
        default=Path("dist/macos-arm64/nkcolor-server/nkcolor-server"),
    )
    args = parser.parse_args()
    smoke(args.executable)
    print(f"macOS package smoke test passed: {args.executable.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
