from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QTabWidget,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app.i18n import tr
from app.models import SIDES, TICK_DIRECTIONS, TICK_NOTATIONS
from app.widgets import SciDoubleSpinBox

MATHTEXT_HINT = "수식 문법 사용 가능: 위첨자 $x^2$, 아래첨자 $R_{xy}$, 그리스문자 $\\mu$, $\\Omega$ 등"

TICK_NOTATION_LABELS = {
    "auto": "auto (기본, 위에 1e-6 식 표시)",
    "plain": "plain (지수 없이 그대로)",
    "scientific": "scientific (매 눈금마다 지수)",
    "engineering": "engineering (µ, m, k, M 단위 접두사)",
    "scaled": "scaled (배율 지정 — 10^n 으로 나눠서 표시)",
}


class AxisBoxPanel(QScrollArea):
    """Per-subplot: title, X/Y/secondary-Y axis label+range+scale, and the
    'box' — which spines and which major/minor ticks are drawn on each of
    the four sides. Which subplot is edited is chosen once, in the main
    toolbar (v2), instead of a combo per tab."""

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

        title_widget = QWidget()
        title_form = QFormLayout(title_widget)
        self.title_edit = QLineEdit()
        self.title_edit.editingFinished.connect(lambda: self._apply(lambda p: setattr(p, "title", self.title_edit.text())))
        title_form.addRow("패널 제목:", self.title_edit)
        title_hint = QLabel(MATHTEXT_HINT)
        title_hint.setStyleSheet("color: #888; font-size: 11px;")
        title_hint.setWordWrap(True)
        title_form.addRow(title_hint)

        self.sub_tabs = QTabWidget()
        layout.addWidget(self.sub_tabs)
        self._add_page("X축", self._build_axis_group("x_axis", "X 축"))
        self._add_page("Y축", self._build_axis_group("y_axis", "Y 축 (Primary)"))
        self._add_page(
            "Y2·Z",
            self._build_axis_group("y2_axis", "Y2 축 (Secondary / Double-Y)"),
            self._build_axis_group("z_axis", "Z 축 (3D 패널 전용)"),
        )
        self._add_page("박스", self._build_box_group())
        self._add_page("고급", title_widget, self._build_break_group(), self._build_stack_group())

        self.main.state_changed.connect(self._reload)


    def _add_page(self, title: str, *widgets) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setAlignment(Qt.AlignTop)
        for w in widgets:
            lay.addWidget(w)
        self.sub_tabs.addTab(page, title)

    def reveal(self, widget) -> None:
        """Switch to the sub-tab containing `widget`, then scroll to it —
        used by the click-on-axis-label navigation."""
        for i in range(self.sub_tabs.count()):
            if self.sub_tabs.widget(i).isAncestorOf(widget):
                self.sub_tabs.setCurrentIndex(i)
                break
        self.ensureWidgetVisible(widget)

    # ------------------------------------------------------------ axis group (reused for x/y/y2)
    def _build_axis_group(self, attr: str, title: str) -> QGroupBox:
        group = QGroupBox(title)
        form = QFormLayout(group)

        label_edit = QLineEdit()
        label_edit.editingFinished.connect(
            lambda: self._apply(lambda p: setattr(getattr(p, attr), "label", label_edit.text()))
        )
        form.addRow("라벨:", label_edit)

        show_label_check = QCheckBox("라벨 표시")
        show_label_check.setToolTip("끄면 축 제목 텍스트를 숨깁니다 (라벨 내용은 유지)")
        show_label_check.toggled.connect(
            lambda v: self._apply(lambda p: setattr(getattr(p, attr), "show_label", v))
        )
        show_ticklabel_check = QCheckBox("눈금 숫자 표시")
        show_ticklabel_check.setToolTip("끄면 눈금 선은 남기고 숫자만 숨깁니다 — arb. unit 그림용")
        show_ticklabel_check.toggled.connect(
            lambda v: self._apply(lambda p: setattr(getattr(p, attr), "show_tick_labels", v))
        )
        show_row = QHBoxLayout()
        show_row.addWidget(show_label_check)
        show_row.addWidget(show_ticklabel_check)
        form.addRow(show_row)

        label_size = _double_spin(4, 60, 0.5)
        label_size.valueChanged.connect(
            lambda v: self._apply(lambda p: setattr(getattr(p, attr), "label_font_size", v), key=f"{attr}.lsize")
        )
        form.addRow("라벨 글자크기:", label_size)

        label_bold = QCheckBox("굵게")
        label_bold.toggled.connect(
            lambda v: self._apply(lambda p: setattr(getattr(p, attr), "label_bold", v))
        )
        form.addRow(label_bold)

        tick_size = _double_spin(4, 60, 0.5)
        tick_size.valueChanged.connect(
            lambda v: self._apply(lambda p: setattr(getattr(p, attr), "tick_label_size", v), key=f"{attr}.tsize")
        )
        form.addRow("눈금 글자크기:", tick_size)

        label_pad = _double_spin(-20, 80, 1.0)
        label_pad.setToolTip("축 라벨(제목)과 눈금 숫자 사이 간격 (pt)")
        label_pad.valueChanged.connect(
            lambda v: self._apply(lambda p: setattr(getattr(p, attr), "label_pad", v), key=f"{attr}.lpad")
        )
        form.addRow("라벨 간격:", label_pad)

        tick_pad = _double_spin(0, 40, 0.5)
        tick_pad.setToolTip("눈금 숫자와 축 선 사이 간격 (pt)")
        tick_pad.valueChanged.connect(
            lambda v: self._apply(lambda p: setattr(getattr(p, attr), "tick_pad", v), key=f"{attr}.tpad")
        )
        form.addRow("눈금 숫자 간격:", tick_pad)

        log_check = QCheckBox("Log scale")
        log_check.toggled.connect(lambda v: self._apply(lambda p: setattr(getattr(p, attr), "log_scale", v)))
        form.addRow(log_check)

        notation_combo = QComboBox()
        for key in TICK_NOTATIONS:
            notation_combo.addItem(TICK_NOTATION_LABELS[key], key)
        notation_combo.currentIndexChanged.connect(
            lambda idx: self._apply(lambda p: setattr(getattr(p, attr), "tick_notation", notation_combo.itemData(idx)))
        )
        form.addRow("눈금 표기:", notation_combo)

        eng_unit_edit = QLineEdit()
        eng_unit_edit.setPlaceholderText("예: V, A, Ω (engineering 모드에서만 사용)")
        eng_unit_edit.editingFinished.connect(
            lambda: self._apply(lambda p: setattr(getattr(p, attr), "engineering_unit", eng_unit_edit.text()))
        )
        form.addRow("단위 표시:", eng_unit_edit)

        scale_pow_spin = QSpinBox()
        scale_pow_spin.setRange(-24, 24)
        scale_pow_spin.setKeyboardTracking(False)
        scale_pow_spin.valueChanged.connect(
            lambda v: self._apply(lambda p: setattr(getattr(p, attr), "tick_scale_pow", v), key=f"{attr}.scalepow")
        )
        form.addRow("배율 order 10^:", scale_pow_spin)
        scale_hint = QLabel("scaled 모드 전용. 예: -6 → 1e-6이 '1'로 표시됨. 라벨에 (µ) 등 단위는 직접 입력.")
        scale_hint.setStyleSheet("color: #888; font-size: 11px;")
        scale_hint.setWordWrap(True)
        form.addRow(scale_hint)

        step_edit = QLineEdit()
        step_edit.setPlaceholderText("비우면 자동 (예: 0.5, 100, 5e-7)")
        step_edit.setToolTip("Major tick 사이 간격 (데이터 단위). 숫자가 빽빽할 때 간격을 키워서 정리")

        def apply_step():
            text = step_edit.text().strip()
            if not text:
                value = None
            else:
                try:
                    value = float(text)
                except ValueError:
                    current = getattr(self.main.current_panel_style(), attr).tick_step
                    step_edit.setText("" if current is None else f"{current:g}")
                    return
                if value <= 0:
                    value = None
                    step_edit.setText("")
            self._apply(lambda p: setattr(getattr(p, attr), "tick_step", value))

        step_edit.editingFinished.connect(apply_step)
        form.addRow("눈금 간격:", step_edit)

        auto_check = QCheckBox("자동 범위")
        # SciDoubleSpinBox: 소수점 제한 없음 + 2.5e-6 같은 지수 표기 입력 가능 (BUG-02)
        min_spin = SciDoubleSpinBox()
        min_spin.setRange(-1e12, 1e12)
        max_spin = SciDoubleSpinBox()
        max_spin.setRange(-1e12, 1e12)

        def apply_range():
            self._apply(
                lambda p: self._set_range(getattr(p, attr), auto_check.isChecked(), min_spin.value(), max_spin.value()),
                key=f"{attr}.range",
            )

        auto_check.toggled.connect(lambda _: apply_range())
        min_spin.valueChanged.connect(lambda _: apply_range())
        max_spin.valueChanged.connect(lambda _: apply_range())
        form.addRow(auto_check)
        range_row = QHBoxLayout()
        range_row.addWidget(QLabel("min"))
        range_row.addWidget(min_spin)
        range_row.addWidget(QLabel("max"))
        range_row.addWidget(max_spin)
        form.addRow(range_row)

        setattr(self, f"{attr}_show_label_check", show_label_check)
        setattr(self, f"{attr}_show_ticklabel_check", show_ticklabel_check)
        setattr(self, f"{attr}_label_edit", label_edit)
        setattr(self, f"{attr}_label_size", label_size)
        setattr(self, f"{attr}_label_bold", label_bold)
        setattr(self, f"{attr}_tick_size", tick_size)
        setattr(self, f"{attr}_label_pad", label_pad)
        setattr(self, f"{attr}_tick_pad", tick_pad)
        setattr(self, f"{attr}_log_check", log_check)
        setattr(self, f"{attr}_notation_combo", notation_combo)
        setattr(self, f"{attr}_eng_unit_edit", eng_unit_edit)
        setattr(self, f"{attr}_scale_pow_spin", scale_pow_spin)
        setattr(self, f"{attr}_step_edit", step_edit)
        setattr(self, f"{attr}_auto_check", auto_check)
        setattr(self, f"{attr}_min_spin", min_spin)
        setattr(self, f"{attr}_max_spin", max_spin)
        return group

    @staticmethod
    def _set_range(axis_style, auto: bool, min_value: float, max_value: float) -> None:
        axis_style.auto_range = auto
        axis_style.min = None if auto else min_value
        axis_style.max = None if auto else max_value

    # ------------------------------------------------------------ broken axis group
    def _build_break_group(self) -> QGroupBox:
        group = QGroupBox("Y축 자르기 (Broken Axis, //)")
        form = QFormLayout(group)
        hint = QLabel(
            "지정한 구간을 잘라내고 아래·위 두 구간을 // 표시로 이어 붙입니다. "
            "값 차이가 큰 데이터용. 일반(rect) 패널 전용 — Double-Y·bar·heatmap과는 함께 쓸 수 없습니다."
        )
        hint.setStyleSheet("color: #888; font-size: 11px;")
        hint.setWordWrap(True)
        form.addRow(hint)

        self.break_check = QCheckBox("축 자르기 사용")
        self.break_check.toggled.connect(
            lambda v: self._apply(lambda p: setattr(p, "y_break_enabled", v))
        )
        form.addRow(self.break_check)

        self.break_low_spin = SciDoubleSpinBox()
        self.break_low_spin.setRange(-1e12, 1e12)
        self.break_low_spin.setToolTip("아래 구간이 여기까지 표시됩니다")
        self.break_low_spin.valueChanged.connect(
            lambda v: self._apply(lambda p: setattr(p, "y_break_low", v), key="break.low")
        )
        form.addRow("자르기 시작 (아래 구간 끝):", self.break_low_spin)

        self.break_high_spin = SciDoubleSpinBox()
        self.break_high_spin.setRange(-1e12, 1e12)
        self.break_high_spin.setToolTip("위 구간이 여기부터 표시됩니다")
        self.break_high_spin.valueChanged.connect(
            lambda v: self._apply(lambda p: setattr(p, "y_break_high", v), key="break.high")
        )
        form.addRow("자르기 끝 (위 구간 시작):", self.break_high_spin)
        return group

    # ------------------------------------------------------------ offset stack group
    def _build_stack_group(self) -> QGroupBox:
        group = QGroupBox("오프셋 스택 (XRD 스타일)")
        form = QFormLayout(group)

        hint = QLabel(
            "이 패널의 N번째 시리즈 y 값에 N × 간격을 자동으로 더해 "
            "곡선들이 겹치지 않게 위로 쭈르륵 나열합니다 (시리즈 목록 순서). "
            "개별 미세조정은 '시리즈' 탭의 Y 오프셋과 합산됩니다."
        )
        hint.setStyleSheet("color: #888; font-size: 11px;")
        hint.setWordWrap(True)
        form.addRow(hint)

        self.stack_check = QCheckBox("자동 오프셋 스택 사용")
        self.stack_check.toggled.connect(
            lambda v: self._apply(lambda p: setattr(p, "stack_offset_enabled", v))
        )
        form.addRow(self.stack_check)

        self.stack_step_edit = QLineEdit()
        self.stack_step_edit.setPlaceholderText("예: 1000, 0.5, 2e4 (데이터 단위)")

        def apply_step():
            text = self.stack_step_edit.text().strip()
            try:
                value = float(text) if text else 0.0
            except ValueError:
                current = self.main.current_panel_style().stack_offset_step
                self.stack_step_edit.setText(f"{current:g}" if current else "")
                return
            self._apply(lambda p: setattr(p, "stack_offset_step", value))

        self.stack_step_edit.editingFinished.connect(apply_step)
        form.addRow("시리즈 간 간격:", self.stack_step_edit)
        return group

    # ------------------------------------------------------------ box group
    def _build_box_group(self) -> QGroupBox:
        group = QGroupBox("박스 (Spine / Tick)")
        outer = QVBoxLayout(group)

        grid = QGridLayout()
        grid.addWidget(QLabel(""), 0, 0)
        grid.addWidget(QLabel("Spine"), 0, 1)
        grid.addWidget(QLabel("Major Tick"), 0, 2)
        grid.addWidget(QLabel("Minor Tick"), 0, 3)

        self.spine_checks: dict[str, QCheckBox] = {}
        self.major_checks: dict[str, QCheckBox] = {}
        self.minor_checks: dict[str, QCheckBox] = {}
        for row, side in enumerate(SIDES, start=1):
            grid.addWidget(QLabel(side), row, 0)
            spine_cb = QCheckBox()
            spine_cb.toggled.connect(lambda v, s=side: self._apply(lambda p: p.box.spines.__setitem__(s, v)))
            self.spine_checks[side] = spine_cb
            grid.addWidget(spine_cb, row, 1)

            major_cb = QCheckBox()
            major_cb.toggled.connect(lambda v, s=side: self._apply(lambda p: p.box.major_ticks.__setitem__(s, v)))
            self.major_checks[side] = major_cb
            grid.addWidget(major_cb, row, 2)

            minor_cb = QCheckBox()
            minor_cb.toggled.connect(lambda v, s=side: self._apply(lambda p: p.box.minor_ticks.__setitem__(s, v)))
            self.minor_checks[side] = minor_cb
            grid.addWidget(minor_cb, row, 3)
        outer.addLayout(grid)

        form = QFormLayout()
        self.tick_dir_combo = QComboBox()
        self.tick_dir_combo.addItems(list(TICK_DIRECTIONS))
        self.tick_dir_combo.currentTextChanged.connect(
            lambda v: self._apply(lambda p: setattr(p.box, "tick_direction", v))
        )
        form.addRow("Tick 방향:", self.tick_dir_combo)

        self.tick_len_major_spin = _double_spin(0, 30, 0.5)
        self.tick_len_major_spin.valueChanged.connect(
            lambda v: self._apply(lambda p: setattr(p.box, "tick_length_major", v), key="box.tlen_major")
        )
        form.addRow("Major tick 길이:", self.tick_len_major_spin)

        self.tick_len_minor_spin = _double_spin(0, 30, 0.5)
        self.tick_len_minor_spin.valueChanged.connect(
            lambda v: self._apply(lambda p: setattr(p.box, "tick_length_minor", v), key="box.tlen_minor")
        )
        form.addRow("Minor tick 길이:", self.tick_len_minor_spin)

        self.tick_width_spin = _double_spin(0.1, 10, 0.1)
        self.tick_width_spin.valueChanged.connect(
            lambda v: self._apply(lambda p: setattr(p.box, "tick_width", v), key="box.twidth")
        )
        form.addRow("Tick 굵기:", self.tick_width_spin)

        self.spine_width_spin = _double_spin(0.1, 10, 0.1)
        self.spine_width_spin.valueChanged.connect(
            lambda v: self._apply(lambda p: setattr(p.box, "spine_width", v), key="box.swidth")
        )
        form.addRow("Spine 굵기:", self.spine_width_spin)
        outer.addLayout(form)
        return group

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
            self.title_edit.setText(panel.title)
            for attr in ("x_axis", "y_axis", "y2_axis", "z_axis"):
                axis_style = getattr(panel, attr)
                getattr(self, f"{attr}_label_edit").setText(axis_style.label)
                getattr(self, f"{attr}_show_label_check").setChecked(axis_style.show_label)
                getattr(self, f"{attr}_show_ticklabel_check").setChecked(axis_style.show_tick_labels)
                getattr(self, f"{attr}_label_size").setValue(axis_style.label_font_size)
                getattr(self, f"{attr}_label_bold").setChecked(axis_style.label_bold)
                getattr(self, f"{attr}_tick_size").setValue(axis_style.tick_label_size)
                getattr(self, f"{attr}_label_pad").setValue(axis_style.label_pad)
                getattr(self, f"{attr}_tick_pad").setValue(axis_style.tick_pad)
                getattr(self, f"{attr}_log_check").setChecked(axis_style.log_scale)
                notation_combo = getattr(self, f"{attr}_notation_combo")
                notation_combo.setCurrentIndex(max(0, notation_combo.findData(axis_style.tick_notation)))
                getattr(self, f"{attr}_eng_unit_edit").setText(axis_style.engineering_unit)
                getattr(self, f"{attr}_scale_pow_spin").setValue(axis_style.tick_scale_pow)
                getattr(self, f"{attr}_step_edit").setText(
                    "" if axis_style.tick_step is None else f"{axis_style.tick_step:g}"
                )
                getattr(self, f"{attr}_auto_check").setChecked(axis_style.auto_range)
                getattr(self, f"{attr}_min_spin").setValue(axis_style.min if axis_style.min is not None else 0.0)
                getattr(self, f"{attr}_max_spin").setValue(axis_style.max if axis_style.max is not None else 0.0)

            self.break_check.setChecked(panel.y_break_enabled)
            self.break_low_spin.setValue(panel.y_break_low)
            self.break_high_spin.setValue(panel.y_break_high)

            self.stack_check.setChecked(panel.stack_offset_enabled)
            self.stack_step_edit.setText(
                f"{panel.stack_offset_step:g}" if panel.stack_offset_step else ""
            )

            for side in SIDES:
                self.spine_checks[side].setChecked(panel.box.spines[side])
                self.major_checks[side].setChecked(panel.box.major_ticks[side])
                self.minor_checks[side].setChecked(panel.box.minor_ticks[side])
            self.tick_dir_combo.setCurrentText(panel.box.tick_direction)
            self.tick_len_major_spin.setValue(panel.box.tick_length_major)
            self.tick_len_minor_spin.setValue(panel.box.tick_length_minor)
            self.tick_width_spin.setValue(panel.box.tick_width)
            self.spine_width_spin.setValue(panel.box.spine_width)
        finally:
            self._loading = False


def _double_spin(minimum: float, maximum: float, step: float) -> QDoubleSpinBox:
    spin = QDoubleSpinBox()
    spin.setRange(minimum, maximum)
    spin.setSingleStep(step)
    spin.setKeyboardTracking(False)
    return spin
