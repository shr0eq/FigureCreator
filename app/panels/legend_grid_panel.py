from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app.i18n import tr
from app.models import LEGEND_LOCATIONS, LINE_STYLES


class LegendGridPanel(QScrollArea):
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

        layout.addWidget(self._build_legend_group())
        layout.addWidget(self._build_grid_group())

        self.main.state_changed.connect(self._reload)

    def _build_legend_group(self) -> QGroupBox:
        group = QGroupBox("범례 (Legend)")
        form = QFormLayout(group)

        self.legend_show_check = QCheckBox("표시")
        self.legend_show_check.toggled.connect(lambda v: self._apply(lambda p: setattr(p.legend, "show", v)))
        form.addRow(self.legend_show_check)

        self.legend_loc_combo = QComboBox()
        self.legend_loc_combo.addItems(list(LEGEND_LOCATIONS))
        self.legend_loc_combo.currentTextChanged.connect(
            lambda v: self._apply(lambda p: setattr(p.legend, "loc", v))
        )
        form.addRow("위치:", self.legend_loc_combo)

        self.legend_font_spin = _double_spin(4, 60, 0.5)
        self.legend_font_spin.valueChanged.connect(
            lambda v: self._apply(lambda p: setattr(p.legend, "font_size", v), key="legend.font")
        )
        form.addRow("글자크기:", self.legend_font_spin)

        self.legend_ncol_spin = QSpinBox()
        self.legend_ncol_spin.setRange(1, 10)
        self.legend_ncol_spin.valueChanged.connect(
            lambda v: self._apply(lambda p: setattr(p.legend, "ncol", v), key="legend.ncol")
        )
        form.addRow("열 개수:", self.legend_ncol_spin)

        self.legend_frame_check = QCheckBox("테두리 표시")
        self.legend_frame_check.toggled.connect(
            lambda v: self._apply(lambda p: setattr(p.legend, "frame_on", v))
        )
        form.addRow(self.legend_frame_check)

        self.legend_custom_pos_check = QCheckBox("직접 위치 지정 (axes 비율 0~1)")
        self.legend_x_spin = _double_spin(-0.5, 1.5, 0.01)
        self.legend_y_spin = _double_spin(-0.5, 1.5, 0.01)

        def apply_position():
            self._apply(
                lambda p: self._set_legend_position(
                    p.legend, self.legend_custom_pos_check.isChecked(),
                    self.legend_x_spin.value(), self.legend_y_spin.value(),
                ),
                key="legend.pos",
            )

        def on_custom_toggled(checked: bool) -> None:
            # First activation: seed a sensible top-right start instead of
            # dropping the legend at (0, 0) in the bottom-left corner.
            if checked and self.legend_x_spin.value() == 0.0 and self.legend_y_spin.value() == 0.0:
                for spin, value in ((self.legend_x_spin, 0.85), (self.legend_y_spin, 0.9)):
                    spin.blockSignals(True)
                    spin.setValue(value)
                    spin.blockSignals(False)
            apply_position()

        self.legend_custom_pos_check.toggled.connect(on_custom_toggled)
        self.legend_x_spin.valueChanged.connect(lambda _: apply_position())
        self.legend_y_spin.valueChanged.connect(lambda _: apply_position())
        form.addRow(self.legend_custom_pos_check)
        pos_row = QHBoxLayout()
        pos_row.addWidget(QLabel("x"))
        pos_row.addWidget(self.legend_x_spin)
        pos_row.addWidget(QLabel("y"))
        pos_row.addWidget(self.legend_y_spin)
        form.addRow(pos_row)
        return group

    @staticmethod
    def _set_legend_position(legend_style, custom: bool, x: float, y: float) -> None:
        legend_style.bbox_x = x if custom else None
        legend_style.bbox_y = y if custom else None

    def _build_grid_group(self) -> QGroupBox:
        group = QGroupBox("그리드 (Grid)")
        form = QFormLayout(group)

        self.grid_show_check = QCheckBox("표시")
        self.grid_show_check.toggled.connect(lambda v: self._apply(lambda p: setattr(p.grid, "show", v)))
        form.addRow(self.grid_show_check)

        self.grid_color_btn = QPushButton()
        self.grid_color_btn.clicked.connect(self._pick_grid_color)
        form.addRow("색상:", self.grid_color_btn)

        self.grid_width_spin = _double_spin(0.1, 10, 0.1)
        self.grid_width_spin.valueChanged.connect(
            lambda v: self._apply(lambda p: setattr(p.grid, "width", v), key="grid.width")
        )
        form.addRow("굵기:", self.grid_width_spin)

        self.grid_style_combo = QComboBox()
        self.grid_style_combo.addItems(list(LINE_STYLES.keys()))
        self.grid_style_combo.currentTextChanged.connect(
            lambda v: self._apply(lambda p: setattr(p.grid, "style", v))
        )
        form.addRow("스타일:", self.grid_style_combo)
        return group

    def _pick_grid_color(self) -> None:
        initial = QColor(self.main.current_panel_style().grid.color)
        color = QColorDialog.getColor(initial, self, tr("그리드 색상 선택"))
        if not color.isValid():
            return
        hex_color = color.name()
        self._apply(lambda p: setattr(p.grid, "color", hex_color))
        self.grid_color_btn.setStyleSheet(f"background-color: {hex_color};")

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
            self.legend_show_check.setChecked(panel.legend.show)
            self.legend_loc_combo.setCurrentText(panel.legend.loc)
            self.legend_font_spin.setValue(panel.legend.font_size)
            self.legend_ncol_spin.setValue(panel.legend.ncol)
            self.legend_frame_check.setChecked(panel.legend.frame_on)
            has_custom = panel.legend.bbox_x is not None
            self.legend_custom_pos_check.setChecked(has_custom)
            self.legend_x_spin.setValue(panel.legend.bbox_x or 0.0)
            self.legend_y_spin.setValue(panel.legend.bbox_y or 0.0)

            self.grid_show_check.setChecked(panel.grid.show)
            self.grid_color_btn.setStyleSheet(f"background-color: {panel.grid.color};")
            self.grid_width_spin.setValue(panel.grid.width)
            self.grid_style_combo.setCurrentText(panel.grid.style)
        finally:
            self._loading = False


def _double_spin(minimum: float, maximum: float, step: float) -> QDoubleSpinBox:
    spin = QDoubleSpinBox()
    spin.setRange(minimum, maximum)
    spin.setSingleStep(step)
    spin.setKeyboardTracking(False)
    return spin
