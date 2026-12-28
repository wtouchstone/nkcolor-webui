(function (root) {
  'use strict';

  const MODEL_VERSION = 1;
  const SHARED_STATE_SCHEMA = 12;
  const DEFAULT_SCAN_QUARTER_TURNS = 3;

  function record(value, name) {
    if (typeof value !== 'object' || Array.isArray(value)) {
      throw new TypeError(`${name} must be an object`);
    }
    return value;
  }

  function copy(value, name = 'value', ancestors = new Set()) {
    if (value === null || typeof value === 'string' || typeof value === 'boolean') return value;
    if (typeof value === 'number') {
      if (!Number.isFinite(value)) throw new RangeError(`${name} must contain finite numbers`);
      return value;
    }
    if (typeof value !== 'object') throw new TypeError(`${name} must contain JSON values`);
    if (ancestors.has(value)) throw new TypeError(`${name} must contain JSON values`);
    ancestors.add(value);
    let result;
    if (Array.isArray(value)) {
      result = value.map((item, index) => copy(item, `${name}[${index}]`, ancestors));
    } else {
      result = {};
      for (const [key, item] of Object.entries(value)) result[key] = copy(item, `${name}.${key}`, ancestors);
    }
    ancestors.delete(value);
    return result;
  }

  function number(value, fallback, name) {
    if (value === undefined || value === null || value === '') return fallback;
    if (typeof value === 'boolean') throw new TypeError(`${name} must be a finite number`);
    const result = Number(value);
    if (!Number.isFinite(result)) throw new TypeError(`${name} must be a finite number`);
    return result;
  }

  function integer(value, fallback, name) {
    if (typeof value === 'boolean') throw new TypeError(`${name} must be an integer`);
    if (typeof value === 'string' && !/^[+-]?\d+$/.test(value.trim())) {
      throw new TypeError(`${name} must be an integer`);
    }
    const result = number(value, fallback, name);
    if (!Number.isInteger(result)) throw new TypeError(`${name} must be an integer`);
    return result;
  }

  function boolean(value, fallback, name) {
    if (value === undefined || value === null) return fallback;
    if (typeof value !== 'boolean') throw new TypeError(`${name} must be a boolean`);
    return value;
  }

  function nullableString(value, name) {
    if (value === undefined || value === null) return null;
    if (typeof value !== 'string') throw new TypeError(`${name} must be a string or null`);
    return value;
  }

  function string(value, name) {
    if (typeof value !== 'string') throw new TypeError(`${name} must be a string`);
    return value;
  }

  function requiredString(value, name) {
    if (typeof value !== 'string' || value.length === 0) {
      throw new TypeError(`${name} must be a nonempty string`);
    }
    return value;
  }

  function extraFields(source, known) {
    const result = {};
    const names = new Set(known);
    for (const [key, value] of Object.entries(source)) {
      if (!names.has(key)) result[key] = copy(value);
    }
    return result;
  }

  function numberArray(value, length, name, fallback = null) {
    if (value === undefined || value === null) return fallback === null ? null : fallback.slice();
    if (!Array.isArray(value) || value.length !== length) {
      throw new TypeError(`${name} must contain ${length} numbers`);
    }
    return value.map((item, index) => number(item, undefined, `${name}[${index}]`));
  }

  function quarterTurns(value, fallback, name = 'quarter turns') {
    const result = integer(value, fallback, name);
    return ((result % 4) + 4) % 4;
  }

  const GEOMETRY_FIELDS = ['quarter_turns', 'flip_horizontal', 'flip_vertical', 'rotation', 'crop', 'crop_modified', 'autocrop', 'autocrop_buffer', 'debug_crop'];

  function adaptGeometry(value = {}) {
    const source = record(value, 'geometry');
    const crop = numberArray(source.crop, 4, 'geometry.crop', [0, 0, 1, 1]);
    if (crop.some(item => item < 0 || item > 1) || crop[0] >= crop[2] || crop[1] >= crop[3]) {
      throw new RangeError('geometry.crop must be an ordered normalized rectangle');
    }
    const autocropBuffer = number(source.autocrop_buffer, 0, 'geometry.autocrop_buffer');
    if (autocropBuffer < 0 || autocropBuffer > 1000) throw new RangeError('geometry.autocrop_buffer must be from 0 through 1000');
    const rotation = number(source.rotation, 0, 'geometry.rotation');
    if (rotation < -45 || rotation > 45) throw new RangeError('geometry.rotation must be from -45 through 45');
    return {
      ...extraFields(source, GEOMETRY_FIELDS),
      quarter_turns: quarterTurns(source.quarter_turns, 0, 'geometry.quarter_turns'),
      flip_horizontal: boolean(source.flip_horizontal, false, 'geometry.flip_horizontal'),
      flip_vertical: boolean(source.flip_vertical, false, 'geometry.flip_vertical'),
      rotation,
      crop,
      crop_modified: boolean(source.crop_modified, false, 'geometry.crop_modified'),
      autocrop: boolean(source.autocrop, true, 'geometry.autocrop'),
      autocrop_buffer: autocropBuffer,
      debug_crop: boolean(source.debug_crop, false, 'geometry.debug_crop'),
    };
  }

  function serializeGeometry(value = {}) {
    return adaptGeometry(value);
  }

  const SCAN_FRAME_STATE_FIELDS = ['index', 'frame', 'scanIndex', 'scan_index', 'rect', 'thumbnailBounds', 'thumbnailFrame', 'baseDensity', 'autoOffset', 'offset', 'quarterTurns', 'quarter_turns', 'queued', 'hasThumbnail', 'state', 'version', 'thumbnailVersion', 'preview_capture_id', 'scan_capture_id', 'error', 'preview_offset', 'scan_offset', 'progress', 'eta_seconds', 'preview', 'activeReplacementStarted'];

  function adaptScanFrameState(value) {
    const source = record(value, 'scan frame state');
    const frame = integer(source.frame, undefined, 'scan frame state.frame');
    if (frame < 1) throw new RangeError('scan frame state.frame must be at least 1');
    const result = {
      ...extraFields(source, SCAN_FRAME_STATE_FIELDS),
      index: integer(source.index, frame - 1, 'scan frame state.index'),
      frame,
      scanIndex: integer(source.scanIndex === undefined ? source.scan_index : source.scanIndex, frame, 'scan frame state.scanIndex'),
      autoOffset: 0,
      offset: number(source.offset, 0, 'scan frame state.offset'),
      quarterTurns: quarterTurns(
        source.quarterTurns === undefined ? source.quarter_turns : source.quarterTurns,
        DEFAULT_SCAN_QUARTER_TURNS,
        'scan frame state.quarterTurns',
      ),
      queued: boolean(source.queued, true, 'scan frame state.queued'),
      hasThumbnail: boolean(source.hasThumbnail, false, 'scan frame state.hasThumbnail'),
      state: nullableString(source.state, 'scan frame state.state') || 'queued',
      version: integer(source.version, 0, 'scan frame state.version'),
      thumbnailVersion: integer(source.thumbnailVersion, 0, 'scan frame state.thumbnailVersion'),
    };
    for (const [key, length] of [['rect', 4], ['thumbnailBounds', 4], ['thumbnailFrame', 3], ['baseDensity', 3]]) {
      if (source[key] !== undefined && source[key] !== null) result[key] = numberArray(source[key], length, `scan frame state.${key}`);
    }
    for (const key of ['preview_capture_id', 'scan_capture_id', 'error']) {
      if (source[key] !== undefined) result[key] = nullableString(source[key], `scan frame state.${key}`);
    }
    for (const key of ['preview_offset', 'scan_offset', 'progress', 'eta_seconds']) {
      if (source[key] !== undefined && source[key] !== null) result[key] = number(source[key], 0, `scan frame state.${key}`);
    }
    for (const key of ['preview', 'activeReplacementStarted']) {
      if (source[key] !== undefined) result[key] = boolean(source[key], false, `scan frame state.${key}`);
    }
    return result;
  }

  function serializeScanFrameState(value) {
    const result = adaptScanFrameState(value);
    delete result.queued;
    delete result.activeReplacementStarted;
    return result;
  }

  const SCAN_FRAME_REQUEST_FIELDS = ['frame', 'scan_index', 'rect', 'adjustment', 'quarter_turns', 'thumbnail', 'preview', 'replace_scan_capture_id'];

  function scanRequestRect(value) {
    if (value === undefined || value === null) return null;
    if (!Array.isArray(value) || value.length !== 4) {
      throw new RangeError('scan frame request.rect must contain four integers');
    }
    const rect = value.map(item => integer(item, undefined, 'scan frame request.rect'));
    if (Math.min(...rect) < 0) throw new RangeError('scan frame request.rect values must not be negative');
    if (rect[2] <= rect[0] || rect[3] <= rect[1]) {
      throw new RangeError('scan frame request.rect must have a positive height and width');
    }
    return rect;
  }

  function scanRequestAdjustment(value) {
    if (Array.isArray(value)) {
      if (!value.length) throw new RangeError('scan frame request.adjustment must not be an empty list');
      value = value[value.length - 1];
    }
    return scanInteger(value, 0, 'scan frame request.adjustment');
  }

  function adaptScanFrameRequest(value) {
    const source = record(value, 'scan frame request');
    if (source.frame === undefined) throw new RangeError('scan frame request needs a frame number');
    const frame = integer(source.frame, undefined, 'scan frame request.frame');
    if (frame < 1) throw new RangeError('scan frame request.frame must be at least 1');
    let replacement = nullableString(source.replace_scan_capture_id, 'scan frame request.replace_scan_capture_id');
    if (replacement === '') replacement = null;
    const result = {
      ...extraFields(source, SCAN_FRAME_REQUEST_FIELDS),
      frame,
      rect: scanRequestRect(source.rect),
      adjustment: scanRequestAdjustment(source.adjustment),
      quarter_turns: ((scanInteger(source.quarter_turns, DEFAULT_SCAN_QUARTER_TURNS, 'scan frame request.quarter_turns') % 4) + 4) % 4,
      thumbnail: scanBoolean(source.thumbnail, false, 'scan frame request.thumbnail'),
      preview: scanBoolean(source.preview, false, 'scan frame request.preview'),
      replace_scan_capture_id: replacement,
    };
    if (source.scan_index !== undefined && source.scan_index !== null && source.scan_index !== '') {
      result.scan_index = scanBoundedInteger(source.scan_index, undefined, 'scan frame request.scan_index', 0, 0x7fffffff);
    }
    return result;
  }

  function serializeScanFrameRequest(value) {
    return adaptScanFrameRequest(value);
  }

  const PROJECT_ITEM_FIELDS = ['id', 'name', 'active', 'process', 'nikon_available', 'nikon_note', 'infrared_available', 'super_fine', 'monochrome', 'warning', 'render_warning', 'preview', 'frame', 'frame_offset', 'frame_rotation', 'prepared', 'cache_ready', 'cache_error', 'thumbnail_version', 'scan_hash'];

  function adaptProjectItem(value) {
    const source = record(value, 'project item');
    const id = requiredString(source.id, 'project item.id');
    const frame = source.frame === undefined || source.frame === null
      ? null
      : integer(source.frame, null, 'project item.frame');
    if (frame !== null && frame < 0) throw new RangeError('project item.frame must not be negative');
    const frameOffset = source.frame_offset === undefined || source.frame_offset === null
      ? null
      : integer(source.frame_offset, null, 'project item.frame_offset');
    const frameRotation = source.frame_rotation === undefined || source.frame_rotation === null
      ? null
      : integer(source.frame_rotation, null, 'project item.frame_rotation');
    if (frameRotation !== null && (frameRotation < 0 || frameRotation > 3)) {
      throw new RangeError('project item.frame_rotation must be from 0 through 3');
    }
    const thumbnailVersion = integer(source.thumbnail_version, 0, 'project item.thumbnail_version');
    if (thumbnailVersion < 0) throw new RangeError('project item.thumbnail_version must not be negative');
    return {
      ...extraFields(source, PROJECT_ITEM_FIELDS),
      id,
      name: requiredString(source.name, 'project item.name'),
      active: boolean(source.active, false, 'project item.active'),
      process: nullableString(source.process, 'project item.process'),
      nikon_available: boolean(source.nikon_available, false, 'project item.nikon_available'),
      // Sent only for an exact Nikon pipeline that is not validated (2026-11-13)
      ...(nullableString(source.nikon_note, 'project item.nikon_note')
        ? {nikon_note: source.nikon_note} : {}),
      infrared_available: boolean(source.infrared_available, false, 'project item.infrared_available'),
      // Sent only for a scan known to be Super Fine, as by the server (2026-11-06)
      ...(boolean(source.super_fine, false, 'project item.super_fine') ? {super_fine: true} : {}),
      // Sent only for a black and white negative, as by the server (2026-11-17)
      ...(boolean(source.monochrome, false, 'project item.monochrome') ? {monochrome: true} : {}),
      warning: nullableString(source.warning, 'project item.warning'),
      // Sent only when the render worked around a problem (2026-11-07)
      ...(nullableString(source.render_warning, 'project item.render_warning')
        ? {render_warning: source.render_warning} : {}),
      preview: boolean(source.preview, false, 'project item.preview'),
      frame,
      frame_offset: frameOffset,
      frame_rotation: frameRotation,
      prepared: boolean(source.prepared, false, 'project item.prepared'),
      cache_ready: boolean(source.cache_ready, false, 'project item.cache_ready'),
      cache_error: nullableString(source.cache_error, 'project item.cache_error'),
      thumbnail_version: thumbnailVersion,
      // The scan pixels' hash: a rescan writes the same file and keeps its
      // ID, so pixels and thumbnails are keyed on this too (2026-12-02)
      ...(nullableString(source.scan_hash, 'project item.scan_hash')
        ? {scan_hash: source.scan_hash} : {}),
    };
  }

  function serializeProjectItem(value) {
    return adaptProjectItem(value);
  }

  const SHARED_STATE_UPDATE_FIELDS = ['server_id', 'author', 'base_revision', 'base_state', 'state'];

  function adaptSharedStateUpdate(value = {}) {
    const source = record(value, 'shared state update');
    const baseRevision = integer(source.base_revision, -1, 'shared state update.base_revision');
    if (baseRevision < -1) throw new RangeError('shared state update.base_revision must be at least -1');
    const baseState = record(source.base_state === undefined ? {} : source.base_state, 'shared state update.base_state');
    const state = record(source.state === undefined ? {} : source.state, 'shared state update.state');
    return {
      ...extraFields(source, SHARED_STATE_UPDATE_FIELDS),
      server_id: string(source.server_id === undefined ? '' : source.server_id, 'shared state update.server_id').trim(),
      author: string(source.author === undefined ? '' : source.author, 'shared state update.author').slice(0, 100),
      base_revision: baseRevision,
      base_state: copy(baseState),
      state: copy(state),
    };
  }

  function serializeSharedStateUpdate(value) {
    return adaptSharedStateUpdate(value);
  }

  function finite(value, name) {
    if (value === null || value === undefined || value === '' || typeof value === 'boolean') {
      throw new TypeError(`${name} must be a number`);
    }
    const result = Number(value);
    if (!Number.isFinite(result)) throw new RangeError(`${name} must be finite`);
    return result;
  }

  function fixedNumbers(value, length, name) {
    if (!Array.isArray(value) || value.length !== length) {
      throw new RangeError(`${name} must contain ${length} numbers`);
    }
    return value.map(item => finite(item, name));
  }

  function editCurve(value, name) {
    if (!Array.isArray(value) || value.length < 2) {
      throw new RangeError(`${name} needs at least two points`);
    }
    const points = value.map((point, index) => fixedNumbers(point, 2, `${name}[${index}]`));
    for (let index = 0; index < points.length; index++) {
      const [x, y] = points[index];
      if (x < 0 || x > 1 || y < 0 || y > 1) throw new RangeError(`${name} points must be from 0 through 1`);
      if (index && x <= points[index - 1][0]) throw new RangeError(`${name} input positions must increase`);
      if (index && y < points[index - 1][1]) throw new RangeError(`${name} output values must not decrease`);
    }
    return points;
  }

  // Nikon hue points [x, v, w] (docs/research/32-nikon-hue-editor.md).
  // The old [x, y] format is accepted and read as nkcolor reads it.
  function hueCurve(value, name) {
    if (!Array.isArray(value)) throw new RangeError(`${name} must be a list of points`);
    const legacy = value.length && value.every(point => Array.isArray(point) && point.length === 2);
    if (legacy) return value.map((point, index) => fixedNumbers(point, 2, `${name}[${index}]`));
    const points = value.map((point, index) => fixedNumbers(point, 3, `${name}[${index}]`));
    points.forEach(([x, v, w], index) => {
      if (x < 0 || x >= 1) throw new RangeError(`${name} positions must be from 0 to below 1`);
      if (Math.abs(v) > 1) throw new RangeError(`${name} heights must be from -1 to 1`);
      if (w < 0 || w > 0.5) throw new RangeError(`${name} widths must be from 0 to 0.5`);
      if (index && x <= points[index - 1][0]) throw new RangeError(`${name} positions must increase`);
    });
    return points;
  }

  function densityBounds(value, required = false) {
    if (value === undefined || value === null) {
      if (required) throw new RangeError('density bounds are required');
      return null;
    }
    if (!Array.isArray(value) || value.length !== 3) {
      throw new RangeError('density bounds must contain three channel pairs');
    }
    return value.map((pair, index) => {
      const [low, high] = fixedNumbers(pair, 2, `density bounds[${index}]`);
      if (high <= low) throw new RangeError('each density bound must have a low value below its high value');
      return [low, high];
    });
  }

  function validateEditInput(source) {
    const curves = source.curves === undefined ? {} : record(source.curves, 'curves');
    for (const channel of ['red', 'green', 'blue']) {
      if (curves[channel] !== undefined) editCurve(curves[channel], `${channel} density curve`);
    }
    if (source.matrix !== undefined) {
      if (!Array.isArray(source.matrix) || source.matrix.length !== 3) throw new RangeError('the density matrix must contain three rows');
      source.matrix.forEach((row, index) => fixedNumbers(row, 3, `density matrix row ${index}`));
    }
    const output = source.output === undefined ? {} : record(source.output, 'output');
    const toneCurves = output.curves === undefined ? {} : record(output.curves, 'output curves');
    for (const channel of ['master', 'red', 'green', 'blue']) {
      if (toneCurves[channel] !== undefined) editCurve(toneCurves[channel], `${channel} output curve`);
    }
    const curveGamma = output.curve_gamma === undefined ? {} : record(output.curve_gamma, 'curve gamma');
    for (const channel of ['master', 'red', 'green', 'blue']) {
      if (curveGamma[channel] !== undefined) finite(curveGamma[channel], `${channel} curve gamma`);
    }
    for (const key of ['brightness', 'contrast', 'temperature', 'luminance', 'saturation', 'vibrance', 'hue']) {
      if (output[key] !== undefined) finite(output[key], `output.${key}`);
    }
    if (output.balance !== undefined) fixedNumbers(output.balance, 3, 'output.balance');
    if (output.hsl !== undefined) {
      const hsl = record(output.hsl, 'output.hsl');
      for (const [name, values] of Object.entries(hsl)) {
        if (!['red', 'orange', 'yellow', 'green', 'aqua', 'blue', 'purple', 'magenta'].includes(name)) {
          throw new RangeError(`unknown HSL color: ${name}`);
        }
        fixedNumbers(values, 3, `output.hsl.${name}`);
      }
    }
    if (output.quick_tones !== undefined) {
      const tones = record(output.quick_tones, 'output.quick_tones');
      for (const [name, value] of Object.entries(tones)) {
        if (!['whites', 'highlights', 'mids', 'shadows', 'blacks'].includes(name)) {
          throw new RangeError(`unknown quick tone slider: ${name}`);
        }
        finite(value, `output.quick_tones.${name}`);
      }
    }
    const lch = output.lch === undefined ? {} : record(output.lch, 'output.lch');
    if (lch.lightness !== undefined) editCurve(lch.lightness, 'lightness curve');
    if (lch.chroma !== undefined) editCurve(lch.chroma, 'chroma curve');
    if (lch.hue !== undefined) {
      const value = lch.hue;
      const oldIdentity = Array.isArray(value) && JSON.stringify(value) === JSON.stringify([[0, 0], [1, 1]]);
      hueCurve(oldIdentity ? [] : value, 'hue curve');
    }
    if (lch.hue_offset !== undefined && Math.abs(finite(lch.hue_offset, 'hue offset')) > 1) {
      throw new RangeError('hue offset must be from -1 to 1');
    }
    const grading = output.grading === undefined ? {} : record(output.grading, 'output.grading');
    for (const name of ['shadows', 'midtones', 'highlights']) {
      if (grading[name] !== undefined) fixedNumbers(grading[name], 2, `output.grading.${name}`);
    }
    densityBounds(source.density_bounds);
    if (source.analysis_rect !== undefined && source.analysis_rect !== null) {
      const rect = fixedNumbers(source.analysis_rect, 4, 'analysis rectangle');
      if (rect.some(item => item < 0 || item > 1) || rect[2] <= rect[0] || rect[3] <= rect[1]) {
        throw new RangeError('analysis rectangle must be an ordered normalized rectangle');
      }
    }
  }

  function adaptEditInput(value) {
    const source = record(value, 'edit');
    validateEditInput(source);
    return copy(source);
  }

  function serializeEditInput(value) {
    return adaptEditInput(value);
  }

  const RENDER_FIELDS = ['quality', 'preview_resolution', 'edit_preview_pixels', 'client_geometry', 'geometry'];

  function adaptRenderRequest(value) {
    const source = record(value, 'render request');
    const quality = source.quality === undefined ? 'editor' : string(source.quality, 'render quality');
    if (!['thumbnail', 'editor'].includes(quality)) throw new RangeError('render quality must be thumbnail or editor');
    const previewResolution = source.preview_resolution === undefined ? 'fast' : string(source.preview_resolution, 'preview resolution');
    if (!['fast', 'full'].includes(previewResolution)) throw new RangeError('preview resolution must be fast or full');
    const previewPixels = integer(source.edit_preview_pixels, 1800, 'edit preview pixels');
    if (previewPixels < 600 || previewPixels > 2400) throw new RangeError('edit preview pixels must be from 600 through 2400');
    const edit = adaptEditInput(extraFields(source, RENDER_FIELDS));
    return {
      ...edit,
      quality,
      preview_resolution: previewResolution,
      edit_preview_pixels: previewPixels,
      client_geometry: boolean(source.client_geometry, false, 'client geometry'),
      geometry: adaptGeometry(source.geometry === undefined ? {} : source.geometry),
    };
  }

  function serializeRenderRequest(value) {
    return adaptRenderRequest(value);
  }

  function normalizedPoint(value, name) {
    const point = fixedNumbers(value, 2, name);
    if (point.some(item => item < 0 || item > 1)) throw new RangeError(`${name} must be inside the image`);
    return point;
  }

  const PIXEL_PROBE_FIELDS = ['point', 'geometry', 'density_bounds'];

  function adaptPixelProbeRequest(value) {
    const source = record(value, 'pixel probe request');
    if (source.point === undefined) throw new RangeError('pixel probe request needs a point');
    if (source.geometry === undefined) throw new RangeError('pixel probe request needs geometry');
    if (source.density_bounds === undefined) throw new RangeError('pixel probe request needs density bounds');
    return {
      ...extraFields(source, PIXEL_PROBE_FIELDS),
      point: normalizedPoint(source.point, 'pixel probe point'),
      geometry: adaptGeometry(source.geometry),
      density_bounds: densityBounds(source.density_bounds, true),
    };
  }

  function serializePixelProbeRequest(value) {
    return adaptPixelProbeRequest(value);
  }

  const PRECAL_POINT_FIELDS = ['capture_id', 'point', 'density_bounds'];

  // One point of a Pre-calibration card: the hover readout (2026-11-23)
  function adaptPrecalPointRequest(value) {
    const source = record(value, 'pre-calibration point request');
    if (typeof source.capture_id !== 'string' || !source.capture_id) {
      throw new RangeError('pre-calibration point request needs capture id');
    }
    if (source.point === undefined) throw new RangeError('pre-calibration point request needs a point');
    if (source.density_bounds === undefined) {
      throw new RangeError('pre-calibration point request needs density bounds');
    }
    return {
      ...extraFields(source, PRECAL_POINT_FIELDS),
      capture_id: source.capture_id,
      point: normalizedPoint(source.point, 'pre-calibration point'),
      density_bounds: densityBounds(source.density_bounds, true),
    };
  }

  function serializePrecalPointRequest(value) {
    return adaptPrecalPointRequest(value);
  }

  // One spot a user marks as grey (2026-11-23)
  function adaptGreyPickRequest(value) {
    const source = record(value, 'picked grey request');
    if (typeof source.capture_id !== 'string' || !source.capture_id) {
      throw new RangeError('picked grey request needs capture id');
    }
    return {capture_id: source.capture_id, point: normalizedPoint(source.point, 'picked grey point')};
  }

  function serializeGreyPickRequest(value) {
    return adaptGreyPickRequest(value);
  }

  function adaptBuilderViewRequest(value) {
    const source = record(value, 'builder request');
    const channel = integer(source.channel, 0, 'builder channel');
    if (channel < 0 || channel > 2) throw new RangeError('builder channel must be from 0 through 2');
    const edit = adaptEditInput(extraFields(source, ['channel']));
    return {...edit, channel};
  }

  function serializeBuilderViewRequest(value) {
    return adaptBuilderViewRequest(value);
  }

  function levelLine(value, name) {
    const line = fixedNumbers(value, 4, name);
    if (line[0] === line[2] && line[1] === line[3]) throw new RangeError(`${name} is too short`);
    return line;
  }

  const LEVEL_FIELDS = ['mode', 'line', 'lines', 'center_x'];

  function adaptLevelRequest(value) {
    const source = record(value, 'level request');
    const mode = source.mode === undefined ? '' : string(source.mode, 'level mode');
    if (!['horizontal', 'vertical', 'guided'].includes(mode)) {
      throw new RangeError('level mode must be horizontal, vertical, or guided');
    }
    const result = {...extraFields(source, LEVEL_FIELDS), mode};
    if (mode === 'horizontal') {
      result.line = levelLine(source.line, 'level line');
    } else {
      if (!Array.isArray(source.lines) || !source.lines.length) {
        throw new RangeError('level lines must contain at least one line');
      }
      result.lines = source.lines.map(line => levelLine(line, 'level line'));
      result.center_x = finite(source.center_x, 'level center x');
    }
    return result;
  }

  function serializeLevelRequest(value) {
    return adaptLevelRequest(value);
  }

  function presetName(value, name) {
    const result = string(value, name).trim();
    if (!result) throw new RangeError(`${name} must not be blank`);
    if (!/[a-z0-9]/i.test(result)) throw new RangeError(`${name} has no usable characters`);
    return result;
  }

  function adaptSavePrecalPresetRequest(value) {
    const source = record(value, 'Pre-calibration preset');
    const stock = presetName(source.stock === undefined ? '' : source.stock, 'stock');
    const development = presetName(source.development === undefined ? '' : source.development, 'development');
    const film = source.film === undefined || source.film === null
      ? undefined
      : serializeRollFilmRequest(source.film);
    const edit = adaptEditInput(extraFields(source, ['stock', 'development', 'film']));
    return film === undefined ? {...edit, stock, development} : {...edit, stock, development, film};
  }

  function serializeSavePrecalPresetRequest(value) {
    return adaptSavePrecalPresetRequest(value);
  }

  function adaptDeletePrecalPresetRequest(value) {
    const source = record(value, 'delete pre-calibration preset request');
    const id = string(source.id === undefined ? '' : source.id, 'preset id').trim();
    if (!id) throw new RangeError('preset id must not be blank');
    return {id};
  }

  function serializeDeletePrecalPresetRequest(value) {
    return adaptDeletePrecalPresetRequest(value);
  }

  function serializeRollFrameLightRequest(value) {
    const source = record(value, 'roll frame light request');
    const light = String(source.light || '');
    if (!['daylight', 'tungsten', 'flash', 'overcast', 'exclude'].includes(light)) {
      throw new RangeError('roll frame light must be daylight, tungsten, flash, overcast or exclude');
    }
    const captureId = String(source.capture_id ?? '');
    if (!captureId) throw new RangeError('roll frame light request needs capture_id');
    return {capture_id: captureId, light};
  }

  function serializeRollFilmRequest(value) {
    const source = record(value, 'roll film request');
    if (
      source.align_base !== undefined
      || source.anchor_black !== undefined
      || source.slopes !== undefined
      || source.light_balance !== undefined
    ) {
      const slopes = String(source.slopes || 'nikon_c41');
      if (!['nikon_c41', 'ecn2', 'measured'].includes(slopes)) {
        throw new RangeError('channel slopes must be nikon_c41, ecn2 or measured');
      }
      const light_balance = String(source.light_balance || 'off');
      if (!['off', 'daylight', 'tungsten'].includes(light_balance)) {
        throw new RangeError('film light balance must be off, daylight or tungsten');
      }
      return {
        align_base: Boolean(source.align_base),
        anchor_black: Boolean(source.anchor_black),
        slopes,
        light_balance,
      };
    }
    const type = String(source.type || '');
    if (!['c41', 'ecn2'].includes(type)) throw new RangeError('film type must be c41 or ecn2');
    const balance = String(source.balance || '');
    if (!['daylight', 'tungsten'].includes(balance)) throw new RangeError('film balance must be daylight or tungsten');
    const ecn2Dev = type === 'c41' && Boolean(source.ecn2_development);
    return {
      align_base: type === 'ecn2' || ecn2Dev,
      anchor_black: false,
      slopes: type === 'ecn2' ? 'ecn2' : 'nikon_c41',
      light_balance: (type === 'ecn2' || ecn2Dev || balance !== 'daylight') ? balance : 'off',
    };
  }

  function serializeNeutralizeRequest(value) {
    const source = record(value, 'neutralize request');
    const result = {};
    for (const name of ['daylight', 'tungsten', 'flash', 'overcast', 'charts']) {
      if (typeof source[name] !== 'boolean') throw new TypeError(`neutralize request needs ${name}: true or false`);
      result[name] = source[name];
    }
    // Picked greys (2026-11-23): sent when the page has the check box
    if (source.greys !== undefined) {
      if (typeof source.greys !== 'boolean') throw new TypeError('neutralize request greys must be true or false');
      result.greys = source.greys;
    }
    return result;
  }

  function serializeTestChartMarksRequest(value) {
    const source = record(value, 'test chart request');
    const captureId = String(source.capture_id ?? '');
    if (!captureId) throw new RangeError('test chart request needs capture_id');
    const numbers = (list, size, name) => {
      if (!Array.isArray(list) || list.length !== size) throw new TypeError(`${name} needs ${size} numbers`);
      return list.map(item => { const n = Number(item); if (!Number.isFinite(n)) throw new TypeError(`${name} must be finite`); return n; });
    };
    const result = {
      capture_id: captureId,
      corners: (source.corners || []).map(corner => numbers(corner, 2, 'test chart corner')),
    };
    // No patches: the server finds them inside the corners (2026-11-03)
    if (source.patches !== undefined && source.patches !== null) {
      result.patches = source.patches.map(patch => {
        if (!['grey', 'color', 'red', 'green', 'blue'].includes(patch.kind)) throw new RangeError('test chart patch kind is invalid');
        return {id: String(patch.id || ''), kind: patch.kind, rect: numbers(patch.rect, 4, 'test chart patch rectangle')};
      });
    }
    if (result.corners.length !== 0 && result.corners.length !== 4) throw new RangeError('test chart needs 4 corners');
    if (source.rect_transform) {
      if (!Array.isArray(source.rect_transform) || source.rect_transform.length !== 3) {
        throw new TypeError('test chart rect transform must be 3 by 3');
      }
      result.rect_transform = source.rect_transform.map(row => numbers(row, 3, 'test chart rect transform'));
    }
    return result;
  }

  function adaptSaveScanPresetRequest(value) {
    const source = record(value, 'scan preset');
    const settings = record(source.settings === undefined ? {} : source.settings, 'scan preset settings');
    return {
      ...extraFields(source, ['name', 'settings']),
      name: presetName(source.name === undefined ? '' : source.name, 'scan preset name'),
      settings: copy(settings, 'scan preset settings'),
    };
  }

  function serializeSaveScanPresetRequest(value) {
    return adaptSaveScanPresetRequest(value);
  }

  function adaptClientPrecalSourceRequest(value) {
    const source = record(value, 'client Pre-cal source request');
    if (source.id === undefined) throw new RangeError('client Pre-cal source request needs an id');
    const geometry = adaptGeometry(source.geometry === undefined ? {} : source.geometry);
    const quality = source.quality === undefined ? 'thumbnail' : string(source.quality, 'client source quality');
    // "full" is the whole scan, for the Full detail preview in the browser.
    if (!['thumbnail', 'editor', 'full'].includes(quality)) {
      throw new RangeError('client source quality is invalid');
    }
    const applyGeometry = boolean(source.apply_geometry, true, 'client source geometry');
    if (applyGeometry && quality === 'full') {
      throw new RangeError('the full client source has no geometry');
    }
    const hasMaxPixels = source.max_pixels !== undefined && source.max_pixels !== null;
    const maxPixels = hasMaxPixels ? integer(source.max_pixels, null, 'client source max pixels') : null;
    if (hasMaxPixels) {
      if (quality === 'full') throw new RangeError('the full client source cannot set max pixels');
      if (maxPixels < 1 || maxPixels > 2400) throw new RangeError('client source max pixels must be from 1 through 2400');
    }
    return {
      ...extraFields(source, ['id', 'geometry', 'quality', 'apply_geometry', 'max_pixels']),
      id: requiredString(source.id, 'client Pre-cal source id'),
      geometry,
      quality,
      apply_geometry: applyGeometry,
      ...(hasMaxPixels ? {max_pixels: maxPixels} : {}),
    };
  }

  function serializeClientPrecalSourceRequest(value) {
    return adaptClientPrecalSourceRequest(value);
  }

  function adaptClientPrecalModelRequest(value) {
    const source = record(value, 'client Pre-cal model request');
    if (source.id === undefined) throw new RangeError('client Pre-cal model request needs an id');
    return {
      ...extraFields(source, ['id', 'edit']),
      id: requiredString(source.id, 'client Pre-cal model id'),
      edit: adaptEditInput(source.edit === undefined ? {} : source.edit),
    };
  }

  function serializeClientPrecalModelRequest(value) {
    return adaptClientPrecalModelRequest(value);
  }

  function serializeClientPrecalReferenceRequest(value) {
    const source = record(value, 'client Pre-cal reference request');
    if (source.id === undefined) throw new RangeError('client Pre-cal reference request needs an id');
    const quality = source.quality === undefined ? 'thumbnail' : string(source.quality, 'client reference quality');
    if (!['thumbnail', 'editor', 'full'].includes(quality)) throw new RangeError('client reference quality is invalid');
    const hasMaxPixels = source.max_pixels !== undefined && source.max_pixels !== null;
    const maxPixels = hasMaxPixels ? integer(source.max_pixels, null, 'client reference max pixels') : null;
    if (hasMaxPixels) {
      if (quality === 'full') throw new RangeError('the full client reference cannot set max pixels');
      if (maxPixels < 1 || maxPixels > 2400) throw new RangeError('client reference max pixels must be from 1 through 2400');
    }
    return {
      id: requiredString(source.id, 'client Pre-cal reference id'),
      edit: adaptEditInput(source.edit === undefined ? {} : source.edit),
      quality,
      apply_geometry: boolean(source.apply_geometry, true, 'client reference geometry'),
      ...(hasMaxPixels ? {max_pixels: maxPixels} : {}),
    };
  }

  function adaptExportItemRequest(value) {
    const source = record(value, 'export item');
    if (source.id === undefined) throw new RangeError('export item needs an id');
    return {
      ...extraFields(source, ['id', 'edit']),
      id: requiredString(source.id, 'export item id'),
      edit: adaptEditInput(source.edit === undefined ? {} : source.edit),
    };
  }

  function validImmichUrl(value) {
    let parsed;
    try {
      parsed = new URL(value);
    } catch {
      throw new RangeError('Immich server URL must start with http:// or https://');
    }
    if (!['http:', 'https:'].includes(parsed.protocol) || !parsed.hostname) {
      throw new RangeError('Immich server URL must start with http:// or https://');
    }
    if (parsed.username || parsed.password || parsed.search || parsed.hash) {
      throw new RangeError('Immich server URL must not contain credentials, a query, or a fragment');
    }
  }

  const EXPORT_UPLOAD_FIELDS = ['destination', 'server_url', 'api_key', 'raw_scans', 'create_album', 'album_name'];

  function adaptExportUploadSettings(value = {}) {
    const source = record(value, 'upload settings');
    const destination = string(source.destination === undefined ? 'none' : source.destination, 'upload destination').toLowerCase();
    if (!['none', 'immich'].includes(destination)) throw new RangeError('unknown upload destination');
    const serverUrl = string(source.server_url === undefined ? '' : source.server_url, 'Immich server URL').trim();
    const apiKey = string(source.api_key === undefined ? '' : source.api_key, 'Immich API key').trim();
    const createAlbum = boolean(source.create_album, false, 'create album');
    const albumName = string(source.album_name === undefined ? '' : source.album_name, 'Immich album name').trim();
    if (destination === 'immich') {
      validImmichUrl(serverUrl);
      if (!apiKey) throw new RangeError('Immich API key is required');
      if (createAlbum && !albumName) throw new RangeError('enter an Immich album name');
    }
    return {
      ...extraFields(source, EXPORT_UPLOAD_FIELDS),
      destination,
      server_url: serverUrl,
      api_key: apiKey,
      raw_scans: boolean(source.raw_scans, false, 'raw scan upload'),
      create_album: createAlbum,
      album_name: albumName,
    };
  }

  function exportNameTemplate(value) {
    const result = string(value, 'export name template').slice(0, 240);
    const known = new Set(['original name', 'index', 'frame']);
    for (const match of result.matchAll(/{{\s*([^{}]+?)\s*}}/g)) {
      if (!known.has(match[1].trim())) throw new RangeError(`unknown filename placeholder: {{${match[1].trim()}}}`);
    }
    return result;
  }

  const EXPORT_FIELDS = ['items', 'folder', 'format', 'bit_depth', 'color', 'name_template', 'upload', 'encoding'];
  // RGB, or Nikon Scan's Grayscale (2026-11-13)
  const EXPORT_COLORS = ['rgb', 'gray'];
  // Each format's label, bit depths (default first), and encoder settings as
  // [kind, allowed values or [min, max], default]. These mirror EXPORT_FORMATS and
  // EXPORT_ENCODING_SETTINGS in models/operations.py.
  const CHROMA_SETTING = Object.freeze(['choice', Object.freeze(['444', '422', '420']), '444']);
  const EXPORT_FORMATS = Object.freeze({
    tiff: {label: 'TIFF', bitDepths: [16, 8], settings: {
      compression: ['choice', ['deflate', 'lzw', 'zstd', 'none'], 'deflate'],
    }},
    png: {label: 'PNG', bitDepths: [16, 8], settings: {level: ['integer', [0, 9], 3]}},
    jxl: {label: 'JPEG XL', bitDepths: [16, 8], settings: {
      lossless: ['boolean', null, true],
      distance: ['number', [0, 25], 1],
      effort: ['integer', [1, 10], 7],
    }},
    jpeg: {label: 'JPEG', bitDepths: [8], settings: {
      quality: ['integer', [1, 100], 92],
      chroma: CHROMA_SETTING,
    }},
    webp: {label: 'WebP', bitDepths: [8], settings: {
      lossless: ['boolean', null, false],
      quality: ['integer', [1, 100], 90],
      effort: ['integer', [0, 6], 4],
    }},
    avif: {label: 'AVIF', bitDepths: [10, 12, 8], settings: {
      lossless: ['boolean', null, false],
      quality: ['integer', [0, 100], 80],
      effort: ['integer', [0, 10], 4],
      chroma: CHROMA_SETTING,
    }},
  });

  function depthText(depths) {
    const ordered = depths.slice().sort((a, b) => a - b).map(String);
    if (ordered.length < 3) return ordered.join(' or ');
    return `${ordered.slice(0, -1).join(', ')}, or ${ordered[ordered.length - 1]}`;
  }

  function adaptExportEncoding(format, value) {
    const spec = EXPORT_FORMATS[format];
    const source = record(value === undefined || value === null ? {} : value, 'export encoding');
    const unknown = Object.keys(source).filter(name => !Object.prototype.hasOwnProperty.call(spec.settings, name)).sort();
    if (unknown.length) throw new RangeError(`${spec.label} export has no setting named ${unknown[0]}`);
    const result = {};
    for (const [name, [kind, allowed, fallback]] of Object.entries(spec.settings)) {
      const title = `${spec.label} ${name}`;
      if (kind === 'boolean') {
        result[name] = boolean(source[name], fallback, title);
      } else if (kind === 'choice') {
        const choice = string(source[name] === undefined ? fallback : source[name], title).toLowerCase();
        if (!allowed.includes(choice)) throw new RangeError(`${title} must be one of ${allowed.join(', ')}`);
        result[name] = choice;
      } else {
        const amount = kind === 'integer'
          ? integer(source[name], fallback, title)
          : number(source[name], fallback, title);
        if (amount < allowed[0] || amount > allowed[1]) {
          throw new RangeError(`${title} must be from ${allowed[0]} to ${allowed[1]}`);
        }
        result[name] = amount;
      }
    }
    return result;
  }

  function adaptExportRequest(value) {
    const source = record(value, 'export request');
    if (!Array.isArray(source.items) || !source.items.length) throw new RangeError('select at least one image to export');
    if (source.items.length > 200) throw new RangeError('export at most 200 images at one time');
    const format = string(source.format === undefined ? 'tiff' : source.format, 'export format').toLowerCase();
    if (!Object.prototype.hasOwnProperty.call(EXPORT_FORMATS, format)) {
      throw new RangeError('export format must be TIFF, PNG, JPEG XL, JPEG, WebP, or AVIF');
    }
    const {label, bitDepths} = EXPORT_FORMATS[format];
    const bitDepth = integer(source.bit_depth, bitDepths[0], 'export bit depth');
    if (!bitDepths.includes(bitDepth)) {
      throw new RangeError(`${label} export bit depth must be ${depthText(bitDepths)}`);
    }
    const encoding = adaptExportEncoding(format, source.encoding);
    const color = string(source.color === undefined ? 'rgb' : source.color, 'export colour').toLowerCase();
    if (!EXPORT_COLORS.includes(color)) throw new RangeError('export colour must be rgb or gray');
    return {
      ...extraFields(source, EXPORT_FIELDS),
      items: source.items.map(adaptExportItemRequest),
      folder: string(source.folder === undefined ? '' : source.folder, 'export folder').trim(),
      format,
      bit_depth: bitDepth,
      color,
      name_template: exportNameTemplate(source.name_template === undefined ? '{{original name}}_edited' : source.name_template),
      upload: adaptExportUploadSettings(source.upload === undefined ? {} : source.upload),
      encoding,
    };
  }

  function serializeExportRequest(value) {
    return adaptExportRequest(value);
  }

  function adaptDebugEventRequest(value = {}) {
    const source = record(value, 'debug event');
    return {
      ...extraFields(source, ['event', 'details', 'client_id']),
      event: string(source.event === undefined ? 'browser.event' : source.event, 'debug event name'),
      details: copy(source.details === undefined ? null : source.details, 'debug event details'),
      client_id: string(source.client_id === undefined ? '' : source.client_id, 'debug client id'),
    };
  }

  function serializeDebugEventRequest(value = {}) {
    return adaptDebugEventRequest(value);
  }

  function adaptEmptyJsonRequest(value = {}) {
    const source = scanRecord(value, 'request');
    return copy(source, 'request');
  }

  function serializeEmptyJsonRequest(value = {}) {
    return adaptEmptyJsonRequest(value);
  }

  function adaptCaptureIdRequest(value) {
    const source = scanRecord(value, 'capture request');
    if (!Object.prototype.hasOwnProperty.call(source, 'id')) throw new RangeError('capture request needs an id');
    const id = string(source.id, 'capture id');
    if (!id) throw new RangeError('capture id must not be empty');
    return {...extraFields(source, ['id']), id};
  }

  function serializeCaptureIdRequest(value) {
    return adaptCaptureIdRequest(value);
  }

  function adaptFolderOpenRequest(value) {
    const source = scanRecord(value, 'folder-open request');
    if (!Object.prototype.hasOwnProperty.call(source, 'path')) throw new RangeError('folder-open request needs a path');
    const path = string(source.path, 'folder-open path');
    if (!path) throw new RangeError('folder-open path must not be empty');
    if (!path.trim()) throw new RangeError('folder-open path must not be blank');
    return {...extraFields(source, ['path']), path};
  }

  function serializeFolderOpenRequest(value) {
    return adaptFolderOpenRequest(value);
  }

  function adaptFolderCreateRequest(value) {
    const source = scanRecord(value, 'folder-create request');
    if (!Object.prototype.hasOwnProperty.call(source, 'parent') || !Object.prototype.hasOwnProperty.call(source, 'name')) {
      throw new RangeError('folder-create request needs parent and name');
    }
    const parent = string(source.parent, 'folder parent');
    if (!parent) throw new RangeError('folder parent must not be empty');
    if (!parent.trim()) throw new RangeError('folder parent must not be blank');
    const name = string(source.name, 'folder name').trim();
    if (!name || name === '.' || name === '..' || name.includes('/') || name.includes('\\')) {
      throw new RangeError('folder name must be one name');
    }
    return {...extraFields(source, ['parent', 'name']), parent, name};
  }

  function serializeFolderCreateRequest(value) {
    return adaptFolderCreateRequest(value);
  }

  const SCAN_SETTINGS_FIELDS = ['ui_scanner', 'device', 'scanner_model', 'scan_folder', 'name_prefix', 'name_digits', 'name_suffix', 'starting_index', 'overwrite_existing', 'film', 'format', 'frame_items', 'frame_table_items', 'dpi', 'preview_dpi', 'overscan', 'full_width', 'samples', 'superfine', 'ir_dust_removal', 'dust_quality', 'optical_dust_detect', 'optical_capture_ir', 'white_balance', 'lock_ae', 'meter', 'nikon_meter', 'focus_mode', 'focus', 'focus_position', 'force_autofocus', 'exposures', 'nikon_pipeline', 'no_eject', 'cms', 'frame', 'frame_number', 'frame_rect', 'frame_adjustment', 'quarter_turns'];
  const SCAN_FILMS = ['positive', 'negative', 'kodachrome', 'mono'];
  const SCAN_FORMATS = ['', '135', 'half', 'IX240', '16', '645', '66', '67', '68', '69'];

  function scanRecord(value, name) {
    if (value === null || typeof value !== 'object' || Array.isArray(value)) {
      throw new TypeError(`${name} must be an object`);
    }
    return value;
  }

  function scanInteger(value, fallback, name) {
    const selected = value === undefined ? fallback : value;
    if (selected === null || selected === '') throw new TypeError(`${name} must be an integer`);
    return integer(selected, undefined, name);
  }

  function scanBoundedInteger(value, fallback, name, low, high) {
    const result = scanInteger(value, fallback, name);
    if (result < low || result > high) throw new RangeError(`${name} must be from ${low} through ${high}`);
    return result;
  }

  function optionalScanInteger(value, name, low, high) {
    if (value === undefined || value === null || value === '') return null;
    return scanBoundedInteger(value, undefined, name, low, high);
  }

  function scanBoolean(value, fallback, name) {
    const selected = value === undefined ? fallback : value;
    if (typeof selected !== 'boolean') throw new TypeError(`${name} must be a boolean`);
    return selected;
  }

  function scanString(value, fallback, name) {
    const selected = value === undefined ? fallback : value;
    return string(selected, name);
  }

  function scanChoice(value, fallback, name, choices) {
    const result = scanString(value, fallback, name);
    if (!choices.includes(result)) throw new RangeError(`unsupported ${name}`);
    return result;
  }

  function scanFormat(value) {
    if (value === undefined) return '';
    if (typeof value === 'string') {
      if (SCAN_FORMATS.includes(value)) return value;
      if (/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/.test(value.trim()) && Number.isFinite(Number(value))) return value;
    } else if (typeof value === 'number' && Number.isFinite(value)) {
      return String(value);
    }
    throw new RangeError('unsupported scan format');
  }

  function scanMappingList(value, name) {
    if (!Array.isArray(value)) throw new TypeError(`${name} must be a list`);
    return value.map((item, index) => copy(scanRecord(item, `${name} item`), `${name}[${index}]`));
  }

  function scanFrameItems(value) {
    if (!Array.isArray(value)) throw new TypeError('scan frame items must be a list');
    const result = value.map(adaptScanFrameRequest);
    const frames = result.map(item => item.frame);
    if (new Set(frames).size !== frames.length) throw new RangeError('scan frame numbers must be unique');
    return result;
  }

  function scanFocus(value) {
    const result = numberArray(value, 2, 'scan focus');
    if (result.some(item => item < 0 || item > 1)) throw new RangeError('scan focus values must be from 0 through 1');
    return result;
  }

  function scanExposures(value) {
    if (value === undefined || value === null) return null;
    if (!Array.isArray(value) || value.length !== 3) {
      throw new RangeError('scan exposures must contain red, green, and blue');
    }
    return value.map(item => scanBoundedInteger(item, undefined, 'scan exposure', 1, 0xFFFFFFFF));
  }

  function scanFrameRect(value) {
    if (value === undefined || value === null) return null;
    const result = numberArray(value, 4, 'preview frame rectangle');
    if (Math.min(...result) < 0 || result[2] <= result[0] || result[3] <= result[1]) {
      throw new RangeError('preview frame rectangle must have positive bounds');
    }
    return result;
  }

  function adaptScanSettings(value = {}) {
    const source = scanRecord(value, 'scan settings');
    const uiScanner = source.ui_scanner === undefined ? {} : scanRecord(source.ui_scanner, 'scanner UI state');
    return {
      ...extraFields(source, SCAN_SETTINGS_FIELDS),
      ui_scanner: copy(uiScanner, 'scanner UI state'),
      device: scanString(source.device, '', 'scanner device'),
      scanner_model: scanString(source.scanner_model, '', 'scanner model'),
      scan_folder: scanString(source.scan_folder, '', 'scan folder'),
      name_prefix: scanString(source.name_prefix, '', 'scan name prefix'),
      name_digits: scanBoundedInteger(source.name_digits, 3, 'scan name digits', 1, 9),
      name_suffix: scanString(source.name_suffix, '', 'scan name suffix'),
      starting_index: scanBoundedInteger(source.starting_index, 1, 'scan starting index', 0, 0x7fffffff),
      overwrite_existing: scanBoolean(source.overwrite_existing, false, 'scan overwrite existing'),
      film: scanChoice(source.film, 'negative', 'film type', SCAN_FILMS),
      format: scanFormat(source.format),
      frame_items: scanFrameItems(source.frame_items === undefined ? [] : source.frame_items),
      frame_table_items: scanMappingList(source.frame_table_items === undefined ? [] : source.frame_table_items, 'scan frame table'),
      dpi: optionalScanInteger(source.dpi, 'scan dpi', 1, 65535),
      preview_dpi: scanBoundedInteger(source.preview_dpi, 500, 'preview dpi', 1, 65535),
      overscan: scanBoundedInteger(source.overscan, 0, 'scan overscan', 0, 0xFFFFFFFF),
      full_width: scanBoolean(source.full_width, false, 'scan full width'),
      samples: scanBoundedInteger(source.samples, 1, 'scan samples', 1, 16),
      superfine: scanBoolean(source.superfine, false, 'scan superfine'),
      ir_dust_removal: scanChoice(source.ir_dust_removal, 'during_scan', 'IR dust removal', ['during_scan', 'after_scan', 'optical_ml', 'none']),
      optical_dust_detect: Boolean(source.optical_dust_detect),
      optical_capture_ir: Boolean(source.optical_capture_ir),
      dust_quality: scanChoice(source.dust_quality, 'normal', 'dust quality', ['normal', 'fine']),
      white_balance: scanChoice(source.white_balance, 'default', 'white-balance mode', ['default', 'unlocked', 'locked']),
      lock_ae: scanBoolean(source.lock_ae, false, 'scan exposure lock'),
      meter: scanBoolean(source.meter, true, 'scan meter'),
      nikon_meter: scanBoolean(source.nikon_meter, true, 'Nikon meter'),
      focus_mode: scanChoice(source.focus_mode, 'default', 'focus mode', ['default', 'point', 'position']),
      focus: scanFocus(source.focus === undefined ? [0.5, 0.5] : source.focus),
      focus_position: scanBoundedInteger(source.focus_position, 0, 'focus position', 0, 65535),
      force_autofocus: scanBoolean(source.force_autofocus, false, 'forced autofocus'),
      exposures: scanExposures(source.exposures),
      nikon_pipeline: scanBoolean(source.nikon_pipeline, true, 'Nikon pipeline'),
      no_eject: scanBoolean(source.no_eject, true, 'no-eject setting'),
      cms: scanBoolean(source.cms, true, 'Nikon CMS'),
      frame: optionalScanInteger(source.frame, 'preview frame', 0, 65534),
      frame_number: optionalScanInteger(source.frame_number, 'source frame', 1, 65535),
      frame_rect: scanFrameRect(source.frame_rect),
      frame_adjustment: scanInteger(source.frame_adjustment, 0, 'preview frame adjustment'),
      quarter_turns: ((scanInteger(source.quarter_turns, DEFAULT_SCAN_QUARTER_TURNS, 'preview quarter turns') % 4) + 4) % 4,
    };
  }

  function serializeScanSettings(value = {}) {
    return adaptScanSettings(value);
  }

  function adaptScannerCapabilitiesRequest(value = {}) {
    const source = record(value, 'scanner capabilities request');
    return {
      ...extraFields(source, ['device']),
      device: string(source.device === undefined ? '' : source.device, 'scanner device'),
    };
  }

  function serializeScannerCapabilitiesRequest(value = {}) {
    return adaptScannerCapabilitiesRequest(value);
  }

  root.NkcolorApiModels = Object.freeze({
    MODEL_VERSION,
    SHARED_STATE_SCHEMA,
    DEFAULT_SCAN_QUARTER_TURNS,
    adaptGeometry,
    serializeGeometry,
    adaptScanFrameState,
    serializeScanFrameState,
    adaptScanFrameRequest,
    serializeScanFrameRequest,
    adaptProjectItem,
    serializeProjectItem,
    adaptSharedStateUpdate,
    serializeSharedStateUpdate,
    adaptEditInput,
    serializeEditInput,
    adaptRenderRequest,
    serializeRenderRequest,
    adaptPixelProbeRequest,
    serializePixelProbeRequest,
    adaptPrecalPointRequest,
    serializePrecalPointRequest,
    adaptGreyPickRequest,
    serializeGreyPickRequest,
    adaptBuilderViewRequest,
    serializeBuilderViewRequest,
    adaptLevelRequest,
    serializeLevelRequest,
    adaptSavePrecalPresetRequest,
    serializeSavePrecalPresetRequest,
    adaptDeletePrecalPresetRequest,
    serializeDeletePrecalPresetRequest,
    serializeRollFilmRequest,
    serializeRollFrameLightRequest,
    serializeNeutralizeRequest,
    serializeTestChartMarksRequest,
    adaptSaveScanPresetRequest,
    serializeSaveScanPresetRequest,
    adaptClientPrecalSourceRequest,
    serializeClientPrecalSourceRequest,
    adaptClientPrecalModelRequest,
    serializeClientPrecalModelRequest,
    serializeClientPrecalReferenceRequest,
    adaptExportRequest,
    serializeExportRequest,
    EXPORT_FORMATS,
    adaptDebugEventRequest,
    serializeDebugEventRequest,
    adaptEmptyJsonRequest,
    serializeEmptyJsonRequest,
    adaptCaptureIdRequest,
    serializeCaptureIdRequest,
    adaptFolderOpenRequest,
    serializeFolderOpenRequest,
    adaptFolderCreateRequest,
    serializeFolderCreateRequest,
    adaptScanSettings,
    serializeScanSettings,
    adaptScannerCapabilitiesRequest,
    serializeScannerCapabilitiesRequest,
  });
})(globalThis);
