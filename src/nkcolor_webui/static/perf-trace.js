(function (root) {
  'use strict';

  // Browser half of the performance trace (user request, 2026-11-04). The
  // server writes the trace file (perf_trace.py) while the trace is on; then
  // this page sends its own events to /api/trace: every request and image
  // load, every main-thread block, and errors. At the full level it also
  // sends every method of the page's classes and app.js functions that takes
  // MIN_MS or longer. When the trace is off, it records nothing and sends
  // nothing.
  //
  // The trace can be switched on and off while the server runs (user
  // request, 2026-11-10), from Preferences or from another machine. This page
  // reads the trace state every POLL_MS while it is visible, so it joins a
  // trace that someone else switched on.

  const MIN_MS = 2;
  const FLUSH_MS = 2000;
  const POLL_MS = 20000;
  const LIMIT = 20000;
  const state = {
    on: null, level: '', status: null, events: [], observers: [], timer: null, poll: null, wrapped: 0,
    switchInput: null, switchStatus: null, switchError: '',
  };
  const now = () => performance.now();
  const epoch = moment => performance.timeOrigin + moment;

  function record(kind, name, start, duration, fields) {
    if (state.on === false || state.events.length >= LIMIT) return;
    state.events.push({source: 'browser', kind, name: String(name), epoch: epoch(start),
      ms: Math.round(duration * 1000) / 1000, ...(fields || {})});
  }

  function flush() {
    if (!state.on || !state.events.length) return;
    while (state.events.length) {
      const events = state.events.splice(0, 2000);
      try {
        root.fetch('/api/trace', {method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({events}), keepalive: events.length < 200}).catch(() => {});
      } catch (_error) {
        return;
      }
    }
  }

  function timed(fn, name) {
    if (typeof fn !== 'function' || fn.__nkcolorTraced) return fn;
    const traced = function (...args) {
      if (state.on === false || state.level === 'light') return fn.apply(this, args);
      const start = now();
      let result;
      try {
        result = fn.apply(this, args);
      } catch (error) {
        record('call', name, start, now() - start, {error: String(error && error.message || error).slice(0, 200)});
        throw error;
      }
      if (result && typeof result.then === 'function') {
        result.then(
          () => { const ms = now() - start; if (ms >= MIN_MS) record('async', name, start, ms); },
          error => record('async', name, start, now() - start, {error: String(error && error.message || error).slice(0, 200)}),
        );
      } else {
        const ms = now() - start;
        if (ms >= MIN_MS) record('call', name, start, ms);
      }
      return result;
    };
    traced.__nkcolorTraced = true;
    return traced;
  }

  function isClass(value) {
    return typeof value === 'function' && /^class[\s{]/.test(Function.prototype.toString.call(value));
  }

  function instrumentClass(cls, label) {
    for (const target of [cls.prototype, cls]) {
      for (const key of Object.getOwnPropertyNames(target)) {
        if (key === 'constructor' || key === 'prototype' || key === 'length' || key === 'name') continue;
        const descriptor = Object.getOwnPropertyDescriptor(target, key);
        if (!descriptor || typeof descriptor.value !== 'function' || !descriptor.writable) continue;
        if (isClass(descriptor.value)) continue;
        try {
          target[key] = timed(descriptor.value, `${label}.${target === cls ? '' : 'prototype.'}${key}`);
          state.wrapped += 1;
        } catch (_error) {
          // A frozen class keeps its own methods
        }
      }
    }
  }

  // The page's classes: every class exported on an Nkcolor* namespace
  function instrumentNamespaces() {
    for (const space of Object.keys(root).filter(key => key.startsWith('Nkcolor') && key !== 'NkcolorTrace')) {
      const value = root[space];
      if (!value || typeof value !== 'object') continue;
      for (const [name, member] of Object.entries(value)) {
        if (isClass(member)) instrumentClass(member, `${space}.${name}`);
      }
    }
  }

  // app.js functions are global bindings: replacing them times every call
  // that goes through the name.
  function instrumentGlobals() {
    for (const key of Object.keys(root)) {
      const descriptor = Object.getOwnPropertyDescriptor(root, key);
      if (!descriptor || typeof descriptor.value !== 'function' || !descriptor.writable) continue;
      const value = descriptor.value;
      if (value.__nkcolorTraced || isClass(value) || key.startsWith('Nkcolor')) continue;
      const source = Function.prototype.toString.call(value);
      if (source.includes('[native code]')) continue;
      try {
        root[key] = timed(value, `app.${key}`);
        state.wrapped += 1;
      } catch (_error) {
        // Not writable after all
      }
    }
  }

  function observeEntries(type, handle, options = {}, buffered = true) {
    try {
      const observer = new PerformanceObserver(list => { for (const entry of list.getEntries()) handle(entry); });
      observer.observe({type, buffered, ...options});
      state.observers.push(observer);
    } catch (_error) {
      // This browser does not offer the entry type
    }
  }

  function path(url) {
    try {
      const parsed = new URL(url, root.location.href);
      return parsed.pathname + (parsed.search ? parsed.search.slice(0, 160) : '');
    } catch (_error) {
      return String(url).slice(0, 200);
    }
  }

  // A trace switched on later in the life of the page does not replay the
  // entries from before it (buffered false).
  function startObservers(buffered = true) {
    const observe = (type, handle, options = {}) => observeEntries(type, handle, options, buffered);
    try { performance.setResourceTimingBufferSize(20000); } catch (_error) { /* not offered */ }
    observe('navigation', entry => record('navigation', entry.name, entry.startTime, entry.duration, {
      dom_interactive: entry.domInteractive, dom_content_loaded: entry.domContentLoadedEventEnd,
      load: entry.loadEventEnd, transfer: entry.transferSize,
    }));
    observe('resource', entry => {
      if (path(entry.name).startsWith('/api/trace')) return;
      record('resource', path(entry.name), entry.startTime, entry.duration, {
        initiator: entry.initiatorType, bytes: entry.transferSize, body: entry.decodedBodySize,
        wait_ms: entry.responseStart && entry.requestStart ? Math.round(entry.responseStart - entry.requestStart) : null,
        download_ms: entry.responseEnd && entry.responseStart ? Math.round(entry.responseEnd - entry.responseStart) : null,
        queued_ms: entry.requestStart ? Math.round(entry.requestStart - entry.startTime) : null,
      });
    });
    observe('longtask', entry => record('longtask', entry.name, entry.startTime, entry.duration, {
      attribution: (entry.attribution || []).map(item => item.containerSrc || item.name).slice(0, 4),
    }));
    observe('long-animation-frame', entry => record('frame', 'long animation frame', entry.startTime, entry.duration, {
      blocking_ms: entry.blockingDuration, render_ms: entry.renderStart ? Math.round(entry.startTime + entry.duration - entry.renderStart) : null,
      scripts: (entry.scripts || []).slice(0, 6).map(script => ({
        ms: Math.round(script.duration), invoker: String(script.invoker || '').slice(0, 120),
        function: script.sourceFunctionName, source: path(script.sourceURL || ''), char: script.sourceCharPosition,
      })),
    }));
    observe('paint', entry => record('paint', entry.name, entry.startTime, 0));
    observe('event', entry => record('input', entry.name, entry.startTime, entry.duration, {
      processing_ms: Math.round(entry.processingEnd - entry.processingStart),
      delay_ms: Math.round(entry.processingStart - entry.startTime),
    }), {durationThreshold: 16});
    observe('measure', entry => record('measure', entry.name, entry.startTime, entry.duration));
  }

  function describeBrowser() {
    record('browser', 'start', 0, now(), {
      user_agent: navigator.userAgent, cores: navigator.hardwareConcurrency,
      memory_gb: navigator.deviceMemory || null, webgpu: Boolean(navigator.gpu),
      screen: `${root.screen?.width}x${root.screen?.height}@${root.devicePixelRatio}`,
    });
    if (!navigator.gpu) return;
    const start = now();
    navigator.gpu.requestAdapter().then(adapter => {
      const info = adapter?.info || {};
      record('browser', 'webgpu adapter', start, now() - start, {
        found: Boolean(adapter), vendor: info.vendor, architecture: info.architecture,
        device: info.device, description: info.description,
      });
    }).catch(error => record('browser', 'webgpu adapter', start, now() - start, {error: String(error)}));
  }

  function stop() {
    state.on = false;
    state.level = '';
    state.events.length = 0;
    for (const observer of state.observers) observer.disconnect();
    state.observers.length = 0;
    if (state.timer !== null) root.clearInterval(state.timer);
    state.timer = null;
  }

  // Follow the server's trace state: start or stop recording to match it.
  function apply(value) {
    state.status = value && typeof value === 'object' ? value : null;
    if (!state.status || !state.status.on) {
      if (state.on) flush();
      stop();
      render();
      return;
    }
    state.level = String(state.status.level || 'full');
    if (!state.on) {
      const restarted = state.on === false;
      state.on = true;
      if (restarted) startObservers(false);
      record('browser', 'trace on', now(), 0, {wrapped: state.wrapped, server_file: state.status.path, level: state.level});
      flush();
      if (state.timer === null) state.timer = root.setInterval(flush, FLUSH_MS);
    }
    render();
  }

  function refresh() {
    return root.fetch('/api/trace').then(response => response.json()).then(apply).catch(() => {
      if (state.on === null) stop();
    });
  }

  function start() {
    refresh();
    root.addEventListener('pagehide', flush);
    state.poll = root.setInterval(() => {
      if (root.document && root.document.visibilityState === 'hidden') return;
      refresh();
    }, POLL_MS);
  }

  // The Preferences switch. It acts at once, without the Save button.
  function describe(value) {
    if (!value || !value.on) return '';
    if (typeof value.ends_at === 'number') {
      const time = new Date(value.ends_at * 1000).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'});
      return `The trace is on until ${time}.`;
    }
    return 'The trace is on until the server stops.';
  }

  function render() {
    if (!state.switchInput) return;
    state.switchInput.checked = Boolean(state.status && state.status.on);
    if (state.switchStatus) state.switchStatus.textContent = state.switchError || describe(state.status);
  }

  async function switchTrace(on) {
    const response = await root.fetch('/api/trace/switch', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({on}),
    });
    const value = await response.json().catch(() => null);
    if (!response.ok) throw new Error(String(value && value.error || response.statusText || response.status));
    return value;
  }

  function bindSwitch(input, status) {
    if (!input || state.switchInput === input) return;
    state.switchInput = input;
    state.switchStatus = status || null;
    input.addEventListener('change', () => {
      input.disabled = true;
      switchTrace(input.checked).then(value => {
        state.switchError = '';
        apply(value);
      }).catch(error => {
        state.switchError = `The trace did not change. ${String(error && error.message || error)}`;
        return refresh();
      }).finally(() => {
        input.disabled = false;
        render();
      });
    });
    render();
  }

  function bindPreferences() {
    const document = root.document;
    if (!document) return;
    bindSwitch(document.getElementById('traceSwitch'), document.getElementById('traceStatus'));
    const dialog = document.getElementById('preferencesDialog');
    if (!dialog || typeof root.MutationObserver !== 'function') return;
    // Read the state again each time Preferences opens
    new root.MutationObserver(() => {
      if (!dialog.open) return;
      state.switchError = '';
      refresh();
    }).observe(dialog, {attributes: true, attributeFilter: ['open']});
  }

  root.addEventListener('error', event => record('error', event.message || 'error', now(), 0, {
    source: path(event.filename || ''), line: event.lineno,
  }));
  root.addEventListener('unhandledrejection', event => record('error', 'unhandled rejection', now(), 0, {
    reason: String(event.reason && event.reason.message || event.reason).slice(0, 300),
  }));

  instrumentNamespaces();
  startObservers();
  describeBrowser();
  // app.js loads after this file; time its functions once it has run
  root.addEventListener('DOMContentLoaded', () => {
    bindPreferences();
    if (state.on === false) return;
    instrumentGlobals();
    record('browser', 'app functions timed', now(), 0, {wrapped: state.wrapped});
  });
  start();

  root.NkcolorTrace = Object.freeze({record, flush, timed, state, refresh, bindSwitch});
})(typeof globalThis === 'undefined' ? this : globalThis);
