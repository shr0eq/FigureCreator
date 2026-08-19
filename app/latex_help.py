"""'알아두면 좋은 LaTeX(mathtext) 문법' popup.

Every example is rendered with matplotlib's own mathtext engine, so what
the dialog shows is exactly what the figure will show. Text color follows
the palette so it stays readable in dark mode.
"""

from __future__ import annotations

import io

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.i18n import tr

# (설명, 그대로 복사해 쓸 수 있는 예시)
EXAMPLES = [
    ("위첨자", r"$x^2$   $10^{-6}$   $e^{-t/\tau}$"),
    ("아래첨자", r"$R_{xy}$   $H_{ext}$   $M_s$"),
    ("위+아래 동시", r"$V_{xy}^{2\omega}$"),
    ("그리스 문자", r"$\alpha$ $\beta$ $\gamma$ $\theta$ $\phi$ $\mu$ $\rho$ $\tau$ $\omega$ $\Omega$ $\Delta$"),
    ("자주 쓰는 조합", r"$\mu_0 H$ (mT)    $2\theta$ (deg.)    $\phi_H$ (deg.)"),
    ("분수", r"$\frac{V_{xy}}{I}$   $\frac{\Delta R}{R_0}$"),
    ("제곱근", r"$\sqrt{x}$   $\sqrt{H^2 + H_k^2}$"),
    ("벡터 / 단위벡터", r"$\vec{M}$   $\hat{z}$   $\vec{m}\times\hat{y}$"),
    ("연산 기호", r"$\pm$ $\times$ $\cdot$ $\propto$ $\sim$ $\leq$ $\geq$ $\approx$"),
    ("단위 표기", r"$^\circ$C   $\AA$   $\Omega\,$cm   emu/cm$^3$"),
    ("굵게 / 곧게(upright)", r"$\mathbf{M}$   $\mathrm{R}_{\mathrm{xy}}$ vs $R_{xy}$"),
    ("일반 텍스트와 혼용", r"Intensity (arb. units), $M/M_s$, Field $\mu_0 H$ (T)"),
]

TIP = (
    "팁: 라벨·범례·주석·패널 제목 어디든 $...$ 로 감싼 부분만 수식으로 처리됩니다.\n"
    "중괄호 {}로 묶으면 여러 글자를 한 덩어리로: $10^{-6}$ (O) vs $10^-6$ (X).\n"
    "백슬래시 명령 뒤에는 공백이나 중괄호: $\\mu_0$, $\\theta$."
)


def _render_mathtext(text: str, color: str, dpi: int = 120) -> QPixmap | None:
    try:
        fig = Figure(figsize=(4.6, 0.42), dpi=dpi)
        FigureCanvasAgg(fig)
        fig.text(0.01, 0.5, text, fontsize=12, va="center", color=color)
        buf = io.BytesIO()
        fig.savefig(buf, format="png", transparent=True, dpi=dpi)
        pixmap = QPixmap()
        pixmap.loadFromData(buf.getvalue(), "PNG")
        pixmap.setDevicePixelRatio(dpi / 72.0)
        return pixmap
    except Exception:
        return None


class LatexHelpDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("알아두면 좋은 LaTeX 문법 (mathtext)"))
        self.resize(680, 560)

        layout = QVBoxLayout(self)
        intro = QLabel(tr(TIP))
        intro.setWordWrap(True)
        intro.setStyleSheet("color: #888;")
        layout.addWidget(intro)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        grid = QGridLayout(content)
        grid.setColumnStretch(1, 1)

        mono = QFont("Menlo")
        mono.setStyleHint(QFont.Monospace)
        mono.setPointSize(11)
        text_color = self.palette().windowText().color().name()

        grid.addWidget(_header(tr("입력 (복사해서 사용)")), 0, 0)
        grid.addWidget(_header(tr("실제 렌더링")), 0, 1)
        for row, (title, code) in enumerate(EXAMPLES, start=1):
            code_label = QLabel(f"{tr(title)}\n{code}")
            code_label.setFont(mono)
            code_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
            code_label.setWordWrap(True)
            grid.addWidget(code_label, row, 0)

            pixmap = _render_mathtext(code, text_color)
            rendered = QLabel()
            if pixmap is not None:
                rendered.setPixmap(pixmap)
            else:
                rendered.setText(tr("(렌더 실패)"))
            grid.addWidget(rendered, row, 1)

        scroll.setWidget(content)
        layout.addWidget(scroll, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)
        buttons.clicked.connect(self.close)
        layout.addWidget(buttons)


def _header(text: str) -> QLabel:
    label = QLabel(text)
    label.setStyleSheet("font-weight: bold; padding: 2px 0 6px 0;")
    return label
