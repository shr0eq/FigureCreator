from __future__ import annotations

import os

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QGroupBox,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.i18n import tr

FORMATS = ["png", "pdf", "svg", "eps", "tiff"]


class ExportPanel(QWidget):
    def __init__(self, main_window) -> None:
        super().__init__()
        self.main = main_window
        self._last_export_dir: str | None = None

        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignTop)

        info = QLabel(
            "저장 크기는 '피겨·프리셋' 탭의 가로/세로(inch)를 그대로 사용합니다 (자르기 없이 정확한 크기로 저장). "
            "DPI도 같은 탭의 출력 DPI 값을 사용합니다 (벡터 형식은 폰트/선 정밀도에는 영향, 파일 크기에는 영향 없음)."
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        format_group = QGroupBox("내보낼 형식 선택")
        format_layout = QVBoxLayout(format_group)
        self.format_checks: dict[str, QCheckBox] = {}
        for fmt in FORMATS:
            cb = QCheckBox(fmt.upper())
            if fmt == "png":
                cb.setChecked(True)
            self.format_checks[fmt] = cb
            format_layout.addWidget(cb)
        layout.addWidget(format_group)

        export_btn = QPushButton("Figure 내보내기...")
        export_btn.clicked.connect(self._export)
        layout.addWidget(export_btn)

        copy_btn = QPushButton("클립보드로 복사 (출력 DPI)")
        copy_btn.clicked.connect(self.main.copy_figure)
        layout.addWidget(copy_btn)

        self.open_folder_btn = QPushButton("저장 폴더 열기")
        self.open_folder_btn.setEnabled(False)
        self.open_folder_btn.clicked.connect(self._open_last_folder)
        layout.addWidget(self.open_folder_btn)

        layout.addStretch(1)

    def _export(self) -> None:
        # An image-only figure (external image panels, no data series) is
        # perfectly exportable — only block when there is nothing at all.
        has_images = any(p.image_path for p in self.main.figure_style.panels)
        if not self.main.series_list and not has_images:
            QMessageBox.information(
                self, tr("안내"), tr("내보낼 내용이 없습니다. 데이터 시리즈나 이미지 패널을 먼저 추가하세요.")
            )
            return
        selected = [fmt for fmt, cb in self.format_checks.items() if cb.isChecked()]
        if not selected:
            QMessageBox.information(self, tr("안내"), tr("내보낼 형식을 하나 이상 선택하세요."))
            return

        start = os.path.join(self._last_export_dir, "figure") if self._last_export_dir else "figure"
        path, _ = QFileDialog.getSaveFileName(self, tr("Figure 저장"), start, "")
        if not path:
            return
        base, _ext = os.path.splitext(path)
        self._last_export_dir = os.path.dirname(path)
        self.open_folder_btn.setEnabled(True)

        saved = []
        failed = []
        for fmt in selected:
            out_path = f"{base}.{fmt}"
            try:
                # No bbox_inches="tight": that would crop/rescale the output,
                # so the saved file no longer matches the width_in x height_in
                # set in the 피겨 탭. This keeps the physical size exact.
                self.main.canvas.fig.savefig(out_path, dpi=self.main.figure_style.dpi)
                saved.append(out_path)
            except Exception as exc:
                failed.append(f"{out_path}: {exc}")

        message_lines = []
        if saved:
            message_lines.append(tr("저장됨:\n") + "\n".join(saved))
        if failed:
            message_lines.append(tr("실패:\n") + "\n".join(failed))
        QMessageBox.information(self, tr("내보내기 결과"), "\n\n".join(message_lines))

    def _open_last_folder(self) -> None:
        if self._last_export_dir and os.path.isdir(self._last_export_dir):
            QDesktopServices.openUrl(QUrl.fromLocalFile(self._last_export_dir))
