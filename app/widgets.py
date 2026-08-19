"""Small shared Qt widgets.

SciDoubleSpinBox exists to fix BUG-02: the stock QDoubleSpinBox shows two
decimals, so a manual axis range like 0.0035 or 5e-7 was impossible to
enter. This subclass keeps full float precision internally, displays the
value in compact %g form (no forced trailing zeros), and accepts any text
Python's float() understands — including scientific notation like 2.5e-6.
"""

from __future__ import annotations

from PySide6.QtGui import QValidator
from PySide6.QtWidgets import QAbstractSpinBox, QDoubleSpinBox


class SciDoubleSpinBox(QDoubleSpinBox):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        # High decimal count = internal precision only; textFromValue below
        # keeps the *display* compact, so this never shows 12 zeros.
        self.setDecimals(12)
        self.setKeyboardTracking(False)
        # Arrow steps scale with the current magnitude (0.001 → steps of
        # 0.0001) instead of the fixed two-decimal step.
        self.setStepType(QAbstractSpinBox.AdaptiveDecimalStepType)
        # The compact %g display also shrinks Qt's automatic size hint —
        # without a floor the field can collapse to a few pixels inside a
        # narrow form row and the number becomes unreadable.
        self.setMinimumWidth(90)

    def textFromValue(self, value: float) -> str:  # noqa: N802 (Qt API)
        return f"{value:g}"

    def valueFromText(self, text: str) -> float:  # noqa: N802 (Qt API)
        try:
            return float(text.strip().replace(",", ""))
        except ValueError:
            return self.value()

    def validate(self, text: str, pos: int):  # noqa: N802 (Qt API)
        stripped = text.strip().replace(",", "")
        if stripped in ("", "+", "-", ".", "-.", "+."):
            return QValidator.Intermediate, text, pos
        try:
            float(stripped)
            return QValidator.Acceptable, text, pos
        except ValueError:
            # Allow half-typed scientific notation ("1e", "1e-").
            if stripped[-1] in ("e", "E") or stripped[-2:] in ("e-", "e+", "E-", "E+"):
                try:
                    float(stripped.rstrip("eE+-"))
                    return QValidator.Intermediate, text, pos
                except ValueError:
                    pass
            return QValidator.Invalid, text, pos
