"""The WebGPU renderers: exact where they use integers, near elsewhere (2026-11-03).

User: "render everything with webgpu first, snap in web assembly for perfect
representation when it's done". The GPU image is a first image only; the
exact one replaces it. These tests run gpu-math.js on the software GPU of
Playwright's Chromium (SwiftShader) and check that the tone tables, grading
and CML4 give the exact bytes, and that the float32 parts stay within one
level. A pure grey takes its exact hue from a table: its hue comes from
float64 rounding, which float32 cannot repeat.
"""

import functools
import http.server
import json
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from urllib.request import urlopen

import pytest

from browser_harness import _PLAYWRIGHT_CHROMIUM, CML4, STATIC, ChromePage

SCRIPTS = ["curve-editor.js", "hue-curve.js", "features/edit-pixels.js", "features/edit-quick-tones.js", "native-math.js", "gpu-math.js", "precal-worker.js"]
CML4_PARTS = [
    "lch-atan-u16le.bin", "lch-sincos-i16le.bin", "lch-reciprocal-u16le.bin",
    "cml4-stage1-input-lut0.bin", "cml4-stage1-clut0.bin", "cml4-stage1-output-lut0.bin",
    "cml4-stage2-input-lut0.bin", "cml4-stage2-clut0.bin", "cml4-stage2-output-lut0.bin",
]

pytestmark = pytest.mark.skipif(not _PLAYWRIGHT_CHROMIUM, reason="Playwright's Chromium is required")


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_args):
        pass


@pytest.fixture(scope="module")
def page():
    with tempfile.TemporaryDirectory(prefix="nkcolor-gpu-math-") as temporary:
        site = Path(temporary) / "site"
        site.mkdir()
        for name in SCRIPTS:
            shutil.copy(STATIC / name, site / Path(name).name)
        shutil.copy(STATIC / "nkcolor-native.wasm", site / "nkcolor-native.wasm")
        (site / "cml4.bin").write_bytes(b"".join((CML4 / name).read_bytes() for name in CML4_PARTS))
        (site / "lengths.json").write_text(json.dumps([(CML4 / name).stat().st_size for name in CML4_PARTS]))
        tags = "".join(f'<script src="{Path(name).name}"></script>' for name in SCRIPTS)
        (site / "index.html").write_text(f"<!doctype html><meta charset=utf-8><body>{tags}</body>")
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Quiet, directory=str(site)))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()
        process = subprocess.Popen([
            str(_PLAYWRIGHT_CHROMIUM[0]), "--headless", "--single-process", "--no-zygote", "--enable-unsafe-webgpu",
            "--disable-crash-reporter", "--disable-crashpad", "--disable-breakpad", "--no-first-run", "--remote-allow-origins=*",
            f"--remote-debugging-port={port}", f"--user-data-dir={Path(temporary) / 'profile'}", "about:blank",
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        browser_page = None
        try:
            deadline = time.monotonic() + 15
            while browser_page is None and time.monotonic() < deadline:
                try:
                    with urlopen(f"http://127.0.0.1:{port}/json/list", timeout=0.5) as response:
                        targets = [target for target in json.load(response) if target.get("type") == "page"]
                    if targets:
                        browser_page = ChromePage(targets[0]["webSocketDebuggerUrl"])
                except OSError:
                    time.sleep(0.1)
            if browser_page is None:
                pytest.skip("Chromium did not start")
            browser_page.socket.settimeout(120)
            browser_page.call("Page.navigate", {"url": f"http://127.0.0.1:{server.server_address[1]}/index.html"})
            browser_page.wait_for("typeof NkcolorGpuMath === 'object' && typeof renderPixels === 'function'", timeout=15)
            if not browser_page.evaluate("NkcolorGpuMath.supported()"):
                pytest.skip("this Chromium has no WebGPU adapter")
            yield browser_page
        finally:
            if browser_page is not None:
                try:
                    browser_page.call("Browser.close")
                except Exception:
                    pass
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
            server.shutdown()


COMPARE = """
const compare = (expected, found) => {
  let differing = 0, maximum = 0;
  for (let pixel = 0; pixel < expected.length / 4; pixel++) {
    let any = false;
    for (let c = 0; c < 3; c++) { const d = Math.abs(expected[pixel * 4 + c] - found[pixel * 4 + c]); if (d) { any = true; maximum = Math.max(maximum, d); } }
    if (any) differing++;
  }
  return {differing, maximum, pixels: expected.length / 4};
};
"""


def test_the_edit_renderer_is_exact_for_tone_and_near_for_colour(page):
    result = page.evaluate("""(async () => {
      """ + COMPARE + """
      const identity = () => [[0, 0], [1, 1]];
      const curveIsIdentity = p => p.length >= 2 && p[0][0] === 0 && p[0][1] === 0 && p.at(-1)[0] === 1 && p.at(-1)[1] === 1 && p.every(q => Math.abs(q[0] - q[1]) < 1e-12);
      const helpers = {curveIsIdentity, hueCurveIsIdentity: NkcolorHueCurve.hueCurveIsIdentity, hslValues: NkcolorEditPixelsFeature.hslValues};
      const math = NkcolorEditPixelsFeature.createPixelMath({evaluate: (p, x) => NkcolorCurveEditor.evaluateCurve(p, x), curveIsIdentity, hueCurveIsIdentity: NkcolorHueCurve.hueCurveIsIdentity});
      const defaults = {curves: {master: identity(), red: identity(), green: identity(), blue: identity()}, curve_gamma: {master: 1, red: 1, green: 1, blue: 1},
        brightness: 0, contrast: 0, balance: [0, 0, 0], temperature: 0, luminance: 0, saturation: 0, vibrance: 0, hue: 0,
        lch: {lightness: identity(), chroma: identity(), hue: [], hue_offset: 0}, grading: {shadows: [0, 0], midtones: [0, 0], highlights: [0, 0]}};
      const renderer = await NkcolorGpuMath.createEditRenderer(helpers);
      const image = NkcolorNativeMath.testImage(160 * 120), rows = [];
      for (const output of NkcolorNativeMath.testOutputs(defaults)) {
        const tone = {...JSON.parse(JSON.stringify(output)), luminance: 0, saturation: 0, vibrance: 0, hue: 0, hsl: {},
          lch: {lightness: identity(), chroma: identity(), hue: [], hue_offset: 0}};
        for (const [kind, settings] of [['tone', tone], ['colour', output]]) {
          const luts = math.outputLuts(settings), offsets = math.gradingOffsets(settings), expected = new Uint8ClampedArray(image.length);
          math.editPixels(image, expected, luts, offsets, settings);
          rows.push({kind, ...compare(expected, await renderer.render(image, luts, offsets, settings))});
        }
      }
      return rows;
    })()""")

    tone = [row for row in result if row["kind"] == "tone"]
    colour = [row for row in result if row["kind"] == "colour"]
    assert all(row["differing"] == 0 for row in tone), tone
    assert all(row["maximum"] <= 1 and row["differing"] <= row["pixels"] * 0.02 for row in colour), colour


def test_the_precal_renderer_is_exact_for_cml4_and_near_for_the_correction(page):
    result = page.evaluate("""(async () => {
      """ + COMPARE + """
      const lengths = await (await fetch('lengths.json')).json(), buffer = await (await fetch('cml4.bin')).arrayBuffer();
      await loadCml4Assets({profile: 'test', nativeBits: 14, lengths, assetsBuffer: buffer, wasmBuffer: await (await fetch('nkcolor-native.wasm')).arrayBuffer()});
      const cml4 = cml4ByProfile.get('test'), renderer = await NkcolorGpuMath.createPrecalRenderer();
      const random = checkRandom(41), width = 200, height = 150, pixels = new Uint16Array(width * height * 3), tableLength = 16384;
      for (let i = 0; i < pixels.length; i++) pixels[i] = 3000 + Math.floor(random() * 55000);
      const tables = new Uint16Array(tableLength * 3);
      for (let c = 0; c < 3; c++) for (let code = 0; code < tableLength; code++) tables[c * tableLength + code] = Math.min(65535, Math.round(Math.pow(code / 16383, 0.6) * 65535));
      const source = {pixels, width, height, nativeBits: 14, capturedExposures: [110000, 210000, 310000]};
      const model = {renderedTables: tables, selectedExposures: [125000, 198000, 355000].map(Math.fround), finalReference: [0.12, 0.21, 0.29]};
      const context = {span: [1, 1, 1], exposureBits: 32, profile: 'test'};
      const settings = {curves: {red: [[0, 0], [0.4, 0.46], [1, 1]], green: [[0, 0], [0.6, 0.55], [1, 1]], blue: [[0, 0], [1, 1]]},
        matrix: [[1, 0.08, -0.04], [-0.03, 1, 0.02], [0.05, -0.06, 1]], densityBounds: [[-0.15, 1.2], [-0.2, 1.25], [-0.1, 1.35]]};
      const job = {nativeBits: 14, capturedExposures: source.capturedExposures, selectedExposures: model.selectedExposures, finalReference: model.finalReference,
        span: context.span, settings, tables, identity: false, curveSlopes, curveIsIdentity};
      lastCorrectedCodes = null;
      const exactCms = renderPixels(source, model, {...settings, cms: true}, context, true);
      const cml4Only = compare(exactCms.rgba, await renderer.render({...job, pixels: exactCms.codes, cml4, codesGiven: true}));
      lastCorrectedCodes = null;
      const exactPlain = renderPixels(source, model, {...settings, cms: false}, context);
      const correction = compare(exactPlain, await renderer.render({...job, pixels, cml4: null, codesGiven: false}));
      return {cml4Only, correction};
    })()""")

    assert result["cml4Only"]["differing"] == 0, result
    assert result["correction"]["maximum"] <= 1, result
    assert result["correction"]["differing"] <= result["correction"]["pixels"] * 0.01, result
