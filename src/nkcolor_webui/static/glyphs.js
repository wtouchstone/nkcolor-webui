(function (root) {
  'use strict';

  const GLYPHS = Object.freeze(Object.fromEntries(Object.entries({
    close: {text: '×'},
    parent: {text: '↑'},
    moveUp: {text: '↑'},
    moveDown: {text: '↓'},
    rotateLeft: {
      path: 'M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8M3 3v5h5',
    },
    rotateRight: {
      path: 'M21 12a9 9 0 1 1-9-9c2.52 0 4.93 1 6.74 2.74L21 8M21 3v5h-5',
    },
    nudgeLeft: {text: '◀'},
    nudgeRight: {text: '▶'},
    more: {text: '…'},
    zoomOut: {text: '−'},
    zoomIn: {text: '+'},
    plus: {path: 'M12 5v14M5 12h14'},
    fullscreen: {text: '⛶'},
    warning: {text: '!'},
    help: {text: '?'},
    pending: {text: '…'},
    disclosureClosed: {text: '▾'},
    disclosureOpen: {text: '▴'},
    breadcrumb: {text: '›'},
    folder: {text: '📁'},
    selected: {text: '✓'},
    shadowClipping: {text: '▼'},
    highlightClipping: {text: '▲'},
    preview: {
      path: 'M12 5C6.8 5 2.9 8.4 1.5 12c1.4 3.6 5.3 7 10.5 7s9.1-3.4 10.5-7'
        + 'c-1.4-3.6-5.3-7-10.5-7Zm0 11.5a4.5 4.5 0 1 1 0-9 4.5 4.5 0 0 1 0 9Z'
        + 'M12 10a2 2 0 1 0 0 4 2 2 0 0 0 0-4Z',
    },
    autofocus: {text: 'AF'},
    flipHorizontal: {path: 'M12 3v18M9 6 4 12l5 6V6Zm6 0 5 6-5 6V6Z'},
    flipVertical: {path: 'M3 12h18M6 9l6-5 6 5H6Zm0 6 6 5 6-5H6Z'},
    tungstenLight: {
      path: 'M9 18h6M10 21.5h4M12 2.5a6.5 6.5 0 0 0-3.8 11.8c.5.4.8 1 .8 1.6V16h6v-.1'
        + 'c0-.6.3-1.2.8-1.6A6.5 6.5 0 0 0 12 2.5Z',
    },
    removeCircle: {path: 'M12 2.5a9.5 9.5 0 1 0 0 19 9.5 9.5 0 0 0 0-19ZM8.6 8.6l6.8 6.8M15.4 8.6l-6.8 6.8'},
    daylight: {
      path: 'M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8ZM12 2v2.5M12 19.5V22M2 12h2.5M19.5 12H22'
        + 'M4.9 4.9l1.8 1.8M17.3 17.3l1.8 1.8M4.9 19.1l1.8-1.8M17.3 6.7l1.8-1.8',
    },
    brush: {path: 'M3.5 20.5 4.8 16 16 4.8l3.2 3.2L8 19.2l-4.5 1.3ZM14.5 6.3l3.2 3.2M16 3l5 5'},
    // Frame lights and the test chart flag (user direction, 2026-11-18)
    flash: {path: 'M13.5 2.5 5 13.5h6.5L10.5 21.5 19 10.5h-6.5l1-8Z'},
    overcast: {path: 'M7 18.5h10.5a4 4 0 0 0 .4-8 6 6 0 0 0-11.6 1.7A3.4 3.4 0 0 0 7 18.5Z'},
    testChart: {path: 'M5.5 21.5V3M5.5 3.5h12l-2.6 4.25 2.6 4.25h-12'},
  }).map(([name, value]) => [name, Object.freeze(value)])));

  function definition(name) {
    const glyph = GLYPHS[name];
    if (!glyph) throw new RangeError(`Unknown glyph: ${String(name)}`);
    return glyph;
  }

  function text(name) {
    const glyph = definition(name);
    if (glyph.text === undefined) throw new TypeError(`${name} is not a text glyph.`);
    return glyph.text;
  }

  /** Return the outline of a drawn glyph, for a caller placing its own node. */
  function path(name) {
    const glyph = definition(name);
    if (glyph.path === undefined) throw new TypeError(`${name} is not a drawn glyph.`);
    return glyph.path;
  }

  function render(element, name) {
    if (!element || typeof element.replaceChildren !== 'function') {
      throw new TypeError('Glyph rendering needs a DOM element.');
    }
    const glyph = definition(name);
    element.dataset.glyph = name;
    if (glyph.text !== undefined) {
      element.textContent = glyph.text;
      return element;
    }
    const document = element.ownerDocument;
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    path.setAttribute('d', glyph.path);
    svg.append(path);
    element.replaceChildren(svg);
    return element;
  }

  function apply(scope = root.document) {
    if (!scope) return 0;
    const document = scope.ownerDocument || scope;
    const documentElement = document.documentElement;
    for (const [name, glyph] of Object.entries(GLYPHS)) {
      if (glyph.text !== undefined && documentElement?.style) {
        const cssName = name.replace(/[A-Z]/g, letter => `-${letter.toLowerCase()}`);
        documentElement.style.setProperty(`--glyph-${cssName}`, JSON.stringify(glyph.text));
      }
    }
    const elements = [];
    if (scope.nodeType === 1 && scope.matches?.('[data-glyph]')) elements.push(scope);
    elements.push(...(scope.querySelectorAll?.('[data-glyph]') || []));
    for (const element of elements) render(element, element.dataset.glyph);
    return elements.length;
  }

  root.NkcolorGlyphs = Object.freeze({GLYPHS, text, path, render, apply});
  if (root.document) apply(root.document);
})(typeof globalThis !== 'undefined' ? globalThis : this);
