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
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.i18n import tr
from app.models import LINE_STYLES, Annotation, RefLine
from app.widgets import SciDoubleSpinBox

MATHTEXT_HINT = "수식 문법 사용 가능: 위첨자 $x^2$, 아래첨자 $R_{xy}$, 그리스문자 $\\mu$, $\\Omega$ 등"


class AnnotationPanel(QScrollArea):
    """Text / arrow annotations for the currently-edited subplot panel.
    Positions are in data coordinates, so an annotation stays pinned to
    the feature it's pointing at (e.g. a peak) even as styling changes."""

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

        list_group = QGroupBox("주석 목록")
        list_layout = QVBoxLayout(list_group)
        self.annotation_list = QListWidget()
        self.annotation_list.currentRowChanged.connect(self._on_annotation_selected)
        list_layout.addWidget(self.annotation_list)

        btn_row = QHBoxLayout()
        add_btn = QPushButton("추가")
        add_btn.clicked.connect(self._add_annotation)
        remove_btn = QPushButton("제거")
        remove_btn.clicked.connect(self._remove_annotation)
        btn_row.addWidget(add_btn)
        btn_row.addWidget(remove_btn)
        list_layout.addLayout(btn_row)
        _ann_widgets = [list_group]

        edit_group = QGroupBox("선택한 주석 편집")
        form = QFormLayout(edit_group)
        self.text_edit = QLineEdit()
        self.text_edit.editingFinished.connect(lambda: self._apply(lambda a: setattr(a, "text", self.text_edit.text())))
        form.addRow("텍스트:", self.text_edit)
        hint = QLabel(MATHTEXT_HINT)
        hint.setStyleSheet("color: #888; font-size: 11px;")
        hint.setWordWrap(True)
        form.addRow(hint)

        self.x_spin = _double_spin(-1e9, 1e9, 0.1)
        self.x_spin.valueChanged.connect(lambda v: self._apply(lambda a: setattr(a, "x", v), key="x"))
        form.addRow("X (데이터 좌표):", self.x_spin)

        self.y_spin = _double_spin(-1e9, 1e9, 0.1)
        self.y_spin.valueChanged.connect(lambda v: self._apply(lambda a: setattr(a, "y", v), key="y"))
        form.addRow("Y (데이터 좌표):", self.y_spin)

        self.font_size_spin = _double_spin(4, 60, 0.5)
        self.font_size_spin.valueChanged.connect(lambda v: self._apply(lambda a: setattr(a, "font_size", v), key="font"))
        form.addRow("글자크기:", self.font_size_spin)

        self.color_btn = QPushButton()
        self.color_btn.clicked.connect(self._pick_color)
        form.addRow("색상:", self.color_btn)

        self.arrow_check = QCheckBox("화살표 사용")
        self.arrow_check.toggled.connect(lambda v: self._apply(lambda a: setattr(a, "arrow", v)))
        form.addRow(self.arrow_check)

        self.arrow_x_spin = _double_spin(-1e9, 1e9, 0.1)
        self.arrow_x_spin.valueChanged.connect(lambda v: self._apply(lambda a: setattr(a, "arrow_x", v), key="ax"))
        form.addRow("화살표 끝 X:", self.arrow_x_spin)

        self.arrow_y_spin = _double_spin(-1e9, 1e9, 0.1)
        self.arrow_y_spin.valueChanged.connect(lambda v: self._apply(lambda a: setattr(a, "arrow_y", v), key="ay"))
        form.addRow("화살표 끝 Y:", self.arrow_y_spin)
        _ann_widgets.append(edit_group)
        self._set_edit_enabled(False)

        self.sub_tabs = QTabWidget()
        layout.addWidget(self.sub_tabs)
        _page = QWidget()
        _lay = QVBoxLayout(_page)
        _lay.setAlignment(Qt.AlignTop)
        for _w in _ann_widgets:
            _lay.addWidget(_w)
        self.sub_tabs.addTab(_page, "텍스트 주석")
        _page2 = QWidget()
        _lay2 = QVBoxLayout(_page2)
        _lay2.setAlignment(Qt.AlignTop)
        _lay2.addWidget(self._build_refline_group())
        self.sub_tabs.addTab(_page2, "참조선·영역")

        self.main.state_changed.connect(self._reload)

    # ------------------------------------------------------------ ref lines (v6)
    def _build_refline_group(self) -> QGroupBox:
        group = QGroupBox("참조선 / 영역 강조")
        outer = QVBoxLayout(group)
        hint = QLabel(
            "peak 위치 같은 지점에 세로/가로 기준선을 긋거나, 두 위치 사이를 음영 처리합니다. "
            "위치는 데이터 좌표 (polar 패널: 세로선=각도)."
        )
        hint.setStyleSheet("color: #888; font-size: 11px;")
        hint.setWordWrap(True)
        outer.addWidget(hint)

        self.ref_list = QListWidget()
        self.ref_list.setMaximumHeight(110)
        self.ref_list.currentRowChanged.connect(self._on_ref_selected)
        outer.addWidget(self.ref_list)

        btn_row = QHBoxLayout()
        add_line_btn = QPushButton("선 추가")
        add_line_btn.clicked.connect(lambda: self._add_ref(span=False))
        add_span_btn = QPushButton("영역 추가")
        add_span_btn.clicked.connect(lambda: self._add_ref(span=True))
        remove_ref_btn = QPushButton("제거")
        remove_ref_btn.clicked.connect(self._remove_ref)
        btn_row.addWidget(add_line_btn)
        btn_row.addWidget(add_span_btn)
        btn_row.addWidget(remove_ref_btn)
        outer.addLayout(btn_row)

        form = QFormLayout()
        self.ref_orient_combo = QComboBox()
        self.ref_orient_combo.addItem("세로 (x 위치)", "v")
        self.ref_orient_combo.addItem("가로 (y 위치)", "h")
        self.ref_orient_combo.currentIndexChanged.connect(
            lambda idx: self._apply_ref(lambda r: setattr(r, "orientation", self.ref_orient_combo.itemData(idx)))
        )
        form.addRow("방향:", self.ref_orient_combo)

        self.ref_pos_spin = SciDoubleSpinBox()
        self.ref_pos_spin.setRange(-1e12, 1e12)
        self.ref_pos_spin.valueChanged.connect(
            lambda v: self._apply_ref(lambda r: setattr(r, "position", v), key="pos")
        )
        form.addRow("위치:", self.ref_pos_spin)

        self.ref_pos2_spin = SciDoubleSpinBox()
        self.ref_pos2_spin.setRange(-1e12, 1e12)
        self.ref_pos2_spin.setToolTip("영역(음영) 모드에서 반대쪽 끝 위치")
        self.ref_pos2_spin.valueChanged.connect(
            lambda v: self._apply_ref(lambda r: setattr(r, "position2", v), key="pos2")
        )
        form.addRow("위치 2 (영역):", self.ref_pos2_spin)

        self.ref_style_combo = QComboBox()
        self.ref_style_combo.addItems(list(LINE_STYLES.keys()))
        self.ref_style_combo.setCurrentText("dashed")
        self.ref_style_combo.currentTextChanged.connect(
            lambda v: self._apply_ref(lambda r: setattr(r, "line_style", v))
        )
        form.addRow("선 스타일:", self.ref_style_combo)

        self.ref_width_spin = _double_spin(0.1, 10, 0.1)
        self.ref_width_spin.valueChanged.connect(
            lambda v: self._apply_ref(lambda r: setattr(r, "line_width", v), key="rw")
        )
        form.addRow("선 굵기:", self.ref_width_spin)

        self.ref_alpha_spin = _double_spin(0.05, 1.0, 0.05)
        self.ref_alpha_spin.setToolTip("영역(음영) 모드의 채우기 불투명도")
        self.ref_alpha_spin.valueChanged.connect(
            lambda v: self._apply_ref(lambda r: setattr(r, "alpha", v), key="ra")
        )
        form.addRow("영역 불투명도:", self.ref_alpha_spin)

        self.ref_gradient_check = QCheckBox("그라데이션 (위치→위치2 로 갈수록 투명)")
        self.ref_gradient_check.setToolTip("영역 모드 전용 — 위치 쪽이 진하고 위치2 쪽으로 갈수록 옅어짐")
        self.ref_gradient_check.toggled.connect(
            lambda v: self._apply_ref(lambda r: setattr(r, "gradient", v))
        )
        form.addRow(self.ref_gradient_check)

        self.ref_color_btn = QPushButton()
        self.ref_color_btn.clicked.connect(self._pick_ref_color)
        form.addRow("색상:", self.ref_color_btn)
        outer.addLayout(form)
        self._set_ref_edit_enabled(False)
        return group

    def _ref_widgets(self):
        return (self.ref_orient_combo, self.ref_pos_spin, self.ref_pos2_spin,
                self.ref_style_combo, self.ref_width_spin, self.ref_alpha_spin,
                self.ref_gradient_check, self.ref_color_btn)

    def _set_ref_edit_enabled(self, enabled: bool) -> None:
        for w in self._ref_widgets():
            w.setEnabled(enabled)

    def _ref_label(self, r: RefLine) -> str:
        kind = tr("영역") if r.span else tr("선")
        orient = tr("세로") if r.orientation == "v" else tr("가로")
        pos = f"{r.position:g}~{r.position2:g}" if r.span else f"{r.position:g}"
        return f"{orient} {kind} @ {pos}"

    def _add_ref(self, span: bool) -> None:
        self.main.push_undo()
        panel = self.main.current_panel_style()
        panel.ref_lines.append(RefLine(span=span))
        self.main.state_changed.emit()
        self.main.render()
        self.ref_list.setCurrentRow(len(panel.ref_lines) - 1)

    def _remove_ref(self) -> None:
        row = self.ref_list.currentRow()
        if row < 0:
            return
        self.main.push_undo()
        del self.main.current_panel_style().ref_lines[row]
        self.main.state_changed.emit()
        self.main.render()

    def _selected_ref(self) -> RefLine | None:
        row = self.ref_list.currentRow()
        refs = self.main.current_panel_style().ref_lines
        return refs[row] if 0 <= row < len(refs) else None

    def _apply_ref(self, mutate, key: str | None = None) -> None:
        if self._loading:
            return
        ref = self._selected_ref()
        if ref is None:
            return
        row = self.ref_list.currentRow()
        self.main.push_undo(None if key is None else f"ref{row}:{key}")
        mutate(ref)
        item = self.ref_list.item(row)
        if item is not None:
            item.setText(self._ref_label(ref))
        self.main.render()

    def _pick_ref_color(self) -> None:
        ref = self._selected_ref()
        if ref is None:
            return
        color = QColorDialog.getColor(QColor(ref.color), self, tr("참조선 색상 선택"))
        if not color.isValid():
            return
        self._apply_ref(lambda r: setattr(r, "color", color.name()))
        self.ref_color_btn.setStyleSheet(f"background-color: {color.name()};")

    def _on_ref_selected(self, row: int) -> None:
        ref = self._selected_ref()
        self._set_ref_edit_enabled(ref is not None)
        if ref is None:
            return
        self._loading = True
        try:
            self.ref_orient_combo.setCurrentIndex(max(0, self.ref_orient_combo.findData(ref.orientation)))
            self.ref_pos_spin.setValue(ref.position)
            self.ref_pos2_spin.setValue(ref.position2)
            self.ref_pos2_spin.setEnabled(ref.span)
            self.ref_style_combo.setCurrentText(ref.line_style)
            self.ref_width_spin.setValue(ref.line_width)
            self.ref_alpha_spin.setValue(ref.alpha)
            self.ref_gradient_check.setChecked(ref.gradient)
            self.ref_gradient_check.setEnabled(ref.span)
            self.ref_color_btn.setStyleSheet(f"background-color: {ref.color};")
        finally:
            self._loading = False

    def _set_edit_enabled(self, enabled: bool) -> None:
        for w in (self.text_edit, self.x_spin, self.y_spin, self.font_size_spin, self.color_btn,
                  self.arrow_check, self.arrow_x_spin, self.arrow_y_spin):
            w.setEnabled(enabled)

    # ------------------------------------------------------------ CRUD
    def _add_annotation(self) -> None:
        self.main.push_undo()
        panel = self.main.current_panel_style()
        panel.annotations.append(Annotation(text="Label", x=0.0, y=0.0))
        self.main.state_changed.emit()
        self.main.render()
        self.annotation_list.setCurrentRow(len(panel.annotations) - 1)

    def _remove_annotation(self) -> None:
        row = self.annotation_list.currentRow()
        if row < 0:
            return
        self.main.push_undo()
        del self.main.current_panel_style().annotations[row]
        self.main.state_changed.emit()
        self.main.render()

    def _selected_annotation(self) -> Annotation | None:
        row = self.annotation_list.currentRow()
        annotations = self.main.current_panel_style().annotations
        if 0 <= row < len(annotations):
            return annotations[row]
        return None

    def _apply(self, mutate, key: str | None = None) -> None:
        if self._loading:
            return
        annotation = self._selected_annotation()
        if annotation is None:
            return
        row = self.annotation_list.currentRow()
        self.main.push_undo(None if key is None else f"ann{row}:{key}")
        mutate(annotation)
        # Keep the list entry text in sync without a full rebuild.
        item = self.annotation_list.item(row)
        if item is not None:
            item.setText(f"{annotation.text} ({annotation.x:g}, {annotation.y:g})")
        self.main.render()

    def _pick_color(self) -> None:
        annotation = self._selected_annotation()
        if annotation is None:
            return
        color = QColorDialog.getColor(QColor(annotation.color), self, tr("색상 선택"))
        if not color.isValid():
            return
        hex_color = color.name()
        self._apply(lambda a: setattr(a, "color", hex_color))
        self.color_btn.setStyleSheet(f"background-color: {hex_color};")

    def _on_annotation_selected(self, row: int) -> None:
        annotation = self._selected_annotation()
        self._set_edit_enabled(annotation is not None)
        if annotation is None:
            return
        self._loading = True
        try:
            self.text_edit.setText(annotation.text)
            self.x_spin.setValue(annotation.x)
            self.y_spin.setValue(annotation.y)
            self.font_size_spin.setValue(annotation.font_size)
            self.color_btn.setStyleSheet(f"background-color: {annotation.color};")
            self.arrow_check.setChecked(annotation.arrow)
            self.arrow_x_spin.setValue(annotation.arrow_x)
            self.arrow_y_spin.setValue(annotation.arrow_y)
        finally:
            self._loading = False

    # ------------------------------------------------------------ reload
    def _reload(self) -> None:
        prev_row = self.annotation_list.currentRow()
        prev_ref_row = self.ref_list.currentRow()
        self._loading = True
        try:
            idx = min(self.main.current_panel_index, len(self.main.figure_style.panels) - 1)
            self.context_label.setText(tr("편집 대상: Panel {}  (패널 전환은 상단 툴바에서)").format(idx + 1))
            self.annotation_list.clear()
            for a in self.main.current_panel_style().annotations:
                self.annotation_list.addItem(QListWidgetItem(f"{a.text} ({a.x:g}, {a.y:g})"))
            self.ref_list.clear()
            for r in self.main.current_panel_style().ref_lines:
                self.ref_list.addItem(QListWidgetItem(self._ref_label(r)))
        finally:
            self._loading = False
        # Keep the previous selection alive across reloads (undo, panel edits)
        # so the editor doesn't reset mid-work.
        count = self.annotation_list.count()
        if 0 <= prev_row < count:
            self.annotation_list.setCurrentRow(prev_row)
        else:
            self._set_edit_enabled(False)
        ref_count = self.ref_list.count()
        if 0 <= prev_ref_row < ref_count:
            self.ref_list.setCurrentRow(prev_ref_row)
        else:
            self._set_ref_edit_enabled(False)


def _double_spin(minimum: float, maximum: float, step: float) -> QDoubleSpinBox:
    spin = QDoubleSpinBox()
    spin.setRange(minimum, maximum)
    spin.setSingleStep(step)
    spin.setKeyboardTracking(False)
    return spin
