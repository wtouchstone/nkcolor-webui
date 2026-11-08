(function (root) {
  'use strict';

  // One reader for "what does this image support, and what is wrong with it".
  // The sidebar card, the Pre-calibration rectangle, and the Edit status all
  // asked this in their own way and gave different answers. They now agree
  // because they read the same image record through these functions.

  /** Return whether this image carries complete Nikon capture evidence. */
  function exactNikonAvailable(item) {
    return Boolean(item && item.nikon_available);
  }

  /** Find one library image by id. */
  function findCapture(items, captureId) {
    if (!Array.isArray(items) || captureId === null || captureId === undefined) return null;
    return items.find(entry => entry && entry.id === captureId) || null;
  }

  /** Return whether the named image supports the exact Nikon reconstruction. */
  function captureHasExactNikon(items, captureId) {
    return exactNikonAvailable(findCapture(items, captureId));
  }

  /** Describe the one problem worth marking on this image, most severe first.

  `kind` is `unreadable`, `cache`, `nikon`, `render`, or an empty string when
  the image has no problem. An image with complete Nikon evidence never
  reports a `nikon` problem. `render` is a problem the render worked around:
  the image still renders (user direction, 2026-11-07). */
  function captureProblem(item) {
    if (!item) return {kind: '', text: ''};
    if (item.process === 'unreadable') {
      return {kind: 'unreadable', text: String(item.warning || 'Could not open')};
    }
    if (item.cache_error) return {kind: 'cache', text: String(item.cache_error)};
    if (!exactNikonAvailable(item) && item.warning) {
      return {kind: 'nikon', text: String(item.warning)};
    }
    if (item.render_warning) return {kind: 'render', text: String(item.render_warning)};
    return {kind: '', text: ''};
  }

  root.NkcolorNikonEvidence = Object.freeze({
    captureHasExactNikon,
    captureProblem,
    exactNikonAvailable,
    findCapture,
  });
})(typeof globalThis === 'undefined' ? this : globalThis);
