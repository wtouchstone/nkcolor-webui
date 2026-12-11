(function (root) {
  'use strict';

  // The browser repeats the server's crop calculation while the user moves the
  // crop rectangle or the rotation. The calculation reads only the geometry,
  // the detected frame in raw image coordinates, and the raw image shape. Both
  // of those come from one `/api/geometry` answer and do not change while the
  // user edits. `tests/test_crop_geometry.py` compares this code with
  // `nkcolor_webui.app.geometry_metadata`.

  function quad(value, fallback) {
    if (!Array.isArray(value) || value.length !== 4) return fallback.slice();
    const result = value.map(Number);
    return result.every(Number.isFinite) ? result : fallback.slice();
  }

  function shapeOf(value) {
    if (!Array.isArray(value) || value.length < 2) return [1, 1];
    const height = Math.trunc(Number(value[0]));
    const width = Math.trunc(Number(value[1]));
    return [
      Number.isFinite(height) && height > 0 ? height : 1,
      Number.isFinite(width) && width > 0 ? width : 1,
    ];
  }

  function rotateBounds(bounds, quarterTurns) {
    let [left, top, right, bottom] = bounds.map(Number);
    for (let step = 0; step < ((quarterTurns % 4) + 4) % 4; step += 1) {
      [left, top, right, bottom] = [top, 1 - right, bottom, 1 - left];
    }
    return [left, top, right, bottom];
  }

  function insetBounds(bounds, pixels, shape) {
    const [left, top, right, bottom] = bounds.map(Number);
    const [height, width] = shapeOf(shape);
    const dx = Math.max(0, pixels) / Math.max(width, 1);
    const dy = Math.max(0, pixels) / Math.max(height, 1);
    const result = [left + dx, top + dy, right - dx, bottom - dy];
    return result[2] <= result[0] || result[3] <= result[1]
      ? [left, top, right, bottom] : result;
  }

  function intersection(first, second) {
    const result = [
      Math.max(first[0], second[0]),
      Math.max(first[1], second[1]),
      Math.min(first[2], second[2]),
      Math.min(first[3], second[3]),
    ];
    return result[2] <= result[0] || result[3] <= result[1] ? first.slice() : result;
  }

  function clampBounds(bounds) {
    const value = quad(bounds, [0, 0, 1, 1]);
    const horizontal = [value[0], value[2]].map(item => Math.max(0, Math.min(1, item))).sort((a, b) => a - b);
    const vertical = [value[1], value[3]].map(item => Math.max(0, Math.min(1, item))).sort((a, b) => a - b);
    if (horizontal[1] <= horizontal[0] || vertical[1] <= vertical[0]) return [0, 0, 1, 1];
    return [horizontal[0], vertical[0], horizontal[1], vertical[1]];
  }

  /** Map one box into the expanded rotation canvas and return its safe crop. */
  function expandedRotationGeometry(bounds, angle, shape) {
    const [left, top, right, bottom] = bounds.map(Number);
    const [heightValue, widthValue] = shapeOf(shape);
    const height = heightValue;
    const width = widthValue;
    const radians = Number(angle) * Math.PI / 180;
    const cosine = Math.cos(radians);
    const sine = Math.sin(radians);
    const outputWidth = Math.max(1, Math.ceil(Math.abs(width * cosine) + Math.abs(height * sine)));
    const outputHeight = Math.max(1, Math.ceil(Math.abs(width * sine) + Math.abs(height * cosine)));
    const sourceCx = width / 2;
    const sourceCy = height / 2;
    const outputCx = outputWidth / 2;
    const outputCy = outputHeight / 2;

    const polygon = [];
    for (const [x, y] of [[left, top], [right, top], [right, bottom], [left, bottom]]) {
      const dx = x * width - sourceCx;
      const dy = y * height - sourceCy;
      polygon.push([
        (cosine * dx - sine * dy + outputCx) / outputWidth,
        (sine * dx + cosine * dy + outputCy) / outputHeight,
      ]);
    }

    const boxWidth = (right - left) * width;
    const boxHeight = (bottom - top) * height;
    const aspect = boxWidth / Math.max(boxHeight, 1e-9);
    const safeHeight = Math.min(
      boxHeight / (Math.abs(cosine) + aspect * Math.abs(sine)),
      boxWidth / (aspect * Math.abs(cosine) + Math.abs(sine)),
    );
    const safeWidth = aspect * safeHeight;
    const boxCx = (left + right) * width / 2;
    const boxCy = (top + bottom) * height / 2;
    const dx = boxCx - sourceCx;
    const dy = boxCy - sourceCy;
    const centerX = cosine * dx - sine * dy + outputCx;
    const centerY = sine * dx + cosine * dy + outputCy;
    return {
      polygon,
      safe: [
        (centerX - safeWidth / 2) / outputWidth,
        (centerY - safeHeight / 2) / outputHeight,
        (centerX + safeWidth / 2) / outputWidth,
        (centerY + safeHeight / 2) / outputHeight,
      ],
      outputShape: [outputHeight, outputWidth],
    };
  }

  /** Return the same fields as the server's `/api/geometry` answer. */
  function geometryMetadata(geometry, detectedRaw, sourceShape) {
    const data = geometry || {};
    const quarterTurns = ((Math.trunc(Number(data.quarter_turns) || 0) % 4) + 4) % 4;
    const flipHorizontal = Boolean(data.flip_horizontal);
    const flipVertical = Boolean(data.flip_vertical);
    const angle = Number(data.rotation) || 0;
    const [rawHeight, rawWidth] = shapeOf(sourceShape);
    const orientedShape = quarterTurns % 2 === 0 ? [rawHeight, rawWidth] : [rawWidth, rawHeight];
    let detected = rotateBounds(quad(detectedRaw, [0, 0, 1, 1]), quarterTurns);
    if (flipHorizontal) detected = [1 - detected[2], detected[1], 1 - detected[0], detected[3]];
    if (flipVertical) detected = [detected[0], 1 - detected[3], detected[2], 1 - detected[1]];
    const bufferPixels = Math.max(0, Number(data.autocrop_buffer) || 0);
    const autoEnabled = Boolean(data.autocrop === undefined ? true : data.autocrop)
      && !data.crop_modified;
    const autoBase = insetBounds(detected, bufferPixels, orientedShape);
    const detectedGeometry = expandedRotationGeometry(detected, angle, orientedShape);
    const outputShape = detectedGeometry.outputShape;
    let rotationSafe = expandedRotationGeometry(autoBase, angle, orientedShape).safe;
    let movement = expandedRotationGeometry([0, 0, 1, 1], angle, orientedShape).safe;
    if (Math.abs(angle) >= 0.001) {
      rotationSafe = insetBounds(rotationSafe, 1, outputShape);
      movement = insetBounds(movement, 1, outputShape);
    }
    rotationSafe = intersection(clampBounds(rotationSafe), [0, 0, 1, 1]);
    movement = intersection(clampBounds(movement), [0, 0, 1, 1]);
    // Every crop lies inside the area a manual crop may use. The auto crop
    // reached a few pixels past it on a turned frame, and the first drag of
    // that crop cut them off (crop fuzzing, 2026-12-06).
    rotationSafe = intersection(rotationSafe, movement);
    const manual = clampBounds(data.crop);
    const selected = autoEnabled
      ? expandedRotationGeometry(autoBase, angle, orientedShape).safe
      : manual;
    const constraint = autoEnabled ? rotationSafe : movement;
    const real = clampBounds(intersection(constraint, selected));
    return {
      detected_crop: detected,
      detected_polygon: detectedGeometry.polygon,
      real_crop: real,
      safe_crop: rotationSafe,
      movement_crop: movement,
      buffered_crop: autoBase,
      output_shape: outputShape,
      debug_crop: Boolean(data.debug_crop),
      detected_raw: quad(detectedRaw, [0, 0, 1, 1]),
      source_shape: [rawHeight, rawWidth],
    };
  }

  /** Map one rotated display pixel back to normalized raw-scan coordinates. */
  function displayPixelToRaw(
    displayX,
    displayY,
    outputWidth,
    outputHeight,
    sourceWidth,
    sourceHeight,
    cosine,
    sine,
    flipHorizontal,
    flipVertical,
    quarterTurns,
  ) {
    const dx = displayX - outputWidth / 2;
    const dy = displayY - outputHeight / 2;
    let rawX = (cosine * dx + sine * dy + sourceWidth / 2) / sourceWidth;
    let rawY = (-sine * dx + cosine * dy + sourceHeight / 2) / sourceHeight;
    if (flipHorizontal) rawX = 1 - rawX;
    if (flipVertical) rawY = 1 - rawY;
    const turns = ((Math.trunc(Number(quarterTurns) || 0) % 4) + 4) % 4;
    for (let step = 0; step < turns; step += 1) {
      [rawX, rawY] = [1 - rawY, rawX];
    }
    return [rawX, rawY];
  }

  /** Map the displayed crop back to an enclosing box in unrotated scan coordinates. */
  function recoveryRawBounds(geometry, cropGeometry, fallbackSourceShape = null) {
    if (!cropGeometry || !Array.isArray(cropGeometry.real_crop)) return [0, 0, 1, 1];
    const [left, top, right, bottom] = clampBounds(cropGeometry.real_crop);
    const data = geometry || {};
    const quarterTurns = ((Math.trunc(Number(data.quarter_turns) || 0) % 4) + 4) % 4;
    const flipHorizontal = Boolean(data.flip_horizontal);
    const flipVertical = Boolean(data.flip_vertical);
    const angle = Number(data.rotation) || 0;
    const [rawHeight, rawWidth] = shapeOf(cropGeometry.source_shape || fallbackSourceShape || [1, 1]);
    const orientedShape = quarterTurns % 2 === 0 ? [rawHeight, rawWidth] : [rawWidth, rawHeight];
    const sourceHeight = orientedShape[0];
    const sourceWidth = orientedShape[1];
    const [outputHeight, outputWidth] = shapeOf(
      cropGeometry.output_shape
      || expandedRotationGeometry([0, 0, 1, 1], angle, orientedShape).outputShape,
    );
    const radians = angle * Math.PI / 180;
    const cosine = Math.cos(radians);
    const sine = Math.sin(radians);
    const corners = [
      [left, top],
      [right, top],
      [right, bottom],
      [left, bottom],
    ].map(([x, y]) => displayPixelToRaw(
      x * outputWidth,
      y * outputHeight,
      outputWidth,
      outputHeight,
      sourceWidth,
      sourceHeight,
      cosine,
      sine,
      flipHorizontal,
      flipVertical,
      quarterTurns,
    ));
    return clampBounds([
      Math.min(...corners.map(point => point[0])),
      Math.min(...corners.map(point => point[1])),
      Math.max(...corners.map(point => point[0])),
      Math.max(...corners.map(point => point[1])),
    ]);
  }

  root.NkcolorCropGeometry = Object.freeze({
    geometryMetadata,
    expandedRotationGeometry,
    insetBounds,
    rotateBounds,
    recoveryRawBounds,
  });
})(typeof globalThis === 'undefined' ? this : globalThis);
