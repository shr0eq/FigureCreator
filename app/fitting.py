"""Linear regression + the multi-segment fit-line geometry.

A fit line can have up to three pieces along x:
  1. solid   — spans the actual data range [x_min, x_max]
  2. dashed  — optional, from x=0 out to x_min (only meaningful when x_min > 0)
  3. solid   — optional extrapolation beyond [x_min, x_max], user-specified bounds
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from app.i18n import tr


@dataclass
class FitResult:
    slope: float
    intercept: float
    r_squared: float

    def y(self, x: np.ndarray) -> np.ndarray:
        return self.slope * x + self.intercept

    def equation_text(self, through_origin: bool) -> str:
        if through_origin:
            return f"y = {self.slope:.4g}x\nR² = {self.r_squared:.4f}"
        sign = "+" if self.intercept >= 0 else "−"
        return f"y = {self.slope:.4g}x {sign} {abs(self.intercept):.4g}\nR² = {self.r_squared:.4f}"


@dataclass
class FitSegment:
    x: np.ndarray
    y: np.ndarray
    kind: str  # "solid" or "dashed"


def linear_fit(x: np.ndarray, y: np.ndarray, mode: str = "ax+b") -> FitResult:
    if len(x) < 2:
        raise ValueError(tr("Linear fit에는 최소 2개의 데이터 포인트가 필요합니다."))

    if mode == "ax":
        denom = np.sum(x * x)
        slope = float(np.sum(x * y) / denom) if denom != 0 else 0.0
        intercept = 0.0
    else:
        slope, intercept = (float(v) for v in np.polyfit(x, y, 1))

    y_pred = slope * x + intercept
    ss_res = float(np.sum((y - y_pred) ** 2))
    ss_tot = float(np.sum((y - np.mean(y)) ** 2))
    r_squared = 1.0 - ss_res / ss_tot if ss_tot != 0 else float("nan")
    return FitResult(slope=slope, intercept=intercept, r_squared=r_squared)


def fit_line_segments(
    fit: FitResult,
    x_data_min: float,
    x_data_max: float,
    extend_to_zero: bool = False,
    extrapolate_min: float | None = None,
    extrapolate_max: float | None = None,
) -> list[FitSegment]:
    segments: list[FitSegment] = []

    def add(x0: float, x1: float, kind: str) -> None:
        if x1 <= x0:
            return
        xs = np.array([x0, x1])
        segments.append(FitSegment(x=xs, y=fit.y(xs), kind=kind))

    add(x_data_min, x_data_max, "solid")

    if extend_to_zero and x_data_min > 0:
        add(0.0, x_data_min, "dashed")

    if extrapolate_min is not None and extrapolate_min < x_data_min:
        add(extrapolate_min, x_data_min, "solid")

    if extrapolate_max is not None and extrapolate_max > x_data_max:
        add(x_data_max, extrapolate_max, "solid")

    return segments
