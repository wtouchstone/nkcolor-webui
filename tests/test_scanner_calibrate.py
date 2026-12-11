"""Nikon Scan's Calibrate as a Scan workspace button (user request 2026-10-09).

The scanner's shading measurement (B0h) runs only when asked, through
`nkscan calibrate`. The scanner applies its own shading correction, and
Nikon Scan sends B0h only from its Calibrate button; see
`docs/NIKON-RECONSTRUCTION.md`.
"""

import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nkcolor_webui.scanner import NkscanCli
from nkcolor_webui.services.scan_service import ScanService

STATIC = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "static"


def test_cli_calibrate_runs_nkscan_calibrate_and_reports_its_result():
    cli = object.__new__(NkscanCli)
    cli.executable = "nkscan"
    done = subprocess.CompletedProcess(["nkscan"], 0, stdout="usb:1 LS-50\nConnected to scanner\nCalibrated\n", stderr="")
    with mock.patch("subprocess.run", return_value=done) as run:
        assert cli.calibrate("usb:1") == "Calibrated"
    command = run.call_args.args[0]
    assert command == ["nkscan", "calibrate", "usb:1"]
    assert run.call_args.kwargs["timeout"] > 180


def test_service_calibrate_closes_the_live_session_and_clears_stale_frames():
    service = object.__new__(ScanService)
    calls = []
    service._direct = SimpleNamespace(close=lambda: calls.append("close"))
    service._cli = SimpleNamespace(calibrate=lambda location: calls.append(("calibrate", location)) or "Calibrated")
    service.clear_ephemera = lambda **kwargs: calls.append(("clear", kwargs))

    assert service.calibrate("usb:1") == "Calibrated"
    assert calls == ["close", ("calibrate", "usb:1"), ("clear", {})]


def test_calibrate_button_uses_the_approved_wording_and_the_scanner_flag():
    html = (STATIC / "index.html").read_text()
    scan = (STATIC / "features" / "scan.js").read_text()
    assert 'id="calibrateButton"' in html and ">Calibrate</button>" in html
    assert "Calibrate light source, for correcting streaking along film travel direction" in scan
    assert "This scanner does not offer calibration." in scan
    assert "'Calibrating scanner'" in scan
    assert "this._request('/api/scanner/calibrate', payload)" in scan
    assert "Boolean(caps?.calibrate)" in scan
    assert "'calibrateButton'" in (STATIC / "app.js").read_text()
