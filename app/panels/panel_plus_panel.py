from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.i18n import tr
from app.models import IMAGE_FIT_MODES, PANEL_LABEL_POSITIONS, PANEL_PROJECTIONS
from app.widgets import SciDoubleSpinBox

PROJECTION_LABELS = {
    "rect": "일반 (직교 좌표)",
    "polar": "Angular / Polar (X열=각도, Y열=반지름)",
    "3d": "3D (시리즈에 Z열 필요)",
}

LABEL_POS_LABELS = {
    "left_out": "왼쪽 위 (축 바깥)",
    "right_out": "오른쪽 위 (축 바깥)",
    "left_in": "왼쪽 위 (축 안)",
    "right_in": "오른쪽 위 (축 안)",
}

FIT_MODE_LABELS = {
    "fit": "fit — 비율 유지 (패널 안에 맞춤)",
    "fill": "fill — 패널에 꽉 채움 (비율 무시)",
    "manual": "manual — 배율 직접 지정",
}

IMAGE_FILTER = "Images (*.png *.jpg *.jpeg *.bmp *.tif *.tiff *.svg);;All Files (*)"


class PanelPlusPanel(QScrollArea):
    """v4 per-panel extras, all applied to the panel currently selected in
    the toolbar: the paper-style corner label (a, b, ...), an external
    image shown instead of data, and this panel's rect when the figure is
    in free-layout mode."""

    def __init__(self, main_window) -> None:
        super().__init__()
        self.main = main_window
        self.setWidgetResizable(True)
        self._loading = False

        content = QWidget()
        self.setWidget(content)
        layout = QVBoxLayout(content)
        layout.setAlignment(Qt.AlignTop)

        self.context_label = QLabel("")
        self.context_label.setStyleSheet("color: #888; font-size: 11px;")
        layout.addWidget(self.context_label)

        self.sub_tabs = QTabWidget()
        layout.addWidget(self.sub_tabs)
        self._add_page("종류·배치", self._build_projection_group(), self._build_rect_group())
        self._add_page("라벨·이미지", self._build_label_group(), self._build_image_group())

        self.main.state_changed.connect(self._reload)


    def _add_page(self, title: str, *widgets) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setAlignment(Qt.AlignTop)
        for w in widgets:
            lay.addWidget(w)
        self.sub_tabs.addTab(page, title)

    # ------------------------------------------------------------ projection
    def _build_projection_group(self) -> QGroupBox:
        group = QGroupBox("패널 종류")
        form = QFormLayout(group)

        self.projection_combo = QComboBox()
        for key in PANEL_PROJECTIONS:
            self.projection_combo.addItem(PROJECTION_LABELS[key], key)
        self.projection_combo.currentIndexChanged.connect(self._on_projection_changed)
        form.addRow("종류:", self.projection_combo)

        self.polar_deg_check = QCheckBox("각도 열이 도(°) 단위 (해제 시 라디안)")
        self.polar_deg_check.toggled.connect(
            lambda v: self._apply(lambda p: setattr(p, "polar_degrees", v))
        )
        form.addRow(self.polar_deg_check)

        self.rlabel_combo = QComboBox()
        self.rlabel_combo.addItem("안쪽 (기본 — 22.5° 방향)", "inside")
        self.rlabel_combo.addItem("바깥 세로축 (Origin 스타일)", "outside")
        self.rlabel_combo.setToolTip("반지름(진폭) 눈금 숫자를 원 안쪽에 둘지, 원 밖 세로 방향으로 나열할지")
        self.rlabel_combo.currentIndexChanged.connect(
            lambda idx: self._apply(lambda p: setattr(p, "polar_rlabel_mode", self.rlabel_combo.itemData(idx)))
        )
        form.addRow("r 눈금 위치:", self.rlabel_combo)

        self.rlabel_pad_spin = SciDoubleSpinBox()
        self.rlabel_pad_spin.setRange(0.0, 0.5)
        self.rlabel_pad_spin.setSingleStep(0.01)
        self.rlabel_pad_spin.setToolTip(
            "바깥 세로축과 원 사이 간격 (컬러바 간격처럼 그림 비율 단위). "
            "라벨이 각도 눈금과 겹치면 키우세요."
        )
        self.rlabel_pad_spin.valueChanged.connect(
            lambda v: self._apply(lambda p: setattr(p, "polar_rlabel_pad", v), key="rlabel.pad")
        )
        form.addRow("바깥 축 간격:", self.rlabel_pad_spin)

        self.theta_step_spin = SciDoubleSpinBox()
        self.theta_step_spin.setRange(1.0, 180.0)
        self.theta_step_spin.setSingleStep(15.0)
        self.theta_step_spin.setToolTip("각도 눈금/그리드 간격 (도). 예: 30 → 0°, 30°, 60°...")
        self.theta_step_spin.valueChanged.connect(
            lambda v: self._apply(lambda p: setattr(p, "polar_theta_step", v), key="theta.step")
        )
        form.addRow("각도 눈금 간격(°):", self.theta_step_spin)
        rscale_hint = QLabel("반지름 눈금 간격·범위는 축·박스 탭의 Y축 '눈금 간격'과 '자동 범위'에서 조절합니다.")
        rscale_hint.setStyleSheet("color: #888; font-size: 11px;")
        rscale_hint.setWordWrap(True)
        form.addRow(rscale_hint)

        self.view_elev_spin = SciDoubleSpinBox()
        self.view_elev_spin.setRange(-90, 90)
        self.view_elev_spin.setSingleStep(5)
        self.view_elev_spin.valueChanged.connect(
            lambda v: self._apply(lambda p: setattr(p, "view_elev", v), key="view.elev")
        )
        form.addRow("3D 시점 고도(elev):", self.view_elev_spin)

        self.view_azim_spin = SciDoubleSpinBox()
        self.view_azim_spin.setRange(-180, 180)
        self.view_azim_spin.setSingleStep(5)
        self.view_azim_spin.valueChanged.connect(
            lambda v: self._apply(lambda p: setattr(p, "view_azim", v), key="view.azim")
        )
        form.addRow("3D 시점 방위(azim):", self.view_azim_spin)

        hint = QLabel(
            "polar: X열=각도, Y열=반지름. 3D: 시리즈 탭에서 Z열 지정 — "
            "scatter/line은 3D 곡선, surface는 3D 표면. heatmap은 일반 패널에서 사용."
        )
        hint.setStyleSheet("color: #888; font-size: 11px;")
        hint.setWordWrap(True)
        form.addRow(hint)
        return group

    def _on_projection_changed(self, idx: int) -> None:
        proj = self.projection_combo.itemData(idx)
        self._apply(lambda p: setattr(p, "projection", proj))
        self.polar_deg_check.setEnabled(proj == "polar")
        self.rlabel_combo.setEnabled(proj == "polar")
        self.rlabel_pad_spin.setEnabled(proj == "polar")
        self.theta_step_spin.setEnabled(proj == "polar")
        self.view_elev_spin.setEnabled(proj == "3d")
        self.view_azim_spin.setEnabled(proj == "3d")

    # ------------------------------------------------------------ panel label
    def _build_label_group(self) -> QGroupBox:
        group = QGroupBox("패널 라벨 (논문 스타일 a, b, c...)")
        form = QFormLayout(group)

        hint = QLabel("원하는 텍스트를 그대로 입력하세요 — a / (a) / A / (i) 등. 비우면 표시 안 함.")
        hint.setStyleSheet("color: #888; font-size: 11px;")
        hint.setWordWrap(True)
        form.addRow(hint)

        self.label_edit = QLineEdit()
        self.label_edit.editingFinished.connect(
            lambda: self._apply(lambda p: setattr(p, "panel_label", self.label_edit.text()))
        )
        form.addRow("라벨 텍스트:", self.label_edit)

        self.label_pos_combo = QComboBox()
        for key in PANEL_LABEL_POSITIONS:
            self.label_pos_combo.addItem(LABEL_POS_LABELS[key], key)
        self.label_pos_combo.currentIndexChanged.connect(
            lambda idx: self._apply(lambda p: setattr(p, "panel_label_pos", self.label_pos_combo.itemData(idx)))
        )
        form.addRow("위치:", self.label_pos_combo)

        self.label_size_spin = _double_spin(4, 60, 0.5)
        self.label_size_spin.valueChanged.connect(
            lambda v: self._apply(lambda p: setattr(p, "panel_label_size", v), key="plabel.size")
        )
        form.addRow("글자 크기:", self.label_size_spin)

        self.label_bold_check = QCheckBox("굵게")
        self.label_bold_check.toggled.connect(
            lambda v: self._apply(lambda p: setattr(p, "panel_label_bold", v))
        )
        form.addRow(self.label_bold_check)

        self.label_dx_spin = _double_spin(-1.0, 1.0, 0.01)
        self.label_dx_spin.setDecimals(3)
        self.label_dx_spin.valueChanged.connect(
            lambda v: self._apply(lambda p: setattr(p, "panel_label_dx", v), key="plabel.dx")
        )
        form.addRow("위치 미세조정 X:", self.label_dx_spin)

        self.label_dy_spin = _double_spin(-1.0, 1.0, 0.01)
        self.label_dy_spin.setDecimals(3)
        self.label_dy_spin.valueChanged.connect(
            lambda v: self._apply(lambda p: setattr(p, "panel_label_dy", v), key="plabel.dy")
        )
        form.addRow("위치 미세조정 Y:", self.label_dy_spin)
        return group

    # ------------------------------------------------------------ image panel
    def _build_image_group(self) -> QGroupBox:
        group = QGroupBox("외부 이미지 패널 (PNG / JPG / SVG)")
        form = QFormLayout(group)

        hint = QLabel(
            "이미지를 지정하면 이 패널은 데이터 대신 그 이미지를 표시합니다 "
            "(소자 모식도, TEM 사진 등 — 그래프 패널과 혼합 구성). "
            "패널 라벨·주석은 이미지 위에도 표시됩니다."
        )
        hint.setStyleSheet("color: #888; font-size: 11px;")
        hint.setWordWrap(True)
        form.addRow(hint)

        path_row = QHBoxLayout()
        self.image_path_edit = QLineEdit()
        self.image_path_edit.setReadOnly(True)
        self.image_path_edit.setPlaceholderText("(이미지 없음 — 일반 그래프 패널)")
        browse_btn = QPushButton("찾기...")
        browse_btn.clicked.connect(self._browse_image)
        clear_btn = QPushButton("해제")
        clear_btn.clicked.connect(self._clear_image)
        path_row.addWidget(self.image_path_edit, 1)
        path_row.addWidget(browse_btn)
        path_row.addWidget(clear_btn)
        form.addRow(path_row)

        self.fit_combo = QComboBox()
        for key in IMAGE_FIT_MODES:
            self.fit_combo.addItem(FIT_MODE_LABELS[key], key)
        self.fit_combo.currentIndexChanged.connect(self._on_fit_changed)
        form.addRow("크기 맞춤:", self.fit_combo)

        self.zoom_spin = _double_spin(1, 1000, 5)
        self.zoom_spin.setSuffix(" %")
        self.zoom_spin.setToolTip(
            "manual 모드 전용 — 그림이 차지하는 영역 자체가 배율만큼 커지거나 작아집니다. "
            "100% 초과 시 이웃 패널과 겹칠 수 있습니다."
        )
        self.zoom_spin.valueChanged.connect(
            lambda v: self._apply(lambda p: setattr(p, "image_zoom", v), key="pimg.zoom")
        )
        form.addRow("배율:", self.zoom_spin)
        return group

    # ------------------------------------------------------------ free rect
    def _build_rect_group(self) -> QGroupBox:
        group = QGroupBox("패널 위치·크기 (자유 배치 모드 전용)")
        form = QFormLayout(group)

        self.rect_hint = QLabel(
            "피겨·프리셋 탭에서 레이아웃을 '자유 배치'로 바꾸면 활성화됩니다. "
            "값은 전체 그림에 대한 비율(0~1): x·y는 패널 왼쪽 아래 모서리."
        )
        self.rect_hint.setStyleSheet("color: #888; font-size: 11px;")
        self.rect_hint.setWordWrap(True)
        form.addRow(self.rect_hint)

        self.rect_spins: dict[str, SciDoubleSpinBox] = {}
        for attr, label in (("free_x", "X 위치:"), ("free_y", "Y 위치:"),
                            ("free_w", "너비:"), ("free_h", "높이:")):
            spin = SciDoubleSpinBox()
            spin.setRange(0.0, 1.0)
            spin.setSingleStep(0.02)
            spin.valueChanged.connect(
                lambda v, a=attr: self._apply(lambda p: setattr(p, a, v), key=f"rect.{a}")
            )
            self.rect_spins[attr] = spin
            form.addRow(label, spin)
        return group

    # ------------------------------------------------------------ handlers
    def _browse_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("패널 이미지 선택"), "", IMAGE_FILTER)
        if not path:
            return
        self._apply(lambda p: setattr(p, "image_path", path))
        self.image_path_edit.setText(path)
        self.image_path_edit.setToolTip(path)

    def _clear_image(self) -> None:
        if not self.image_path_edit.text():
            return
        self._apply(lambda p: setattr(p, "image_path", ""))
        self.image_path_edit.clear()
        self.image_path_edit.setToolTip("")

    def _on_fit_changed(self, idx: int) -> None:
        mode = self.fit_combo.itemData(idx)
        self._apply(lambda p: setattr(p, "image_fit", mode))
        self.zoom_spin.setEnabled(mode == "manual")

    # ------------------------------------------------------------ apply/reload
    def _apply(self, mutate, key: str | None = None) -> None:
        if self._loading:
            return
        self.main.push_undo(None if key is None else f"panel{self.main.current_panel_index}:{key}")
        mutate(self.main.current_panel_style())
        self.main.render()

    def _reload(self) -> None:
        self._loading = True
        try:
            idx = min(self.main.current_panel_index, len(self.main.figure_style.panels) - 1)
            self.context_label.setText(tr("편집 대상: Panel {}  (패널 전환은 상단 툴바에서)").format(idx + 1))
            panel = self.main.current_panel_style()

            self.projection_combo.setCurrentIndex(
                max(0, self.projection_combo.findData(panel.projection))
            )
            self.polar_deg_check.setChecked(panel.polar_degrees)
            self.polar_deg_check.setEnabled(panel.projection == "polar")
            self.rlabel_combo.setCurrentIndex(
                max(0, self.rlabel_combo.findData(panel.polar_rlabel_mode))
            )
            self.rlabel_combo.setEnabled(panel.projection == "polar")
            self.rlabel_pad_spin.setValue(panel.polar_rlabel_pad)
            self.rlabel_pad_spin.setEnabled(panel.projection == "polar")
            self.theta_step_spin.setValue(panel.polar_theta_step)
            self.theta_step_spin.setEnabled(panel.projection == "polar")
            self.view_elev_spin.setValue(panel.view_elev)
            self.view_azim_spin.setValue(panel.view_azim)
            self.view_elev_spin.setEnabled(panel.projection == "3d")
            self.view_azim_spin.setEnabled(panel.projection == "3d")

            self.label_edit.setText(panel.panel_label)
            self.label_pos_combo.setCurrentIndex(
                max(0, self.label_pos_combo.findData(panel.panel_label_pos))
            )
            self.label_size_spin.setValue(panel.panel_label_size)
            self.label_bold_check.setChecked(panel.panel_label_bold)
            self.label_dx_spin.setValue(panel.panel_label_dx)
            self.label_dy_spin.setValue(panel.panel_label_dy)

            self.image_path_edit.setText(panel.image_path)
            self.image_path_edit.setToolTip(panel.image_path)
            self.fit_combo.setCurrentIndex(max(0, self.fit_combo.findData(panel.image_fit)))
            self.zoom_spin.setValue(panel.image_zoom)
            self.zoom_spin.setEnabled(panel.image_fit == "manual")

            free_mode = self.main.figure_style.layout_mode == "free"
            for attr, spin in self.rect_spins.items():
                spin.setValue(getattr(panel, attr))
                spin.setEnabled(free_mode)
        finally:
            self._loading = False


def _double_spin(minimum: float, maximum: float, step: float) -> QDoubleSpinBox:
    spin = QDoubleSpinBox()
    spin.setRange(minimum, maximum)
    spin.setSingleStep(step)
    spin.setKeyboardTracking(False)
    return spin
