(function (root) {
  'use strict';

  // One reader for a scan frame's status text. The Scan cards, the Edit
  // sidebar, the Pre-calibration grid, and the status line each had their
  // own copy. The sidebar copy read only the frame's queue check, which the
  // Scan button clears when it hands the frame to the scanner, so a frame
  // waiting in the scanner queue said "Not queued" (user report,
  // 2026-12-05: "enforce SSOT").

  /** Whether the frame's `kind` capture ("scan" or "preview") was made at
  its current position. */
  function captureMatchesOffset(item, kind) {
    const id = item[`${kind}_capture_id`];
    const current = Number(item.offset) || 0;
    const captured = item[`${kind}_offset`];
    return Boolean(id) && (captured === undefined ? current : Number(captured) || 0) === current;
  }

  /** The status text of one scan frame. The scanner job's state comes
  first; the frame's own queue check counts only when no job holds it. */
  function text(item) {
    if (!item) return 'Not queued';
    if (item.state === 'processing') return 'Processing';
    if (item.state === 'preview-queued') return 'Preview queued';
    if (item.state === 'previewing') return 'Previewing';
    if (item.state === 'scanning') return 'Scanning';
    if (item.state === 'queued' || item.state === 'starting') return 'Queued';
    if (captureMatchesOffset(item, 'scan')) return 'Scanned';
    if (captureMatchesOffset(item, 'preview')) return 'Preview';
    if (item.scan_capture_id || item.preview_capture_id) return 'Position changed';
    return item.queued ? 'Queued' : 'Not queued';
  }

  // Fields each window keeps for itself and never shares in the saved UI
  // state. The queue check is per window; the rest come from the scanner
  // job, which each window polls. Saving them made every scan progress
  // update a save to the server, three a second with two windows open
  // (user report, 2026-12-05: "thumbnails are stuck and server is generally
  // very slow"). The server strips the same list (app.py
  // LOCAL_SCAN_FRAME_KEYS).
  const localKeys = Object.freeze(['queued', 'state', 'progress', 'eta_seconds', 'activeReplacementStarted']);

  /** A copy of one scan frame without the fields each window keeps. */
  function shared(item) {
    const result = {...item};
    for (const key of localKeys) delete result[key];
    return result;
  }

  root.NkcolorFrameStatus = Object.freeze({captureMatchesOffset, localKeys, shared, text});
})(typeof globalThis === 'undefined' ? this : globalThis);
