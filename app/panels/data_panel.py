from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

# Internal role *values* (compared against elsewhere) stay in Korean; only
# their display text is localized via tr() when the combo is built.
ROLE_OPTIONS = ("무시", "X", "Y", "Z", "X 오차", "Y 오차")

from app.i18n import mark_no_translate, tr
from app.data_loader import SUPPORTED_SUFFIXES, DataLoadError, guess_skip_rows
from app.models import COLOR_PALETTES, DEFAULT_COLOR_CYCLE, DataSeries

_ERROR_COLOR = QColor("#c0392b")


def _color_icon(color: str) -> QIcon:
    pm = QPixmap(12, 12)
    pm.fill(QColor(color))
    return QIcon(pm)


class DataPanel(QWidget):
    """Load files, inspect their columns, and add (X, Y) column pairs as
    plot series. Loaded files stay in one flat list (not per-file tabs) so
    series from different files can be combined on the same panel freely —
    the file list itself is how you switch which file you're browsing.

    A file that fails to parse with default settings still gets added to
    the list (marked with ⚠) instead of being silently dropped, so the
    user can fix Header Skip Rows / header checkbox and retry without
    re-opening the file dialog."""

    def __init__(self, main_window) -> None:
        super().__init__()
        self.main = main_window
        self._build_ui()
        self.main.state_changed.connect(self._refresh_series_list)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignTop)

        file_group = QGroupBox("파일")
        file_layout = QVBoxLayout(file_group)
        btn_row = QHBoxLayout()
        add_file_btn = QPushButton("파일 추가...")
        add_file_btn.clicked.connect(self.open_file_dialog)
        add_folder_btn = QPushButton("폴더 추가...")
        add_folder_btn.clicked.connect(self.open_folder_dialog)
        btn_row.addWidget(add_file_btn)
        btn_row.addWidget(add_folder_btn)
        file_layout.addLayout(btn_row)

        self.file_list = QListWidget()
        self.file_list.setMaximumHeight(120)
        self.file_list.currentItemChanged.connect(self._on_file_selected)
        file_layout.addWidget(self.file_list)

        remove_row = QHBoxLayout()
        remove_file_btn = QPushButton("선택 파일 제거")
        remove_file_btn.clicked.connect(self._remove_selected_file)
        clear_files_btn = QPushButton("전체 지우기")
        clear_files_btn.clicked.connect(self._clear_all_files)
        remove_row.addWidget(remove_file_btn)
        remove_row.addWidget(clear_files_btn)
        file_layout.addLayout(remove_row)
        layout.addWidget(file_group)

        read_group = QGroupBox("읽기 설정 (값을 바꾸면 바로 다시 읽음)")
        read_layout = QVBoxLayout(read_group)
        skip_row = QHBoxLayout()
        skip_row.addWidget(QLabel("Header Skip Rows:"))
        self.skip_rows_spin = QSpinBox()
        self.skip_rows_spin.setRange(0, 100000)
        self.skip_rows_spin.setKeyboardTracking(False)
        self.skip_rows_spin.setToolTip("파일 상단의 주석/메타데이터 줄 수 — 파일 추가 시 자동 추정됨")
        self.skip_rows_spin.valueChanged.connect(self._reload_current_file)
        skip_row.addWidget(self.skip_rows_spin)
        read_layout.addLayout(skip_row)

        self.header_check = QCheckBox("첫 행을 열 이름으로 사용")
        self.header_check.setChecked(True)
        self.header_check.toggled.connect(self._reload_current_file)
        read_layout.addWidget(self.header_check)

        self.file_status_label = QLabel(tr("파일을 추가하세요."))
        mark_no_translate(self.file_status_label)  # content is fully managed via tr()
        self.file_status_label.setWordWrap(True)
        read_layout.addWidget(self.file_status_label)
        layout.addWidget(read_group)

        add_group = QGroupBox("시리즈 추가 — 열 역할 지정 (Origin 방식)")
        add_layout = QVBoxLayout(add_group)
        role_hint = QLabel(
            "각 열의 역할을 지정하세요. Y가 여러 개면 시리즈도 여러 개 생성됩니다. "
            "Z = heatmap/3D · X/Y 오차 = 오차 막대 (지정하면 자동 표시, 스타일은 시리즈 탭). "
            "X/Z/오차 역할 변경은 이 파일로 만든 기존 시리즈에도 즉시 반영됩니다."
        )
        role_hint.setStyleSheet("color: #888; font-size: 11px;")
        role_hint.setWordWrap(True)
        add_layout.addWidget(role_hint)

        self.role_table = QTableWidget(0, 2)
        self.role_table.setHorizontalHeaderLabels([tr("열"), tr("역할")])
        self.role_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.role_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Fixed)
        self.role_table.setColumnWidth(1, 90)
        self.role_table.verticalHeader().setVisible(False)
        self.role_table.setMaximumHeight(190)
        self.role_table.setSelectionMode(QTableWidget.NoSelection)
        add_layout.addWidget(self.role_table)
        # per-file role memory: path → {col_index: role}
        self._roles: dict[str, dict[int, str]] = {}

        add_series_btn = QPushButton("지정한 역할로 시리즈 추가")
        add_series_btn.setToolTip("현재 편집 중인 패널에 추가됩니다 (툴바에서 패널 선택)")
        add_series_btn.clicked.connect(self._add_series_from_selection)
        add_layout.addWidget(add_series_btn)
        layout.addWidget(add_group)

        series_group = QGroupBox("추가된 시리즈 (전체 파일 통합)")
        series_layout = QVBoxLayout(series_group)
        self.filter_panel_check = QCheckBox("현재 편집 패널의 시리즈만 표시")
        self.filter_panel_check.setToolTip("패널이 많을 때 목록 정리용 — 툴바에서 선택한 패널 기준")
        self.filter_panel_check.toggled.connect(lambda _: self._refresh_series_list())
        series_layout.addWidget(self.filter_panel_check)
        self.series_list_widget = QListWidget()
        self.series_list_widget.currentItemChanged.connect(self._on_series_selected)
        series_layout.addWidget(self.series_list_widget)
        remove_series_btn = QPushButton("선택한 시리즈 제거")
        remove_series_btn.clicked.connect(self._remove_selected_series)
        series_layout.addWidget(remove_series_btn)
        layout.addWidget(series_group)

    def retranslate(self) -> None:
        """Re-localize the parts built with tr() at run time (role table
        header + combos, file status) after a language switch."""
        self.role_table.setHorizontalHeaderLabels([tr("열"), tr("역할")])
        path = self._current_file_path()
        if path:
            self._refresh_columns(path)
        else:
            self.file_status_label.setStyleSheet("")
            self.file_status_label.setText(tr("파일을 추가하세요."))

    # ------------------------------------------------------------ file loading
    def open_file_dialog(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, tr("파일 선택 (여러 개 선택 가능)"), "",
            "Data Files (*.csv *.txt *.xlsx *.xls *.xlsm);;All Files (*)",
        )
        for path in paths:
            self._add_file(path)

    def open_folder_dialog(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, tr("폴더 선택"))
        if not folder:
            return
        for name in sorted(os.listdir(folder)):
            if name.lower().endswith(SUPPORTED_SUFFIXES):
                self._add_file(os.path.join(folder, name))

    def _add_file(self, path: str) -> None:
        existing = {self.file_list.item(i).data(Qt.UserRole) for i in range(self.file_list.count())}
        if path in existing:
            return

        skip_guess = guess_skip_rows(path)
        item = QListWidgetItem(os.path.basename(path))
        item.setData(Qt.UserRole, path)
        item.setData(Qt.UserRole + 1, skip_guess)
        item.setToolTip(path)
        self.file_list.addItem(item)

        loaded = self._try_load(path, skip_guess, True)
        if not loaded:
            item.setForeground(_ERROR_COLOR)
            item.setText(f"⚠ {os.path.basename(path)}")

        if self.file_list.currentItem() is None:
            self.file_list.setCurrentItem(item)

    def _try_load(self, path: str, skip_rows: int, has_header: bool) -> bool:
        try:
            self.main.data_manager.load_file(path, skip_rows, has_header)
            return True
        except DataLoadError:
            return False

    def _on_file_selected(self, current: QListWidgetItem, _previous) -> None:
        if current is None:
            self.role_table.setRowCount(0)
            return
        path = current.data(Qt.UserRole)
        data_file = self.main.data_manager.files.get(path)

        self.skip_rows_spin.blockSignals(True)
        self.header_check.blockSignals(True)
        if data_file is not None:
            self.skip_rows_spin.setValue(data_file.skip_rows)
            self.header_check.setChecked(data_file.has_header)
        else:
            self.skip_rows_spin.setValue(current.data(Qt.UserRole + 1) or 0)
            self.header_check.setChecked(True)
        self.skip_rows_spin.blockSignals(False)
        self.header_check.blockSignals(False)

        self._refresh_columns(path)

    def _refresh_columns(self, path: str) -> None:
        data_file = self.main.data_manager.files.get(path)
        self.role_table.setRowCount(0)
        if data_file is None:
            self.file_status_label.setStyleSheet(f"color: {_ERROR_COLOR.name()};")
            self.file_status_label.setText(
                tr("이 파일을 읽지 못했습니다. Header Skip Rows 값을 조정해 보세요 (주석/메타데이터 줄이 몇 줄인지 세어서 입력).")
            )
            return

        ncols = data_file.df.shape[1]
        roles = self._roles.setdefault(path, {})
        self.role_table.setRowCount(ncols)
        for i in range(ncols):
            default = "X" if i == 0 else ("Y" if i == 1 else "무시")
            role = roles.get(i, default)
            roles[i] = role

            name_item = QTableWidgetItem(f"{i + 1}: {data_file.column_label(i)}")
            name_item.setFlags(Qt.ItemIsEnabled)
            self.role_table.setItem(i, 0, name_item)

            combo = QComboBox()
            for opt in ROLE_OPTIONS:
                combo.addItem(tr(opt), opt)          # display localized, value stays canonical
            combo.setCurrentIndex(max(0, combo.findData(role)))
            mark_no_translate(combo)                 # rebuilt on language switch instead
            combo.currentIndexChanged.connect(
                lambda _idx, cb=combo, p=path, col=i: self._on_role_changed(p, col, cb.currentData())
            )
            self.role_table.setCellWidget(i, 1, combo)
        # Default palette color (not a fixed dark color) so it stays readable
        # in dark mode too.
        self.file_status_label.setStyleSheet("")
        self.file_status_label.setText(tr("로드 완료: {}행 x {}열").format(data_file.df.shape[0], ncols))

    def _current_file_path(self) -> str | None:
        item = self.file_list.currentItem()
        return item.data(Qt.UserRole) if item else None

    def _reload_current_file(self, *_args) -> None:
        path = self._current_file_path()
        if not path:
            return
        item = self.file_list.currentItem()
        loaded = self._try_load(path, self.skip_rows_spin.value(), self.header_check.isChecked())
        if item is not None:
            if loaded:
                item.setData(Qt.ForegroundRole, None)  # reset to palette default (dark-mode safe)
                item.setText(os.path.basename(path))
            else:
                item.setForeground(_ERROR_COLOR)
                item.setText(f"⚠ {os.path.basename(path)}")
        self._refresh_columns(path)
        self.main.render()

    def _remove_selected_file(self) -> None:
        item = self.file_list.currentItem()
        if item is None:
            return
        path = item.data(Qt.UserRole)
        affected = [s for s in self.main.series_list if s.source_file == path]
        if affected:
            reply = QMessageBox.question(
                self, tr("파일 제거"),
                tr("이 파일을 사용하는 시리즈 {}개도 함께 제거됩니다. 계속할까요?").format(len(affected)),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                return

        self.main.push_undo()
        self.main.data_manager.remove_file(path)
        if affected:
            self.main.series_list = [s for s in self.main.series_list if s.source_file != path]
            if self.main.selected_series_id not in {s.id for s in self.main.series_list}:
                self.main.select_series(None)
        self.file_list.takeItem(self.file_list.row(item))
        self.main.state_changed.emit()
        self.main.render()

    def _clear_all_files(self) -> None:
        if self.file_list.count() == 0:
            return
        reply = QMessageBox.question(
            self, tr("전체 지우기"),
            tr("불러온 모든 파일과 시리즈를 제거합니다. 계속할까요?"),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return

        self.main.push_undo()
        self.main.data_manager.files.clear()
        self.main.series_list = []
        self.main.select_series(None)
        self.file_list.clear()
        self.main.state_changed.emit()
        self.main.render()

    def _on_role_changed(self, path: str, col: int, role: str) -> None:
        """Roles are the source of truth for what this file's columns
        mean — so X/Z/error changes apply immediately to series that
        already exist from this file (Y roles only affect future adds)."""
        self._roles.setdefault(path, {})[col] = role
        affected = [s for s in self.main.series_list if s.source_file == path]
        if not affected:
            return
        ordered = sorted(self._roles[path].items())
        x_cols = [c for c, r in ordered if r == "X"]
        z_col = next((c for c, r in ordered if r == "Z"), None)
        xerr = next((c for c, r in ordered if r == "X 오차"), None)
        yerr = next((c for c, r in ordered if r == "Y 오차"), None)

        self.main.push_undo(key=f"roles:{path}")
        for s in affected:
            if x_cols:
                s.x_col = x_cols[0]
            s.z_col = z_col
            s.error_bar.x_err_col = xerr
            s.error_bar.y_err_col = yerr
            s.error_bar.enabled = xerr is not None or yerr is not None
        self.main.state_changed.emit()
        self.main.render()
        self.file_status_label.setStyleSheet("")
        self.file_status_label.setText(
            tr("역할 변경 적용: 이 파일의 시리즈 {}개에 반영됨").format(len(affected))
        )

    # ------------------------------------------------------------ series management
    def _add_series_from_selection(self) -> None:
        path = self._current_file_path()
        data_file = self.main.data_manager.files.get(path) if path else None
        if data_file is None:
            self.file_status_label.setStyleSheet(f"color: {_ERROR_COLOR.name()};")
            self.file_status_label.setText(tr("먼저 파일을 정상적으로 읽어야 시리즈를 추가할 수 있습니다."))
            return
        roles = self._roles.get(path, {})
        ordered = sorted(roles.items())
        x_cols = [c for c, r in ordered if r == "X"]
        y_cols = [c for c, r in ordered if r == "Y"]
        z_col = next((c for c, r in ordered if r == "Z"), None)
        xerr_col = next((c for c, r in ordered if r == "X 오차"), None)
        yerr_col = next((c for c, r in ordered if r == "Y 오차"), None)
        if not y_cols:
            self.file_status_label.setStyleSheet(f"color: {_ERROR_COLOR.name()};")
            self.file_status_label.setText(tr("역할이 'Y'인 열을 하나 이상 지정하세요."))
            return
        x_col = x_cols[0] if x_cols else 0

        color_offset = len(self.main.series_list)
        palette = COLOR_PALETTES.get(self.main.figure_style.palette, DEFAULT_COLOR_CYCLE)
        batch = []
        for i, y_col in enumerate(y_cols):
            label = self.main.data_manager.column_label(path, y_col)
            color = palette[(color_offset + i) % len(palette)]
            series = DataSeries(
                source_file=path, x_col=x_col, y_col=y_col, label=label,
                panel=self.main.current_panel_index,
            )
            series.style.color = color
            series.z_col = z_col
            series.error_bar.x_err_col = xerr_col
            series.error_bar.y_err_col = yerr_col
            series.error_bar.enabled = xerr_col is not None or yerr_col is not None
            batch.append(series)
        # One undo step for the whole batch instead of one per Y column.
        self.main.add_series_batch(batch)

    def _refresh_series_list(self) -> None:
        only_current = self.filter_panel_check.isChecked()
        current_panel = self.main.current_panel_index
        self.series_list_widget.blockSignals(True)
        self.series_list_widget.clear()
        for s in self.main.series_list:
            if only_current and s.panel != current_panel:
                continue
            file_name = os.path.basename(s.source_file)
            text = f"[P{s.panel + 1}] {s.label}  ({file_name})"
            item = QListWidgetItem(text)
            item.setIcon(_color_icon(s.style.color))
            item.setData(Qt.UserRole, s.id)
            self.series_list_widget.addItem(item)
            if s.id == self.main.selected_series_id:
                self.series_list_widget.setCurrentItem(item)
        self.series_list_widget.blockSignals(False)

    def _on_series_selected(self, current: QListWidgetItem, _previous) -> None:
        if current is None:
            return
        self.main.select_series(current.data(Qt.UserRole))

    def _remove_selected_series(self) -> None:
        item = self.series_list_widget.currentItem()
        if item is None:
            return
        self.main.remove_series(item.data(Qt.UserRole))
