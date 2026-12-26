(function (root) {
  'use strict';

  // Pre-calibration curves stored in density above film base (user
  // direction, 2026-11-18: "yes let's do density above base for curve
  // storage"). A render takes each curve from 0 to 1 across its density
  // bounds; a wider crop moved a 0 to 1 curve to other densities. The saved
  // form is ``density_curves``; each use changes it to 0 to 1 with the
  // bounds it renders with. The same rule as nkcolor/density_curves.py.
  const CHANNELS = Object.freeze(['red', 'green', 'blue']);
  // Inner points this close to 0 or 1 are dropped, as in the library
  const EDGE = 1e-7;

  function slopes(x, y) {
    const n = x.length;
    if (n === 2) {
      const slope = (y[1] - y[0]) / (x[1] - x[0]);
      return [slope, slope];
    }
    const h = [], delta = [];
    for (let i = 0; i < n - 1; i += 1) {
      h.push(x[i + 1] - x[i]);
      delta.push((y[i + 1] - y[i]) / h[i]);
    }
    const result = new Array(n).fill(0);
    for (let i = 1; i < n - 1; i += 1) {
      if (delta[i - 1] * delta[i] > 0) {
        const left = 2 * h[i] + h[i - 1];
        const right = h[i] + 2 * h[i - 1];
        result[i] = (left + right) / (left / delta[i - 1] + right / delta[i]);
      }
    }
    const endpoint = (h0, h1, d0, d1) => {
      const value = ((2 * h0 + h1) * d0 - h0 * d1) / (h0 + h1);
      if (Math.sign(value) !== Math.sign(d0)) return 0;
      if (Math.sign(d0) !== Math.sign(d1) && Math.abs(value) > Math.abs(3 * d0)) return 3 * d0;
      return value;
    };
    result[0] = endpoint(h[0], h[1], delta[0], delta[1]);
    result[n - 1] = endpoint(h[n - 2], h[n - 3], delta[n - 2], delta[n - 3]);
    return result;
  }

  function valueAt(x, y, m, t) {
    const n = x.length;
    if (t <= x[0]) return y[0] + (t - x[0]) * m[0];
    if (t >= x[n - 1]) return y[n - 1] + (t - x[n - 1]) * m[n - 1];
    let segment = 0;
    while (segment < n - 2 && x[segment + 1] <= t) segment += 1;
    const width = x[segment + 1] - x[segment];
    const u = (t - x[segment]) / width, u2 = u * u, u3 = u2 * u;
    return (2 * u3 - 3 * u2 + 1) * y[segment] + (u3 - 2 * u2 + u) * width * m[segment]
      + (-2 * u3 + 3 * u2) * y[segment + 1] + (u3 - u2) * width * m[segment + 1];
  }

  const round9 = value => Math.round(value * 1e9) / 1e9;

  /** One density curve as the render's 0 to 1 curve over low to high. */
  function toUnit(points, low, high) {
    if (!Array.isArray(points) || points.length < 2) throw new RangeError('a density curve needs at least two points');
    const span = Math.max(Number(high) - Number(low), 1e-9);
    const x = points.map(point => (Number(point[0]) - low) / span);
    const y = points.map(point => (Number(point[1]) - low) / span);
    const m = slopes(x, y);
    const result = [[0, valueAt(x, y, m, 0)]];
    // A point on a bound (within rounding) is that end point already
    x.forEach((value, index) => { if (value > EDGE && value < 1 - EDGE) result.push([value, y[index]]); });
    result.push([1, valueAt(x, y, m, 1)]);
    let floor = 0;
    const curve = result.map(([a, b]) => {
      floor = Math.max(floor, Math.min(1, Math.max(0, b)));
      return [round9(a), round9(floor)];
    });
    // An added end point that repeats its neighbour's value changes nothing:
    // a 0 to 1 curve is flat past its first and last points. Left in, it
    // became a new point in the curve editor after the release (user report,
    // 2026-11-25: a white point dragged left along the top). The same rule
    // as nkcolor/density_curves.py.
    if (curve.length > 2 && x[x.length - 1] < 1 - EDGE && Math.abs(curve[curve.length - 1][1] - curve[curve.length - 2][1]) <= EDGE) curve.pop();
    if (curve.length > 2 && x[0] > EDGE && Math.abs(curve[0][1] - curve[1][1]) <= EDGE) curve.shift();
    return curve;
  }

  /** One 0 to 1 curve over low to high, in density above base. */
  function toDensity(points, low, high) {
    const span = Number(high) - Number(low);
    return points.map(point => [round9(low + Number(point[0]) * span), round9(low + Number(point[1]) * span)]);
  }

  function unitCurves(densityCurves, bounds) {
    return Object.fromEntries(CHANNELS.filter(name => Array.isArray(densityCurves?.[name]))
      .map(name => {
        const [low, high] = bounds[CHANNELS.indexOf(name)];
        return [name, toUnit(densityCurves[name], low, high)];
      }));
  }

  function densityCurves(curves, bounds) {
    return Object.fromEntries(CHANNELS.filter(name => Array.isArray(curves?.[name]))
      .map(name => {
        const [low, high] = bounds[CHANNELS.indexOf(name)];
        return [name, toDensity(curves[name], low, high)];
      }));
  }

  /** The 0 to 1 curves an edit renders with over ``bounds``. */
  function curvesFor(edit, bounds) {
    if (edit?.density_curves && Array.isArray(bounds) && bounds.length === 3) {
      return {...(edit.curves || {}), ...unitCurves(edit.density_curves, bounds)};
    }
    return edit?.curves;
  }

  root.NkcolorDensityCurves = Object.freeze({CHANNELS, toUnit, toDensity, unitCurves, densityCurves, curvesFor});
})(globalThis);
