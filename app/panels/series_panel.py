from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QTabWidget,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app.i18n import tr
from app.models import COLORMAPS, LINE_CONNECTS, LINE_STYLES, MARKER_SHAPES, PLOT_TYPES

PLOT_TYPE_LABELS = {
    "scatter": "scatter (점만)",
    "line": "line (선만)",
    "scatter_line": "scatter_line (점+선)",
    "bar": "bar (막대)",
    "heatmap": "heatmap (2D 매핑 — Z열 필요)",
    "surface": "surface (3D 표면 — 3D 패널 + Z열)",
}

LINE_CONNECT_LABELS = {
    "straight": "직선 (기본)",
    "spline": "스플라인 — 부드럽게, 모든 점 통과",
    "bspline": "B-스플라인 — 가장 부드럽게, 점 근사",
    "steps_h": "계단 (가로 → 세로)",
    "steps_v": "계단 (세로 → 가로)",
    "steps_mid": "계단 (점 중간에서 꺾임)",
}

MATHTEXT_HINT = "수식 문법 사용 가능: 위첨자 $x^2$, 아래첨자 $R_{xy}$, 그리스문자 $\\mu$, $\\Omega$ 등"


class SeriesStylePanel(QScrollArea):
    """Everything about the currently-selected series: which plot type,
    marker/line look, which Y axis / subplot panel it belongs to, error
    bars, and its optional linear fit."""

    def __init__(self, main_window) -> None:
        super().__init__()
        self.main = main_window
        self.setWidgetResizable(True)
        self._loading = False

        content = QWidget()
        self.setWidget(content)
        layout = QVBoxLayout(content)
        layout.setAlignment(Qt.AlignTop)

        self.empty_label = QLabel("좌측 '추가된 시리즈' 목록에서 시리즈를 선택하세요.")
        layout.addWidget(self.empty_label)

        self.body = QWidget()
        layout.addWidget(self.body)
        self._build_body()

        self.main.series_selected.connect(self._load_series)
        # Also refresh when state changes wholesale (undo/redo, grid resize)
        # while a series stays selected — keeps panel_spin max etc. current.
        self.main.state_changed.connect(self._refresh_from_state)
        self._set_body_visible(False)

    def _refresh_from_state(self) -> None:
        self._load_series(self.main.selected_series())

    def _set_body_visible(self, visible: bool) -> None:
        self.body.setVisible(visible)
        self.empty_label.setVisible(not visible)

    # ------------------------------------------------------------ layout
    def _add_page(self, title: str, *groups) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setAlignment(Qt.AlignTop)
        for g in groups:
            lay.addWidget(g)
        self.sub_tabs.addTab(page, title)

    def reveal(self, widget) -> None:
        """Switch to the sub-tab containing `widget`, then scroll to it."""
        for i in range(self.sub_tabs.count()):
            if self.sub_tabs.widget(i).isAncestorOf(widget):
                self.sub_tabs.setCurrentIndex(i)
                break
        self.ensureWidgetVisible(widget)

    def _build_body(self) -> None:
        outer = QVBoxLayout(self.body)

        self.header_label = QLabel("")
        self.header_label.setStyleSheet("font-weight: bold;")
        self.header_label.setWordWrap(True)
        outer.addWidget(self.header_label)

        self.sub_tabs = QTabWidget()
        outer.addWidget(self.sub_tabs)

        basic_group = QGroupBox("기본")
        basic_form = QFormLayout(basic_group)
        self.label_edit = QLineEdit()
        self.label_edit.editingFinished.connect(self._apply_label)
        basic_form.addRow("범례 라벨:", self.label_edit)
        hint = QLabel(MATHTEXT_HINT)
        hint.setStyleSheet("color: #888; font-size: 11px;")
        hint.setWordWrap(True)
        basic_form.addRow(hint)

        self.visible_check = QCheckBox("표시")
        self.visible_check.toggled.connect(lambda v: self._apply(lambda s: setattr(s.style, "visible", v)))
        basic_form.addRow(self.visible_check)

        self.color_btn = QPushButton()
        self.color_btn.clicked.connect(self._pick_color)
        basic_form.addRow("색상:", self.color_btn)

        self.plot_type_combo = QComboBox()
        for key in PLOT_TYPES:
            self.plot_type_combo.addItem(PLOT_TYPE_LABELS.get(key, key), key)
        self.plot_type_combo.currentIndexChanged.connect(
            lambda idx: self._apply(lambda s: setattr(s.style, "plot_type", self.plot_type_combo.itemData(idx)))
        )
        basic_form.addRow("종류:", self.plot_type_combo)

        map_group = QGroupBox("매핑 / 3D (heatmap · surface · 3D 선/점)")
        map_form = QFormLayout(map_group)
        map_hint = QLabel(
            "heatmap은 일반 패널에서 (X, Y, Z열)로 2D 컬러맵을 그립니다. "
            "surface·3D 선/점은 패널 종류를 '3d'로 바꾼 뒤 사용하세요 (패널+ 탭). "
            "정규 격자 데이터가 아니어도 자동 삼각분할로 그려집니다."
        )
        map_hint.setStyleSheet("color: #888; font-size: 11px;")
        map_hint.setWordWrap(True)
        map_form.addRow(map_hint)

        self.z_info_label = QLabel("사용 중인 Z 열: 없음")
        self.z_info_label.setToolTip("Z 열 지정은 왼쪽 데이터 패널의 역할 테이블에서 합니다")
        map_form.addRow(self.z_info_label)

        self.colormap_combo = QComboBox()
        self.colormap_combo.addItems(list(COLORMAPS))
        self.colormap_combo.currentTextChanged.connect(
            lambda v: self._apply(lambda s: setattr(s.style, "colormap", v))
        )
        map_form.addRow("컬러맵:", self.colormap_combo)

        self.cmap_range_check = QCheckBox("컬러 범위 수동 (min/max)")
        self.cmap_range_check.setToolTip("해제하면 데이터 최소~최대로 자동")
        self.cmap_range_check.toggled.connect(self._apply_cmap_range)
        map_form.addRow(self.cmap_range_check)

        from app.widgets import SciDoubleSpinBox
        self.cmap_vmin_spin = SciDoubleSpinBox()
        self.cmap_vmin_spin.setRange(-1e12, 1e12)
        self.cmap_vmin_spin.valueChanged.connect(self._apply_cmap_range_value)
        map_form.addRow("컬러 min:", self.cmap_vmin_spin)

        self.cmap_vmax_spin = SciDoubleSpinBox()
        self.cmap_vmax_spin.setRange(-1e12, 1e12)
        self.cmap_vmax_spin.valueChanged.connect(self._apply_cmap_range_value)
        map_form.addRow("컬러 max:", self.cmap_vmax_spin)

        self.colorbar_check = QCheckBox("컬러바 표시")
        self.colorbar_check.toggled.connect(
            lambda v: self._apply(lambda s: setattr(s.style, "show_colorbar", v))
        )
        map_form.addRow(self.colorbar_check)

        self.cbar_tick_size_spin = _double_spin(4, 40, 0.5)
        self.cbar_tick_size_spin.valueChanged.connect(
            lambda v: self._apply(lambda s: setattr(s.style, "colorbar_tick_size", v), key="cb.ts")
        )
        map_form.addRow("컬러바 숫자 크기:", self.cbar_tick_size_spin)

        self.cbar_label_size_spin = _double_spin(4, 40, 0.5)
        self.cbar_label_size_spin.valueChanged.connect(
            lambda v: self._apply(lambda s: setattr(s.style, "colorbar_label_size", v), key="cb.ls")
        )
        map_form.addRow("컬러바 라벨 크기:", self.cbar_label_size_spin)

        self.cbar_thickness_spin = _double_spin(0.005, 0.2, 0.005)
        self.cbar_thickness_spin.setDecimals(3)
        self.cbar_thickness_spin.setToolTip("컬러바 두께 (패널 크기 대비 비율)")
        self.cbar_thickness_spin.valueChanged.connect(
            lambda v: self._apply(lambda s: setattr(s.style, "colorbar_thickness", v), key="cb.th")
        )
        map_form.addRow("컬러바 두께:", self.cbar_thickness_spin)

        self.cbar_pad_spin = _double_spin(0.0, 0.5, 0.01)
        self.cbar_pad_spin.setDecimals(3)
        self.cbar_pad_spin.setToolTip("패널과 컬러바 사이 간격 — Z축 라벨과 겹치면 키우세요")
        self.cbar_pad_spin.valueChanged.connect(
            lambda v: self._apply(lambda s: setattr(s.style, "colorbar_pad", v), key="cb.pad")
        )
        map_form.addRow("컬러바 간격:", self.cbar_pad_spin)

        self.cbar_outline_spin = _double_spin(0.0, 5.0, 0.1)
        self.cbar_outline_spin.setToolTip("컬러바 테두리 박스 선 굵기 (0 = 없음)")
        self.cbar_outline_spin.valueChanged.connect(
            lambda v: self._apply(lambda s: setattr(s.style, "colorbar_outline_width", v), key="cb.ow")
        )
        map_form.addRow("컬러바 테두리 굵기:", self.cbar_outline_spin)

        self.cbar_tick_len_spin = _double_spin(0.0, 20.0, 0.5)
        self.cbar_tick_len_spin.valueChanged.connect(
            lambda v: self._apply(lambda s: setattr(s.style, "colorbar_tick_length", v), key="cb.tl")
        )
        map_form.addRow("컬러바 tick 길이:", self.cbar_tick_len_spin)

        self.cbar_tick_w_spin = _double_spin(0.1, 5.0, 0.1)
        self.cbar_tick_w_spin.valueChanged.connect(
            lambda v: self._apply(lambda s: setattr(s.style, "colorbar_tick_width", v), key="cb.tw")
        )
        map_form.addRow("컬러바 tick 굵기:", self.cbar_tick_w_spin)

        line_group = QGroupBox("선")
        line_form = QFormLayout(line_group)
        self.line_width_spin = _double_spin(0.1, 20, 0.1)
        self.line_width_spin.valueChanged.connect(
            lambda v: self._apply(lambda s: setattr(s.style, "line_width", v), key="style.line_width")
        )
        line_form.addRow("굵기:", self.line_width_spin)

        self.line_style_combo = QComboBox()
        self.line_style_combo.addItems(list(LINE_STYLES.keys()))
        self.line_style_combo.currentTextChanged.connect(
            lambda v: self._apply(lambda s: setattr(s.style, "line_style", v))
        )
        line_form.addRow("스타일:", self.line_style_combo)

        self.line_connect_combo = QComboBox()
        for key in LINE_CONNECTS:
            self.line_connect_combo.addItem(LINE_CONNECT_LABELS[key], key)
        self.line_connect_combo.setToolTip(
            "점 사이를 잇는 방식 (Origin의 Connect 옵션). 스플라인은 데이터 점을 모두 지나고, "
            "B-스플라인은 더 매끄러운 대신 점을 스쳐 지나갑니다. 히스테리시스 루프에도 안전합니다."
        )
        self.line_connect_combo.currentIndexChanged.connect(
            lambda idx: self._apply(lambda s: setattr(s.style, "line_connect", self.line_connect_combo.itemData(idx)))
        )
        line_form.addRow("연결 방식:", self.line_connect_combo)

        self.fill_under_check = QCheckBox("선 아래 채우기 (커브~기준선 음영)")
        self.fill_under_check.setToolTip("기준선은 y=0 (오프셋 스택 시 각 곡선의 오프셋 기준)")
        self.fill_under_check.toggled.connect(
            lambda v: self._apply(lambda s: setattr(s.style, "fill_under", v))
        )
        line_form.addRow(self.fill_under_check)

        self.fill_alpha_spin = _double_spin(0.05, 1.0, 0.05)
        self.fill_alpha_spin.valueChanged.connect(
            lambda v: self._apply(lambda s: setattr(s.style, "fill_alpha", v), key="style.fill_alpha")
        )
        line_form.addRow("채우기 불투명도:", self.fill_alpha_spin)

        marker_group = QGroupBox("심볼")
        marker_form = QFormLayout(marker_group)
        self.marker_shape_combo = QComboBox()
        self.marker_shape_combo.addItems(list(MARKER_SHAPES.keys()))
        self.marker_shape_combo.currentTextChanged.connect(
            lambda v: self._apply(lambda s: setattr(s.style, "marker_shape", v))
        )
        marker_form.addRow("모양:", self.marker_shape_combo)

        self.marker_size_spin = _double_spin(0.5, 40, 0.5)
        self.marker_size_spin.valueChanged.connect(
            lambda v: self._apply(lambda s: setattr(s.style, "marker_size", v), key="style.marker_size")
        )
        marker_form.addRow("크기:", self.marker_size_spin)

        self.marker_open_check = QCheckBox("Open (테두리만, 채우기 별도 지정)")
        self.marker_open_check.toggled.connect(self._on_marker_open_toggled)
        marker_form.addRow(self.marker_open_check)

        self.marker_fill_btn = QPushButton()
        self.marker_fill_btn.clicked.connect(self._pick_fill_color)
        marker_form.addRow("채우기 색상:", self.marker_fill_btn)

        self.marker_transparent_check = QCheckBox("투명하게 (배경 비침)")
        self.marker_transparent_check.toggled.connect(self._on_marker_transparent_toggled)
        marker_form.addRow(self.marker_transparent_check)

        self.marker_edge_spin = _double_spin(0.1, 10, 0.1)
        self.marker_edge_spin.valueChanged.connect(
            lambda v: self._apply(lambda s: setattr(s.style, "marker_edge_width", v), key="style.marker_edge")
        )
        marker_form.addRow("테두리 굵기:", self.marker_edge_spin)

        bar_group = QGroupBox("막대 (Bar) — 종류를 'bar'로 선택 시 적용")
        bar_form = QFormLayout(bar_group)
        bar_hint = QLabel(
            "같은 패널의 bar 시리즈들은 x 위치별로 자동으로 나란히(그룹) 배치됩니다 — "
            "다른 파일에서 온 시리즈도 x 값/카테고리 이름 기준으로 정렬됩니다."
        )
        bar_hint.setStyleSheet("color: #888; font-size: 11px;")
        bar_hint.setWordWrap(True)
        bar_form.addRow(bar_hint)

        self.bar_width_spin = _double_spin(0.05, 1.0, 0.05)
        self.bar_width_spin.setToolTip("자기 슬롯 안에서 막대가 차지하는 비율 (1.0 = 꽉 채움)")
        self.bar_width_spin.valueChanged.connect(
            lambda v: self._apply(lambda s: setattr(s.style, "bar_width", v), key="style.bar_width")
        )
        bar_form.addRow("막대 폭 비율:", self.bar_width_spin)

        self.bar_alpha_spin = _double_spin(0.05, 1.0, 0.05)
        self.bar_alpha_spin.setToolTip("불투명도 (1.0 = 불투명)")
        self.bar_alpha_spin.valueChanged.connect(
            lambda v: self._apply(lambda s: setattr(s.style, "bar_alpha", v), key="style.bar_alpha")
        )
        bar_form.addRow("불투명도:", self.bar_alpha_spin)

        self.bar_edge_width_spin = _double_spin(0.0, 10, 0.1)
        self.bar_edge_width_spin.setToolTip("0이면 테두리 없음")
        self.bar_edge_width_spin.valueChanged.connect(
            lambda v: self._apply(lambda s: setattr(s.style, "bar_edge_width", v), key="style.bar_edge_width")
        )
        bar_form.addRow("테두리 굵기:", self.bar_edge_width_spin)

        self.bar_edge_color_btn = QPushButton()
        self.bar_edge_color_btn.clicked.connect(self._pick_bar_edge_color)
        bar_form.addRow("테두리 색상:", self.bar_edge_color_btn)

        axis_group = QGroupBox("축 / 패널 배치")
        axis_form = QFormLayout(axis_group)
        self.primary_radio = QRadioButton("Primary Y (왼쪽)")
        self.secondary_radio = QRadioButton("Secondary Y (오른쪽, Double-Y)")
        self.primary_radio.toggled.connect(lambda v: v and self._apply(lambda s: setattr(s, "y_axis", 0), refresh_list=True))
        self.secondary_radio.toggled.connect(lambda v: v and self._apply(lambda s: setattr(s, "y_axis", 1), refresh_list=True))
        axis_form.addRow(self.primary_radio)
        axis_form.addRow(self.secondary_radio)

        self.panel_spin = QSpinBox()
        self.panel_spin.setMinimum(1)
        self.panel_spin.valueChanged.connect(
            lambda v: self._apply(lambda s: setattr(s, "panel", v - 1), refresh_list=True)
        )
        axis_form.addRow("서브플롯 패널:", self.panel_spin)

        self.y_offset_spin = _double_spin(-1e12, 1e12, 0.1)
        self.y_offset_spin.setDecimals(6)
        self.y_offset_spin.setToolTip(
            "이 시리즈의 모든 y 값에 더해지는 오프셋 (XRD처럼 곡선을 위로 띄울 때). "
            "패널 단위 자동 스택은 '축·박스' 탭의 오프셋 스택 참조."
        )
        self.y_offset_spin.valueChanged.connect(
            lambda v: self._apply(lambda s: setattr(s, "y_offset", v), key="y_offset")
        )
        axis_form.addRow("Y 오프셋:", self.y_offset_spin)

        error_group = QGroupBox("오차 막대 표시 스타일")
        error_form = QFormLayout(error_group)
        error_hint = QLabel(
            "오차 열 지정은 왼쪽 데이터 패널의 역할 테이블(X 오차 / Y 오차)에서 합니다. "
            "열이 지정되면 자동으로 표시됩니다."
        )
        error_hint.setStyleSheet("color: #888; font-size: 11px;")
        error_hint.setWordWrap(True)
        error_form.addRow(error_hint)

        self.error_info_label = QLabel("사용 중인 오차 열: 없음")
        error_form.addRow(self.error_info_label)

        clear_err_btn = QPushButton("이 시리즈의 오차 열 해제")
        clear_err_btn.clicked.connect(self._clear_error_cols)
        error_form.addRow(clear_err_btn)

        self.error_cap_spin = _double_spin(0, 20, 0.5)
        self.error_cap_spin.valueChanged.connect(
            lambda v: self._apply(lambda s: setattr(s.error_bar, "cap_size", v), key="eb.cap")
        )
        error_form.addRow("캡 크기:", self.error_cap_spin)

        self.error_width_spin = _double_spin(0.1, 20, 0.1)
        self.error_width_spin.valueChanged.connect(
            lambda v: self._apply(lambda s: setattr(s.error_bar, "line_width", v), key="eb.lw")
        )
        error_form.addRow("선 굵기:", self.error_width_spin)

        self.error_every_spin = QSpinBox()
        self.error_every_spin.setRange(1, 1000)
        self.error_every_spin.setKeyboardTracking(False)
        self.error_every_spin.setToolTip("데이터가 빽빽할 때 N개마다 하나씩만 오차막대 표시")
        self.error_every_spin.valueChanged.connect(
            lambda v: self._apply(lambda s: setattr(s.error_bar, "every", v), key="eb.every")
        )
        error_form.addRow("N개마다 표시:", self.error_every_spin)

        self.error_same_color_check = QCheckBox("시리즈 색상과 동일")
        self.error_same_color_check.toggled.connect(self._on_error_same_color_toggled)
        error_form.addRow(self.error_same_color_check)

        self.error_color_btn = QPushButton()
        self.error_color_btn.clicked.connect(self._pick_error_color)
        error_form.addRow("오차막대 색상:", self.error_color_btn)

        fit_group = QGroupBox("Linear Fit")
        fit_form = QFormLayout(fit_group)
        self.fit_enabled_check = QCheckBox("활성화")
        self.fit_enabled_check.toggled.connect(lambda v: self._apply(lambda s: setattr(s.fit, "enabled", v)))
        fit_form.addRow(self.fit_enabled_check)

        self.fit_mode_combo = QComboBox()
        self.fit_mode_combo.addItems(["ax+b", "ax"])
        self.fit_mode_combo.currentTextChanged.connect(
            lambda v: self._apply(lambda s: setattr(s.fit, "mode", v))
        )
        fit_form.addRow("모드:", self.fit_mode_combo)

        self.fit_eq_check = QCheckBox("그래프에 수식/R² 표시")
        self.fit_eq_check.toggled.connect(self._on_fit_eq_toggled)
        fit_form.addRow(self.fit_eq_check)

        self.fit_eq_x_spin = _double_spin(0.0, 1.0, 0.02)
        self.fit_eq_x_spin.setToolTip("수식 텍스트의 가로 위치 (axes 비율 0~1)")
        self.fit_eq_x_spin.valueChanged.connect(
            lambda v: self._apply(lambda s: setattr(s.fit, "equation_x", v), key="fit.eq_x")
        )
        fit_form.addRow("수식 위치 X:", self.fit_eq_x_spin)

        self.fit_eq_y_spin = _double_spin(0.0, 1.0, 0.02)
        self.fit_eq_y_spin.setToolTip("수식 텍스트의 세로 위치 (axes 비율 0~1)")
        self.fit_eq_y_spin.valueChanged.connect(
            lambda v: self._apply(lambda s: setattr(s.fit, "equation_y", v), key="fit.eq_y")
        )
        fit_form.addRow("수식 위치 Y:", self.fit_eq_y_spin)

        self.fit_extend_zero_check = QCheckBox("x=0부터 데이터 시작점까지 Short Dash로 연장")
        self.fit_extend_zero_check.toggled.connect(
            lambda v: self._apply(lambda s: setattr(s.fit, "extend_to_zero", v))
        )
        fit_form.addRow(self.fit_extend_zero_check)

        self.fit_extra_min_check = QCheckBox("왼쪽 외삽:")
        self.fit_extra_min_spin = _double_spin(-1e9, 1e9, 0.1)
        self.fit_extra_min_check.toggled.connect(self._apply_extrapolate_min)
        self.fit_extra_min_spin.valueChanged.connect(self._apply_extrapolate_min_value)
        fit_form.addRow(self.fit_extra_min_check, self.fit_extra_min_spin)

        self.fit_extra_max_check = QCheckBox("오른쪽 외삽:")
        self.fit_extra_max_spin = _double_spin(-1e9, 1e9, 0.1)
        self.fit_extra_max_check.toggled.connect(self._apply_extrapolate_max)
        self.fit_extra_max_spin.valueChanged.connect(self._apply_extrapolate_max_value)
        fit_form.addRow(self.fit_extra_max_check, self.fit_extra_max_spin)

        self.fit_line_width_spin = _double_spin(0.1, 20, 0.1)
        self.fit_line_width_spin.valueChanged.connect(
            lambda v: self._apply(lambda s: setattr(s.fit, "line_width", v), key="fit.lw")
        )
        fit_form.addRow("Fit 선 굵기:", self.fit_line_width_spin)
        self._add_page("기본", basic_group, axis_group)
        self._add_page("선·심볼", line_group, marker_group)
        self._add_page("막대", bar_group)
        self._add_page("오차", error_group)
        self._add_page("매핑·3D", map_group)
        self._add_page("Fit", fit_group)

    # ------------------------------------------------------------ apply helpers
    def _apply(self, mutate, key: str | None = None, refresh_list: bool = False) -> None:
        if self._loading:
            return
        series = self.main.selected_series()
        if series is None:
            return
        self.main.push_undo(None if key is None else f"{series.id}:{key}")
        mutate(series)
        if refresh_list:
            # Left-hand series list shows label/color/panel — keep it current.
            self.main.state_changed.emit()
        self.main.render()

    def _apply_label(self) -> None:
        self._apply(lambda s: setattr(s, "label", self.label_edit.text()), refresh_list=True)

    def _apply_cmap_range(self, checked: bool) -> None:
        vmin = self.cmap_vmin_spin.value() if checked else None
        vmax = self.cmap_vmax_spin.value() if checked else None

        def set_range(s):
            s.style.cmap_vmin = vmin
            s.style.cmap_vmax = vmax

        self._apply(set_range)
        self.cmap_vmin_spin.setEnabled(checked)
        self.cmap_vmax_spin.setEnabled(checked)

    def _apply_cmap_range_value(self, _v) -> None:
        if self.cmap_range_check.isChecked():
            vmin, vmax = self.cmap_vmin_spin.value(), self.cmap_vmax_spin.value()

            def set_range(s):
                s.style.cmap_vmin = vmin
                s.style.cmap_vmax = vmax

            self._apply(set_range, key="cmap.range")

    def _clear_error_cols(self) -> None:
        def clear(s):
            s.error_bar.x_err_col = None
            s.error_bar.y_err_col = None
            s.error_bar.enabled = False

        self._apply(clear)
        self.error_info_label.setText(tr("사용 중인 오차 열: 없음"))

    def _error_info_text(self, eb) -> str:
        parts = []
        if eb.x_err_col is not None:
            parts.append(tr("X 오차 = {}번 열").format(eb.x_err_col + 1))
        if eb.y_err_col is not None:
            parts.append(tr("Y 오차 = {}번 열").format(eb.y_err_col + 1))
        return tr("사용 중인 오차 열: ") + (", ".join(parts) if parts else tr("없음"))

    def _on_error_same_color_toggled(self, checked: bool) -> None:
        self._apply(lambda s: setattr(s.error_bar, "color", None if checked else s.style.color))
        self.error_color_btn.setEnabled(not checked)

    def _pick_error_color(self) -> None:
        series = self.main.selected_series()
        if series is None:
            return
        initial = QColor(series.error_bar.color or series.style.color)
        color = QColorDialog.getColor(initial, self, tr("오차막대 색상 선택"))
        if not color.isValid():
            return
        hex_color = color.name()
        self._apply(lambda s: setattr(s.error_bar, "color", hex_color))
        self.error_color_btn.setStyleSheet(f"background-color: {hex_color};")

    def _on_fit_eq_toggled(self, checked: bool) -> None:
        self._apply(lambda s: setattr(s.fit, "show_equation", checked))
        self.fit_eq_x_spin.setEnabled(checked)
        self.fit_eq_y_spin.setEnabled(checked)

    def _apply_extrapolate_min(self, checked: bool) -> None:
        self._apply(lambda s: setattr(s.fit, "extrapolate_min", self.fit_extra_min_spin.value() if checked else None))

    def _apply_extrapolate_min_value(self, value: float) -> None:
        if self.fit_extra_min_check.isChecked():
            self._apply(lambda s: setattr(s.fit, "extrapolate_min", value), key="fit.extra_min")

    def _apply_extrapolate_max(self, checked: bool) -> None:
        self._apply(lambda s: setattr(s.fit, "extrapolate_max", self.fit_extra_max_spin.value() if checked else None))

    def _apply_extrapolate_max_value(self, value: float) -> None:
        if self.fit_extra_max_check.isChecked():
            self._apply(lambda s: setattr(s.fit, "extrapolate_max", value), key="fit.extra_max")

    def _on_marker_open_toggled(self, checked: bool) -> None:
        self._apply(lambda s: setattr(s.style, "marker_open", checked))
        self.marker_fill_btn.setEnabled(checked and not self.marker_transparent_check.isChecked())
        self.marker_transparent_check.setEnabled(checked)

    def _on_marker_transparent_toggled(self, checked: bool) -> None:
        series = self.main.selected_series()
        if checked:
            self._apply(lambda s: setattr(s.style, "marker_fill_color", None))
        else:
            fallback = (series.style.marker_fill_color if series else None) or "#ffffff"
            self._apply(lambda s: setattr(s.style, "marker_fill_color", fallback))
        self.marker_fill_btn.setEnabled(not checked and self.marker_open_check.isChecked())

    def _pick_bar_edge_color(self) -> None:
        series = self.main.selected_series()
        if series is None:
            return
        color = QColorDialog.getColor(QColor(series.style.bar_edge_color), self, tr("막대 테두리 색상 선택"))
        if not color.isValid():
            return
        hex_color = color.name()
        self._apply(lambda s: setattr(s.style, "bar_edge_color", hex_color))
        self.bar_edge_color_btn.setStyleSheet(f"background-color: {hex_color};")

    def _pick_fill_color(self) -> None:
        series = self.main.selected_series()
        if series is None:
            return
        initial = QColor(series.style.marker_fill_color or "#ffffff")
        color = QColorDialog.getColor(initial, self, tr("채우기 색상 선택"))
        if not color.isValid():
            return
        hex_color = color.name()
        self._apply(lambda s: setattr(s.style, "marker_fill_color", hex_color))
        self.marker_fill_btn.setStyleSheet(f"background-color: {hex_color};")

    def _pick_color(self) -> None:
        series = self.main.selected_series()
        if series is None:
            return
        color = QColorDialog.getColor(QColor(series.style.color), self, tr("색상 선택"))
        if not color.isValid():
            return
        hex_color = color.name()
        self._apply(lambda s: setattr(s.style, "color", hex_color), refresh_list=True)
        self.color_btn.setStyleSheet(f"background-color: {hex_color};")

    # ------------------------------------------------------------ load
    def _load_series(self, series) -> None:
        if series is None:
            self._set_body_visible(False)
            return
        self._set_body_visible(True)
        self._loading = True
        try:
            self.header_label.setText(
                tr("편집 중: {}  ({})").format(series.label or series.id, os.path.basename(series.source_file))
            )
            self.label_edit.setText(series.label)
            self.visible_check.setChecked(series.style.visible)
            self.color_btn.setStyleSheet(f"background-color: {series.style.color};")
            self.plot_type_combo.setCurrentIndex(
                max(0, self.plot_type_combo.findData(series.style.plot_type))
            )
            self.z_info_label.setText(
                tr("사용 중인 Z 열: ")
                + (tr("{}번 열").format(series.z_col + 1) if series.z_col is not None
                   else tr("없음 (왼쪽 데이터 패널에서 Z 역할 지정)"))
            )
            self.colormap_combo.setCurrentText(series.style.colormap)
            has_range = series.style.cmap_vmin is not None and series.style.cmap_vmax is not None
            self.cmap_range_check.setChecked(has_range)
            self.cmap_vmin_spin.setValue(series.style.cmap_vmin if has_range else 0.0)
            self.cmap_vmax_spin.setValue(series.style.cmap_vmax if has_range else 1.0)
            self.cmap_vmin_spin.setEnabled(has_range)
            self.cmap_vmax_spin.setEnabled(has_range)
            self.colorbar_check.setChecked(series.style.show_colorbar)
            self.cbar_tick_size_spin.setValue(series.style.colorbar_tick_size)
            self.cbar_label_size_spin.setValue(series.style.colorbar_label_size)
            self.cbar_thickness_spin.setValue(series.style.colorbar_thickness)
            self.cbar_pad_spin.setValue(series.style.colorbar_pad)
            self.cbar_outline_spin.setValue(series.style.colorbar_outline_width)
            self.cbar_tick_len_spin.setValue(series.style.colorbar_tick_length)
            self.cbar_tick_w_spin.setValue(series.style.colorbar_tick_width)
            self.fill_under_check.setChecked(series.style.fill_under)
            self.fill_alpha_spin.setValue(series.style.fill_alpha)
            self.line_width_spin.setValue(series.style.line_width)
            self.line_style_combo.setCurrentText(series.style.line_style)
            self.line_connect_combo.setCurrentIndex(
                max(0, self.line_connect_combo.findData(series.style.line_connect))
            )
            self.marker_shape_combo.setCurrentText(series.style.marker_shape)
            self.marker_size_spin.setValue(series.style.marker_size)
            self.marker_open_check.setChecked(series.style.marker_open)
            fill_color = series.style.marker_fill_color
            self.marker_transparent_check.setChecked(fill_color is None)
            self.marker_fill_btn.setStyleSheet(f"background-color: {fill_color or '#ffffff'};")
            self.marker_fill_btn.setEnabled(series.style.marker_open and fill_color is not None)
            self.marker_transparent_check.setEnabled(series.style.marker_open)
            self.marker_edge_spin.setValue(series.style.marker_edge_width)
            self.bar_width_spin.setValue(series.style.bar_width)
            self.bar_alpha_spin.setValue(series.style.bar_alpha)
            self.bar_edge_width_spin.setValue(series.style.bar_edge_width)
            self.bar_edge_color_btn.setStyleSheet(f"background-color: {series.style.bar_edge_color};")
            self.primary_radio.setChecked(series.y_axis == 0)
            self.secondary_radio.setChecked(series.y_axis == 1)
            self.panel_spin.setMaximum(max(len(self.main.figure_style.panels), 1))
            self.panel_spin.setValue(series.panel + 1)
            self.y_offset_spin.setValue(series.y_offset)

            eb = series.error_bar
            self.error_info_label.setText(self._error_info_text(eb))
            self.error_cap_spin.setValue(eb.cap_size)
            self.error_width_spin.setValue(eb.line_width)
            self.error_every_spin.setValue(eb.every)
            self.error_same_color_check.setChecked(eb.color is None)
            self.error_color_btn.setStyleSheet(f"background-color: {eb.color or series.style.color};")
            self.error_color_btn.setEnabled(eb.color is not None)

            self.fit_enabled_check.setChecked(series.fit.enabled)
            self.fit_mode_combo.setCurrentText(series.fit.mode)
            self.fit_eq_check.setChecked(series.fit.show_equation)
            self.fit_eq_x_spin.setValue(series.fit.equation_x)
            self.fit_eq_y_spin.setValue(series.fit.equation_y)
            self.fit_eq_x_spin.setEnabled(series.fit.show_equation)
            self.fit_eq_y_spin.setEnabled(series.fit.show_equation)
            self.fit_extend_zero_check.setChecked(series.fit.extend_to_zero)
            self.fit_extra_min_check.setChecked(series.fit.extrapolate_min is not None)
            self.fit_extra_min_spin.setValue(series.fit.extrapolate_min or 0.0)
            self.fit_extra_max_check.setChecked(series.fit.extrapolate_max is not None)
            self.fit_extra_max_spin.setValue(series.fit.extrapolate_max or 0.0)
            self.fit_line_width_spin.setValue(series.fit.line_width)
        finally:
            self._loading = False


def _double_spin(minimum: float, maximum: float, step: float) -> QDoubleSpinBox:
    spin = QDoubleSpinBox()
    spin.setRange(minimum, maximum)
    spin.setSingleStep(step)
    spin.setKeyboardTracking(False)
    return spin
