"""Line-connect smoothing (Origin-style), pure numpy — no scipy needed.

Both smoothers are *parametric* (they treat the series as a path in the
x-y plane, not as a function y(x)), so hysteresis loops and back-tracking
sweeps — common in magnetics data — smooth correctly instead of exploding.
"""

from __future__ import annotations

import numpy as np


def catmull_rom(x, y, density: int = 12) -> tuple[np.ndarray, np.ndarray]:
    """Centripetal-flavored uniform Catmull-Rom spline that passes through
    every data point (Origin's "Spline"). `density` = interpolated samples
    per segment."""
    pts = np.column_stack([np.asarray(x, float), np.asarray(y, float)])
    n = len(pts)
    if n < 3:
        return np.asarray(x, float), np.asarray(y, float)

    padded = np.vstack([pts[0], pts, pts[-1]])
    t = np.linspace(0.0, 1.0, density, endpoint=False)[:, None]
    pieces = []
    for i in range(n - 1):
        p0, p1, p2, p3 = padded[i], padded[i + 1], padded[i + 2], padded[i + 3]
        seg = 0.5 * (
            (2.0 * p1)
            + (-p0 + p2) * t
            + (2.0 * p0 - 5.0 * p1 + 4.0 * p2 - p3) * t**2
            + (-p0 + 3.0 * p1 - 3.0 * p2 + p3) * t**3
        )
        pieces.append(seg)
    pieces.append(pts[-1][None, :])
    curve = np.vstack(pieces)
    return curve[:, 0], curve[:, 1]


def chaikin(x, y, iterations: int = 3) -> tuple[np.ndarray, np.ndarray]:
    """Chaikin corner cutting — converges to a quadratic B-spline
    (Origin's "B-Spline" look): very smooth, hugs the polyline but does
    not pass exactly through interior points. Endpoints are preserved."""
    pts = np.column_stack([np.asarray(x, float), np.asarray(y, float)])
    if len(pts) < 3:
        return np.asarray(x, float), np.asarray(y, float)

    for _ in range(max(1, iterations)):
        q = pts[:-1] * 0.75 + pts[1:] * 0.25
        r = pts[:-1] * 0.25 + pts[1:] * 0.75
        mid = np.empty((2 * len(q), 2))
        mid[0::2] = q
        mid[1::2] = r
        pts = np.vstack([pts[0], mid, pts[-1]])
    return pts[:, 0], pts[:, 1]
