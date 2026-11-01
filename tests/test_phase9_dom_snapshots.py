"""Stable DOM snapshots for the shared Phase 9 browser components."""

from __future__ import annotations

import json
import hashlib
import os
from pathlib import Path
import re

import pytest

from browser_harness import CHROME, running_blank_browser


# 2026-10-09: every fingerprint changed for the neutral grey styling; the
# range controls also changed for the shared slider row (no hover text).
SNAPSHOT = Path(__file__).with_name("phase9-dom-snapshots-v1.json")
STATIC = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "static"

pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")


@pytest.fixture(scope="module")
def browser():
    modules = [
        "glyphs.js",
        "frame-card.js",
        "image-thumbnail.js",
        "curve-editor.js",
        "histogram-view.js",
        "range-control.js",
        "scrub-number.js",
        "rectangle-tool.js",
        "image-viewport.js",
    ]
    source = "\n".join((STATIC / name).read_text() for name in modules)
    stylesheet = (STATIC / "styles" / "index.css").read_text()
    parts = re.findall(r'@import url\("([^"]+)"\);', stylesheet)
    css = "\n".join((STATIC / "styles" / name).read_text() for name in parts)
    with running_blank_browser(profile_prefix="nkcolor-phase9-snapshots-") as page:
        page.evaluate(
            f"""(() => {{
              document.documentElement.innerHTML = '<head></head><body></body>';
              const style = document.createElement('style');
              style.textContent = {json.dumps(css)};
              document.head.append(style);
              {source}
            }})()"""
        )
        yield page


def _phase9_snapshots(browser):
    return browser.evaluate(
        r"""
        (async () => {
          const previous = document.getElementById('phase9-snapshot-fixture');
          if (previous) previous.remove();
          const fixture = document.createElement('div');
          fixture.id = 'phase9-snapshot-fixture';
          Object.assign(fixture.style, {
            position: 'fixed', left: '0', top: '0', width: '760px', height: '720px',
            padding: '12px', overflow: 'hidden', background: '#111518', zIndex: '1000',
          });
          document.body.append(fixture);

          const round = value => Math.round(value * 100) / 100;
          const ownText = element => Array.from(element.childNodes)
            .filter(node => node.nodeType === Node.TEXT_NODE)
            .map(node => node.textContent.replace(/\s+/g, ' ').trim())
            .filter(Boolean)
            .join(' ');
          const interestingAttributes = [
            'aria-disabled', 'aria-label', 'aria-pressed', 'data-frame-action',
            'data-frame-control', 'data-frame-mode', 'data-frame-role', 'data-list-key',
            'data-analysis-handle', 'data-crop-handle', 'data-crop-move',
            'role', 'title', 'type', 'viewBox',
          ];
          const visualNode = element => {
            const computed = getComputedStyle(element);
            const box = element.getBoundingClientRect();
            const attributes = {};
            for (const name of interestingAttributes) {
              if (element.hasAttribute(name)) attributes[name] = element.getAttribute(name);
            }
            const answer = {
              node: [element.localName, Array.from(element.classList).join(' ')],
              attributes,
              text: ownText(element),
              box: [round(box.width), round(box.height)],
              visual: [
                computed.display, computed.position, computed.color,
                computed.backgroundColor, computed.borderTopColor,
                computed.borderTopWidth, computed.borderRadius, computed.opacity,
                computed.cursor, computed.objectFit, computed.pointerEvents,
              ],
            };
            if ('hidden' in element && element.hidden) answer.hidden = true;
            if ('disabled' in element && element.disabled) answer.disabled = true;
            if ('checked' in element) answer.checked = element.checked;
            if ('value' in element && ['input', 'output', 'select'].includes(element.localName)) {
              answer.value = element.value;
            }
            if (element.tabIndex !== -1 || element.hasAttribute('tabindex')) answer.tabIndex = element.tabIndex;
            return answer;
          };
          const visualTree = root => ({
            root: visualNode(root),
            controls: Array.from(root.querySelectorAll([
              '[data-frame-role]', '[data-frame-action]', '[data-frame-control]',
              '[data-analysis-handle]', '[data-crop-handle]', '[data-crop-move]',
              'input', 'output', 'img', 'canvas', 'path', 'circle',
            ].join(','))).map(visualNode),
          });
          const mount = element => {
            const cell = document.createElement('div');
            cell.style.width = '240px';
            cell.append(element);
            fixture.append(cell);
            return cell;
          };

          const cardSnapshots = {};
          const {
            FrameCard, createScanModeAdapter, createEditModeAdapter,
            createPrecalModeAdapter,
          } = globalThis.NkcolorFrameCard;
          const imageLoader = (element, source) => { element.dataset.visualSource = source || ''; };
          const scanAdapter = createScanModeAdapter({
            createMedia: kind => {
              if (kind !== 'canvas') return document.createElement('img');
              const holder = document.createElement('div');
              holder.className = 'framing-thumbnail';
              const canvas = document.createElement('canvas');
              canvas.width = 120;
              canvas.height = 80;
              holder.append(canvas);
              return holder;
            },
            loadImage: imageLoader,
          });
          const editAdapter = createEditModeAdapter({loadImage: imageLoader});
          const precalAdapter = createPrecalModeAdapter({loadImage: imageLoader});
          const cards = [];
          const snapCard = (name, adapter, item) => {
            const card = new FrameCard(adapter, item);
            cards.push(card);
            const cell = mount(card.element);
            cardSnapshots[name] = visualTree(card.element);
            cell.remove();
          };
          snapCard('scan-queued-framing', scanAdapter, {
            key: 'scan:1', frame: 1, queued: true, offset: 4, interactive: true,
            imageInteractive: true,
            image: {kind: 'canvas', version: 'framing-v1', alt: 'Frame 1 framing thumbnail'},
            status: 'Queued',
          });
          snapCard('scan-complete', scanAdapter, {
            key: 'scan:2', frame: 2, queued: false, offset: -3, interactive: true,
            image: {source: 'scan-complete', alt: 'Frame 2'}, status: 'Complete',
            previewDisabled: true,
          });
          snapCard('edit-active-selected-warning', editAdapter, {
            key: 'edit:a', captureId: 'a', active: true, selected: true,
            selectable: true, interactive: true,
            image: {source: 'edit-a', alt: 'Frame A'}, caption: 'Frame A',
            warning: 'Pixels-only fallback',
          });
          snapCard('edit-preparing-openable', editAdapter, {
            key: 'edit:b', captureId: 'b', preparing: true, interactive: true,
            selectable: false,
            placeholder: {text: '…', className: 'edit-frame-placeholder preparing'},
            caption: 'Frame B · Preparing',
          });
          snapCard('edit-unreadable', editAdapter, {
            key: 'edit:c', captureId: 'c', unreadable: true, interactive: false,
            selectable: false,
            placeholder: {text: '!', className: 'edit-frame-placeholder unreadable'},
            caption: 'Frame C · Could not open', warning: 'Could not open',
          });
          snapCard('precal-active-warning', precalAdapter, {
            key: 'precal:a', captureId: 'a', active: true, interactive: true,
            image: {source: 'precal-a', alt: 'Frame A'}, caption: 'Frame A',
            warning: 'Pixels-only fallback',
          });

          const controlSnapshots = {};
          const controlHost = document.createElement('section');
          controlHost.style.width = '360px';
          fixture.append(controlHost);

          const rangeLabel = document.createElement('label');
          rangeLabel.textContent = 'Contrast';
          const rangeOutput = document.createElement('output');
          const rangeInput = document.createElement('input');
          rangeInput.type = 'range';
          rangeInput.min = '-100';
          rangeInput.max = '100';
          rangeLabel.append(rangeOutput, rangeInput);
          controlHost.append(rangeLabel);
          let rangeValue = 0;
          const range = new globalThis.NkcolorRangeControl.RangeControl({
            input: rangeInput, output: rangeOutput, read: () => rangeValue,
            write: value => { rangeValue = value; }, preview: () => {}, commit: () => {},
            format: value => `${value > 0 ? '+' : ''}${value}`,
          });
          controlSnapshots['range-idle'] = visualTree(rangeLabel);
          rangeInput.value = '37';
          rangeInput.dispatchEvent(new Event('input', {bubbles: true}));
          controlSnapshots['range-live'] = visualTree(rangeLabel);
          range.setDisabled(true);
          controlSnapshots['range-disabled'] = visualTree(rangeLabel);

          const rotationGroup = document.createElement('span');
          rotationGroup.className = 'rotation-number';
          const rotationInput = document.createElement('input');
          rotationInput.type = 'text';
          rotationInput.className = 'rotation-value';
          rotationInput.value = '0.00';
          rotationGroup.append(rotationInput, document.createTextNode('°'));
          controlHost.append(rotationGroup);
          let rotation = 0;
          const scrub = new globalThis.NkcolorScrubNumber.ScrubNumber(rotationInput, {
            get: () => rotation,
            valueAt: (start, movement) => start + movement / 2,
            set: value => { rotation = value; rotationInput.value = value.toFixed(2); },
          });
          controlSnapshots['scrub-idle'] = visualTree(rotationGroup);
          scrub.begin({button: 0, pointerId: 81, clientX: 20, preventDefault() {}});
          scrub.move({pointerId: 81, clientX: 28, movementX: 8, preventDefault() {}});
          controlSnapshots['scrub-active'] = visualTree(rotationGroup);
          scrub.finish({pointerId: 81});

          const svgNamespace = 'http://www.w3.org/2000/svg';
          const curveSnapshots = {};
          const curveEditors = [];
          const curveMode = (name, key) => {
            const config = globalThis.NkcolorCurveEditor.CURVE_EDITOR_MODES[name];
            const svg = document.createElementNS(svgNamespace, 'svg');
            svg.setAttribute('viewBox', `0 0 ${config.viewWidth} ${config.viewHeight}`);
            svg.classList.add('curve-plot');
            if (name === 'lch' && key === 'hue') svg.classList.add('hue-mode');
            Object.assign(svg.style, {width: '240px', height: '240px'});
            const line = document.createElementNS(svgNamespace, 'path');
            line.classList.add('curve-line');
            const handles = document.createElementNS(svgNamespace, 'g');
            svg.append(line, handles);
            controlHost.append(svg);
            const points = key === 'hue' ? [] : [[0, 0], [1, 1]];
            const draw = () => {
              const path = points.map((point, index) => {
                const x = config.originX + point[0] * config.contentWidth;
                const y = config.originY + (1 - point[1]) * config.contentHeight;
                return `${index ? 'L' : 'M'} ${x} ${y}`;
              }).join(' ');
              line.setAttribute('d', path);
              handles.replaceChildren(...points.map((point, index) => {
                const circle = document.createElementNS(svgNamespace, 'circle');
                circle.classList.add('curve-handle-dot');
                circle.dataset.curveIndex = String(index);
                circle.setAttribute('cx', config.originX + point[0] * config.contentWidth);
                circle.setAttribute('cy', config.originY + (1 - point[1]) * config.contentHeight);
                circle.setAttribute('r', '4');
                return circle;
              }));
            };
            const editor = new globalThis.NkcolorCurveEditor.CurveEditor({
              mode: name, plot: svg, selection: () => ({key, points}), draw,
            });
            curveEditors.push(editor);
            draw();
            editor.addAtLargestGap();
            curveSnapshots[`${name}-${key}`] = {points, tree: visualTree(svg)};
            svg.remove();
          };
          curveMode('density', 'red');
          curveMode('rgb-tone', 'master');
          curveMode('lch', 'hue');
          controlSnapshots.curves = curveSnapshots;

          const histogramSnapshots = {};
          const combinedCanvas = document.createElement('canvas');
          combinedCanvas.width = 192;
          combinedCanvas.height = 96;
          controlHost.append(combinedCanvas);
          const combinedView = new globalThis.NkcolorHistogramView.HistogramView({
            mode: 'combined-rgb-canvas', target: combinedCanvas,
          });
          const histogramCounts = Array.from({length: 256}, (_, index) =>
            Math.round(120 * Math.exp(-(((index - 128) / 48) ** 2))),
          );
          combinedView.draw({
            red: histogramCounts,
            green: histogramCounts.map((value, index) => value + index % 7),
            blue: histogramCounts.map((value, index) => value + index % 5),
            white: histogramCounts.map((value, index) => value + index % 3),
          });
          const pixels = combinedCanvas.getContext('2d').getImageData(
            0, 0, combinedCanvas.width, combinedCanvas.height,
          ).data;
          let pixelHash = 2166136261;
          let paintedPixels = 0;
          for (let index = 0; index < pixels.length; index += 1) {
            pixelHash = Math.imul(pixelHash ^ pixels[index], 16777619);
            if (index % 4 === 3 && pixels[index]) paintedPixels += 1;
          }
          histogramSnapshots.combined = {
            tree: visualTree(combinedCanvas),
            pixelHash: (pixelHash >>> 0).toString(16).padStart(8, '0'),
            paintedPixels,
          };
          combinedCanvas.remove();

          const densitySvg = document.createElementNS(svgNamespace, 'svg');
          densitySvg.setAttribute('viewBox', '0 0 300 220');
          densitySvg.classList.add('curve-plot', 'density-curve-plot');
          const densityPath = document.createElementNS(svgNamespace, 'path');
          densityPath.classList.add('histogram');
          const densityProbe = document.createElementNS(svgNamespace, 'g');
          densitySvg.append(densityPath, densityProbe);
          controlHost.append(densitySvg);
          const densityView = new globalThis.NkcolorHistogramView.HistogramView({
            mode: 'density-svg', target: densityPath, probeTarget: densityProbe,
          });
          densityView.draw({channel: 'red', values: [0, .25, 1, .5, 0], probe: {
            cx: 152, cy: 110, color: '#fff', title: '128',
          }});
          histogramSnapshots.density = visualTree(densitySvg);
          densitySvg.remove();

          for (const [mode, color] of [['curve-svg', '#f4f6f7'], ['lch-svg', '#65a8ef']]) {
            const svg = document.createElementNS(svgNamespace, 'svg');
            svg.setAttribute('viewBox', '0 0 320 320');
            svg.classList.add('curve-plot');
            const group = document.createElementNS(svgNamespace, 'g');
            svg.append(group);
            controlHost.append(svg);
            const view = new globalThis.NkcolorHistogramView.HistogramView({mode, target: group});
            if (mode === 'curve-svg') {
              view.draw({channel: 'master', histograms: {white: [0, 2, 8, 2, 0]}});
            } else {
              view.draw({channel: 'lightness', color, values: [0, 2, 8, 2, 0]});
            }
            histogramSnapshots[mode] = visualTree(svg);
            svg.remove();
          }
          controlSnapshots.histograms = histogramSnapshots;

          const rectangleSnapshots = {};
          const analysisViewer = document.createElement('div');
          analysisViewer.className = 'analysis-rectangle-viewer';
          Object.assign(analysisViewer.style, {width: '320px', height: '200px'});
          const analysisOverlay = document.createElement('div');
          analysisOverlay.className = 'analysis-overlay';
          const analysisRectangle = document.createElement('div');
          analysisRectangle.className = 'analysis-rectangle';
          analysisRectangle.dataset.analysisHandle = 'move';
          for (const handle of ['nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w']) {
            const node = document.createElement('span');
            node.dataset.analysisHandle = handle;
            analysisRectangle.append(node);
          }
          analysisOverlay.append(analysisRectangle);
          analysisViewer.append(analysisOverlay);
          controlHost.append(analysisViewer);
          let analysisState = {rect: [.15, .2, .8, .75]};
          const drawAnalysis = state => Object.assign(analysisRectangle.style, {
            left: `${state.rect[0] * 100}%`, top: `${state.rect[1] * 100}%`,
            width: `${(state.rect[2] - state.rect[0]) * 100}%`,
            height: `${(state.rect[3] - state.rect[1]) * 100}%`,
          });
          drawAnalysis(analysisState);
          const analysisTool = new globalThis.NkcolorRectangleTool.RectangleTool({
            surface: analysisOverlay,
            adapter: globalThis.NkcolorRectangleTool.createAnalysisRectangleAdapter(),
            read: () => analysisState,
            write: state => { analysisState = state; drawAnalysis(state); },
          });
          rectangleSnapshots.analysis = {state: analysisState, tree: visualTree(analysisViewer)};

          const cropSvg = document.createElementNS(svgNamespace, 'svg');
          cropSvg.id = 'levelOverlay';
          cropSvg.classList.add('active');
          cropSvg.setAttribute('viewBox', '0 0 320 200');
          Object.assign(cropSvg.style, {position: 'relative', width: '320px', height: '200px'});
          const cropArea = document.createElementNS(svgNamespace, 'rect');
          cropArea.classList.add('crop-move-area');
          cropArea.dataset.cropMove = '';
          cropArea.setAttribute('x', '48'); cropArea.setAttribute('y', '40');
          cropArea.setAttribute('width', '208'); cropArea.setAttribute('height', '110');
          const cropHandle = document.createElementNS(svgNamespace, 'circle');
          cropHandle.classList.add('crop-handle');
          cropHandle.dataset.cropHandle = 'se';
          cropHandle.setAttribute('cx', '256'); cropHandle.setAttribute('cy', '150');
          cropHandle.setAttribute('r', '6');
          cropSvg.append(cropArea, cropHandle);
          controlHost.append(cropSvg);
          let cropState = {rect: [.15, .2, .8, .75], rotation: 2.5, autocrop: false, crop_modified: true};
          const cropTool = new globalThis.NkcolorRectangleTool.RectangleTool({
            surface: cropSvg,
            adapter: globalThis.NkcolorRectangleTool.createCropRectangleAdapter(),
            read: () => cropState, write: state => { cropState = state; },
          });
          rectangleSnapshots.crop = {state: cropState, tree: visualTree(cropSvg)};
          controlSnapshots.rectangles = rectangleSnapshots;

          const viewportHost = document.createElement('div');
          viewportHost.className = 'viewer';
          Object.assign(viewportHost.style, {width: '320px', height: '200px'});
          const stage = document.createElement('div'); stage.className = 'image-stage';
          const frame = document.createElement('div'); frame.className = 'image-frame';
          const viewportImage = document.createElement('img');
          frame.append(viewportImage); stage.append(frame); viewportHost.append(stage);
          controlHost.append(viewportHost);
          const viewport = new globalThis.NkcolorImageViewport.ImageViewport({
            viewer: viewportHost, stage, frame, image: viewportImage,
          });
          viewport.setBackground('middle');
          const fit = viewport.setSource({width: 1200, height: 800, mode: 'display'});
          const fitTree = visualTree(viewportHost);
          const cropMode = viewport.enterCropMode();
          controlSnapshots.viewport = {
            fit, fitTree, cropMode, cropTree: visualTree(viewportHost),
          };

          const visibility = {observe(_element, show) { show(); return () => {}; }};
          const loading = {load() { return Promise.reject(new Error('snapshot load failure')); }};
          const objectUrls = {set() { return 'blob:snapshot'; }, delete() {}};
          const directThumbnail = new globalThis.NkcolorImageThumbnail.ImageThumbnail({
            visibility, loading, objectUrls, key: 'direct', alt: 'Direct thumbnail',
          });
          directThumbnail.setSources({scan: 'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw=='});
          const directHost = document.createElement('div');
          directHost.className = 'edit-frame-card';
          directHost.style.width = '240px';
          directHost.append(directThumbnail.element);
          controlHost.append(directHost);
          const direct = visualTree(directThumbnail.element);
          const failedThumbnail = new globalThis.NkcolorImageThumbnail.ImageThumbnail({
            visibility, loading, objectUrls, key: 'failed', alt: 'Failed thumbnail',
          });
          failedThumbnail.setSources({scan: '/snapshot-missing'});
          await new Promise(resolve => setTimeout(resolve, 0));
          const failedHost = document.createElement('div');
          failedHost.className = 'edit-frame-card';
          failedHost.style.width = '240px';
          failedHost.append(failedThumbnail.element);
          controlHost.append(failedHost);
          controlSnapshots.thumbnails = {
            direct,
            failed: {error: failedThumbnail.error?.message || '', tree: visualTree(failedThumbnail.element)},
          };

          const result = {cards: cardSnapshots, controls: controlSnapshots};
          for (const card of cards) card.dispose();
          range.destroy();
          scrub.destroy();
          for (const editor of curveEditors) editor.destroy();
          analysisTool.destroy();
          cropTool.destroy();
          viewport.destroy();
          directThumbnail.dispose();
          failedThumbnail.dispose();
          fixture.remove();
          return result;
        })()
        """
    )


def test_phase9_card_and_control_visual_states_match_snapshot(browser):
    actual = _phase9_snapshots(browser)
    controls = actual["controls"]
    states = {
        **{f"card/{name}": value for name, value in actual["cards"].items()},
        **{
            f"control/{name}": controls[name]
            for name in (
                "range-idle",
                "range-live",
                "range-disabled",
                "scrub-idle",
                "scrub-active",
            )
        },
        **{f"curve/{name}": value for name, value in controls["curves"].items()},
        **{f"histogram/{name}": value for name, value in controls["histograms"].items()},
        **{f"rectangle/{name}": value for name, value in controls["rectangles"].items()},
        "viewport/fit": {
            "state": controls["viewport"]["fit"],
            "tree": controls["viewport"]["fitTree"],
        },
        "viewport/crop": {
            "state": controls["viewport"]["cropMode"],
            "tree": controls["viewport"]["cropTree"],
        },
        **{f"thumbnail/{name}": value for name, value in controls["thumbnails"].items()},
    }
    fingerprints = {
        name: hashlib.sha256(
            json.dumps(value, separators=(",", ":"), sort_keys=True).encode()
        ).hexdigest()
        for name, value in states.items()
    }
    expected = json.loads(SNAPSHOT.read_text())
    if os.environ.get("NKCOLOR_PRINT_PHASE9_SNAPSHOTS"):
        print(json.dumps(fingerprints, indent=2, sort_keys=True))

    assert fingerprints == expected
