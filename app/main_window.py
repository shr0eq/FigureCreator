from __future__ import annotations

import copy
import time

from PySide6.QtCore import QSettings, QStringListModel, Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QGuiApplication, QKeySequence, QPalette, QShortcut
from PySide6.QtWidgets import QMenu
from PySide6.QtWidgets import (
    QComboBox,
    QCompleter,
    QLabel,
    QLineEdit,
    QMainWindow,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSplitter,
    QTabWidget,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app import i18n
from app.i18n import tr
from app.data_manager import DataManager
from app.models import DataSeries, FigureStyle
from app.plot_canvas import FigureCanvas
from app.undo_stack import UndoStack

from app.panels.data_panel import DataPanel
from app.panels.series_panel import SeriesStylePanel
from app.panels.axis_panel import AxisBoxPanel
from app.panels.legend_grid_panel import LegendGridPanel
from app.panels.figure_panel import FigurePanel
from app.panels.panel_plus_panel import PanelPlusPanel
from app.panels.annotation_panel import AnnotationPanel
from app.panels.export_panel import ExportPanel


class MainWindow(QMainWindow):
    """Owns all app state; panels read/write it directly and call back
    into the methods below. Two Qt signals keep panels in sync with state
    that can change from *outside* the panel itself (undo/redo, another
    panel adding/removing a series, switching which subplot is being
    edited).

    v2 layout changes vs v1:
    - The "which subplot panel am I editing" combo lives once in the
      toolbar instead of being duplicated in three tabs.
    - Preview zoom slider + fit-to-window (display-only; export unchanged).
    - Keyboard shortcuts: undo/redo (platform standard), figure copy.
    """

    series_selected = Signal(object)  # DataSeries | None
    state_changed = Signal()  # figure_style / series_list mutated wholesale (undo, redo, file load)

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Figure Creator v7")

        self.data_manager = DataManager()
        self.figure_style = FigureStyle()
        self.series_list: list[DataSeries] = []
        self.selected_series_id: str | None = None
        self.current_panel_index: int = 0
        self.undo_stack = UndoStack()

        self.canvas = FigureCanvas()
        self._panel_drag: dict | None = None
        self._rotate3d: dict | None = None  # in-flight 3D view rotation (mpl-driven)
        self._zoom_drag: dict | None = None  # in-flight magnifier rubber-band
        self._panel_style_clipboard = None  # 우클릭 "패널 스타일 복사" 버퍼

        # Interactive rendering is throttled: a full clear+replot per mouse
        # move stutters with multiple panels, so drags re-render at a
        # bounded rate (the Qt ghost overlay keeps feedback instant) and
        # zoom bursts only render the trailing value.
        self._last_render_time = 0.0
        self._render_pending = False
        # Visual selection state: clicking empty canvas / outside the
        # canvas hides the dashed outline (current_panel_index stays valid
        # for the tabs, only the visual selection clears).
        self._selection_visible = True
        self._zoom_render_timer = QTimer(self)
        self._zoom_render_timer.setSingleShot(True)
        self._zoom_render_timer.setInterval(40)
        self._zoom_render_timer.timeout.connect(self.render)

        self._build_ui()
        self.state_changed.connect(self._sync_panel_combo)

        # Interactive canvas: click = select panel, Cmd/Ctrl+wheel & pinch
        # = preview zoom, drag / arrow keys = move panel (free layout).
        self.canvas.zoom_step_requested.connect(self._on_wheel_zoom)
        self.canvas.pinch_zoom.connect(self._on_pinch_zoom)
        self.canvas.panel_nudge.connect(self._on_panel_nudge)
        self.canvas.panel_delete_requested.connect(self._on_panel_delete_key)
        self.canvas.mpl_connect("button_press_event", self._on_canvas_press)
        self.canvas.mpl_connect("motion_notify_event", self._on_canvas_motion)
        self.canvas.mpl_connect("button_release_event", self._on_canvas_release)

        self.state_changed.emit()
        self.render()

        # Apply the saved language (UI is built in Korean, then translated).
        if i18n.get_language() == "en":
            self._retranslate_ui()

    # ------------------------------------------------------------ language
    def _set_language(self, code: str) -> None:
        if code == i18n.get_language():
            return
        i18n.set_language(code)
        i18n.save_language(code)
        self._retranslate_ui()

    def _retranslate_ui(self) -> None:
        i18n.translate_tree(self)
        # Panels that build text with interpolated values re-render it here.
        self.data_panel.retranslate()
        for i in range(self.tabs.count()):
            widget = self.tabs.widget(i)
            if hasattr(widget, "retranslate"):
                widget.retranslate()
        # The LaTeX help popup is rebuilt in the new language on next open.
        dialog = getattr(self, "_latex_dialog", None)
        if dialog is not None:
            dialog.close()
            self._latex_dialog = None
        # Refresh dynamic labels / status through the normal update paths.
        self.state_changed.emit()
        self.series_selected.emit(self.selected_series())
        self.render()
        self._refresh_language_button()
        self._refresh_settings_search()
        self._update_data_panel_action()

    def _refresh_language_button(self) -> None:
        self.lang_button.setText("EN" if i18n.get_language() == "en" else "KO")
        self.lang_button.setToolTip(
            "Language / 언어 — English" if i18n.get_language() == "en" else "Language / 언어 — 한국어"
        )

    # ------------------------------------------------------------ workspace layout
    def _restore_workspace_layout(self) -> None:
        settings = QSettings("FigureCreator", "FigureCreator")
        raw_sizes = settings.value("workspace/splitter_sizes")
        try:
            sizes = [int(value) for value in raw_sizes] if raw_sizes and len(raw_sizes) == 3 else [340, 800, 380]
        except (TypeError, ValueError):
            sizes = [340, 800, 380]
        saved_left_width = settings.value("workspace/data_panel_width", sizes[0] or 340)
        try:
            self._left_expanded_width = max(260, int(saved_left_width))
        except (TypeError, ValueError):
            self._left_expanded_width = 340
        self.splitter.setSizes(sizes)

        visible = settings.value("workspace/data_panel_visible", True, type=bool)
        self.data_panel_action.blockSignals(True)
        self.data_panel_action.setChecked(visible)
        self.data_panel_action.blockSignals(False)
        self.data_panel.setVisible(visible)
        self._update_data_panel_action()

    def _save_workspace_layout(self) -> None:
        sizes = self.splitter.sizes()
        if self.data_panel.isVisible() and sizes[0] > 0:
            self._left_expanded_width = sizes[0]
        settings = QSettings("FigureCreator", "FigureCreator")
        settings.setValue("workspace/splitter_sizes", sizes)
        settings.setValue("workspace/data_panel_width", self._left_expanded_width)

    def _on_splitter_moved(self, _pos: int, _index: int) -> None:
        self._layout_save_timer.start()

    def _toggle_data_panel(self, visible: bool) -> None:
        sizes = self.splitter.sizes()
        if not visible and sizes[0] > 0:
            self._left_expanded_width = sizes[0]
        self.data_panel.setVisible(visible)
        if visible:
            total = max(1, sum(sizes))
            left = min(max(self._left_expanded_width, 260), max(260, total // 2))
            middle = max(1, sizes[1] - max(0, left - sizes[0]))
            self.splitter.setSizes([left, middle, sizes[2]])
        self._update_data_panel_action()
        QSettings("FigureCreator", "FigureCreator").setValue("workspace/data_panel_visible", visible)
        self._save_workspace_layout()

    def _update_data_panel_action(self) -> None:
        self.data_panel_action.setText("◀ Data" if self.data_panel.isVisible() else "▶ Data")
        self.data_panel_action.setToolTip(
            tr("왼쪽 데이터 패널 접기") if self.data_panel.isVisible() else tr("왼쪽 데이터 패널 펼치기")
        )

    # ------------------------------------------------------------ settings search
    def _build_settings_search(self) -> None:
        self._settings_targets = [
            (("data", "files", "데이터", "파일"), self.data_panel, self.data_panel.file_list),
            (("column roles", "roles", "열 역할", "역할"), self.data_panel, self.data_panel.role_table),
            (("legend label", "series label", "범례 라벨", "시리즈 라벨"), self.series_panel, self.series_panel.label_edit),
            (("colormap", "mapping", "컬러맵", "매핑"), self.series_panel, self.series_panel.colormap_combo),
            (("colorbar", "컬러바"), self.series_panel, self.series_panel.colorbar_check),
            (("line width", "line", "선 굵기", "선"), self.series_panel, self.series_panel.line_width_spin),
            (("marker size", "marker", "마커 크기", "마커"), self.series_panel, self.series_panel.marker_size_spin),
            (("error bars", "error", "오차 막대", "오차"), self.series_panel, self.series_panel.error_width_spin),
            (("fit", "fitting", "피팅", "맞춤"), self.series_panel, self.series_panel.fit_enabled_check),
            (("x axis label", "x label", "x축 라벨"), self.axis_panel, self.axis_panel.x_axis_label_edit),
            (("y axis label", "y label", "y축 라벨"), self.axis_panel, self.axis_panel.y_axis_label_edit),
            (("axis range", "range", "축 범위", "범위"), self.axis_panel, self.axis_panel.x_axis_auto_check),
            (("tick spacing", "tick interval", "눈금 간격"), self.axis_panel, self.axis_panel.x_axis_step_edit),
            (("broken axis", "axis break", "축 자르기"), self.axis_panel, self.axis_panel.break_check),
            (("offset stack", "stack", "오프셋 스택"), self.axis_panel, self.axis_panel.stack_check),
            (("legend", "범례"), self.legend_panel, self.legend_panel.legend_show_check),
            (("grid", "그리드"), self.legend_panel, self.legend_panel.grid_show_check),
            (("panel type", "polar", "3d", "패널 종류"), self.panel_plus_panel, self.panel_plus_panel.projection_combo),
            (("panel label", "패널 라벨"), self.panel_plus_panel, self.panel_plus_panel.label_edit),
            (("image panel", "image", "이미지 패널", "외부 이미지"), self.panel_plus_panel, self.panel_plus_panel.image_path_edit),
            (("figure size", "size", "피겨 크기", "그림 크기"), self.figure_panel, self.figure_panel.width_spin),
            (("dpi", "resolution", "해상도"), self.figure_panel, self.figure_panel.dpi_spin),
            (("journal preset", "journal", "저널 프리셋", "저널"), self.figure_panel, self.figure_panel.journal_combo),
            (("layout", "multi-panel", "레이아웃", "다중 패널"), self.figure_panel, self.figure_panel.layout_mode_combo),
            (("annotation", "text annotation", "주석", "텍스트 주석"), self.annotation_panel, self.annotation_panel.text_edit),
            (("reference line", "reference region", "참조선", "영역 강조"), self.annotation_panel, self.annotation_panel.ref_list),
        ]
        self._refresh_settings_search()

    def _refresh_settings_search(self) -> None:
        if not hasattr(self, "_settings_targets"):
            return
        english = i18n.get_language() == "en"
        labels = [keywords[0] if english else keywords[-1] for keywords, _panel, _widget in self._settings_targets]
        self.settings_search_model.setStringList(labels)
        self.settings_search.setPlaceholderText("Search settings…" if english else "설정 검색…")
        self.settings_search.setToolTip("Search settings (Ctrl+K)" if english else "설정 검색 (Ctrl+K)")

    def _focus_settings_search(self) -> None:
        self.settings_search.setFocus(Qt.ShortcutFocusReason)
        self.settings_search.selectAll()

    def _open_setting(self, text: str | None = None) -> None:
        query = (text if text is not None else self.settings_search.text()).strip().casefold()
        if not query:
            return
        matches = []
        for target in self._settings_targets:
            keywords = target[0]
            exact = any(query == key.casefold() for key in keywords)
            contains = any(query in key.casefold() or key.casefold() in query for key in keywords)
            if exact or contains:
                matches.append((0 if exact else 1, min(len(key) for key in keywords), target))
        if not matches:
            self.status_label.setText(tr("설정을 찾지 못했습니다: {}").format(query))
            return
        _score, _length, (_keywords, panel, widget) = min(matches, key=lambda item: (item[0], item[1]))
        if panel is self.data_panel:
            if not self.data_panel.isVisible():
                self.data_panel_action.setChecked(True)
        else:
            self.tabs.setCurrentWidget(panel)
        for sub_tabs in panel.findChildren(QTabWidget):
            for index in range(sub_tabs.count()):
                page = sub_tabs.widget(index)
                if page is widget or page.isAncestorOf(widget):
                    sub_tabs.setCurrentIndex(index)
                    break
        if isinstance(panel, QScrollArea):
            panel.ensureWidgetVisible(widget)
        widget.setFocus(Qt.ShortcutFocusReason)
        if isinstance(widget, QLineEdit):
            widget.selectAll()
        self.status_label.setText(tr("설정으로 이동: {}").format(self.settings_search.text()))

    def closeEvent(self, event) -> None:
        self._save_workspace_layout()
        super().closeEvent(event)

    def eventFilter(self, obj, event) -> bool:
        # Mouse press on the scroll-area backdrop (outside the canvas
        # widget) = deselect. Canvas clicks never reach here.
        from PySide6.QtCore import QEvent

        if obj is self.canvas_scroll.viewport() and event.type() == QEvent.MouseButtonPress:
            self._clear_panel_selection()
        return super().eventFilter(obj, event)

    # ------------------------------------------------------------ state helpers
    def selected_series(self) -> DataSeries | None:
        return next((s for s in self.series_list if s.id == self.selected_series_id), None)

    def current_panel_style(self):
        idx = min(self.current_panel_index, len(self.figure_style.panels) - 1)
        return self.figure_style.panels[idx]

    def push_undo(self, key: str | None = None) -> None:
        self.undo_stack.push(self.figure_style, self.series_list, key)
        self._update_undo_redo_actions()

    def select_series(self, series_id: str | None) -> None:
        self.selected_series_id = series_id
        self.series_selected.emit(self.selected_series())

    def add_series(self, series: DataSeries) -> None:
        self.add_series_batch([series])

    def add_series_batch(self, series_batch) -> None:
        batch = list(series_batch)
        if not batch:
            return
        self.push_undo()
        self.series_list.extend(batch)
        self.select_series(batch[-1].id)
        self.state_changed.emit()
        self.render()

    def remove_series(self, series_id: str) -> None:
        self.push_undo()
        self.series_list = [s for s in self.series_list if s.id != series_id]
        if self.selected_series_id == series_id:
            self.select_series(None)
        self.state_changed.emit()
        self.render()

    def _highlight_wanted(self) -> bool:
        # Free layout always shows the outline+handles (they're the resize
        # affordance, needed even with a single panel); grid mode only
        # bothers when there is something to disambiguate.
        return len(self.figure_style.panels) > 1 or self.figure_style.layout_mode == "free"

    def set_current_panel_index(self, index: int) -> None:
        self.current_panel_index = index
        self._selection_visible = True
        self.canvas.set_highlight_panel(index if self._highlight_wanted() else None)
        self.state_changed.emit()

    def _clear_panel_selection(self) -> None:
        self._selection_visible = False
        self.canvas.set_highlight_panel(None)

    def render_throttled(self, min_interval_ms: int = 80) -> None:
        """Render now if enough time has passed, otherwise coalesce into
        one deferred render — mouse-move bursts collapse instead of
        queueing a full redraw each."""
        remaining = min_interval_ms / 1000.0 - (time.monotonic() - self._last_render_time)
        if remaining <= 0:
            self.render()
        elif not self._render_pending:
            self._render_pending = True
            QTimer.singleShot(max(int(remaining * 1000), 1), self._fire_pending_render)

    def _fire_pending_render(self) -> None:
        self._render_pending = False
        self.render()

    def render(self) -> None:
        self._last_render_time = time.monotonic()
        self.canvas.render(self.figure_style, self.series_list, self.data_manager)
        self.canvas.set_highlight_panel(
            self.current_panel_index
            if self._selection_visible and self._highlight_wanted()
            else None
        )
        if self.canvas.last_error:
            self.status_label.setText(tr("오류: {}").format(self.canvas.last_error))
            return
        parts = [
            tr("시리즈 {}개").format(len(self.series_list)),
            tr("패널 {}개").format(len(self.figure_style.panels)),
            tr("{}x{} in @ {} dpi(저장)").format(
                f"{self.figure_style.width_in:.2f}", f"{self.figure_style.height_in:.2f}", self.figure_style.dpi
            ),
        ]
        selected = self.selected_series()
        if selected is not None:
            parts.append(tr("선택: {}").format(selected.label or selected.id))
        self.status_label.setText(" · ".join(parts))

    # ------------------------------------------------------------ undo/redo
    def undo(self) -> None:
        result = self.undo_stack.undo(self.figure_style, self.series_list)
        if result is None:
            return
        self.figure_style, self.series_list = result
        self._after_state_restored()

    def redo(self) -> None:
        result = self.undo_stack.redo(self.figure_style, self.series_list)
        if result is None:
            return
        self.figure_style, self.series_list = result
        self._after_state_restored()

    def _after_state_restored(self) -> None:
        self.current_panel_index = min(self.current_panel_index, len(self.figure_style.panels) - 1)
        if self.selected_series_id not in {s.id for s in self.series_list}:
            self.selected_series_id = None
        self._update_undo_redo_actions()
        self.state_changed.emit()
        self.series_selected.emit(self.selected_series())
        self.render()

    def _update_undo_redo_actions(self) -> None:
        try:
            self.undo_action.setEnabled(self.undo_stack.can_undo)
            self.redo_action.setEnabled(self.undo_stack.can_redo)
        except RuntimeError:
            # App teardown: a lingering editingFinished can fire after the
            # toolbar actions are already destroyed — ignore.
            pass

    # ------------------------------------------------------------ toolbar handlers
    def _on_panel_combo(self, index: int) -> None:
        if index >= 0 and index != self.current_panel_index:
            self.set_current_panel_index(index)

    def _sync_panel_combo(self) -> None:
        count = len(self.figure_style.panels)
        self.panel_combo.blockSignals(True)
        if self.panel_combo.count() != count:
            self.panel_combo.clear()
            self.panel_combo.addItems([f"Panel {i + 1}" for i in range(count)])
        self.panel_combo.setCurrentIndex(min(self.current_panel_index, count - 1))
        self.panel_combo.setEnabled(count > 1)
        self.panel_combo.blockSignals(False)

    def _on_zoom_changed(self, value: int) -> None:
        self.zoom_label.setText(f"{value}%")
        self.canvas.preview_dpi = value
        # Debounce: rapid wheel ticks / pinch updates re-arm the timer so
        # only the final zoom level triggers the expensive re-render.
        self._zoom_render_timer.start()

    def zoom_fit(self) -> None:
        vp = self.canvas_scroll.viewport()
        fs = self.figure_style
        dpi = min((vp.width() - 24) / fs.width_in, (vp.height() - 24) / fs.height_in)
        value = int(max(40, min(300, dpi)))
        if self.zoom_slider.value() == value:
            self._on_zoom_changed(value)
        else:
            self.zoom_slider.setValue(value)

    # ------------------------------------------------------------ canvas interaction
    def _on_wheel_zoom(self, step: int) -> None:
        self.zoom_slider.setValue(self.zoom_slider.value() + step * 8)

    def _on_pinch_zoom(self, delta: float) -> None:
        self.zoom_slider.setValue(round(self.zoom_slider.value() * (1.0 + delta)))

    @staticmethod
    def _clamp01(v: float) -> float:
        return min(max(v, 0.0), 0.98)

    def _on_canvas_press(self, event) -> None:
        if event.button == 3:
            self._show_panel_context_menu(event)
            return
        if event.button != 1:
            return

        # Magnifier (Origin-style box zoom): toolbar toggle or Cmd/Ctrl+drag.
        zoom_mode = self.zoom_tool_action.isChecked() or bool(
            QGuiApplication.keyboardModifiers() & (Qt.ControlModifier | Qt.MetaModifier)
        )
        if zoom_mode:
            self._start_zoom_drag(event)
            return

        # Grab priority: annotation > legend > resize handle > series line
        # > bare panel. Annotations/legends sit on top visually, so they
        # must win the click.
        ann_hit = self.canvas.annotation_at(event)
        if ann_hit is not None:
            panel_idx, ann_id = ann_hit
            if panel_idx != self.current_panel_index:
                self.set_current_panel_index(panel_idx)
            ax = self.canvas._axes_by_panel.get(panel_idx)
            note = next((n for n in self.figure_style.panels[panel_idx].annotations if n.id == ann_id), None)
            if ax is None or note is None:
                return
            dx_, dy_ = ax.transData.inverted().transform((event.x, event.y))
            self._panel_drag = {
                "mode": "annotation", "idx": panel_idx, "ann_id": ann_id,
                "start": (event.x, event.y),
                "grab_off": (dx_ - note.x, dy_ - note.y),
                "moved": False,
            }
            return

        legend_idx = self.canvas.legend_at(event)
        if legend_idx is not None:
            if legend_idx != self.current_panel_index:
                self.set_current_panel_index(legend_idx)
            ax = self.canvas._axes_by_panel.get(legend_idx)
            center = self.canvas.legend_center_axes_frac(legend_idx)
            if ax is None:
                return
            fx, fy = ax.transAxes.inverted().transform((event.x, event.y))
            off = (fx - center[0], fy - center[1]) if center else (0.0, 0.0)
            self._panel_drag = {
                "mode": "legend", "idx": legend_idx,
                "start": (event.x, event.y), "grab_off": off,
                "moved": False,
            }
            self.tabs.setCurrentWidget(self.legend_panel)
            return

        # Axis label / tick numbers → jump to the matching editor field.
        # Precise text hits beat the (area-based) resize-handle zones: on
        # 3D panels the tick numbers sit close to the panel edge and were
        # being swallowed by the free-layout handle check.
        axis_hit = self.canvas.axis_target_at(event)
        if axis_hit is not None:
            self._open_axis_editor(*axis_hit)
            return

        hit = self.canvas.handle_at(event)

        # Colorbar (bar / numbers / label) → its series' 매핑·3D page.
        # Checked *after* the precise axis-text hit test: on 3D panels the
        # Z label can sit inside the colorbar's axes region.
        cbar_sid = self.canvas.colorbar_at(event)
        if cbar_sid is not None and any(s.id == cbar_sid for s in self.series_list):
            self.select_series(cbar_sid)
            self.tabs.setCurrentWidget(self.series_panel)
            self.series_panel.reveal(self.series_panel.colormap_combo)
            self.status_label.setText(tr("컬러바 설정 — 시리즈 탭 · 매핑·3D"))
            return

        idx = hit[0] if hit is not None else self.canvas.panel_at(event)
        if idx is None:
            # Clicked empty canvas → drop the visual selection.
            self._clear_panel_selection()
            return
        if idx != self.current_panel_index:
            self.set_current_panel_index(idx)
        elif not self._selection_visible:
            self.set_current_panel_index(idx)  # re-show the outline

        # 3D panel: a plain drag inside is matplotlib's built-in view
        # rotation — don't hijack it with a panel-move drag. The rotated
        # angles are stored back into the panel on release. Hold Option
        # (Alt) to move the panel instead; edge handles still resize.
        panel = self.figure_style.panels[idx]
        if (
            panel.projection == "3d" and event.button == 1 and hit is None
            and not (QGuiApplication.keyboardModifiers() & Qt.AltModifier)
        ):
            self._rotate3d = {"idx": idx, "old": (panel.view_elev, panel.view_azim)}
            return

        # Grid mode: dragging a shared boundary re-balances col/row ratios.
        if self.figure_style.layout_mode == "grid" and hit is not None:
            self._start_grid_boundary_drag(idx, hit[1], event)
            return

        # Clicking directly on a plotted line/marker/bar selects that
        # series and jumps to the 시리즈 tab (a free-mode panel drag can
        # still start from the same press).
        if hit is None:
            series_id = self.canvas.series_at(event)
            if series_id is not None and any(s.id == series_id for s in self.series_list):
                self.select_series(series_id)
                self.tabs.setCurrentIndex(0)
                self.state_changed.emit()

        if self.figure_style.layout_mode == "free":
            panel = self.figure_style.panels[idx]
            self._panel_drag = {
                "idx": idx,
                "mode": "resize" if hit is not None else "move",
                "handle": hit[1] if hit is not None else "",
                "start": (event.x, event.y),
                "orig": (panel.free_x, panel.free_y, panel.free_w, panel.free_h),
                "moved": False,
            }

    def _on_canvas_motion(self, event) -> None:
        if self._zoom_drag is not None:
            if event.x is not None and event.y is not None:
                z = self._zoom_drag
                self.canvas.set_zoom_rect((z["x0"], z["y0"], event.x, event.y))
            return
        drag = self._panel_drag
        if drag is None or event.x is None or event.y is None:
            return
        sx, sy = drag["start"]
        dx_px, dy_px = event.x - sx, event.y - sy
        if not drag["moved"]:
            if abs(dx_px) < 4 and abs(dy_px) < 4:
                return  # ignore jitter so a plain click never becomes a move
            # One undo step per drag gesture (key=None → no coalescing
            # with anything else), pushed with the pre-drag state.
            self.push_undo()
            drag["moved"] = True
        mode = drag["mode"]
        if mode == "annotation":
            self._drag_annotation(drag, event)
            return
        if mode == "legend":
            self._drag_legend(drag, event)
            return
        if mode in ("grid-col", "grid-row"):
            self._drag_grid_boundary(drag, event)
            return

        # mpl event coords are in buffer pixels with y up — same convention
        # as figure fraction, so the conversion is a straight division.
        dxf = dx_px / self.canvas.fig.bbox.width
        dyf = dy_px / self.canvas.fig.bbox.height
        panel = self.figure_style.panels[drag["idx"]]
        x, y, w, h = drag["orig"]
        if mode == "move":
            nx, ny = x + dxf, y + dyf
            nx, ny, snap_lines = self._snap_move(drag["idx"], nx, ny, w, h, state=drag)
            panel.free_x = self._clamp01(nx)
            panel.free_y = self._clamp01(ny)
            self.canvas.set_snap_lines(snap_lines)
        else:
            self._resize_panel(drag["idx"], panel, drag["handle"], x, y, w, h, dxf, dyf, state=drag)
        # Instant feedback via the ghost rect; the real render trails at a
        # bounded rate.
        self.canvas.set_drag_ghost((panel.free_x, panel.free_y, panel.free_w, panel.free_h))
        self.render_throttled(120)

    def _open_axis_editor(self, panel_idx: int, axis_attr: str, kind: str) -> None:
        """Clicking an axis label or a tick number jumps to the 축·박스 tab
        with the matching field focused (label text vs tick font size)."""
        if panel_idx != self.current_panel_index:
            self.set_current_panel_index(panel_idx)
        self.tabs.setCurrentWidget(self.axis_panel)
        widget = getattr(
            self.axis_panel,
            f"{axis_attr}_label_edit" if kind == "label" else f"{axis_attr}_tick_size",
            None,
        )
        if widget is not None:
            self.axis_panel.reveal(widget)
            widget.setFocus()
            if hasattr(widget, "selectAll"):
                widget.selectAll()
        axis_names = {"x_axis": "X축", "y_axis": "Y축", "y2_axis": "Y2축"}
        kind_names = {"label": "라벨", "ticks": "눈금 숫자"}
        self.status_label.setText(
            tr("{} {} 편집 — 축·박스 탭").format(
                tr(axis_names.get(axis_attr, axis_attr)), tr(kind_names.get(kind, kind))
            )
        )

    # ------------------------------------------------------------ magnifier zoom
    def _start_zoom_drag(self, event) -> None:
        idx = self.canvas.panel_at(event)
        if idx is None:
            return
        panel = self.figure_style.panels[idx]
        if panel.projection != "rect" or panel.image_path or panel.y_break_enabled:
            self.status_label.setText(tr("영역 확대는 일반(rect) 패널 전용입니다 — 3D/polar/이미지/축자르기 제외."))
            return
        if idx != self.current_panel_index:
            self.set_current_panel_index(idx)
        ax = self.canvas._axes_by_panel.get(idx)
        if ax is None:
            return
        if getattr(event, "dblclick", False):
            # double-click = back to auto range
            self.push_undo()
            for axis_style in (panel.x_axis, panel.y_axis):
                axis_style.auto_range = True
                axis_style.min = None
                axis_style.max = None
            self.state_changed.emit()
            self.render()
            self.status_label.setText(tr("축 범위를 자동으로 복원했습니다."))
            return
        self._zoom_drag = {"idx": idx, "ax": ax, "x0": event.x, "y0": event.y}

    def _finish_zoom_drag(self, event) -> None:
        z, self._zoom_drag = self._zoom_drag, None
        self.canvas.set_zoom_rect(None)
        ex = getattr(event, "x", None) if event is not None else None
        ey = getattr(event, "y", None) if event is not None else None
        if ex is None or ey is None:
            return
        if abs(ex - z["x0"]) < 6 and abs(ey - z["y0"]) < 6:
            return  # click, not a box
        ax = z["ax"]
        if ax.figure is not self.canvas.fig:
            return  # panel was re-rendered mid-drag
        inv = ax.transData.inverted()
        (dx0, dy0) = inv.transform((z["x0"], z["y0"]))
        (dx1, dy1) = inv.transform((ex, ey))
        panel = self.figure_style.panels[z["idx"]]
        self.push_undo()
        panel.x_axis.auto_range = False
        panel.x_axis.min, panel.x_axis.max = sorted((float(dx0), float(dx1)))
        panel.y_axis.auto_range = False
        panel.y_axis.min, panel.y_axis.max = sorted((float(dy0), float(dy1)))
        self.state_changed.emit()
        self.render()
        self.status_label.setText(
            tr("영역 확대: X {}~{}, Y {}~{} (더블클릭=자동 범위 복원)").format(
                f"{panel.x_axis.min:g}", f"{panel.x_axis.max:g}",
                f"{panel.y_axis.min:g}", f"{panel.y_axis.max:g}",
            )
        )

    # ------------------------------------------------------------ grid boundary drag
    def _start_grid_boundary_drag(self, idx: int, handle: str, event) -> None:
        fs = self.figure_style
        rows, cols = fs.panel_rows, fs.panel_cols
        r, c = divmod(idx, cols)
        if handle in ("l", "r"):
            b = c - 1 if handle == "l" else c  # boundary between columns b, b+1
            ratios = list(fs.col_ratios) if len(fs.col_ratios) == cols else [1.0] * cols
            ax_a = self.canvas._axes_by_panel.get(r * cols + b)
            ax_b = self.canvas._axes_by_panel.get(r * cols + b + 1)
            if ax_a is None or ax_b is None:
                return
            pa, pb = ax_a.get_position(), ax_b.get_position()
            self._panel_drag = {
                "mode": "grid-col", "b": b, "ratios": ratios,
                "wa": pa.width, "wb": pb.width, "a0": pa.x0,
                "start": (event.x, event.y), "moved": False, "idx": idx,
            }
        else:
            b = r - 1 if handle == "t" else r  # boundary between rows b (top), b+1
            ratios = list(fs.row_ratios) if len(fs.row_ratios) == rows else [1.0] * rows
            ax_a = self.canvas._axes_by_panel.get(b * cols + c)
            ax_b = self.canvas._axes_by_panel.get((b + 1) * cols + c)
            if ax_a is None or ax_b is None:
                return
            pa, pb = ax_a.get_position(), ax_b.get_position()
            self._panel_drag = {
                "mode": "grid-row", "b": b, "ratios": ratios,
                "ha": pa.height, "hb": pb.height, "a1": pa.y1,
                "start": (event.x, event.y), "moved": False, "idx": idx,
            }

    def _drag_grid_boundary(self, drag, event) -> None:
        fs = self.figure_style
        ratios = list(drag["ratios"])
        b = drag["b"]
        if drag["mode"] == "grid-col":
            dxf = (event.x - drag["start"][0]) / self.canvas.fig.bbox.width
            wa, wb = drag["wa"], drag["wb"]
            wa2, wb2 = wa + dxf, wb - dxf
            # sticky magnet at equal column widths
            wa2, _hit = self._magnet(wa2, [(wa + wb) / 2.0], drag, "snap_gc")
            wb2 = wa + wb - wa2
            floor = 0.15 * (wa + wb)
            wa2 = min(max(wa2, floor), wa + wb - floor)
            wb2 = wa + wb - wa2
            ratios[b] = drag["ratios"][b] * wa2 / wa
            ratios[b + 1] = drag["ratios"][b + 1] * wb2 / wb
            fs.col_ratios = ratios
            self.canvas.set_snap_lines([("v", drag["a0"] + wa2)])
        else:
            dyf = (event.y - drag["start"][1]) / self.canvas.fig.bbox.height
            ha, hb = drag["ha"], drag["hb"]
            # row b is the *upper* row; moving the boundary up (dyf > 0)
            # shrinks it.
            ha2, hb2 = ha - dyf, hb + dyf
            # sticky magnet at equal row heights
            ha2, _hit = self._magnet(ha2, [(ha + hb) / 2.0], drag, "snap_gr")
            hb2 = ha + hb - ha2
            floor = 0.15 * (ha + hb)
            ha2 = min(max(ha2, floor), ha + hb - floor)
            hb2 = ha + hb - ha2
            ratios[b] = drag["ratios"][b] * ha2 / ha
            ratios[b + 1] = drag["ratios"][b + 1] * hb2 / hb
            fs.row_ratios = ratios
            self.canvas.set_snap_lines([("h", drag["a1"] - ha2)])
        self.render_throttled(120)

    def _drag_annotation(self, drag, event) -> None:
        ax = self.canvas._axes_by_panel.get(drag["idx"])
        panel = self.figure_style.panels[drag["idx"]]
        note = next((n for n in panel.annotations if n.id == drag["ann_id"]), None)
        if ax is None or note is None:
            return
        dx_, dy_ = ax.transData.inverted().transform((event.x, event.y))
        offx, offy = drag["grab_off"]
        note.x = float(dx_ - offx)
        note.y = float(dy_ - offy)
        self.render_throttled(80)

    def _drag_legend(self, drag, event) -> None:
        ax = self.canvas._axes_by_panel.get(drag["idx"])
        panel = self.figure_style.panels[drag["idx"]]
        if ax is None:
            return
        fx, fy = ax.transAxes.inverted().transform((event.x, event.y))
        offx, offy = drag["grab_off"]
        panel.legend.bbox_x = float(fx - offx)
        panel.legend.bbox_y = float(fy - offy)
        self.render_throttled(80)

    # ------------------------------------------------------------ snapping
    # Magnet feel: CATCH is the approach zone; once caught the value stays
    # locked until the cursor pulls RELEASE away (hysteresis). Without the
    # hysteresis a normal-speed drag hops straight across the catch zone
    # between two mouse events and the snap never visibly engages.
    _SNAP_TOL = 0.012
    _SNAP_RELEASE = 0.03

    def _magnet(self, raw: float, cands: list[float], state: dict | None, key: str,
                tol: float | None = None, release: float | None = None) -> tuple[float, float | None]:
        """Sticky magnet for one scalar. Returns (value, active_candidate).
        `state` is the live drag dict holding the currently-locked
        candidate under `key` (None → stateless, catch-zone only)."""
        tol = self._SNAP_TOL if tol is None else tol
        release = self._SNAP_RELEASE if release is None else release
        active = state.get(key) if state is not None else None
        if active is not None and abs(raw - active) < release:
            return active, active
        best = None
        for c in cands:
            d = abs(raw - c)
            if d < tol and (best is None or d < abs(raw - best)):
                best = c
        if state is not None:
            state[key] = best
        return (best, best) if best is not None else (raw, None)

    def _snap_candidates(self, skip_idx: int) -> tuple[list[float], list[float]]:
        """X and Y snap positions kept separate — mixing them made edges
        snap to other panels' *vertical* coordinates and vice versa."""
        xs = [0.0, 1.0]
        ys = [0.0, 1.0]
        for i, p in enumerate(self.figure_style.panels):
            if i == skip_idx:
                continue
            xs += [p.free_x, p.free_x + p.free_w]
            ys += [p.free_y, p.free_y + p.free_h]
        return xs, ys

    def _snap_move(self, idx: int, nx: float, ny: float, w: float, h: float, state: dict | None = None):
        """Magnet the moving panel's edges to other panels' edges and the
        figure borders (sticky). Returns adjusted (nx, ny) + guide lines."""
        xs, ys = self._snap_candidates(idx)
        lines: list[tuple[str, float]] = []
        # Both edges compete: offer left-edge and right-edge positions as
        # one candidate pool by snapping the *left* edge against xs plus
        # xs shifted by -w (which aligns the right edge).
        x_pool = xs + [c - w for c in xs]
        nx, hit = self._magnet(nx, x_pool, state, "snap_mx")
        if hit is not None:
            edge = hit if hit in xs else hit + w
            lines.append(("v", edge))
        y_pool = ys + [c - h for c in ys]
        ny, hit = self._magnet(ny, y_pool, state, "snap_my")
        if hit is not None:
            edge = hit if hit in ys else hit + h
            lines.append(("h", edge))
        return nx, ny, lines

    _MIN_PANEL_SIZE = 0.05

    def _resize_panel(self, idx: int, panel, handle: str, x, y, w, h, dxf, dyf, state: dict | None = None) -> None:
        """Edge/corner resize. Shift keeps the panel's aspect ratio; the
        edge or corner opposite the grabbed handle stays anchored."""
        w2, h2 = w, h
        if "r" in handle:
            w2 = w + dxf
        elif "l" in handle:
            w2 = w - dxf
        if "t" in handle:
            h2 = h + dyf
        elif "b" in handle:
            h2 = h - dyf

        if QGuiApplication.keyboardModifiers() & Qt.ShiftModifier and w > 0 and h > 0:
            # Shift = keep aspect ratio. The magnet still works: instead of
            # snapping an edge directly (which would break the ratio), the
            # *scale factor* snaps to values that make a moving edge align
            # or the size match another panel.
            has_h = "l" in handle or "r" in handle
            has_v = "t" in handle or "b" in handle
            if has_h and has_v:  # corner: follow the dominant axis
                s = w2 / w if abs(w2 / w - 1.0) >= abs(h2 / h - 1.0) else h2 / h
            elif has_h:
                s = w2 / w
            else:
                s = h2 / h

            xs, ys = self._snap_candidates(idx)
            size_w = [p.free_w for i, p in enumerate(self.figure_style.panels) if i != idx]
            size_h = [p.free_h for i, p in enumerate(self.figure_style.panels) if i != idx]
            s_cands: list[float] = []
            if "r" in handle:
                s_cands += [(c - x) / w for c in xs]
            elif "l" in handle:
                s_cands += [(x + w - c) / w for c in xs]
            if "t" in handle:
                s_cands += [(c - y) / h for c in ys]
            elif "b" in handle:
                s_cands += [(y + h - c) / h for c in ys]
            s_cands += [mw / w for mw in size_w] + [mh / h for mh in size_h]
            s_cands = [v for v in s_cands if v * w >= self._MIN_PANEL_SIZE and v * h >= self._MIN_PANEL_SIZE]
            # Same pixel feel as the plain magnet: tolerance in scale units
            # = edge tolerance divided by the panel dimension.
            dim = max(w, h)
            s, hit = self._magnet(s, s_cands, state, "snap_rs",
                                  tol=self._SNAP_TOL / dim, release=self._SNAP_RELEASE / dim)
            w2, h2 = w * s, h * s
            lines = []
            if hit is not None:
                if "r" in handle:
                    lines.append(("v", x + w2))
                elif "l" in handle:
                    lines.append(("v", x + w - w2))
                if "t" in handle:
                    lines.append(("h", y + h2))
                elif "b" in handle:
                    lines.append(("h", y + h - h2))
            self.canvas.set_snap_lines(lines)
        else:
            # Snap priority: edge alignment with neighbors/figure borders,
            # then size match (same width/height as another panel) so
            # multi-panel figures are easy to make uniform.
            xs, ys = self._snap_candidates(idx)
            size_w = [p.free_w for i, p in enumerate(self.figure_style.panels) if i != idx]
            size_h = [p.free_h for i, p in enumerate(self.figure_style.panels) if i != idx]
            lines: list[tuple[str, float]] = []
            if "r" in handle or "l" in handle:
                # One sticky magnet over a combined pool: candidate widths
                # from edge alignment (aligning the moving edge with xs)
                # and from size matching other panels' widths.
                if "r" in handle:
                    edge_widths = [c - x for c in xs]      # w that puts edge at c
                    edge_of = lambda wv: x + wv
                else:
                    edge_widths = [x + w - c for c in xs]
                    edge_of = lambda wv: x + w - wv
                pool = [v for v in edge_widths + size_w if v >= self._MIN_PANEL_SIZE]
                w2, hit = self._magnet(w2, pool, state, "snap_rw")
                if hit is not None:
                    lines.append(("v", edge_of(w2)))
            if "t" in handle or "b" in handle:
                if "t" in handle:
                    edge_heights = [c - y for c in ys]
                    edge_of = lambda hv: y + hv
                else:
                    edge_heights = [y + h - c for c in ys]
                    edge_of = lambda hv: y + h - hv
                pool = [v for v in edge_heights + size_h if v >= self._MIN_PANEL_SIZE]
                h2, hit = self._magnet(h2, pool, state, "snap_rh")
                if hit is not None:
                    lines.append(("h", edge_of(h2)))
            self.canvas.set_snap_lines(lines)

        w2 = max(w2, self._MIN_PANEL_SIZE)
        h2 = max(h2, self._MIN_PANEL_SIZE)
        panel.free_w = w2
        panel.free_h = h2
        # Left/bottom handles move the origin so the opposite side stays put.
        panel.free_x = self._clamp01(x + (w - w2) if "l" in handle else x)
        panel.free_y = self._clamp01(y + (h - h2) if "b" in handle else y)

    def _on_canvas_release(self, _event) -> None:
        if self._zoom_drag is not None:
            self._finish_zoom_drag(_event)
            return

        # 3D rotation finished: persist the new camera angles so the next
        # re-render (which rebuilds all axes) keeps the view — one undo
        # step per rotation gesture.
        if self._rotate3d is not None:
            info, self._rotate3d = self._rotate3d, None
            idx = info["idx"]
            ax = self.canvas._axes_by_panel.get(idx)
            if ax is not None and idx < len(self.figure_style.panels):
                new = (float(getattr(ax, "elev", info["old"][0])),
                       float(getattr(ax, "azim", info["old"][1])))
                if (abs(new[0] - info["old"][0]) > 1e-6 or abs(new[1] - info["old"][1]) > 1e-6):
                    panel = self.figure_style.panels[idx]
                    panel.view_elev, panel.view_azim = info["old"]
                    self.push_undo()
                    panel.view_elev, panel.view_azim = new
                    self.state_changed.emit()  # sync the 패널+ view spins
            return

        if self._panel_drag is not None and self._panel_drag["moved"]:
            # Final full-quality render, then sync the tab widgets (rect
            # spins / annotation coords / legend anchor) once.
            self.canvas.set_drag_ghost(None)
            self.canvas.set_snap_lines([])
            self.render()
            self.state_changed.emit()
        self._panel_drag = None
        self.canvas.set_drag_ghost(None)
        self.canvas.set_snap_lines([])

    # ------------------------------------------------------------ context menu
    def _show_panel_context_menu(self, event) -> None:
        idx = self.canvas.panel_at(event)
        if idx is None:
            return
        if idx != self.current_panel_index:
            self.set_current_panel_index(idx)

        free_mode = self.figure_style.layout_mode == "free"
        menu = QMenu(self)
        copy_act = menu.addAction(tr("패널 {} 스타일 복사").format(idx + 1))
        paste_act = menu.addAction(tr("패널 스타일 붙여넣기"))
        paste_act.setEnabled(self._panel_style_clipboard is not None)
        menu.addSeparator()
        dup_act = menu.addAction(tr("패널 복제 (스타일 그대로 새 패널)"))
        dup_act.setEnabled(free_mode)
        delete_act = menu.addAction(tr("패널 {} 삭제").format(idx + 1))
        delete_act.setEnabled(free_mode and len(self.figure_style.panels) > 1)
        reset_ratio_act = None
        if not free_mode:
            dup_act.setToolTip(tr("자유 배치 모드에서만 가능합니다 (그리드는 행x열이 고정)"))
            delete_act.setToolTip(tr("자유 배치 모드에서만 가능합니다 — 그리드는 행/열 수로 조절"))
            menu.addSeparator()
            reset_ratio_act = menu.addAction(tr("그리드 행/열 비율 초기화 (균등)"))
            reset_ratio_act.setEnabled(bool(self.figure_style.col_ratios or self.figure_style.row_ratios))

        chosen = menu.exec(QCursor.pos())
        if chosen is copy_act:
            self._panel_style_clipboard = copy.deepcopy(self.figure_style.panels[idx])
            self.status_label.setText(tr("패널 {} 스타일을 복사했습니다.").format(idx + 1))
        elif chosen is paste_act:
            self._paste_panel_style(idx)
        elif chosen is dup_act:
            self._duplicate_panel(idx)
        elif chosen is delete_act:
            self._delete_panel(idx)
        elif reset_ratio_act is not None and chosen is reset_ratio_act:
            self.push_undo()
            self.figure_style.col_ratios = []
            self.figure_style.row_ratios = []
            self.state_changed.emit()
            self.render()

    def _paste_panel_style(self, idx: int) -> None:
        src = self._panel_style_clipboard
        if src is None:
            return
        self.push_undo()
        target = self.figure_style.panels[idx]
        pasted = copy.deepcopy(src)
        # Style travels; the panel's own placement stays.
        pasted.free_x, pasted.free_y = target.free_x, target.free_y
        pasted.free_w, pasted.free_h = target.free_w, target.free_h
        self.figure_style.panels[idx] = pasted
        self.state_changed.emit()
        self.render()
        self.status_label.setText(tr("패널 {}에 스타일을 붙여넣었습니다.").format(idx + 1))

    def _on_panel_delete_key(self) -> None:
        if self.figure_style.layout_mode != "free":
            self.status_label.setText(tr("그리드 모드에서는 패널 삭제 대신 행/열 수를 줄이세요."))
            return
        if not self._selection_visible or len(self.figure_style.panels) <= 1:
            return
        self._delete_panel(min(self.current_panel_index, len(self.figure_style.panels) - 1))

    def _delete_panel(self, idx: int) -> None:
        from PySide6.QtWidgets import QMessageBox

        fs = self.figure_style
        if fs.layout_mode != "free" or len(fs.panels) <= 1:
            return
        affected = [s for s in self.series_list if s.panel == idx]
        if affected:
            reply = QMessageBox.question(
                self, tr("패널 삭제"),
                tr("패널 {}을(를) 삭제하면 이 패널의 시리즈 {}개도 함께 제거됩니다. 계속할까요?").format(
                    idx + 1, len(affected)
                ),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                return

        self.push_undo()
        fs.panels.pop(idx)
        fs.free_panel_count = len(fs.panels)
        self.series_list = [s for s in self.series_list if s.panel != idx]
        for s in self.series_list:
            if s.panel > idx:
                s.panel -= 1
        if self.selected_series_id not in {s.id for s in self.series_list}:
            self.select_series(None)
        self.current_panel_index = min(self.current_panel_index, len(fs.panels) - 1)
        self.state_changed.emit()
        self.render()
        self.status_label.setText(tr("패널 {}을(를) 삭제했습니다.").format(idx + 1))

    def _duplicate_panel(self, idx: int) -> None:
        self.push_undo()
        fs = self.figure_style
        clone = copy.deepcopy(fs.panels[idx])
        # Offset the copy a bit so it's visibly a new panel, and clamp.
        clone.free_x = self._clamp01(clone.free_x + 0.04)
        clone.free_y = self._clamp01(max(clone.free_y - 0.04, 0.0))
        fs.panels.append(clone)
        fs.free_panel_count = len(fs.panels)
        self.set_current_panel_index(len(fs.panels) - 1)
        self.state_changed.emit()
        self.render()
        self.status_label.setText(tr("패널 {}을(를) 복제했습니다 → 패널 {}.").format(idx + 1, len(fs.panels)))

    def _on_panel_nudge(self, dx: float, dy: float) -> None:
        if self.figure_style.layout_mode != "free":
            return
        idx = min(self.current_panel_index, len(self.figure_style.panels) - 1)
        panel = self.figure_style.panels[idx]
        # Rapid arrow presses coalesce into one undo step.
        self.push_undo(key=f"panel{idx}:nudge")
        panel.free_x = self._clamp01(panel.free_x + dx)
        panel.free_y = self._clamp01(panel.free_y + dy)
        self.state_changed.emit()
        self.render()

    def _show_latex_help(self) -> None:
        from app.latex_help import LatexHelpDialog

        if getattr(self, "_latex_dialog", None) is None:
            self._latex_dialog = LatexHelpDialog(self)
        self._latex_dialog.show()
        self._latex_dialog.raise_()
        self._latex_dialog.activateWindow()

    def copy_figure(self) -> None:
        self.canvas.copy_to_clipboard(dpi=self.figure_style.dpi)
        self.status_label.setText(tr("그림을 클립보드로 복사했습니다 ({} dpi).").format(self.figure_style.dpi))

    # ------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        toolbar = QToolBar("Main")
        toolbar.setMovable(False)
        self.addToolBar(toolbar)

        self.undo_action = toolbar.addAction("↺ 실행 취소", self.undo)
        self.undo_action.setShortcut(QKeySequence.Undo)
        self.undo_action.setEnabled(False)
        self.redo_action = toolbar.addAction("↻ 다시 실행", self.redo)
        self.redo_action.setShortcut(QKeySequence.Redo)
        self.redo_action.setEnabled(False)

        toolbar.addSeparator()
        copy_action = toolbar.addAction("그림 복사", self.copy_figure)
        copy_action.setShortcut(QKeySequence("Ctrl+Shift+C"))
        copy_action.setToolTip("현재 그림을 출력 DPI 해상도의 PNG로 클립보드에 복사 (Ctrl/Cmd+Shift+C)")

        latex_action = toolbar.addAction("𝑓ₓ 수식 문법", self._show_latex_help)
        latex_action.setToolTip("라벨/범례/주석에 쓸 수 있는 LaTeX(mathtext) 문법 모음 — 예시와 실제 렌더링")

        self.zoom_tool_action = toolbar.addAction("🔍 영역 확대")
        self.zoom_tool_action.setCheckable(True)
        self.zoom_tool_action.setToolTip(
            "돋보기: 그래프 위에서 사각형을 드래그하면 그 영역이 축 범위가 됩니다.\n"
            "더블클릭 = 자동 범위 복원. 토글 없이 Cmd/Ctrl+드래그로도 동작 (일반 패널 전용)"
        )
        self.zoom_tool_action.toggled.connect(self.canvas.set_zoom_tool)

        toolbar.addSeparator()
        toolbar.addWidget(QLabel(" 편집 패널: "))
        self.panel_combo = QComboBox()
        self.panel_combo.setToolTip("축·범례·주석 탭이 편집할 서브플롯 패널 선택")
        self.panel_combo.currentIndexChanged.connect(self._on_panel_combo)
        toolbar.addWidget(self.panel_combo)

        toolbar.addSeparator()
        toolbar.addWidget(QLabel(" 미리보기 확대: "))
        self.zoom_slider = QSlider(Qt.Horizontal)
        self.zoom_slider.setRange(40, 300)
        self.zoom_slider.setValue(100)
        self.zoom_slider.setFixedWidth(130)
        self.zoom_slider.setToolTip("화면 표시 배율만 바꿉니다 — 저장 파일에는 영향 없음")
        self.zoom_slider.valueChanged.connect(self._on_zoom_changed)
        toolbar.addWidget(self.zoom_slider)
        self.zoom_label = QLabel("100%")
        self.zoom_label.setFixedWidth(44)
        toolbar.addWidget(self.zoom_label)
        toolbar.addAction("창에 맞춤", self.zoom_fit)

        toolbar.addSeparator()
        self.data_panel_action = toolbar.addAction("◀ Data")
        self.data_panel_action.setCheckable(True)
        self.data_panel_action.setChecked(True)
        self.data_panel_action.setShortcut(QKeySequence("Ctrl+Shift+B"))
        self.data_panel_action.toggled.connect(self._toggle_data_panel)

        self.settings_search = QLineEdit()
        self.settings_search.setClearButtonEnabled(True)
        self.settings_search.setMaximumWidth(190)
        self.settings_search_model = QStringListModel(self)
        self.settings_completer = QCompleter(self.settings_search_model, self)
        self.settings_completer.setCaseSensitivity(Qt.CaseInsensitive)
        self.settings_completer.setFilterMode(Qt.MatchContains)
        self.settings_search.setCompleter(self.settings_completer)
        self.settings_search.returnPressed.connect(self._open_setting)
        self.settings_completer.activated.connect(self._open_setting)
        toolbar.addWidget(self.settings_search)
        self.settings_search_shortcut = QShortcut(QKeySequence("Ctrl+K"), self)
        self.settings_search_shortcut.activated.connect(self._focus_settings_search)

        self.lang_button = QToolButton()
        self.lang_button.setFixedWidth(42)
        self.lang_button.setPopupMode(QToolButton.InstantPopup)
        lang_menu = QMenu(self.lang_button)
        lang_menu.addAction("English", lambda: self._set_language("en"))
        lang_menu.addAction("한국어", lambda: self._set_language("ko"))
        self.lang_button.setMenu(lang_menu)
        i18n.mark_no_translate(self.lang_button)
        toolbar.addWidget(self.lang_button)
        self._refresh_language_button()

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)

        self.splitter = QSplitter(Qt.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self._layout_save_timer = QTimer(self)
        self._layout_save_timer.setSingleShot(True)
        self._layout_save_timer.setInterval(250)
        self._layout_save_timer.timeout.connect(self._save_workspace_layout)
        self.splitter.splitterMoved.connect(self._on_splitter_moved)
        root.addWidget(self.splitter, 1)

        self.data_panel = DataPanel(self)
        self.data_panel.setMinimumWidth(260)
        self.data_panel.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.splitter.addWidget(self.data_panel)

        self.canvas.setToolTip(
            "클릭: 패널 선택 (빈 곳 클릭 = 해제) · 곡선/막대 클릭: 시리즈 선택 · 주석·범례 드래그 이동\n"
            "우클릭: 스타일 복사/붙여넣기 · 복제 · 삭제 · Cmd/Ctrl+휠·핀치: 확대/축소\n"
            "3D 패널: 드래그=시점 회전 · Option+드래그=패널 이동\n"
            "그리드: 패널 사이 경계선 드래그로 행/열 크기 조절 (같은 크기에서 자석)\n"
            "자유 배치: 드래그 이동/크기 조절 (스냅: 정렬+크기 일치, Shift=비율 유지) · 방향키 이동 · Delete=삭제"
        )
        self.canvas_scroll = QScrollArea()
        self.canvas_scroll.setWidgetResizable(False)
        self.canvas_scroll.setAlignment(Qt.AlignCenter)
        self.canvas_scroll.setWidget(self.canvas)
        # Clicking the gray backdrop around the figure clears the panel
        # selection outline.
        self.canvas_scroll.viewport().installEventFilter(self)
        # Neutral backdrop so the white figure reads as a "page" in both
        # light and dark system themes.
        self.canvas_scroll.viewport().setBackgroundRole(QPalette.Mid)
        self.canvas_scroll.viewport().setAutoFillBackground(True)
        self.splitter.addWidget(self.canvas_scroll)

        self.tabs = QTabWidget()
        self.tabs.setMinimumWidth(300)
        # Long translated labels must not override the width chosen with the splitter.
        self.tabs.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.series_panel = SeriesStylePanel(self)
        self.axis_panel = AxisBoxPanel(self)
        self.tabs.addTab(self.series_panel, "시리즈")
        self.tabs.addTab(self.axis_panel, "축·박스")
        self.panel_plus_panel = PanelPlusPanel(self)
        self.tabs.addTab(self.panel_plus_panel, "패널+")
        self.legend_panel = LegendGridPanel(self)
        self.tabs.addTab(self.legend_panel, "범례·그리드")
        self.figure_panel = FigurePanel(self)
        self.tabs.addTab(self.figure_panel, "피겨·프리셋")
        self.annotation_panel = AnnotationPanel(self)
        self.tabs.addTab(self.annotation_panel, "주석")
        self.export_panel = ExportPanel(self)
        self.tabs.addTab(self.export_panel, "내보내기")
        self.splitter.addWidget(self.tabs)

        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setStretchFactor(2, 0)
        self._left_expanded_width = 340
        self._build_settings_search()
        QTimer.singleShot(0, self._restore_workspace_layout)

        self.status_label = QLabel("")
        self.statusBar().addWidget(self.status_label, 1)

        credit_label = QLabel("Figure Creator ver.7 made by Won-Young Choi (KIST)")
        credit_label.setStyleSheet("color: #999; padding: 0 8px;")
        self.statusBar().addPermanentWidget(credit_label)
