"""Run the WebGPU candidates on a real frame and write one comparison image.

User, 2026-11-03: "for webgpu candidates run tests and let me evaluate if i
like them". The script renders one Nikon frame with the browser code, runs
each GPU candidate in tools/webgpu/candidates.js, compares it with the
WebAssembly result, and writes:

  <out>/webgpu-candidates.png   one row per candidate: WebAssembly | WebGPU | differing pixels
  <out>/webgpu-candidates.json  exactness and timings

The page draws the comparison sheet with a canvas.

With --serve the script does not start a browser. It serves the page and
prints its address; open it in your own Chrome, so the candidates run on
your GPU. The page shows the sheet and saves the files above when it is done.

Usage: python tools/webgpu_candidates.py [--serve] [--port N] [--capture PATH] [--out DIR] [--size N]
"""

from __future__ import annotations

import argparse
import base64
import functools
import http.server
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.request import urlopen

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "src" / "nkcolor_webui" / "static"
sys.path.insert(0, str(ROOT / "tests"))
from browser_harness import _PLAYWRIGHT_CHROMIUM as PLAYWRIGHT_CHROMIUM, ChromePage  # noqa: E402

CHROME = Path(os.environ.get("NKCOLOR_WEBGPU_CHROME") or (PLAYWRIGHT_CHROMIUM[0] if PLAYWRIGHT_CHROMIUM else "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"))
DEFAULT_CAPTURE = ROOT.parent / "images" / "verification" / "ls50" / "complete-20260902"
DEFAULT_OUT = ROOT.parent / "runtime" / "webgpu-candidates"

SCRIPTS = ["curve-editor.js", "hue-curve.js", "features/edit-pixels.js", "native-math.js", "gpu-math.js", "precal-worker.js"]

CURVES = {"red": [[0, 0], [0.42, 0.47], [1, 1]], "green": [[0, 0], [0.58, 0.54], [1, 1]], "blue": [[0, 0], [1, 1]]}
MATRIX = [[1, 0.04, -0.02], [-0.01, 1, 0.03], [0.02, -0.03, 1]]


def write_frame_data(capture, folder, size):
    from nkcolor.nikon import EditSettings, NikonEditSession

    editor = NikonEditSession(capture, draft_size=96, display_size=size, editor_size=size)
    bounds = editor.absolute_density_bounds()
    settings = EditSettings.from_mapping({"cms": True, "curves": CURVES, "matrix": MATRIX, "density_bounds": bounds.tolist()})
    assets = editor.precalibration_builder.assets
    (folder / "assets.bin").write_bytes(b"".join((
        np.ascontiguousarray(assets.master, dtype="<f8").tobytes(),
        np.ascontiguousarray(assets.templates, dtype="<f8").tobytes(),
        np.ascontiguousarray(assets.fixed, dtype="<u2").tobytes(),
        np.ascontiguousarray(assets.gamma, dtype="<u2").tobytes(),
    )))
    cml4 = editor.nikon_renderer._cms_instance()
    parts = [
        np.ascontiguousarray(cml4.atan, dtype="<u2"), np.ascontiguousarray(cml4.sincos, dtype="<i2"),
        np.ascontiguousarray(cml4.reciprocal, dtype="<u2"), np.ascontiguousarray(cml4.s1_input, dtype="<u2"),
        np.ascontiguousarray(cml4.s1_clut, dtype="<u2"), np.ascontiguousarray(cml4.s1_output, dtype="<u2"),
        np.ascontiguousarray(cml4.s2_input, dtype="<u2"), np.ascontiguousarray(cml4.s2_clut, dtype="<u2"),
        np.ascontiguousarray(cml4.s2_output, dtype="<u2"),
    ]
    (folder / "cml4.bin").write_bytes(b"".join(part.tobytes() for part in parts))
    (folder / "meter.bin").write_bytes(np.ascontiguousarray(editor.meter_pixels, dtype="<u2").tobytes())
    source = editor.sources["display"]
    (folder / "source.bin").write_bytes(np.ascontiguousarray(source, dtype="<u2").tobytes())
    context = editor.frame_context
    return {
        "profile": context.profile.name,
        "assetLengths": [assets.master.size * 8, assets.templates.size * 8, assets.fixed.size * 2, assets.gamma.size * 2],
        "cml4Lengths": [part.nbytes for part in parts],
        "context": {
            "profile": context.profile.name,
            "variant": context.profile.variant.native_id,
            "nativeBits": context.native_bits,
            "width": context.meter_pixels.shape[1],
            "height": context.meter_pixels.shape[0],
            "analysisRect": list(context.analysis_rect),
            "startupExposures": context.startup_exposures.tolist(),
            "meterExposures": context.meter_exposures.tolist(),
            "exposureBits": int(context.meter_exposures.dtype.itemsize * 8),
            "reference": context.reference.tolist(),
            "span": context.span.tolist(),
        },
        "source": {"width": source.shape[1], "height": source.shape[0], "nativeBits": context.native_bits,
                   "capturedExposures": context.captured_exposures.tolist()},
        "settings": {"curves": CURVES, "matrix": MATRIX, "densityBounds": bounds.tolist(), "analysisRect": None, "cms": True},
    }


RUNNER = r"""
(async () => {
  const meta = __META__, candidates = NkcolorWebGpuCandidates, buffer = async name => (await fetch(name)).arrayBuffer();
  const encode = bytes => { let text = ''; const view = new Uint8Array(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    for (let index = 0; index < view.length; index += 32768) text += String.fromCharCode.apply(null, view.subarray(index, index + 32768));
    return btoa(text); };
  // One row per candidate: WebAssembly | WebGPU | differing pixels.
  const sheet = (rows, width, height) => {
    const scale = Math.min(1, 560 / width), tileW = Math.round(width * scale), tileH = Math.round(height * scale);
    const gap = 8, label = 48, rowH = tileH + label;
    const canvas = document.createElement('canvas');
    canvas.width = 3 * tileW + 4 * gap; canvas.height = rows.length * (rowH + gap) + gap;
    const context = canvas.getContext('2d');
    context.fillStyle = '#181818'; context.fillRect(0, 0, canvas.width, canvas.height);
    const tile = data => { const c = document.createElement('canvas'); c.width = width; c.height = height;
      c.getContext('2d').putImageData(new ImageData(new Uint8ClampedArray(data), width, height), 0, 0); return c; };
    rows.forEach((row, index) => {
      // Differing pixels in magenta, grown to 5 x 5 so they stay visible
      // when the panel is scaled down; the rest is the image, dimmed.
      const y = gap + index * (rowH + gap), difference = new Uint8ClampedArray(row.expected.length), marked = new Uint8Array(width * height);
      for (let p = 0; p < width * height; p++) {
        const i = p * 4;
        for (let c = 0; c < 3; c++) difference[i + c] = row.expected[i + c] * 0.3;
        difference[i + 3] = 255;
        if (row.expected[i] !== row.found[i] || row.expected[i + 1] !== row.found[i + 1] || row.expected[i + 2] !== row.found[i + 2]) marked[p] = 1;
      }
      for (let p = 0; p < width * height; p++) if (marked[p]) {
        const px = p % width, py = Math.floor(p / width);
        for (let dy = -2; dy <= 2; dy++) for (let dx = -2; dx <= 2; dx++) {
          const qx = px + dx, qy = py + dy;
          if (qx >= 0 && qy >= 0 && qx < width && qy < height) difference.set([255, 0, 255], (qy * width + qx) * 4);
        }
      }
      const verdict = row.exact ? 'same bytes' : `${row.differing.toLocaleString()} of ${row.pixels.toLocaleString()} pixels differ, by up to ${row.maximum}`;
      context.font = '15px Helvetica, Arial, sans-serif';
      context.fillStyle = '#ebebeb'; context.fillText(`${row.name} (${row.note}): ${verdict}`, gap, y + 16);
      context.fillStyle = '#b4b4b4'; context.fillText(`WebAssembly ${row.wasmMs.toFixed(1)} ms | WebGPU ${row.gpuSteadyMs.toFixed(1)} ms (first run with upload ${row.gpuFirstMs.toFixed(1)} ms)`, gap, y + 36);
      [['WebAssembly', row.expected], ['WebGPU', row.found], ['differing pixels in magenta', difference]].forEach(([title, data], column) => {
        const x = gap + column * (tileW + gap);
        context.imageSmoothingQuality = 'high';
        context.drawImage(tile(data), x, y + label, tileW, tileH);
        context.fillStyle = '#ffff00'; context.fillText(title, x + 6, y + label + 18);
      });
    });
    return canvas.toDataURL('image/png').split(',')[1];
  };
  const wasm = await buffer('nkcolor-native.wasm');
  const report = {userAgent: navigator.userAgent};
  // The worker code, on this page: assets, frame, model and the CMS render.
  loadAssets({profile: meta.profile, lengths: meta.assetLengths, assetsBuffer: await buffer('assets.bin')});
  await loadCml4Assets({profile: meta.profile, nativeBits: meta.context.nativeBits, lengths: meta.cml4Lengths, assetsBuffer: await buffer('cml4.bin'), wasmBuffer: wasm.slice(0)});
  loadContext({captureKey: 'frame', context: meta.context, contextBuffer: await buffer('meter.bin')});
  loadSource({captureKey: 'frame', sourceKey: 'display', sourceBuffer: await buffer('source.bin'), ...meta.source});
  const nativeState = await settleNative(prepareNative(wasm.slice(0)));
  report.workerMath = nativeStatus();
  const frame = frames.get('frame'), source = frame.sources.get('display'), settings = meta.settings;
  const model = buildModel(frame, settings);
  lastCorrectedCodes = null;
  const rendered = renderPixels(source, model, settings, frame.context, true);
  const base = rendered.rgba, pixelCount = source.width * source.height, tableLength = 1 << source.nativeBits;
  const cml4 = cml4ByProfile.get(meta.profile);
  // The Edit math: the JavaScript reference and the WebAssembly version.
  const slopes = points => { if (points.length === 2) { const s = (points[1][1] - points[0][1]) / (points[1][0] - points[0][0]); return [s, s]; }
    const w = [], d = [], r = new Array(points.length).fill(0);
    for (let i = 0; i < points.length - 1; i++) { w.push(points[i + 1][0] - points[i][0]); d.push((points[i + 1][1] - points[i][1]) / w[i]); }
    for (let i = 1; i < points.length - 1; i++) if (d[i - 1] * d[i] > 0) { const a = 2 * w[i] + w[i - 1], b = w[i] + 2 * w[i - 1]; r[i] = (a + b) / (a / d[i - 1] + b / d[i]); }
    const end = (w0, w1, d0, d1) => { let v = ((2 * w0 + w1) * d0 - w0 * d1) / (w0 + w1); if (Math.sign(v) !== Math.sign(d0)) return 0;
      if (Math.sign(d0) !== Math.sign(d1) && Math.abs(v) > Math.abs(3 * d0)) v = 3 * d0; return v; };
    r[0] = end(w[0], w[1], d[0], d[1]); r[r.length - 1] = end(w[w.length - 1], w[w.length - 2], d[d.length - 1], d[d.length - 2]); return r; };
  const curveIsIdentityOutput = p => p.length >= 2 && p[0][0] === 0 && p[0][1] === 0 && p.at(-1)[0] === 1 && p.at(-1)[1] === 1 && p.every(q => Math.abs(q[0] - q[1]) < 1e-12);
  const curves = {evaluate: (p, x) => NkcolorCurveEditor.evaluateCurve(p, x), curveIsIdentity: curveIsIdentityOutput, hueCurveIsIdentity: NkcolorHueCurve.hueCurveIsIdentity};
  const reference = NkcolorEditPixelsFeature.createPixelMath(curves);
  const editNative = await NkcolorNativeMath.instantiate(wasm.slice(0));
  const math = NkcolorNativeMath.createPixelMath(editNative, NkcolorEditPixelsFeature.createPixelMath(curves),
    {curveIsIdentity: curveIsIdentityOutput, hueCurveIsIdentity: NkcolorHueCurve.hueCurveIsIdentity, hslValues: NkcolorEditPixelsFeature.hslValues});
  const TAU = Math.PI * 2, refs = [[1, 0, 0], [1, .5, 0], [1, 1, 0], [0, 1, 0], [0, 1, 1], [0, 0, 1], [.5, 0, 1], [1, 0, 1]];
  const centers = refs.map(([r, g, b]) => { const y = .2126 * r + .7152 * g + .0722 * b; return (((-Math.atan2(b - y, r - y)) % TAU) + TAU) % TAU; });
  const gaps = centers.map((c, i) => (((centers[(i + 1) % 8] - c) % TAU) + TAU) % TAU);
  const M = [[0.4124564, 0.3575761, 0.1804375], [0.2126729, 0.7151522, 0.0721750], [0.0193339, 0.1191920, 0.9503041]];
  const inv = m => { const [[a, b, c], [d, e, f], [g, h, i]] = m, A = e * i - f * h, B = -(d * i - f * g), C = d * h - e * g, det = a * A + b * B + c * C;
    return [[A / det, -(b * i - c * h) / det, (b * f - c * e) / det], [B / det, (a * i - c * g) / det, -(a * f - c * d) / det], [C / det, -(a * h - b * g) / det, (a * e - b * d) / det]]; };
  const N = inv(M), white = M.map(row => row[0] + row[1] + row[2]);
  const helpers = {hslValues: NkcolorEditPixelsFeature.hslValues, hueCurveIsIdentity: NkcolorHueCurve.hueCurveIsIdentity, slopes,
    hslCentres: {centers, gaps}, labMatrices: [...M.flat(), ...N.flat(), ...white]};
  const identity = () => [[0, 0], [1, 1]];
  const tone = {curves: {master: [[0, 0], [0.25, 0.2], [0.75, 0.82], [1, 1]], red: [[0, 0], [0.5, 0.53], [1, 1]], green: identity(), blue: [[0, 0.02], [1, 0.97]]},
    curve_gamma: {master: 1.15, red: 1, green: 1, blue: 1}, brightness: 0.05, contrast: 0.15, balance: [0.03, 0, -0.02], temperature: 0.1,
    luminance: 0, saturation: 0, vibrance: 0, hue: 0, hsl: {}, lch: {lightness: identity(), chroma: identity(), hue: [], hue_offset: 0},
    grading: {shadows: [210, 0.25], midtones: [0, 0], highlights: [40, 0.2]}};
  const colour = {...JSON.parse(JSON.stringify(tone)), luminance: 0.05, saturation: 0.25, vibrance: 0.2, hue: 0.02,
    hsl: {red: [0.2, -0.1, 0.1], blue: [-0.3, 0.2, -0.2], green: [0.1, 0.15, 0]},
    lch: {lightness: [[0, 0], [0.5, 0.55], [1, 1]], chroma: [[0, 0], [0.4, 0.46], [1, 1]], hue: [[0.1, 0.12, 0.15], [0.6, -0.1, 0.2]], hue_offset: 0.03}};
  report.adapter = await candidates.adapterName();
  const editRenderer = await NkcolorGpuMath.createEditRenderer({curveIsIdentity: curveIsIdentityOutput, hueCurveIsIdentity: NkcolorHueCurve.hueCurveIsIdentity, hslValues: NkcolorEditPixelsFeature.hslValues});
  const precalRenderer = await NkcolorGpuMath.createPrecalRenderer();
  if (!editRenderer || !precalRenderer) throw new Error('This browser has no WebGPU device.');
  const workerApi = {renderPixels, clearCodes: () => { lastCorrectedCodes = null; }, curveSlopes, curveIsIdentity, isIdentity, renderCml4, renderCml4Wasm};
  const results = [
    ...await candidates.edit(editRenderer, math, base, tone, colour),
    ...await candidates.precal(precalRenderer, workerApi, source, model, settings, frame.context, cml4),
  ];
  report.width = source.width; report.height = source.height;
  report.sheet = sheet(results, source.width, source.height);
  report.candidates = results.map(({expected, found, ...rest}) => rest);
  return report;
})()
"""


def chrome_page(port_folder):
    debug_socket = socket.socket()
    debug_socket.bind(("127.0.0.1", 0))
    debug_port = debug_socket.getsockname()[1]
    debug_socket.close()
    # Playwright's Chromium runs in one process, which the tool sandbox
    # allows; Google Chrome needs its helper processes.
    single = CHROME in PLAYWRIGHT_CHROMIUM
    command = [
        str(CHROME), "--headless" if single else "--headless=new", *(["--single-process", "--no-zygote"] if single else []),
        "--enable-unsafe-webgpu", "--disable-crash-reporter", "--disable-crashpad", "--disable-breakpad",
        "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--remote-allow-origins=*",
        f"--remote-debugging-port={debug_port}", f"--user-data-dir={port_folder}", "about:blank",
    ]
    process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        try:
            with urlopen(f"http://127.0.0.1:{debug_port}/json/list", timeout=0.5) as response:
                targets = [target for target in json.load(response) if target.get("type") == "page"]
            if targets:
                return process, ChromePage(targets[0]["webSocketDebuggerUrl"])
        except OSError:
            time.sleep(0.1)
    process.kill()
    raise RuntimeError("Chrome did not start")


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    out = None

    def log_message(self, *_args):
        pass

    def do_POST(self):
        # The served page posts its report here when it is done.
        if self.path != "/report" or self.out is None:
            self.send_error(404)
            return
        report = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        save(report, self.out)
        self.send_response(204)
        self.end_headers()


def save(report, out):
    (out / "webgpu-candidates.png").write_bytes(base64.b64decode(report.pop("sheet")))
    (out / "webgpu-candidates.json").write_text(json.dumps(report, indent=2))
    print(f"saved {out / 'webgpu-candidates.png'}", flush=True)


SERVED_PAGE = """<!doctype html><meta charset=utf-8><title>WebGPU candidates</title>
<style>body{background:#181818;color:#ddd;font:14px Helvetica,Arial,sans-serif;margin:16px}td,th{padding:3px 10px;text-align:left}img{max-width:100%}</style>
<body><p id=status>Running the candidates on this browser's GPU...</p><table id=table></table><img id=sheet>
__TAGS__
<script>
(async () => {
  try {
    const report = await __RUNNER__;
    const rows = report.candidates.map(c => `<tr><td>${c.name}</td><td>${c.note}</td><td>${c.exact ? 'same bytes' : `${c.differing} of ${c.pixels} pixels differ, by up to ${c.maximum}`}</td><td>WebGPU ${c.gpuSteadyMs.toFixed(1)} ms</td><td>first run ${c.gpuFirstMs.toFixed(1)} ms</td><td>WebAssembly ${c.wasmMs.toFixed(1)} ms</td><td>${c.javascriptMs ? `JavaScript ${c.javascriptMs.toFixed(1)} ms` : ''}</td></tr>`);
    document.getElementById('table').innerHTML = `<tr><th colspan=7>${report.adapter} | ${report.userAgent}</th></tr>` + rows.join('');
    document.getElementById('sheet').src = 'data:image/png;base64,' + report.sheet;
    await fetch('/report', {method: 'POST', body: JSON.stringify(report)});
    document.getElementById('status').textContent = 'Done. The report is saved.';
  } catch (error) {
    document.getElementById('status').textContent = 'Failed: ' + (error && error.stack || error);
  }
})();
</script></body>"""


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--capture", type=Path, default=DEFAULT_CAPTURE)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--size", type=int, default=1200)
    parser.add_argument("--serve", action="store_true", help="serve the page for your own browser")
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="nkcolor-webgpu-") as temporary:
        folder = Path(temporary) / "site"
        folder.mkdir()
        meta = write_frame_data(args.capture, folder, args.size)
        for name in SCRIPTS:
            shutil.copy(STATIC / name, folder / Path(name).name)
        shutil.copy(STATIC / "nkcolor-native.wasm", folder / "nkcolor-native.wasm")
        shutil.copy(ROOT / "tools" / "webgpu" / "candidates.js", folder / "candidates.js")
        tags = "".join(f'<script src="{Path(name).name}"></script>' for name in SCRIPTS + ["candidates.js"])
        (folder / "index.html").write_text(f"<!doctype html><meta charset=utf-8><body>{tags}</body>")
        QuietHandler.out = args.out
        if args.serve:
            runner = RUNNER.replace("__META__", json.dumps(meta)).strip().replace("</script", "<\\/script")
            (folder / "index.html").write_text(SERVED_PAGE.replace("__TAGS__", tags).replace("__RUNNER__", runner))
            server = http.server.ThreadingHTTPServer(("127.0.0.1", args.port), functools.partial(QuietHandler, directory=str(folder)))
            print(f"open http://127.0.0.1:{server.server_address[1]}/ in Chrome", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            return
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(QuietHandler, directory=str(folder)))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        profile = Path(temporary) / "profile"
        process, page = chrome_page(profile)
        try:
            page.socket.settimeout(600)
            page.call("Page.enable")
            page.call("Page.navigate", {"url": f"http://127.0.0.1:{server.server_address[1]}/index.html"})
            deadline = time.monotonic() + 15
            while page.evaluate("typeof NkcolorWebGpuCandidates") != "object":
                if time.monotonic() > deadline:
                    raise RuntimeError("the candidate page did not load")
                time.sleep(0.1)
            report = page.evaluate(RUNNER.replace("__META__", json.dumps(meta)))
        finally:
            try:
                page.call("Browser.close")
            except Exception:
                pass
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
            server.shutdown()
    save(report, args.out)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
