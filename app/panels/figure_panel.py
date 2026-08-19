from __future__ import annotations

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
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app.i18n import mark_no_translate, tr
from app.models import COLOR_PALETTES, JOURNAL_PRESETS, PALETTE_LABELS
from app.presets import load_project, load_style_preset, save_project, save_style_preset

FONT_FAMILIES = ["Arial", "Helvetica", "Times New Roman", "DejaVu Sans", "Calibri", "Cambria", "Georgia"]

JOURNAL_TIP = (
    "권장 최대 높이: 대부분 저널 9.0~9.5 in. 해상도: 300 dpi(최소) / 600 dpi(선호).\n"
    "Nature 3.50/7.20 · APS 3.37/6.97 · ACS 3.25/7.00 · Wiley 3.50/7.20 · Elsevier 3.54/6.69 (단단/양단, inch)"
)


class FigurePanel(QScrollArea):
    """Whole-figure settings: physical size, DPI, global font, and the
    subplot grid (rows x cols) — plus style-preset / project save & load."""

    def __init__(self, main_window) -> None:
        super().__init__()
        self.main = main_window
        self.setWidgetResizable(True)
        self._loading = False

        content = QWidget()
        self.setWidget(content)
        layout = QVBoxLayout(content)
        layout.setAlignment(Qt.AlignTop)

        size_group = QGroupBox("크기 / 해상도")
        size_form = QFormLayout(size_group)
        self.width_spin = _double_spin(0.5, 60, 0.1)
        self.width_spin.valueChanged.connect(lambda v: self._apply(lambda fs: setattr(fs, "width_in", v), key="fig.width"))
        size_form.addRow("가로 (inch):", self.width_spin)

        self.height_spin = _double_spin(0.5, 60, 0.1)
        self.height_spin.valueChanged.connect(lambda v: self._apply(lambda fs: setattr(fs, "height_in", v), key="fig.height"))
        size_form.addRow("세로 (inch):", self.height_spin)

        self.dpi_spin = QSpinBox()
        self.dpi_spin.setRange(50, 2400)
        self.dpi_spin.setKeyboardTracking(False)
        self.dpi_spin.setToolTip("저장/클립보드 복사에 쓰이는 해상도 — 화면 미리보기 배율은 툴바의 확대 슬라이더")
        self.dpi_spin.valueChanged.connect(lambda v: self._apply(lambda fs: setattr(fs, "dpi", v), key="fig.dpi"))
        size_form.addRow("출력 DPI:", self.dpi_spin)

        self.cm_label = QLabel("")
        self.cm_label.setStyleSheet("color: #888; font-size: 11px;")
        size_form.addRow(self.cm_label)
        self.width_spin.valueChanged.connect(self._update_cm_label)
        self.height_spin.valueChanged.connect(self._update_cm_label)

        self.journal_combo = QComboBox()
        mark_no_translate(self.journal_combo)  # items carry numbers; rebuilt via _populate_journal_combo
        self._populate_journal_combo()
        self.journal_combo.activated.connect(self._apply_journal_preset)
        size_form.addRow("저널 규격:", self.journal_combo)

        journal_hint = QLabel(JOURNAL_TIP)
        journal_hint.setStyleSheet("color: #888; font-size: 11px;")
        journal_hint.setWordWrap(True)
        size_form.addRow(journal_hint)

        self.font_combo = QComboBox()
        self.font_combo.setEditable(True)
        self.font_combo.addItems(FONT_FAMILIES)
        self.font_combo.currentTextChanged.connect(lambda v: self._apply(lambda fs: setattr(fs, "font_family", v)))
        size_form.addRow("글꼴:", self.font_combo)

        self.palette_combo = QComboBox()
        for key in COLOR_PALETTES:
            self.palette_combo.addItem(PALETTE_LABELS.get(key, key), key)
        self.palette_combo.setToolTip("새 시리즈를 추가할 때 사용할 색상 순환 팔레트")
        self.palette_combo.currentIndexChanged.connect(
            lambda idx: self._apply(lambda fs: setattr(fs, "palette", self.palette_combo.itemData(idx)))
        )
        size_form.addRow("색상 팔레트:", self.palette_combo)

        repaint_btn = QPushButton("기존 시리즈에 팔레트 다시 칠하기")
        repaint_btn.setToolTip("현재 팔레트 순서대로 모든 시리즈 색을 다시 배정합니다")
        repaint_btn.clicked.connect(self._repaint_series)
        size_form.addRow(repaint_btn)
        _figure_groups = [("크기·스타일", [size_group])]

        panel_group = QGroupBox("서브플롯 레이아웃 (Multi-panel)")
        panel_form = QFormLayout(panel_group)

        self.layout_mode_combo = QComboBox()
        self.layout_mode_combo.addItem("균등 그리드 (행 x 열)", "grid")
        self.layout_mode_combo.addItem("자유 배치 (패널별 위치·크기 직접 지정)", "free")
        self.layout_mode_combo.currentIndexChanged.connect(self._on_layout_mode_changed)
        panel_form.addRow("레이아웃 방식:", self.layout_mode_combo)

        free_hint = QLabel(
            "자유 배치: 예) 왼쪽 큰 패널 1개 + 오른쪽 위아래 2개. "
            "각 패널의 위치·크기는 '패널+' 탭에서 조정합니다. 축 공유/패널 붙이기는 그리드 전용."
        )
        free_hint.setStyleSheet("color: #888; font-size: 11px;")
        free_hint.setWordWrap(True)
        panel_form.addRow(free_hint)

        self.free_count_spin = QSpinBox()
        self.free_count_spin.setRange(1, 16)
        self.free_count_spin.setKeyboardTracking(False)
        self.free_count_spin.valueChanged.connect(self._apply_free_count)
        panel_form.addRow("패널 개수 (자유 배치):", self.free_count_spin)

        self.rows_spin = QSpinBox()
        self.rows_spin.setRange(1, 8)
        self.rows_spin.valueChanged.connect(self._apply_grid_shape)
        panel_form.addRow("행(rows):", self.rows_spin)

        self.cols_spin = QSpinBox()
        self.cols_spin.setRange(1, 8)
        self.cols_spin.valueChanged.connect(self._apply_grid_shape)
        panel_form.addRow("열(cols):", self.cols_spin)

        self.hspace_spin = _double_spin(0, 2, 0.05)
        self.hspace_spin.valueChanged.connect(lambda v: self._apply(lambda fs: setattr(fs, "hspace", v), key="fig.hspace"))
        panel_form.addRow("행 간격:", self.hspace_spin)

        self.wspace_spin = _double_spin(0, 2, 0.05)
        self.wspace_spin.valueChanged.connect(lambda v: self._apply(lambda fs: setattr(fs, "wspace", v), key="fig.wspace"))
        panel_form.addRow("열 간격:", self.wspace_spin)

        self.share_x_check = QCheckBox("X축 공유 (열이 1개일 때 — 패널을 위아래로 쌓을 때 유용)")
        self.share_x_check.toggled.connect(lambda v: self._apply(lambda fs: setattr(fs, "share_x", v)))
        self.share_x_check.toggled.connect(self._update_joined_enabled)
        panel_form.addRow(self.share_x_check)

        self.share_y_check = QCheckBox("Y축 공유 (행이 1개일 때 — 패널을 옆으로 나열할 때 유용)")
        self.share_y_check.toggled.connect(lambda v: self._apply(lambda fs: setattr(fs, "share_y", v)))
        self.share_y_check.toggled.connect(self._update_joined_enabled)
        panel_form.addRow(self.share_y_check)

        share_hint = QLabel("공유 시 패널들의 축 범위가 함께 움직이고, 안쪽 패널의 중복 눈금 숫자는 자동으로 숨겨집니다.")
        share_hint.setStyleSheet("color: #888; font-size: 11px;")
        share_hint.setWordWrap(True)
        panel_form.addRow(share_hint)

        self.share_joined_check = QCheckBox("패널 붙이기 (간격 0, 라벨은 바깥쪽에만)")
        self.share_joined_check.setToolTip(
            "축 공유가 켜진 방향으로 패널 사이 간격을 0으로 붙이고, "
            "공유 축 라벨은 맨 아래(X 공유)/맨 왼쪽(Y 공유)에만 한 번 표시 — Origin의 merged layer 스타일"
        )
        self.share_joined_check.toggled.connect(lambda v: self._apply(lambda fs: setattr(fs, "share_joined", v)))
        panel_form.addRow(self.share_joined_check)

        joined_hint = QLabel("X/Y축 공유가 켜져 있을 때만 적용됩니다. 행/열 간격 값은 무시되고 0으로 붙습니다.")
        joined_hint.setStyleSheet("color: #888; font-size: 11px;")
        joined_hint.setWordWrap(True)
        panel_form.addRow(joined_hint)
        _figure_groups.append(("레이아웃", [panel_group]))

        preset_group = QGroupBox("스타일 프리셋")
        preset_layout = QVBoxLayout(preset_group)
        preset_hint = QLabel("스타일만 저장/적용 (데이터 없음) — v1 프리셋 JSON과 호환됩니다.")
        preset_hint.setStyleSheet("color: #888; font-size: 11px;")
        preset_hint.setWordWrap(True)
        preset_layout.addWidget(preset_hint)
        preset_row = QHBoxLayout()
        save_preset_btn = QPushButton("프리셋 저장...")
        save_preset_btn.clicked.connect(self._save_preset)
        load_preset_btn = QPushButton("프리셋 불러오기...")
        load_preset_btn.clicked.connect(self._load_preset)
        preset_row.addWidget(save_preset_btn)
        preset_row.addWidget(load_preset_btn)
        preset_layout.addLayout(preset_row)
        _figure_groups.append(("저장", [preset_group]))

        project_group = QGroupBox("프로젝트 (데이터 참조 + 시리즈 + 스타일 전체)")
        project_layout = QVBoxLayout(project_group)
        project_row = QHBoxLayout()
        save_project_btn = QPushButton("프로젝트 저장...")
        save_project_btn.clicked.connect(self._save_project)
        load_project_btn = QPushButton("프로젝트 불러오기...")
        load_project_btn.clicked.connect(self._load_project)
        project_row.addWidget(save_project_btn)
        project_row.addWidget(load_project_btn)
        project_layout.addLayout(project_row)
        _figure_groups[-1][1].append(project_group)
        self.sub_tabs = QTabWidget()
        layout.addWidget(self.sub_tabs)
        for _title, _groups in _figure_groups:
            _page = QWidget()
            _lay = QVBoxLayout(_page)
            _lay.setAlignment(Qt.AlignTop)
            for _g in _groups:
                _lay.addWidget(_g)
            self.sub_tabs.addTab(_page, _title)

        self.main.state_changed.connect(self._reload)

    def _populate_journal_combo(self) -> None:
        self.journal_combo.blockSignals(True)
        self.journal_combo.clear()
        self.journal_combo.addItem(tr("저널 프리셋 선택..."), None)
        for name, (single, double) in JOURNAL_PRESETS.items():
            self.journal_combo.addItem(f"{tr(name)} — {tr('단단')} {single:.2f} in", single)
            self.journal_combo.addItem(f"{tr(name)} — {tr('양단')} {double:.2f} in", double)
        self.journal_combo.setCurrentIndex(0)
        self.journal_combo.setToolTip(tr(JOURNAL_TIP))
        self.journal_combo.blockSignals(False)

    def retranslate(self) -> None:
        """Rebuild the journal combo (its items carry interpolated numbers,
        so the walker can't translate them) after a language switch."""
        self._populate_journal_combo()

    def _update_cm_label(self, *_args) -> None:
        self.cm_label.setText(
            f"= {self.width_spin.value() * 2.54:.2f} cm × {self.height_spin.value() * 2.54:.2f} cm"
        )

    def _apply_journal_preset(self, index: int) -> None:
        width = self.journal_combo.itemData(index)
        if width is None or self._loading:
            return
        self.main.push_undo()
        self.main.figure_style.width_in = float(width)
        self.main.state_changed.emit()
        self.main.render()
        self.journal_combo.setCurrentIndex(0)  # back to placeholder

    def _repaint_series(self) -> None:
        if not self.main.series_list:
            return
        self.main.push_undo()
        palette = COLOR_PALETTES.get(self.main.figure_style.palette, COLOR_PALETTES["default"])
        for i, s in enumerate(self.main.series_list):
            s.style.color = palette[i % len(palette)]
        self.main.state_changed.emit()
        self.main.render()

    def _update_joined_enabled(self, *_args) -> None:
        self.share_joined_check.setEnabled(self.share_x_check.isChecked() or self.share_y_check.isChecked())

    # ------------------------------------------------------------ layout mode
    def _on_layout_mode_changed(self, idx: int) -> None:
        if self._loading:
            return
        mode = self.layout_mode_combo.itemData(idx)
        self.main.push_undo()
        fs = self.main.figure_style
        fs.layout_mode = mode
        if mode == "free":
            # Keep the same number of panels the grid had, and — if the
            # rects were never customized — seed them from the current grid
            # so the switch starts from what's already on screen.
            fs.free_panel_count = len(fs.panels)
            if all(
                (p.free_x, p.free_y, p.free_w, p.free_h) == (0.1, 0.1, 0.8, 0.8)
                for p in fs.panels
            ):
                self._seed_free_rects_from_grid(fs)
        fs.ensure_panel_count()
        self._clamp_orphan_series()
        self.main.state_changed.emit()
        self.main.render()

    @staticmethod
    def _seed_free_rects_from_grid(fs) -> None:
        rows, cols = max(fs.panel_rows, 1), max(fs.panel_cols, 1)
        margin_l, margin_r, margin_t, margin_b, gap = 0.10, 0.04, 0.06, 0.10, 0.08
        w = max((1.0 - margin_l - margin_r - (cols - 1) * gap) / cols, 0.05)
        h = max((1.0 - margin_t - margin_b - (rows - 1) * gap) / rows, 0.05)
        for idx, panel in enumerate(fs.panels):
            r, c = divmod(idx, cols)
            panel.free_x = margin_l + c * (w + gap)
            # grid row 0 is the top row; figure y runs bottom-up.
            panel.free_y = margin_b + (rows - 1 - r) * (h + gap)
            panel.free_w = w
            panel.free_h = h

    def _apply_free_count(self, value: int) -> None:
        if self._loading or self.main.figure_style.layout_mode != "free":
            return
        self.main.push_undo()
        fs = self.main.figure_style
        old_count = len(fs.panels)
        fs.free_panel_count = value
        fs.ensure_panel_count()
        # Cascade newly added panels a little so they don't stack exactly
        # on top of each other before the user positions them.
        for i in range(old_count, len(fs.panels)):
            k = i % 5
            fs.panels[i].free_x = 0.08 + 0.05 * k
            fs.panels[i].free_y = 0.08 + 0.05 * k
            fs.panels[i].free_w = 0.4
            fs.panels[i].free_h = 0.4
        self._clamp_orphan_series()
        self.main.state_changed.emit()
        self.main.render()

    def _clamp_orphan_series(self) -> None:
        # When the panel count shrinks, series assigned to removed panels
        # would silently vanish — move them to the last remaining panel.
        fs = self.main.figure_style
        count = len(fs.panels)
        self.main.current_panel_index = min(self.main.current_panel_index, count - 1)
        for s in self.main.series_list:
            if s.panel >= count:
                s.panel = count - 1

    # ------------------------------------------------------------ apply
    def _apply(self, mutate, key: str | None = None) -> None:
        if self._loading:
            return
        self.main.push_undo(key)
        mutate(self.main.figure_style)
        self.main.render()

    def _apply_grid_shape(self, _value: int) -> None:
        if self._loading:
            return
        self.main.push_undo()
        fs = self.main.figure_style
        if fs.panel_rows != self.rows_spin.value():
            fs.row_ratios = []  # 커스텀 행 비율은 행 수가 바뀌면 무의미
        if fs.panel_cols != self.cols_spin.value():
            fs.col_ratios = []
        fs.panel_rows = self.rows_spin.value()
        fs.panel_cols = self.cols_spin.value()
        fs.ensure_panel_count()
        self._clamp_orphan_series()
        self.main.state_changed.emit()
        self.main.render()

    # ------------------------------------------------------------ preset / project I/O
    def _save_preset(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, tr("스타일 프리셋 저장"), "", "JSON (*.json)")
        if path:
            save_style_preset(self.main.figure_style, path)

    def _load_preset(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("스타일 프리셋 불러오기"), "", "JSON (*.json)")
        if not path:
            return
        try:
            self.main.push_undo()
            self.main.figure_style = load_style_preset(path)
            self.main.current_panel_index = 0
            self.main.state_changed.emit()
            self.main.render()
        except Exception as exc:
            QMessageBox.warning(self, tr("불러오기 실패"), str(exc))

    def _save_project(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, tr("프로젝트 저장"), "", "JSON (*.json)")
        if path:
            save_project(self.main.figure_style, self.main.series_list, path)

    def _load_project(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("프로젝트 불러오기"), "", "JSON (*.json)")
        if not path:
            return
        try:
            figure_style, series_list = load_project(path)
        except Exception as exc:
            QMessageBox.warning(self, tr("불러오기 실패"), str(exc))
            return

        missing = sorted({s.source_file for s in series_list if s.source_file not in self.main.data_manager.files})
        for file_path in missing:
            try:
                self.main.data_manager.load_file(file_path)
            except Exception:
                QMessageBox.warning(
                    self, tr("데이터 파일 없음"),
                    tr("다음 파일을 찾을 수 없어 다시 불러와야 합니다:\n{}").format(file_path),
                )

        self.main.push_undo()
        self.main.figure_style = figure_style
        self.main.series_list = series_list
        self.main.current_panel_index = 0
        self.main.select_series(None)
        self.main.state_changed.emit()
        self.main.render()

    # ------------------------------------------------------------ reload
    def _reload(self) -> None:
        self._loading = True
        try:
            fs = self.main.figure_style
            self.width_spin.setValue(fs.width_in)
            self.height_spin.setValue(fs.height_in)
            self.cm_label.setText(
                f"= {fs.width_in * 2.54:.2f} cm × {fs.height_in * 2.54:.2f} cm"
            )
            self.dpi_spin.setValue(fs.dpi)
            self.font_combo.setCurrentText(fs.font_family)
            self.palette_combo.setCurrentIndex(
                max(0, self.palette_combo.findData(fs.palette))
            )
            self.rows_spin.setValue(fs.panel_rows)
            self.cols_spin.setValue(fs.panel_cols)
            self.hspace_spin.setValue(fs.hspace)
            self.wspace_spin.setValue(fs.wspace)
            self.share_x_check.setChecked(fs.share_x)
            self.share_y_check.setChecked(fs.share_y)
            self.share_joined_check.setChecked(fs.share_joined)

            self.layout_mode_combo.setCurrentIndex(
                max(0, self.layout_mode_combo.findData(fs.layout_mode))
            )
            self.free_count_spin.setValue(len(fs.panels) if fs.layout_mode == "free" else fs.free_panel_count)
            free_mode = fs.layout_mode == "free"
            self.free_count_spin.setEnabled(free_mode)
            for w in (self.rows_spin, self.cols_spin, self.hspace_spin, self.wspace_spin,
                      self.share_x_check, self.share_y_check):
                w.setEnabled(not free_mode)
            self.share_joined_check.setEnabled((fs.share_x or fs.share_y) and not free_mode)
        finally:
            self._loading = False


def _double_spin(minimum: float, maximum: float, step: float) -> QDoubleSpinBox:
    spin = QDoubleSpinBox()
    spin.setRange(minimum, maximum)
    spin.setSingleStep(step)
    spin.setKeyboardTracking(False)
    return spin
