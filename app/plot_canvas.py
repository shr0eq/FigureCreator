"""Turns (FigureStyle, list[DataSeries], DataManager) into a rendered Matplotlib figure.

This module is deliberately the only place that talks to Matplotlib — the
rest of the app only edits the plain dataclasses in models.py. Call
`FigureCanvas.render(...)` any time state changes; it always does a full
clear + redraw, which is simple and fast enough for the data sizes this
tool targets (lab measurement files, not millions of points).

v2 changes vs v1:
- `preview_dpi` is an instance attribute (default 100) so the main window
  can drive a zoom slider; export DPI stays separate in FigureStyle.
- Empty state draws a hint instead of a bare axes.
- twinx (double-Y) hides the secondary axes' duplicate left/top/bottom
  spines, which double-drew when a custom spine width was set.
- copy_to_clipboard takes an optional dpi so the app can copy at export DPI.
"""

from __future__ import annotations

import math
import os

import matplotlib
import numpy as np
from PySide6.QtCore import QEvent, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen

matplotlib.use("QtAgg")

from matplotlib import image as mpimg
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from matplotlib.gridspec import GridSpec
from matplotlib.ticker import AutoMinorLocator, EngFormatter, FuncFormatter, MultipleLocator

# Registers the "3d" projection and makes sure PyInstaller bundles it.
from mpl_toolkits.mplot3d import Axes3D  # noqa: F401

from app.i18n import tr
from app.data_manager import DataManager
from app.fitting import fit_line_segments, linear_fit
from app.smoothing import catmull_rom, chaikin
from app.models import (
    LINE_STYLES,
    MARKER_SHAPES,
    SIDES,
    AxisStyle,
    DataSeries,
    FigureStyle,
    PanelStyle,
)


class FigureCanvas(FigureCanvasQTAgg):
    # The on-screen preview renders at `preview_dpi`, decoupled from
    # figure_style.dpi (export-only). The widget's pixel size is fixed to
    # exactly width_in * preview_dpi so fonts/markers/lines (all specified
    # in points) always look proportionally correct — WYSIWYG at any zoom.

    # Interactive canvas (v4): the main window listens to these instead of
    # the canvas knowing anything about app state.
    zoom_step_requested = Signal(int)  # Cmd/Ctrl+wheel: +1 = zoom in
    pinch_zoom = Signal(float)  # macOS trackpad pinch, fractional delta
    panel_nudge = Signal(float, float)  # arrow keys, figure-fraction dx/dy
    panel_delete_requested = Signal()  # Delete/Backspace on the canvas

    def __init__(self, parent=None):
        self.fig = Figure()
        super().__init__(self.fig)
        if parent is not None:
            self.setParent(parent)
        self.last_error: str | None = None
        self.preview_dpi: int = 100
        # (mtime, array) per path — external panel images are re-read only
        # when the file on disk actually changes, not on every re-render.
        self._image_cache: dict[str, tuple[float, np.ndarray]] = {}
        # Rebuilt on every render: which axes belongs to which panel, so
        # mouse clicks can be resolved to a panel index.
        self._panel_by_axes: dict = {}
        self._axes_by_panel: dict = {}
        self._free_rects: dict[int, tuple[float, float, float, float]] = {}
        self._grid_shape: tuple[int, int] | None = None  # (rows, cols) in grid mode
        self._highlight_panel: int | None = None
        self._hover_cursor = False
        # Draggable artists, rebuilt each render: annotations and legends
        # so the mouse can grab them directly.
        self._annotation_artists: list[tuple[object, int, str]] = []  # (artist, panel_idx, annotation_id)
        self._legend_by_panel: dict[int, object] = {}
        self._y2_axes: dict[int, object] = {}  # twinx axes, for y2 label hit tests
        # Broken-Y panels: panel_idx → the upper segment axes (the lower
        # one is the panel's main axes in _axes_by_panel).
        self._broken_tops: dict[int, object] = {}
        # colorbar axes → owning series id (click → jump to 매핑·3D page)
        self._colorbar_axes: dict = {}
        # extra clickable axis texts (e.g. Origin-style outside r-labels):
        # (artist, panel_idx, axis_attr, kind)
        self._axis_text_artists: list = []
        # Active snap guides (("v"|"h", figure fraction)) drawn during drags.
        self._snap_lines: list[tuple[str, float]] = []
        # Target rect (figure fraction) shown while a panel drag is in
        # flight — pure Qt overlay, so it follows the mouse with zero lag
        # even when the matplotlib re-render is throttled behind it.
        self._drag_ghost: tuple[float, float, float, float] | None = None
        # Rubber-band rect for the magnifier tool, in buffer px (y-up).
        self._zoom_rect: tuple[float, float, float, float] | None = None
        self._zoom_tool = False
        # v5 fix: matplotlib only sets a focus policy when the canvas runs
        # inside its own FigureManager window. Embedded directly (our
        # case) the default is NoFocus, so clicks never focused the canvas
        # and arrow keys went to the surrounding QScrollArea instead of
        # the panel-nudge handler.
        self.setFocusPolicy(Qt.ClickFocus)

    # ------------------------------------------------------------ public API
    def render(self, figure_style: FigureStyle, series_list: list[DataSeries], data_manager: DataManager) -> None:
        self.last_error = None
        matplotlib.rcParams["font.family"] = figure_style.font_family

        self._panel_by_axes.clear()
        self._axes_by_panel.clear()
        self._free_rects.clear()
        self._annotation_artists.clear()
        self._legend_by_panel.clear()
        self._y2_axes.clear()
        self._broken_tops.clear()
        self._colorbar_axes.clear()
        self._axis_text_artists.clear()

        self.fig.clear()

        # Qt's convention: widget_logical_px = fig_inches * dpi / device_pixel_ratio
        # (see FigureCanvasQT.resizeEvent). On a Retina display (ratio=2) the
        # figure dpi must therefore include the ratio, otherwise the Agg buffer
        # comes out at half the widget size and — because the canvas is a
        # WA_OpaquePaintEvent widget that never clears its background — the
        # uncovered area shows stale-framebuffer garbage. That was the "그림이
        # 깨져서 다른 데 가버리는" artifact.
        ratio = float(getattr(self, "device_pixel_ratio", 1.0) or 1.0)
        self.fig.set_dpi(self.preview_dpi * ratio)

        # Fix the widget size *before* drawing so the resize event (which
        # recomputes the figure size from widget px — consistently, thanks to
        # the dpi above) has settled by the time we render the final buffer.
        px_w = max(1, round(figure_style.width_in * self.preview_dpi))
        px_h = max(1, round(figure_style.height_in * self.preview_dpi))
        if (self.width(), self.height()) != (px_w, px_h):
            self.setFixedSize(px_w, px_h)
        self.fig.set_size_inches(figure_style.width_in, figure_style.height_in, forward=False)

        if figure_style.layout_mode == "free":
            self._render_free_layout(figure_style, series_list, data_manager)
            return

        rows, cols = figure_style.panel_rows, figure_style.panel_cols
        self._grid_shape = (rows, cols)
        joined_x = figure_style.share_x and figure_style.share_joined
        joined_y = figure_style.share_y and figure_style.share_joined
        gridspec_kw = {}
        if len(figure_style.col_ratios) == cols and all(r > 0 for r in figure_style.col_ratios):
            gridspec_kw["width_ratios"] = list(figure_style.col_ratios)
        if len(figure_style.row_ratios) == rows and all(r > 0 for r in figure_style.row_ratios):
            gridspec_kw["height_ratios"] = list(figure_style.row_ratios)
        # Panels can have different projections (rect/polar/3d), which
        # fig.subplots can't mix — build the grid axis-by-axis instead.
        # Axis sharing only links the rectilinear panels.
        gs = GridSpec(rows, cols, figure=self.fig, **gridspec_kw)
        axes = [[None] * cols for _ in range(rows)]
        share_ref = None
        for panel_idx in range(rows * cols):
            r, c = divmod(panel_idx, cols)
            panel = figure_style.panels[panel_idx] if panel_idx < len(figure_style.panels) else None
            proj = panel.projection if panel is not None else "rect"
            if panel is not None and self._panel_wants_break(panel):
                # Broken Y: split this grid cell into two stacked segments.
                # Such a panel opts out of cross-panel axis sharing.
                sub = gs[r, c].subgridspec(2, 1, hspace=0.1)
                ax_top = self.fig.add_subplot(sub[0])
                ax = self.fig.add_subplot(sub[1], sharex=ax_top)
                self._broken_tops[panel_idx] = ax_top
                self._panel_by_axes[ax_top] = panel_idx
                axes[r][c] = ax
                continue
            kwargs = {}
            if proj in ("polar", "3d"):
                kwargs["projection"] = proj
            else:
                if figure_style.share_x and share_ref is not None:
                    kwargs["sharex"] = share_ref
                if figure_style.share_y and share_ref is not None:
                    kwargs["sharey"] = share_ref
            ax = self.fig.add_subplot(gs[r, c], **kwargs)
            if proj not in ("polar", "3d") and share_ref is None:
                share_ref = ax
            axes[r][c] = ax

        for panel_idx, panel_style in enumerate(figure_style.panels):
            r, c = divmod(panel_idx, cols)
            ax = axes[r][c]
            self._panel_by_axes[ax] = panel_idx
            self._axes_by_panel[panel_idx] = ax
            panel_series = [s for s in series_list if s.panel == panel_idx and s.style.visible]
            try:
                self._render_panel(ax, panel_style, panel_series, data_manager)
            except Exception as exc:  # keep one bad series from blanking the whole figure
                self.last_error = str(exc)
                # English on purpose: this text renders inside the matplotlib
                # canvas whose font (e.g. Arial) usually has no Hangul glyphs.
                getattr(ax, "text2D", ax.text)(0.5, 0.5, f"Error: {exc}", ha="center", va="center", transform=ax.transAxes, color="red")

            # Sharing links the actual axis limits (zoom/range move together);
            # this just hides the now-redundant tick numbers on interior
            # panels so they don't clutter the shared boundary. Rect only —
            # polar/3d panels don't participate in sharing.
            if ax.name != "rectilinear":
                continue
            if figure_style.share_x and r != rows - 1:
                ax.tick_params(axis="x", labelbottom=False)
                if joined_x:
                    # Joined (Origin-style merged) look: the shared axis label
                    # appears once on the outside only.
                    ax.set_xlabel("")
            if figure_style.share_y and c != 0:
                ax.tick_params(axis="y", labelleft=False)
                if joined_y:
                    ax.set_ylabel("")

        if not series_list and not any(p.image_path for p in figure_style.panels):
            # English on purpose: the figure font (e.g. Arial) usually has no
            # Hangul glyphs, and this hint renders inside the matplotlib canvas.
            hint_ax = axes[0][0]
            getattr(hint_ax, "text2D", hint_ax.text)(
                0.5, 0.5, "Open a data file and add a series to start",
                ha="center", va="center", transform=hint_ax.transAxes,
                color="#aaaaaa", fontsize=11,
            )

        # Some errors (e.g. a tick locator exploding into too many ticks)
        # only surface at draw time; catch them so a bad setting shows up in
        # the status bar instead of crashing the app. The canvas keeps its
        # previous image until the setting is fixed.
        try:
            self.fig.tight_layout()
            # tight_layout recomputes hspace/wspace, so the requested inner
            # spacing must be re-applied afterwards — this is also what makes
            # joined mode's zero gap actually stick.
            if rows > 1 or cols > 1:
                self.fig.subplots_adjust(
                    hspace=0.0 if joined_x else figure_style.hspace,
                    wspace=0.0 if joined_y else figure_style.wspace,
                )
            self._apply_manual_image_zoom(
                lambda idx: axes[idx // cols][idx % cols] if idx < rows * cols else None,
                figure_style,
            )
            self.draw()
            # Post-draw passes (tick positions are only final after the
            # draw above): BUG-01 joined-boundary duplicate labels, and
            # Origin-style outside polar r-labels. Redraw once if needed.
            redraw = False
            if joined_x or joined_y:
                redraw |= self._hide_joined_edge_labels(axes, rows, cols, joined_x, joined_y)
            redraw |= self._post_polar_outside_labels(figure_style)
            if redraw:
                self.draw()
        except Exception as exc:
            self.last_error = str(exc)

    # ------------------------------------------------------------ free layout
    def _render_free_layout(self, figure_style: FigureStyle, series_list: list[DataSeries], data_manager: DataManager) -> None:
        """Every panel gets its own [x, y, w, h] rect in figure fraction —
        e.g. one big panel on the left plus two stacked on the right.
        tight_layout is deliberately skipped: the rects are exactly what
        the user asked for."""
        self._grid_shape = None
        first_ax = None
        free_axes: list = []
        for panel_idx, panel_style in enumerate(figure_style.panels):
            w = min(max(panel_style.free_w, 0.02), 1.0)
            h = min(max(panel_style.free_h, 0.02), 1.0)
            x = min(max(panel_style.free_x, 0.0), 0.98)
            y = min(max(panel_style.free_y, 0.0), 0.98)
            if self._panel_wants_break(panel_style):
                gap = 0.08 * h
                seg = (h - gap) / 2.0
                ax_top = self.fig.add_axes([x, y + seg + gap, w, seg])
                ax = self.fig.add_axes([x, y, w, seg], sharex=ax_top)
                self._broken_tops[panel_idx] = ax_top
                self._panel_by_axes[ax_top] = panel_idx
            else:
                proj_kw = (
                    {"projection": panel_style.projection}
                    if panel_style.projection in ("polar", "3d") else {}
                )
                ax = self.fig.add_axes([x, y, w, h], **proj_kw)
            free_axes.append(ax)
            self._panel_by_axes[ax] = panel_idx
            self._axes_by_panel[panel_idx] = ax
            self._free_rects[panel_idx] = (x, y, w, h)
            if first_ax is None:
                first_ax = ax
            panel_series = [s for s in series_list if s.panel == panel_idx and s.style.visible]
            try:
                self._render_panel(ax, panel_style, panel_series, data_manager, free_layout=True)
            except Exception as exc:
                self.last_error = str(exc)
                getattr(ax, "text2D", ax.text)(0.5, 0.5, f"Error: {exc}", ha="center", va="center", transform=ax.transAxes, color="red")

        if not series_list and not any(p.image_path for p in figure_style.panels) and first_ax is not None:
            getattr(first_ax, "text2D", first_ax.text)(
                0.5, 0.5, "Open a data file and add a series to start",
                ha="center", va="center", transform=first_ax.transAxes,
                color="#aaaaaa", fontsize=11,
            )
        try:
            self._apply_manual_image_zoom(
                lambda idx: free_axes[idx] if idx < len(free_axes) else None,
                figure_style,
                anchor_sw=True,
            )
            self.draw()
            if self._post_polar_outside_labels(figure_style):
                self.draw()
        except Exception as exc:
            self.last_error = str(exc)

    # ------------------------------------------------------------ BUG-01 helpers
    def _hide_joined_edge_labels(self, axes, rows: int, cols: int, joined_x: bool, joined_y: bool) -> bool:
        """For each interior junction, exactly one of the two colliding
        labels is hidden (the lower/left panel keeps the outer one), so the
        boundary still reads one number instead of two overlapping."""
        changed = False
        for r in range(rows):
            for c in range(cols):
                ax = axes[r][c]
                if joined_x and r > 0:  # a panel sits above → drop this panel's top y label
                    changed |= self._hide_edge_tick_label(ax.yaxis, ax.get_ylim())
                if joined_y and c < cols - 1:  # a panel sits to the right → drop this panel's right x label
                    changed |= self._hide_edge_tick_label(ax.xaxis, ax.get_xlim())
        return changed

    @staticmethod
    def _hide_edge_tick_label(axis_obj, lims) -> bool:
        lo, hi = sorted(lims)
        span = (hi - lo) or 1.0
        changed = False
        for tick in axis_obj.get_major_ticks():
            if abs(tick.get_loc() - hi) < 1e-6 * span:
                tick.label1.set_visible(False)
                tick.label2.set_visible(False)
                changed = True
        return changed

    # ------------------------------------------------------------ interaction
    def panel_at(self, mpl_event) -> int | None:
        """Resolve a matplotlib mouse event to a panel index. Falls back to
        the raw free-layout rects for clicks that land in the margin of an
        aspect-shrunk image panel (inaxes only covers the visible box)."""
        ax = getattr(mpl_event, "inaxes", None)
        if ax is not None and ax in self._panel_by_axes:
            return self._panel_by_axes[ax]
        if self._free_rects and mpl_event.x is not None and mpl_event.y is not None:
            xf, yf = self.fig.transFigure.inverted().transform((mpl_event.x, mpl_event.y))
            for idx, (x, y, w, h) in self._free_rects.items():
                if x <= xf <= x + w and y <= yf <= y + h:
                    return idx
        return None

    def handle_at(self, mpl_event) -> tuple[int, str] | None:
        """Resize-handle hit test. Free layout: 8 handles per panel.
        Grid: interior row/column boundaries. Returns (panel_idx, handle)
        with handle in l/r/t/b (+corners in free mode), or None.
        mpl event coords are buffer pixels, y-up — same frame as fig.bbox."""
        if mpl_event.x is None or mpl_event.y is None:
            return None
        if not self._free_rects and self._grid_shape is None:
            return None
        return self._handle_at_buffer(mpl_event.x, mpl_event.y)

    def _handle_at_buffer(self, bx: float, by: float) -> tuple[int, str] | None:
        """Free mode: 8 handles per panel. Grid mode: only the *shared*
        boundaries between rows/columns are grabbable (no corners, no
        outer edges) — dragging them re-balances the col/row ratios."""
        if not self._axes_by_panel:
            return None
        W, H = self.fig.bbox.width, self.fig.bbox.height
        tol = 8.0 * float(getattr(self, "device_pixel_ratio", 1.0) or 1.0)
        # Check the selected panel first so its handles win when panels
        # overlap.
        order = sorted(self._axes_by_panel, key=lambda i: i != self._highlight_panel)
        for idx in order:
            ax = self._axes_by_panel[idx]
            try:
                pos = ax.get_position(original=bool(self._free_rects))
            except Exception:
                continue
            x0, y0, x1, y1 = pos.x0 * W, pos.y0 * H, pos.x1 * W, pos.y1 * H
            in_x = x0 - tol <= bx <= x1 + tol
            in_y = y0 - tol <= by <= y1 + tol
            near_t = in_x and abs(by - y1) <= tol
            near_b = in_x and abs(by - y0) <= tol
            near_l = in_y and abs(bx - x0) <= tol
            near_r = in_y and abs(bx - x1) <= tol
            if self._grid_shape is not None:
                rows, cols = self._grid_shape
                r, c = divmod(idx, cols)
                # interior boundaries only; column boundary wins at corners
                if near_l and c > 0:
                    return idx, "l"
                if near_r and c < cols - 1:
                    return idx, "r"
                if near_t and r > 0:
                    return idx, "t"
                if near_b and r < rows - 1:
                    return idx, "b"
                continue
            handle = ""
            if near_t:
                handle += "t"
            elif near_b:
                handle += "b"
            if near_l:
                handle += "l"
            elif near_r:
                handle += "r"
            if handle:
                return idx, handle
        return None

    _HANDLE_CURSORS = {
        "l": Qt.SizeHorCursor, "r": Qt.SizeHorCursor,
        "t": Qt.SizeVerCursor, "b": Qt.SizeVerCursor,
        "tl": Qt.SizeFDiagCursor, "br": Qt.SizeFDiagCursor,
        "tr": Qt.SizeBDiagCursor, "bl": Qt.SizeBDiagCursor,
    }

    def mouseMoveEvent(self, event) -> None:
        super().mouseMoveEvent(event)
        if self._zoom_tool:
            return  # crosshair stays while the magnifier tool is active
        # Hover feedback: resize cursors near grabbable edges (free-mode
        # panel borders, grid-mode shared boundaries); open hand inside a
        # movable (free-mode) panel.
        if not self._free_rects and self._grid_shape is None:
            if self._hover_cursor:
                self.unsetCursor()
                self._hover_cursor = False
            return
        ratio = float(getattr(self, "device_pixel_ratio", 1.0) or 1.0)
        pos = event.position()
        bx = pos.x() * ratio
        by = self.fig.bbox.height - pos.y() * ratio
        hit = self._handle_at_buffer(bx, by)
        if hit is not None:
            self.setCursor(self._HANDLE_CURSORS[hit[1]])
            self._hover_cursor = True
            return
        W, H = self.fig.bbox.width, self.fig.bbox.height
        inside_free = any(
            x * W <= bx <= (x + w) * W and y * H <= by <= (y + h) * H
            for x, y, w, h in self._free_rects.values()
        )
        if inside_free:
            self.setCursor(Qt.OpenHandCursor)
            self._hover_cursor = True
        elif self._hover_cursor:
            self.unsetCursor()
            self._hover_cursor = False

    def mousePressEvent(self, event) -> None:
        # ClickFocus only works when the click is *accepted* with focus —
        # take it explicitly so arrow keys always reach keyPressEvent.
        self.setFocus(Qt.MouseFocusReason)
        super().mousePressEvent(event)

    def annotation_at(self, mpl_event) -> tuple[int, str] | None:
        """(panel_idx, annotation_id) for the topmost annotation under the
        cursor, or None. Reversed so later (drawn-on-top) notes win."""
        for artist, panel_idx, ann_id in reversed(self._annotation_artists):
            try:
                if artist.contains(mpl_event)[0]:
                    return panel_idx, ann_id
            except Exception:
                continue
        return None

    def legend_at(self, mpl_event) -> int | None:
        """Panel index whose legend is under the cursor, or None."""
        for panel_idx, leg in self._legend_by_panel.items():
            try:
                if leg is not None and leg.contains(mpl_event)[0]:
                    return panel_idx
            except Exception:
                continue
        return None

    def axis_target_at(self, mpl_event) -> tuple[int, str, str] | None:
        """Hit test for axis decorations: returns (panel_idx, axis_attr,
        kind) with axis_attr in x_axis/y_axis/y2_axis and kind in
        label/ticks — so a click can jump straight to the matching
        editor field in the 축·박스 tab."""
        for artist, idx, attr, kind in self._axis_text_artists:
            try:
                if artist.contains(mpl_event)[0]:
                    return idx, attr, kind
            except Exception:
                continue
        checks = []
        for idx, ax in self._axes_by_panel.items():
            checks.append((idx, "x_axis", ax.xaxis))
            checks.append((idx, "y_axis", ax.yaxis))
            if hasattr(ax, "zaxis"):  # 3D panel
                checks.append((idx, "z_axis", ax.zaxis))
        for idx, ax2 in self._y2_axes.items():
            checks.append((idx, "y2_axis", ax2.yaxis))
        for idx, attr, axis_obj in checks:
            try:
                if axis_obj.label.get_text() and axis_obj.label.contains(mpl_event)[0]:
                    return idx, attr, "label"
            except Exception:
                continue
        for idx, attr, axis_obj in checks:
            try:
                for tick_label in axis_obj.get_ticklabels():
                    if tick_label.get_visible() and tick_label.contains(mpl_event)[0]:
                        return idx, attr, "ticks"
            except Exception:
                continue
        return None

    def colorbar_at(self, mpl_event) -> str | None:
        """Series id whose colorbar (bar area, tick numbers or label) is
        under the cursor — clicking it jumps to the 매핑·3D page."""
        ax = getattr(mpl_event, "inaxes", None)
        if ax is not None and ax in self._colorbar_axes:
            return self._colorbar_axes[ax]
        for cax, sid in self._colorbar_axes.items():
            try:
                for tick_label in cax.yaxis.get_ticklabels():
                    if tick_label.contains(mpl_event)[0]:
                        return sid
                if cax.yaxis.label.get_text() and cax.yaxis.label.contains(mpl_event)[0]:
                    return sid
            except Exception:
                continue
        return None

    def series_at(self, mpl_event) -> str | None:
        """Series id of the plotted line/marker/bar under the cursor."""
        ax = getattr(mpl_event, "inaxes", None)
        if ax is None:
            return None
        for artist in ax.get_children():
            gid = artist.get_gid()
            if not gid or gid.startswith("ann:"):
                continue
            try:
                if artist.contains(mpl_event)[0]:
                    return gid
            except Exception:
                continue
        return None

    def legend_center_axes_frac(self, panel_idx: int) -> tuple[float, float] | None:
        """Current legend center in axes-fraction coords — lets a drag
        keep the grab offset instead of snapping the center to the cursor."""
        leg = self._legend_by_panel.get(panel_idx)
        ax = self._axes_by_panel.get(panel_idx)
        if leg is None or ax is None:
            return None
        try:
            bbox = leg.get_window_extent(self.get_renderer())
            cx, cy = (bbox.x0 + bbox.x1) / 2.0, (bbox.y0 + bbox.y1) / 2.0
            fx, fy = ax.transAxes.inverted().transform((cx, cy))
            return float(fx), float(fy)
        except Exception:
            return None

    def set_snap_lines(self, lines: list[tuple[str, float]]) -> None:
        if lines != self._snap_lines:
            self._snap_lines = list(lines)
            self.update()

    def set_drag_ghost(self, rect: tuple[float, float, float, float] | None) -> None:
        if rect != self._drag_ghost:
            self._drag_ghost = rect
            self.update()

    def set_zoom_rect(self, rect: tuple[float, float, float, float] | None) -> None:
        if rect != self._zoom_rect:
            self._zoom_rect = rect
            self.update()

    def set_zoom_tool(self, active: bool) -> None:
        self._zoom_tool = active
        if active:
            self.setCursor(Qt.CrossCursor)
            self._hover_cursor = True
        else:
            self.unsetCursor()
            self._hover_cursor = False

    def set_highlight_panel(self, panel_idx: int | None) -> None:
        """Preview-only selection outline (drawn as a Qt overlay in
        paintEvent, so exports/clipboard never contain it)."""
        if panel_idx != self._highlight_panel:
            self._highlight_panel = panel_idx
            self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self._zoom_rect is not None:
            ratio = float(getattr(self, "device_pixel_ratio", 1.0) or 1.0)
            H = self.fig.bbox.height
            x0, y0, x1, y1 = self._zoom_rect
            lx0, lx1 = sorted((x0 / ratio, x1 / ratio))
            ly0, ly1 = sorted(((H - y0) / ratio, (H - y1) / ratio))
            painter = QPainter(self)
            color = self.palette().highlight().color()
            pen = QPen(color)
            pen.setWidthF(1.2)
            pen.setStyle(Qt.DashLine)
            painter.setPen(pen)
            fill = QColor(color)
            fill.setAlpha(24)
            painter.setBrush(fill)
            painter.drawRect(QRectF(lx0, ly0, lx1 - lx0, ly1 - ly0))
            painter.end()
        if self._drag_ghost is not None:
            painter = QPainter(self)
            color = self.palette().highlight().color()
            pen = QPen(color)
            pen.setWidthF(2.0)
            painter.setPen(pen)
            fill = QColor(color)
            fill.setAlpha(28)
            painter.setBrush(fill)
            gx, gy, gw, gh = self._drag_ghost
            w, h = self.width(), self.height()
            painter.drawRect(QRectF(gx * w, (1.0 - gy - gh) * h, gw * w, gh * h))
            painter.end()
        if self._snap_lines:
            painter = QPainter(self)
            pen = QPen(self.palette().highlight().color())
            pen.setWidthF(1.0)
            painter.setPen(pen)
            w, h = self.width(), self.height()
            for orient, frac in self._snap_lines:
                if orient == "v":
                    x_px = round(frac * w)
                    painter.drawLine(x_px, 0, x_px, h)
                else:
                    y_px = round((1.0 - frac) * h)
                    painter.drawLine(0, y_px, w, y_px)
            painter.end()
        idx = self._highlight_panel
        ax = self._axes_by_panel.get(idx) if idx is not None else None
        if ax is None or ax.figure is not self.fig:
            return
        try:
            pos = ax.get_position(original=bool(self._free_rects))
            top_ax = self._broken_tops.get(idx)
            if top_ax is not None:  # broken Y: outline both segments
                top_pos = top_ax.get_position(original=bool(self._free_rects))
                x0 = min(pos.x0, top_pos.x0); x1 = max(pos.x1, top_pos.x1)
                y0 = min(pos.y0, top_pos.y0); y1 = max(pos.y1, top_pos.y1)
            else:
                x0, x1, y0, y1 = pos.x0, pos.x1, pos.y0, pos.y1
        except Exception:
            return
        w, h = self.width(), self.height()
        rect = QRectF(x0 * w, (1.0 - y1) * h, (x1 - x0) * w, (y1 - y0) * h)
        painter = QPainter(self)
        color = self.palette().highlight().color()
        pen = QPen(color)
        pen.setWidthF(1.5)
        pen.setStyle(Qt.DashLine)
        painter.setPen(pen)
        outline = rect.adjusted(-2, -2, 2, 2)
        painter.drawRect(outline)
        if self._free_rects:
            # Free layout: draw the 8 resize handles so the affordance is
            # visible, matching the edge/corner hit zones.
            painter.setPen(QPen(color, 1))
            painter.setBrush(color)
            s = 3.0
            xs = (outline.left(), outline.center().x(), outline.right())
            ys = (outline.top(), outline.center().y(), outline.bottom())
            for i, hx in enumerate(xs):
                for j, hy in enumerate(ys):
                    if i == 1 and j == 1:
                        continue
                    painter.drawRect(QRectF(hx - s, hy - s, 2 * s, 2 * s))
        painter.end()

    def wheelEvent(self, event) -> None:
        # Cmd(mac)/Ctrl+wheel = preview zoom. Qt on macOS reports Command
        # as ControlModifier, so checking both covers every platform. A
        # plain wheel/two-finger scroll is ignored on purpose → the
        # surrounding QScrollArea scrolls instead.
        if event.modifiers() & (Qt.ControlModifier | Qt.MetaModifier):
            # BUG-03: with a modifier held macOS may transpose the wheel
            # delta onto the X axis (and mice report angleDelta only,
            # trackpads pixelDelta only) — check all four before giving up.
            delta = (
                event.angleDelta().y() or event.angleDelta().x()
                or event.pixelDelta().y() or event.pixelDelta().x()
            )
            if delta:
                self.zoom_step_requested.emit(1 if delta > 0 else -1)
            event.accept()
            return
        event.ignore()

    def event(self, ev) -> bool:
        # macOS trackpad pinch arrives as a native gesture, not a wheel.
        if ev.type() == QEvent.NativeGesture and ev.gestureType() == Qt.ZoomNativeGesture:
            self.pinch_zoom.emit(float(ev.value()))
            return True
        return super().event(ev)

    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key in (Qt.Key_Delete, Qt.Key_Backspace):
            self.panel_delete_requested.emit()
            event.accept()
            return
        if key in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down):
            mods = event.modifiers()
            step = 0.01
            if mods & Qt.ShiftModifier:
                step = 0.05
            elif mods & Qt.AltModifier:
                step = 0.002
            dx = step if key == Qt.Key_Right else -step if key == Qt.Key_Left else 0.0
            dy = step if key == Qt.Key_Up else -step if key == Qt.Key_Down else 0.0
            self.panel_nudge.emit(dx, dy)
            event.accept()
            return
        super().keyPressEvent(event)

    def copy_to_clipboard(self, dpi: int | None = None) -> None:
        import io

        from PySide6.QtGui import QGuiApplication, QImage

        buf = io.BytesIO()
        self.fig.savefig(buf, format="png", dpi=dpi or self.fig.dpi)
        buf.seek(0)
        image = QImage.fromData(buf.getvalue(), "PNG")
        QGuiApplication.clipboard().setImage(image)

    # ------------------------------------------------------------ panel render
    def _render_panel(self, ax, panel_style: PanelStyle, panel_series: list[DataSeries], data_manager: DataManager, free_layout: bool = False) -> None:
        # Image panel: the panel shows an external picture (device sketch,
        # TEM image...) instead of plotted data. Frame/ticks are hidden;
        # panel label, title and annotations still apply on top.
        if panel_style.image_path:
            self._render_image_panel(ax, panel_style, free_layout)
            self._apply_annotations(ax, panel_style)
            self._apply_panel_label(ax, panel_style)
            if panel_style.title:
                ax.set_title(panel_style.title, fontsize=panel_style.title_font_size)
            return

        if panel_style.projection == "3d":
            self._render_panel_3d(ax, panel_style, panel_series, data_manager)
            return
        if panel_style.projection == "polar":
            self._render_panel_polar(ax, panel_style, panel_series, data_manager)
            return
        broken_top = self._broken_tops.get(self._panel_by_axes.get(ax))
        if broken_top is not None:
            self._render_panel_broken(ax, broken_top, panel_style, panel_series, data_manager)
            return

        primary = [s for s in panel_series if s.y_axis == 0]
        secondary = [s for s in panel_series if s.y_axis == 1]

        ax2 = ax.twinx() if secondary else None
        if ax2 is not None and ax in self._panel_by_axes:
            # twinx sits on top of ax and swallows mouse hits — map it to
            # the same panel so clicking a double-Y panel still selects it.
            self._panel_by_axes[ax2] = self._panel_by_axes[ax]
            self._y2_axes[self._panel_by_axes[ax]] = ax2

        # XRD-style waterfall: offset = the series' own y_offset, plus an
        # automatic N*step ladder (per Y axis, in series-list order) when
        # the panel-level stack is on.
        step = panel_style.stack_offset_step if panel_style.stack_offset_enabled else 0.0
        offsets = {}
        for group in (primary, secondary):
            for idx, s in enumerate(group):
                offsets[s.id] = s.y_offset + idx * step

        for target_ax, group in ((ax, primary), (ax2, secondary)):
            if target_ax is None:
                continue
            bars = [s for s in group if s.style.plot_type == "bar"]
            heatmaps = [s for s in group if s.style.plot_type == "heatmap"]
            for s in group:
                if s.style.plot_type in ("bar", "heatmap"):
                    continue
                if s.style.plot_type == "surface":
                    # English on purpose: rendered inside the canvas.
                    raise ValueError("Surface plot needs a 3D panel — set the panel type to '3d' in the Panel+ tab")
                self._plot_series(target_ax, s, data_manager, offsets[s.id])
            if bars:
                self._plot_bar_group(target_ax, bars, data_manager, offsets)
            for s in heatmaps:
                self._plot_heatmap(target_ax, s, data_manager)

        self._apply_box(ax, ax2, panel_style)
        self._apply_axes_style(ax, ax2, panel_style)
        self._apply_grid(ax, panel_style)
        self._apply_ref_lines(ax, panel_style)
        self._apply_legend(ax, ax2, panel_style)
        self._apply_annotations(ax, panel_style)
        self._apply_panel_label(ax, panel_style)

        if panel_style.title:
            ax.set_title(panel_style.title, fontsize=panel_style.title_font_size)

    # ------------------------------------------------------------ panel label
    def _apply_panel_label(self, ax, panel_style: PanelStyle) -> None:
        """Paper-style corner label ("a", "(b)"...) in axes-fraction
        coordinates, so it stays put when the data range changes."""
        text = panel_style.panel_label
        if not text:
            return
        base = {
            "left_out": (-0.12, 1.02, "left", "bottom"),
            "right_out": (1.12, 1.02, "right", "bottom"),
            "left_in": (0.04, 0.96, "left", "top"),
            "right_in": (0.96, 0.96, "right", "top"),
        }
        x, y, ha, va = base.get(panel_style.panel_label_pos, base["left_out"])
        # Axes3D.text is 3-D text; its 2-D overlay variant is text2D.
        text_fn = getattr(ax, "text2D", ax.text)
        text_fn(
            x + panel_style.panel_label_dx,
            y + panel_style.panel_label_dy,
            text,
            transform=ax.transAxes,
            ha=ha, va=va,
            fontsize=panel_style.panel_label_size,
            fontweight="bold" if panel_style.panel_label_bold else "normal",
        )

    # ------------------------------------------------------------ image panel
    def _render_image_panel(self, ax, panel_style: PanelStyle, free_layout: bool = False) -> None:
        img = self._load_image(panel_style.image_path)
        ax.set_axis_off()
        if img is None:
            # English on purpose: renders inside the matplotlib canvas.
            ax.text(
                0.5, 0.5,
                f"Image not found or unreadable:\n{os.path.basename(panel_style.image_path)}",
                ha="center", va="center", transform=ax.transAxes,
                color="red", fontsize=9,
            )
            return

        mode = panel_style.image_fit
        # "fill" stretches to the panel rect (ratio ignored); "fit" and
        # "manual" keep the pixel aspect ratio (matplotlib shrinks the
        # axes box to match). For "manual" the axes box itself is scaled
        # after layout — see _apply_manual_image_zoom — so raising the
        # zoom makes the picture genuinely occupy more of the figure
        # instead of crop-zooming inside a fixed box.
        ax.imshow(img, aspect="auto" if mode == "fill" else "equal")
        # With a fixed aspect matplotlib shrinks the visible box inside the
        # panel rect and, by default, *centers* it — so in free layout an
        # image placed at x=0 floated toward the middle and overlapped its
        # neighbors. Anchor the visible box to the rect's bottom-left
        # corner instead, matching what the 패널+ rect fields promise.
        # Grid mode keeps the centered look, which suits uniform slots.
        if free_layout and mode != "fill":
            ax.set_anchor("SW")

    def _apply_manual_image_zoom(self, get_ax, figure_style: FigureStyle, anchor_sw: bool = False) -> None:
        """Manual image zoom = scale the panel's axes box. Must run *after*
        tight_layout/subplots_adjust (which would overwrite set_position),
        right before the final draw. >100% may overlap neighboring panels —
        that's the point: the picture really grows.

        Grid mode scales about the slot center; free layout scales about
        the bottom-left corner so the user-set (x, y) stays put."""
        for idx, p in enumerate(figure_style.panels):
            if not p.image_path or p.image_fit != "manual":
                continue
            f = max(p.image_zoom, 1.0) / 100.0
            if abs(f - 1.0) < 1e-9:
                continue
            ax = get_ax(idx)
            if ax is None:
                continue
            pos = ax.get_position()
            w, h = pos.width * f, pos.height * f
            if anchor_sw:
                ax.set_position([pos.x0, pos.y0, w, h])
            else:
                cx, cy = (pos.x0 + pos.x1) / 2.0, (pos.y0 + pos.y1) / 2.0
                ax.set_position([cx - w / 2.0, cy - h / 2.0, w, h])

    def _load_image(self, path: str) -> np.ndarray | None:
        if not path or not os.path.exists(path):
            return None
        try:
            mtime = os.path.getmtime(path)
            cached = self._image_cache.get(path)
            if cached is not None and cached[0] == mtime:
                return cached[1]
            if path.lower().endswith(".svg"):
                arr = self._rasterize_svg(path)
            else:
                arr = mpimg.imread(path)
            if arr is not None:
                self._image_cache[path] = (mtime, arr)
            return arr
        except Exception:
            return None

    @staticmethod
    def _rasterize_svg(path: str) -> np.ndarray | None:
        """SVG → RGBA array via Qt (no extra dependency). Rendered at up to
        ~2048 px on the long side so it stays sharp at export DPI."""
        from PySide6.QtGui import QImage, QPainter
        from PySide6.QtSvg import QSvgRenderer

        renderer = QSvgRenderer(path)
        if not renderer.isValid():
            return None
        size = renderer.defaultSize()
        w0, h0 = max(size.width(), 1), max(size.height(), 1)
        scale = 2048.0 / max(w0, h0)
        w, h = max(int(w0 * scale), 1), max(int(h0 * scale), 1)
        image = QImage(w, h, QImage.Format_RGBA8888)
        image.fill(0)
        painter = QPainter(image)
        renderer.render(painter)
        painter.end()
        buf = np.frombuffer(image.constBits(), dtype=np.uint8)
        arr = buf.reshape(h, image.bytesPerLine() // 4, 4)[:, :w, :]
        return arr.copy()

    # ------------------------------------------------------------ ref lines / spans
    def _apply_ref_lines(self, ax, panel_style: PanelStyle) -> None:
        from app.models import LINE_STYLES as _LS

        for rl in panel_style.ref_lines:
            ls = _LS.get(rl.line_style, "--")
            if rl.span:
                if rl.gradient:
                    self._draw_gradient_span(ax, rl)
                    continue
                lo, hi = sorted((rl.position, rl.position2))
                if rl.orientation == "v":
                    ax.axvspan(lo, hi, color=rl.color, alpha=rl.alpha, linewidth=0)
                else:
                    ax.axhspan(lo, hi, color=rl.color, alpha=rl.alpha, linewidth=0)
            elif rl.orientation == "v":
                ax.axvline(rl.position, color=rl.color, linestyle=ls, linewidth=rl.line_width)
            else:
                ax.axhline(rl.position, color=rl.color, linestyle=ls, linewidth=rl.line_width)

    @staticmethod
    def _draw_gradient_span(ax, rl) -> None:
        """Gradient band: full alpha at `position`, fading to transparent
        at `position2`. Sliced spans keep every coordinate system happy
        (axvspan handles the axes-fraction cross axis for us)."""
        n = 48
        edges = np.linspace(rl.position, rl.position2, n + 1)
        for i in range(n):
            a = rl.alpha * (1.0 - (i + 0.5) / n)
            if rl.orientation == "v":
                ax.axvspan(edges[i], edges[i + 1], color=rl.color, alpha=a, linewidth=0)
            else:
                ax.axhspan(edges[i], edges[i + 1], color=rl.color, alpha=a, linewidth=0)

    # ------------------------------------------------------------ colorbar
    def _make_colorbar(self, mappable, ax, style, label: str, shrink: float = 1.0, series_id: str | None = None) -> None:
        thickness = max(style.colorbar_thickness, 0.005)
        cbar = self.fig.colorbar(
            mappable, ax=ax,
            fraction=thickness * 1.3,
            # `fraction` only reserves layout space — the default aspect
            # (20) kept the bar skinny no matter what. Deriving aspect from
            # the requested thickness makes the bar itself actually widen.
            aspect=max(1.5, 0.8 / thickness),
            pad=max(style.colorbar_pad, 0.0),
            shrink=shrink,
        )
        cbar.ax.tick_params(
            labelsize=style.colorbar_tick_size,
            length=style.colorbar_tick_length,
            width=style.colorbar_tick_width,
        )
        cbar.outline.set_linewidth(style.colorbar_outline_width)
        if label:
            cbar.set_label(label, fontsize=style.colorbar_label_size)
        if series_id is not None:
            self._colorbar_axes[cbar.ax] = series_id

    # ------------------------------------------------------------ heatmap (rect)
    def _plot_heatmap(self, ax, s: DataSeries, data_manager: DataManager):
        """Long-form (x, y, z) columns → 2D color map. Complete sweep
        grids use pcolormesh; scattered points fall back to matplotlib's
        built-in triangulation (no scipy dependency)."""
        if s.source_file not in data_manager.files:
            return None
        if s.z_col is None:
            raise ValueError("Heatmap needs a Z column — assign the Z role in the data panel")
        x, y, z = data_manager.get_xyz(s.source_file, s.x_col, s.y_col, s.z_col)
        if len(z) < 4:
            raise ValueError("Heatmap needs at least 4 data points")
        grid = data_manager.try_regular_grid(x, y, z)
        rng = dict(vmin=s.style.cmap_vmin, vmax=s.style.cmap_vmax)
        if grid is not None:
            gx, gy, gz = grid
            mappable = ax.pcolormesh(gx, gy, gz, cmap=s.style.colormap, shading="nearest", **rng)
        else:
            mappable = ax.tripcolor(x, y, z, cmap=s.style.colormap, shading="gouraud", **rng)
        mappable.set_gid(s.id)
        if s.style.show_colorbar:
            self._make_colorbar(mappable, ax, s.style, s.label, series_id=s.id)
        return mappable

    # ------------------------------------------------------------ 3d panel
    def _render_panel_3d(self, ax, panel_style: PanelStyle, panel_series: list[DataSeries], data_manager: DataManager) -> None:
        from app.models import LINE_STYLES as _LS, MARKER_SHAPES as _MS

        for s in panel_series:
            if s.source_file not in data_manager.files:
                continue
            if s.z_col is None:
                raise ValueError(f"3D plot needs a Z column for series '{s.label or s.id}' (assign the Z role in the data panel)")
            if s.style.plot_type in ("bar", "heatmap"):
                raise ValueError("Bar/Heatmap are 2D types — use scatter/line/surface on a 3D panel")
            x, y, z = data_manager.get_xyz(s.source_file, s.x_col, s.y_col, s.z_col)
            style = s.style
            if style.plot_type == "surface":
                grid = data_manager.try_regular_grid(x, y, z)
                rng = dict(vmin=style.cmap_vmin, vmax=style.cmap_vmax)
                if grid is not None:
                    gx, gy, gz = grid
                    mappable = ax.plot_surface(
                        gx, gy, np.ma.masked_invalid(gz),
                        cmap=style.colormap, linewidth=0, antialiased=True, **rng,
                    )
                else:
                    mappable = ax.plot_trisurf(x, y, z, cmap=style.colormap, linewidth=0, **rng)
                if style.show_colorbar:
                    self._make_colorbar(mappable, ax, style, s.label, shrink=0.75, series_id=s.id)
            else:
                show_marker = style.plot_type in ("scatter", "scatter_line")
                show_line = style.plot_type in ("line", "scatter_line")
                line, = ax.plot(
                    x, y, z,
                    marker=_MS.get(style.marker_shape, "o") if show_marker else None,
                    linestyle=_LS.get(style.line_style, "-") if show_line else "None",
                    linewidth=style.line_width,
                    markersize=style.marker_size,
                    color=style.color,
                    label=s.label or s.id,
                )
                line.set_gid(s.id)

        ax.view_init(elev=panel_style.view_elev, azim=panel_style.view_azim)
        box = panel_style.box
        for axis_style, setter, axis_key, axis_obj, lims in (
            (panel_style.x_axis, ax.set_xlabel, "x", ax.xaxis, ax.get_xlim()),
            (panel_style.y_axis, ax.set_ylabel, "y", ax.yaxis, ax.get_ylim()),
            (panel_style.z_axis, ax.set_zlabel, "z", ax.zaxis, ax.get_zlim()),
        ):
            setter(
                axis_style.label if axis_style.show_label else "",
                fontsize=axis_style.label_font_size,
                fontweight="bold" if axis_style.label_bold else "normal",
                labelpad=axis_style.label_pad,
            )
            # Box tick styling (direction/length/width) also applies on 3D —
            # _apply_box is rect-only, so it is set here per axis.
            self._tick_params_safe(
                ax, axis=axis_key, labelsize=axis_style.tick_label_size,
                pad=axis_style.tick_pad, direction=box.tick_direction,
                length=box.tick_length_major, width=box.tick_width,
            )
            self._apply_tick_notation_axis(axis_obj, axis_style)
            self._apply_tick_step_axis(axis_obj, axis_style, lims)
        # 3D "spines" are the axis lines / pane edges — match the box width.
        for axis_obj in (ax.xaxis, ax.yaxis, ax.zaxis):
            try:
                axis_obj.line.set_linewidth(box.spine_width)
            except Exception:
                pass
        xs, ys_, zs = panel_style.x_axis, panel_style.y_axis, panel_style.z_axis
        if not xs.auto_range and xs.min is not None and xs.max is not None:
            ax.set_xlim(xs.min, xs.max)
        if not ys_.auto_range and ys_.min is not None and ys_.max is not None:
            ax.set_ylim(ys_.min, ys_.max)
        if not zs.auto_range and zs.min is not None and zs.max is not None:
            ax.set_zlim(zs.min, zs.max)
        ax.grid(panel_style.grid.show)

        legend = panel_style.legend
        if legend.show:
            handles, labels = ax.get_legend_handles_labels()
            if handles:
                kwargs = dict(fontsize=legend.font_size, ncol=legend.ncol, frameon=legend.frame_on)
                if legend.bbox_x is not None and legend.bbox_y is not None:
                    kwargs["bbox_to_anchor"] = (legend.bbox_x, legend.bbox_y)
                    kwargs["loc"] = "center"
                else:
                    kwargs["loc"] = legend.loc
                leg = ax.legend(handles, labels, **kwargs)
                panel_idx = self._panel_by_axes.get(ax)
                if panel_idx is not None:
                    self._legend_by_panel[panel_idx] = leg
        self._apply_annotations(ax, panel_style)
        self._apply_panel_label(ax, panel_style)
        if panel_style.title:
            ax.set_title(panel_style.title, fontsize=panel_style.title_font_size)

    # ------------------------------------------------------------ broken Y axis
    @staticmethod
    def _panel_wants_break(panel_style: PanelStyle) -> bool:
        return (
            panel_style.y_break_enabled
            and panel_style.projection == "rect"
            and not panel_style.image_path
            and panel_style.y_break_high > panel_style.y_break_low
        )

    def _render_panel_broken(self, ax_bot, ax_top, panel_style: PanelStyle, panel_series: list[DataSeries], data_manager: DataManager) -> None:
        """Origin-style broken Y axis: the same series drawn on two stacked
        segments; the band (y_break_low, y_break_high) is cut out and
        marked with // diagonals. Double-Y / bar / heatmap are not
        supported in this mode."""
        if any(s.y_axis == 1 for s in panel_series):
            raise ValueError("Broken Y axis does not support a secondary (double) Y — move series to primary Y")
        if any(s.style.plot_type in ("bar", "heatmap", "surface") for s in panel_series):
            raise ValueError("Broken Y axis supports scatter/line series only")

        step = panel_style.stack_offset_step if panel_style.stack_offset_enabled else 0.0
        offsets = {s.id: s.y_offset + i * step for i, s in enumerate(panel_series)}
        for target in (ax_top, ax_bot):
            for s in panel_series:
                self._plot_series(target, s, data_manager, offsets[s.id])

        # Outer bounds: manual range if set, else the data extent + margin.
        d0, d1 = ax_bot.dataLim.intervaly
        if not (math.isfinite(d0) and math.isfinite(d1)):
            d0, d1 = 0.0, 1.0
        y_style = panel_style.y_axis
        # Margins proportional to each *segment*, not the full data span —
        # otherwise the huge total range inflates the lower segment.
        lo_margin = 0.05 * max(panel_style.y_break_low - d0, 1e-12)
        hi_margin = 0.05 * max(d1 - panel_style.y_break_high, 1e-12)
        lo = y_style.min if (not y_style.auto_range and y_style.min is not None) else d0 - lo_margin
        hi = y_style.max if (not y_style.auto_range and y_style.max is not None) else d1 + hi_margin
        ax_bot.set_ylim(lo, panel_style.y_break_low)
        ax_top.set_ylim(panel_style.y_break_high, hi)

        for target in (ax_top, ax_bot):
            self._apply_box(target, None, panel_style)
            self._apply_grid(target, panel_style)
            self._apply_ref_lines(target, panel_style)
            target.tick_params(axis="y", labelsize=y_style.tick_label_size)
            self._apply_tick_notation(target, "y", y_style)
            self._apply_tick_step(target, "y", y_style)
            if not y_style.show_tick_labels:
                target.tick_params(axis="y", labelleft=False, labelright=False)

        # Joint styling: no spines/ticks where the segments meet.
        ax_top.spines["bottom"].set_visible(False)
        ax_bot.spines["top"].set_visible(False)
        ax_top.tick_params(axis="x", which="both", bottom=False, labelbottom=False, top=False)
        ax_bot.tick_params(axis="x", which="both", top=False)
        ax_top.set_xlabel("")

        x_style = panel_style.x_axis
        ax_bot.set_xlabel(x_style.label if x_style.show_label else "",
                          fontsize=x_style.label_font_size,
                          fontweight="bold" if x_style.label_bold else "normal")
        ax_bot.tick_params(axis="x", labelsize=x_style.tick_label_size)
        if not x_style.show_tick_labels:
            ax_bot.tick_params(axis="x", labelbottom=False, labeltop=False)
        if x_style.log_scale:
            ax_bot.set_xscale("log")
        if not x_style.auto_range and x_style.min is not None and x_style.max is not None:
            ax_bot.set_xlim(x_style.min, x_style.max)
        self._apply_tick_notation(ax_bot, "x", x_style)
        self._apply_tick_step(ax_bot, "x", x_style)

        # Y label centered on the combined pair (bottom axes coordinates:
        # 1.0 + half the gap above its top edge).
        if y_style.label and y_style.show_label:
            ax_bot.set_ylabel(y_style.label, fontsize=y_style.label_font_size,
                              fontweight="bold" if y_style.label_bold else "normal")
            ax_bot.yaxis.set_label_coords(-0.12, 1.05)

        # The // break marks.
        d = 0.015
        mark = dict(color=ax_bot.spines["left"].get_edgecolor(),
                    linewidth=panel_style.box.spine_width, clip_on=False)
        ax_top.plot((-d, +d), (-d, +d), transform=ax_top.transAxes, **mark)
        ax_top.plot((1 - d, 1 + d), (-d, +d), transform=ax_top.transAxes, **mark)
        ax_bot.plot((-d, +d), (1 - d, 1 + d), transform=ax_bot.transAxes, **mark)
        ax_bot.plot((1 - d, 1 + d), (1 - d, 1 + d), transform=ax_bot.transAxes, **mark)

        legend = panel_style.legend
        if legend.show:
            self._apply_legend(ax_top, None, panel_style)
            panel_idx = self._panel_by_axes.get(ax_bot)
            leg = ax_top.get_legend()
            if panel_idx is not None and leg is not None:
                self._legend_by_panel[panel_idx] = leg
        self._apply_annotations(ax_bot, panel_style)
        self._apply_panel_label(ax_top, panel_style)
        if panel_style.title:
            ax_top.set_title(panel_style.title, fontsize=panel_style.title_font_size)

    # ------------------------------------------------------------ polar panel
    def _render_panel_polar(self, ax, panel_style: PanelStyle, panel_series: list[DataSeries], data_manager: DataManager) -> None:
        from app.models import LINE_STYLES as _LS, MARKER_SHAPES as _MS

        to_rad = math.pi / 180.0 if panel_style.polar_degrees else 1.0
        for s in panel_series:
            if s.source_file not in data_manager.files:
                continue
            style = s.style
            if style.plot_type in ("heatmap", "surface"):
                raise ValueError("Heatmap/Surface are not available on a polar panel")
            x, y = data_manager.get_xy(s.source_file, s.x_col, s.y_col)
            theta = x * to_rad
            if style.plot_type == "bar":
                width = 0.8 * (2 * math.pi / max(len(theta), 1)) * max(0.05, min(style.bar_width, 1.0))
                container = ax.bar(theta, y, width=width, color=style.color,
                                   alpha=style.bar_alpha, label=s.label or s.id)
                for patch in container.patches:
                    patch.set_gid(s.id)
                continue
            show_marker = style.plot_type in ("scatter", "scatter_line")
            show_line = style.plot_type in ("line", "scatter_line")
            line, = ax.plot(
                theta, y,
                marker=_MS.get(style.marker_shape, "o") if show_marker else None,
                linestyle=_LS.get(style.line_style, "-") if show_line else "None",
                linewidth=style.line_width,
                markersize=style.marker_size,
                markerfacecolor=(style.marker_fill_color or "none") if style.marker_open else style.color,
                markeredgecolor=style.color,
                markeredgewidth=style.marker_edge_width,
                color=style.color,
                label=s.label or s.id,
            )
            line.set_gid(s.id)
            if style.fill_under:
                ax.fill_between(theta, y, 0.0, color=style.color, alpha=style.fill_alpha, linewidth=0)

        x_style = panel_style.x_axis
        y_style = panel_style.y_axis
        if y_style.log_scale:
            ax.set_rscale("log")  # radial log scale (all r values must be > 0)
        if not y_style.auto_range and y_style.min is not None and y_style.max is not None:
            ax.set_ylim(y_style.min, y_style.max)
        # Radial (amplitude) axis: label, tick size/visibility, tick step.
        if y_style.label and y_style.show_label:
            # outside r-label mode needs extra room for the number column,
            # proportional to the user-set gap.
            pad = y_style.label_pad + (
                24 + panel_style.polar_rlabel_pad * 300
                if panel_style.polar_rlabel_mode == "outside" else 18
            )
            ax.set_ylabel(y_style.label, fontsize=y_style.label_font_size,
                          fontweight="bold" if y_style.label_bold else "normal",
                          labelpad=pad)
        # Box tick styling (direction/length/width) — _apply_box is rect-only,
        # so angular (x) and radial (y) ticks are styled here on the polar axes.
        box = panel_style.box
        self._tick_params_safe(ax, axis="x", labelsize=x_style.tick_label_size, pad=x_style.tick_pad,
                               direction=box.tick_direction, length=box.tick_length_major, width=box.tick_width)
        self._tick_params_safe(ax, axis="y", labelsize=y_style.tick_label_size, pad=y_style.tick_pad,
                               direction=box.tick_direction, length=box.tick_length_major, width=box.tick_width)
        for sp_name, spine in ax.spines.items():
            spine.set_linewidth(box.spine_width)
        self._apply_tick_notation_axis(ax.yaxis, y_style)
        if not x_style.show_tick_labels:
            ax.set_xticklabels([])
        if not y_style.show_tick_labels or panel_style.polar_rlabel_mode == "outside":
            # outside mode: the numbers are re-drawn as an Origin-style
            # column outside the circle in a post-draw pass.
            ax.set_yticklabels([])
        self._apply_tick_step_axis(ax.yaxis, y_style, ax.get_ylim())
        # Angular grid spacing (Origin-style scale editing).
        step_deg = panel_style.polar_theta_step
        if 1.0 <= step_deg <= 180.0:
            ax.set_xticks(np.arange(0.0, 360.0, step_deg) * math.pi / 180.0)
        # Slightly rotate the r-label ray so the numbers don't sit under data.
        ax.set_rlabel_position(22.5)
        ax.grid(True)  # a polar plot without the ring/spoke grid is unreadable

        # Reference lines: "v" = angle ray, "h" = radius circle.
        for rl in panel_style.ref_lines:
            ls = _LS.get(rl.line_style, "--")
            if rl.orientation == "v":
                if rl.span:
                    ax.axvspan(rl.position * to_rad, rl.position2 * to_rad,
                               color=rl.color, alpha=rl.alpha, linewidth=0)
                else:
                    ax.axvline(rl.position * to_rad, color=rl.color, linestyle=ls, linewidth=rl.line_width)
            elif not rl.span:
                circle_theta = np.linspace(0.0, 2.0 * math.pi, 240)
                ax.plot(circle_theta, np.full_like(circle_theta, rl.position),
                        color=rl.color, linestyle=ls, linewidth=rl.line_width)

        # Same legend semantics as rect panels: loc presets, custom anchor,
        # and draggable (registered in _legend_by_panel).
        legend = panel_style.legend
        if legend.show:
            handles, labels = ax.get_legend_handles_labels()
            if handles:
                kwargs = dict(fontsize=legend.font_size, ncol=legend.ncol, frameon=legend.frame_on)
                if legend.bbox_x is not None and legend.bbox_y is not None:
                    kwargs["bbox_to_anchor"] = (legend.bbox_x, legend.bbox_y)
                    kwargs["loc"] = "center"
                else:
                    kwargs["loc"] = legend.loc
                leg = ax.legend(handles, labels, **kwargs)
                panel_idx = self._panel_by_axes.get(ax)
                if panel_idx is not None:
                    self._legend_by_panel[panel_idx] = leg
        for note in panel_style.annotations:
            ax.text(note.x * to_rad, note.y, note.text, fontsize=note.font_size, color=note.color)
        self._apply_panel_label(ax, panel_style)
        if panel_style.title:
            ax.set_title(panel_style.title, fontsize=panel_style.title_font_size)

    # ------------------------------------------------------------ polar outside r-labels
    def _post_polar_outside_labels(self, figure_style: FigureStyle) -> bool:
        """Origin-style radial scale: after the first draw (when limits
        and ticks are final) draw a proper vertical scale axis outside the
        circle — an axis line with tick marks and numbers, mirrored above
        and below the center like Origin's polar plots."""
        changed = False
        for idx, p in enumerate(figure_style.panels):
            if p.projection != "polar" or p.polar_rlabel_mode != "outside":
                continue
            ax = self._axes_by_panel.get(idx)
            if ax is None or ax.name != "polar":
                continue
            r0, r1 = ax.get_ylim()
            ticks = [t for t in ax.get_yticks() if r0 <= t <= r1]
            if not ticks:
                continue
            inv = ax.transAxes.inverted()
            pad = max(p.polar_rlabel_pad, 0.0)
            x_line = -pad
            # tick mark length scales with the panel's box tick length so
            # the outside scale matches the rest of the figure's styling.
            tick_frac = 0.02 * (p.box.tick_length_major / 4.5)
            line_kw = dict(transform=ax.transAxes, color="black", clip_on=False, zorder=5)

            def fy_of(theta: float, rt: float) -> float:
                return float(inv.transform(ax.transData.transform((theta, rt)))[1])

            # vertical axis line spanning the full diameter
            fy_top, fy_bot = fy_of(math.pi / 2.0, r1), fy_of(-math.pi / 2.0, r1)
            ax.plot([x_line, x_line], [fy_bot, fy_top],
                    linewidth=p.box.spine_width, **line_kw)

            drawn: set[float] = set()
            for rt in ticks:
                label = self._format_tick_value(rt, p.y_axis)
                thetas = (math.pi / 2.0, -math.pi / 2.0)
                for theta in thetas:
                    fy = round(fy_of(theta, rt), 6)
                    if fy in drawn:  # center ring appears once, not twice
                        continue
                    drawn.add(fy)
                    ax.plot([x_line, x_line - tick_frac], [fy, fy],
                            linewidth=p.box.tick_width, **line_kw)
                    artist = ax.text(x_line - tick_frac - 0.01, fy, label,
                                     transform=ax.transAxes,
                                     ha="right", va="center",
                                     fontsize=p.y_axis.tick_label_size)
                    self._axis_text_artists.append((artist, idx, "y_axis", "ticks"))
            changed = True
        return changed

    @staticmethod
    def _format_r_tick(value: float, log_scale: bool) -> str:
        if log_scale and value > 0:
            exp = math.log10(value)
            if abs(exp - round(exp)) < 1e-9:
                return f"$10^{{{int(round(exp))}}}$"
        return f"{value:g}"

    # ------------------------------------------------------------ bar group
    def _plot_bar_group(self, ax, bars: list[DataSeries], data_manager: DataManager, offsets: dict) -> None:
        """Draw every bar series of one axes together so they can be dodged
        side-by-side per x position — including series that come from
        different files.

        Two placement modes, picked automatically:
        - numeric: every X cell of every bar series parses as a number →
          bars sit at the real x values; the group slot is the smallest
          spacing found between any two x positions.
        - categorical: any text label present → the x axis becomes the
          union of labels (first-appearance order across all series/files)
          and series are aligned by label, so files that share categories
          group together and missing categories simply leave a gap."""
        datasets = []
        all_numeric = True
        for s in bars:
            if s.source_file not in data_manager.files:
                continue
            eb = s.error_bar
            y_err_col = eb.y_err_col
            x_values, y, y_err, is_numeric = data_manager.get_bar_data(
                s.source_file, s.x_col, s.y_col, y_err_col
            )
            datasets.append((s, x_values, y, y_err))
            all_numeric &= is_numeric

        if not datasets:
            return

        if all_numeric:
            positions = sorted({float(v) for _s, xv, _y, _e in datasets for v in xv})
            diffs = [b - a for a, b in zip(positions, positions[1:]) if b - a > 0]
            slot = min(diffs) if diffs else 1.0
            def pos_of(v):
                return float(v)
        else:
            categories: list[str] = []
            for _s, xv, _y, _e in datasets:
                for v in xv:
                    label = v if isinstance(v, str) else f"{v:g}"
                    if label not in categories:
                        categories.append(label)
            slot = 1.0
            index = {c: i for i, c in enumerate(categories)}
            def pos_of(v):
                return index[v if isinstance(v, str) else f"{v:g}"]

        n = len(datasets)
        group_total = 0.8 * slot
        for i, (s, x_values, y, y_err) in enumerate(datasets):
            style = s.style
            offset = offsets.get(s.id, 0.0)
            width = group_total / n * max(0.05, min(style.bar_width, 1.0))
            x_pos = [pos_of(v) - group_total / 2 + (i + 0.5) * group_total / n for v in x_values]
            kwargs = dict(
                width=width,
                bottom=offset,
                color=style.color,
                alpha=style.bar_alpha,
                label=s.label or s.id,
            )
            if style.bar_edge_width > 0:
                kwargs.update(edgecolor=style.bar_edge_color, linewidth=style.bar_edge_width)
            if y_err is not None:
                eb = s.error_bar
                kwargs.update(
                    yerr=y_err,
                    capsize=eb.cap_size,
                    error_kw=dict(elinewidth=eb.line_width, capthick=eb.line_width,
                                  ecolor=eb.color or style.color),
                )
            container = ax.bar(x_pos, y, **kwargs)
            for patch in container.patches:
                patch.set_gid(s.id)

        if not all_numeric:
            ax.set_xticks(range(len(categories)))
            ax.set_xticklabels(categories)

    # ------------------------------------------------------------ series + fit
    def _plot_series(self, ax, s: DataSeries, data_manager: DataManager, y_offset: float = 0.0) -> None:
        # A series can outlive its data — e.g. undo-ing a file removal brings
        # the series back before the file is reloaded, or a project references
        # a file that no longer exists. Skip quietly instead of blanking the
        # whole panel with an error.
        if s.source_file not in data_manager.files:
            return

        style = s.style
        eb = s.error_bar

        show_marker = style.plot_type in ("scatter", "scatter_line")
        show_line = style.plot_type in ("line", "scatter_line")

        marker = MARKER_SHAPES.get(style.marker_shape, "o") if show_marker else None
        linestyle = LINE_STYLES.get(style.line_style, "-") if show_line else "None"
        if style.marker_open:
            face = style.marker_fill_color if style.marker_fill_color else "none"
        else:
            face = style.color

        connect = style.line_connect
        smooth = show_line and connect in ("spline", "bspline")
        step_map = {"steps_h": "steps-post", "steps_v": "steps-pre", "steps_mid": "steps-mid"}

        plot_kwargs = dict(
            marker=marker,
            linestyle="None" if smooth else linestyle,
            linewidth=style.line_width,
            markersize=style.marker_size,
            markerfacecolor=face,
            markeredgecolor=style.color,
            markeredgewidth=style.marker_edge_width,
            color=style.color,
            label=s.label or s.id,
        )
        if show_line and connect in step_map:
            plot_kwargs["drawstyle"] = step_map[connect]
        if smooth:
            # Data points become markers only; the smoothed dense curve is
            # drawn separately below. A proxy artist carries the combined
            # marker+line legend entry.
            plot_kwargs["label"] = "_nolegend_"

        # Error bars are on whenever an error column is assigned (the old
        # separate "enabled" switch confused more than it helped).
        has_error = eb.x_err_col is not None or eb.y_err_col is not None
        if has_error:
            x, y, x_err, y_err = data_manager.get_xy_err(s.source_file, s.x_col, s.y_col, eb.x_err_col, eb.y_err_col)
            y = y + y_offset
            container = ax.errorbar(
                x, y, xerr=x_err, yerr=y_err,
                errorevery=max(1, eb.every),
                capsize=eb.cap_size,
                elinewidth=eb.line_width,
                capthick=eb.line_width,
                ecolor=eb.color or style.color,
                **plot_kwargs,
            )
            line = container.lines[0]
        else:
            x, y = data_manager.get_xy(s.source_file, s.x_col, s.y_col)
            y = y + y_offset
            line, = ax.plot(x, y, **plot_kwargs)

        line.set_gid(s.id)

        # Shaded area between the curve and its baseline. With the XRD
        # offset stack the baseline follows the curve's own offset.
        if style.fill_under and style.plot_type != "scatter":
            fx, fy = x, y
            if smooth and len(x) >= 2:
                fx, fy = (catmull_rom(x, y) if connect == "spline" else chaikin(x, y))
            ax.fill_between(fx, fy, y_offset, color=style.color,
                            alpha=style.fill_alpha, linewidth=0)

        if smooth and len(x) >= 2:
            xd, yd = (catmull_rom(x, y) if connect == "spline" else chaikin(x, y))
            curve, = ax.plot(
                xd, yd,
                linestyle=linestyle, linewidth=style.line_width,
                color=style.color, label="_nolegend_",
            )
            curve.set_gid(s.id)
            # legend proxy: marker + line combined, like a normal series
            ax.plot(
                [], [],
                marker=marker, linestyle=linestyle,
                linewidth=style.line_width, markersize=style.marker_size,
                markerfacecolor=face, markeredgecolor=style.color,
                markeredgewidth=style.marker_edge_width, color=style.color,
                label=s.label or s.id,
            )

        # Fit runs on the *displayed* (offset) y so the fit line overlays
        # the curve the reader actually sees.
        if s.fit.enabled and len(x) >= 2:
            self._plot_fit(ax, s, x, y)

    def _plot_fit(self, ax, s: DataSeries, x, y) -> None:
        through_origin = s.fit.mode == "ax"
        result = linear_fit(x, y, s.fit.mode)
        segments = fit_line_segments(
            result,
            x_data_min=float(x.min()),
            x_data_max=float(x.max()),
            extend_to_zero=s.fit.extend_to_zero,
            extrapolate_min=s.fit.extrapolate_min,
            extrapolate_max=s.fit.extrapolate_max,
        )
        for seg in segments:
            ax.plot(
                seg.x, seg.y,
                color=s.style.color,
                linewidth=s.fit.line_width,
                linestyle="-" if seg.kind == "solid" else (0, (4, 2)),
            )
        if s.fit.show_equation:
            ax.text(
                s.fit.equation_x, s.fit.equation_y,
                result.equation_text(through_origin),
                transform=ax.transAxes,
                va="top", ha="left",
                fontsize=9, color=s.style.color,
            )

    @staticmethod
    def _tick_params_safe(ax, **kwargs) -> None:
        """tick_params that tolerates back-ends (mplot3d) which reject a
        kwarg such as ``direction`` — retry without the offenders."""
        try:
            ax.tick_params(**kwargs)
        except (TypeError, ValueError, KeyError):
            for drop in ("direction",):
                kwargs.pop(drop, None)
            try:
                ax.tick_params(**kwargs)
            except Exception:
                pass

    # ------------------------------------------------------------ box (spines/ticks)
    def _apply_box(self, ax, ax2, panel_style: PanelStyle) -> None:
        box = panel_style.box
        right_owner = ax2 if ax2 is not None else ax
        if ax2 is not None:
            ax.spines["right"].set_visible(False)
            # twinx gives ax2 a full set of spines that sit exactly on top of
            # ax's; with a custom spine width the default-width duplicates
            # would show through, so hide everything but ax2's right spine.
            for side in ("left", "top", "bottom"):
                ax2.spines[side].set_visible(False)

        for side in SIDES:
            owner = right_owner if side == "right" else ax
            owner.spines[side].set_visible(box.spines[side])
            owner.spines[side].set_linewidth(box.spine_width)

        tick_kwargs = dict(direction=box.tick_direction, width=box.tick_width)
        ax.tick_params(
            axis="both", which="major", length=box.tick_length_major,
            top=box.major_ticks["top"], bottom=box.major_ticks["bottom"],
            left=box.major_ticks["left"], right=box.major_ticks["right"] and ax2 is None,
            **tick_kwargs,
        )
        if any(box.minor_ticks.values()):
            ax.xaxis.set_minor_locator(AutoMinorLocator())
            ax.yaxis.set_minor_locator(AutoMinorLocator())
            ax.tick_params(
                axis="both", which="minor", length=box.tick_length_minor,
                top=box.minor_ticks["top"], bottom=box.minor_ticks["bottom"],
                left=box.minor_ticks["left"], right=box.minor_ticks["right"] and ax2 is None,
                **tick_kwargs,
            )
        if ax2 is not None:
            ax2.tick_params(
                axis="y", which="major", length=box.tick_length_major,
                right=box.major_ticks["right"], **tick_kwargs,
            )
            if box.minor_ticks["right"]:
                ax2.yaxis.set_minor_locator(AutoMinorLocator())
                ax2.tick_params(axis="y", which="minor", length=box.tick_length_minor, right=True, **tick_kwargs)

    # ------------------------------------------------------------ axis labels/range
    def _apply_axes_style(self, ax, ax2, panel_style: PanelStyle) -> None:
        x_style = panel_style.x_axis
        y_style = panel_style.y_axis

        ax.set_xlabel(x_style.label if x_style.show_label else "",
                       fontsize=x_style.label_font_size,
                       fontweight="bold" if x_style.label_bold else "normal",
                       labelpad=x_style.label_pad)
        ax.set_ylabel(y_style.label if y_style.show_label else "",
                       fontsize=y_style.label_font_size,
                       fontweight="bold" if y_style.label_bold else "normal",
                       labelpad=y_style.label_pad)
        ax.tick_params(axis="x", labelsize=x_style.tick_label_size, pad=x_style.tick_pad)
        ax.tick_params(axis="y", labelsize=y_style.tick_label_size, pad=y_style.tick_pad)
        # "arb. unit" mode: keep the ticks, hide their numbers. Applies to
        # every side that can carry labels so top/right tick label setups
        # are covered too.
        if not x_style.show_tick_labels:
            ax.tick_params(axis="x", labelbottom=False, labeltop=False)
        if not y_style.show_tick_labels:
            ax.tick_params(axis="y", labelleft=False, labelright=False)

        if x_style.log_scale:
            ax.set_xscale("log")
        if y_style.log_scale:
            ax.set_yscale("log")

        if not x_style.auto_range and x_style.min is not None and x_style.max is not None:
            ax.set_xlim(x_style.min, x_style.max)
        if not y_style.auto_range and y_style.min is not None and y_style.max is not None:
            ax.set_ylim(y_style.min, y_style.max)

        self._apply_tick_notation(ax, "x", x_style)
        self._apply_tick_notation(ax, "y", y_style)
        self._apply_tick_step(ax, "x", x_style)
        self._apply_tick_step(ax, "y", y_style)

        if ax2 is not None:
            y2_style = panel_style.y2_axis
            ax2.set_ylabel(y2_style.label if y2_style.show_label else "",
                            fontsize=y2_style.label_font_size,
                            fontweight="bold" if y2_style.label_bold else "normal",
                            labelpad=y2_style.label_pad)
            ax2.tick_params(axis="y", labelsize=y2_style.tick_label_size, pad=y2_style.tick_pad)
            if not y2_style.show_tick_labels:
                ax2.tick_params(axis="y", labelright=False, labelleft=False)
            if y2_style.log_scale:
                ax2.set_yscale("log")
            if not y2_style.auto_range and y2_style.min is not None and y2_style.max is not None:
                ax2.set_ylim(y2_style.min, y2_style.max)
            self._apply_tick_notation(ax2, "y", y2_style)
            self._apply_tick_step(ax2, "y", y2_style)

    def _apply_tick_notation(self, ax, which: str, axis_style: AxisStyle) -> None:
        """"auto" leaves matplotlib's default ScalarFormatter (a shared
        1e-6-style offset text) as-is. The other modes replace it so a
        magnitude like 1.5e-06 either becomes a plain decimal, forced
        scientific notation per tick, an SI-prefixed "1.5 µ", or (scaled)
        a value divided by 10**tick_scale_pow with the unit written into
        the axis label by the user."""
        if axis_style.log_scale or axis_style.tick_notation == "auto":
            return

        axis_obj = ax.xaxis if which == "x" else ax.yaxis
        if axis_style.tick_notation == "engineering":
            axis_obj.set_major_formatter(EngFormatter(unit=axis_style.engineering_unit))
        elif axis_style.tick_notation == "plain":
            ax.ticklabel_format(style="plain", axis=which, useOffset=False)
        elif axis_style.tick_notation == "scientific":
            ax.ticklabel_format(style="sci", axis=which, scilimits=(0, 0), useMathText=True)
        elif axis_style.tick_notation == "scaled":
            scale = 10.0 ** axis_style.tick_scale_pow
            axis_obj.set_major_formatter(FuncFormatter(lambda v, _pos, s=scale: f"{v / s:g}"))

    def _apply_tick_step(self, ax, which: str, axis_style: AxisStyle) -> None:
        """Fixed major-tick spacing in data units (None = automatic).
        Skipped on log axes, and when the step would generate an absurd
        number of ticks (protects against a typo like 1e-9 on a range of
        hundreds, which would otherwise abort the draw)."""
        step = axis_style.tick_step
        if not step or step <= 0 or axis_style.log_scale:
            return

        lo, hi = ax.get_xlim() if which == "x" else ax.get_ylim()
        span = abs(hi - lo)
        # Data limits can be wider than the (possibly not-yet-autoscaled)
        # view limits before the first draw — guard with both.
        interval = ax.dataLim.intervalx if which == "x" else ax.dataLim.intervaly
        if all(math.isfinite(v) for v in interval):
            span = max(span, abs(interval[1] - interval[0]))
        if span / step > 500:
            self.last_error = tr("{}축 눈금 간격 {}이(가) 데이터 범위에 비해 너무 작아 무시했습니다.").format(
                which, f"{step:g}"
            )
            return

        axis_obj = ax.xaxis if which == "x" else ax.yaxis
        axis_obj.set_major_locator(MultipleLocator(step))

    def _apply_tick_notation_axis(self, axis_obj, axis_style: AxisStyle) -> None:
        """Axis-object variant of _apply_tick_notation, usable on polar r
        and 3D x/y/z axes where ax.ticklabel_format can't reach."""
        if axis_style.log_scale or axis_style.tick_notation == "auto":
            return
        if axis_style.tick_notation == "engineering":
            axis_obj.set_major_formatter(EngFormatter(unit=axis_style.engineering_unit))
        elif axis_style.tick_notation == "plain":
            from matplotlib.ticker import ScalarFormatter
            fmt = ScalarFormatter(useOffset=False)
            fmt.set_scientific(False)
            axis_obj.set_major_formatter(fmt)
        elif axis_style.tick_notation == "scientific":
            from matplotlib.ticker import ScalarFormatter
            fmt = ScalarFormatter(useOffset=False, useMathText=True)
            fmt.set_powerlimits((0, 0))
            axis_obj.set_major_formatter(fmt)
        elif axis_style.tick_notation == "scaled":
            scale = 10.0 ** axis_style.tick_scale_pow
            axis_obj.set_major_formatter(FuncFormatter(lambda v, _pos, s=scale: f"{v / s:g}"))

    def _apply_tick_step_axis(self, axis_obj, axis_style: AxisStyle, lims) -> None:
        step = axis_style.tick_step
        if not step or step <= 0 or axis_style.log_scale:
            return
        span = abs(lims[1] - lims[0]) or 1.0
        if span / step > 500:
            self.last_error = tr("눈금 간격이 데이터 범위에 비해 너무 작아 무시했습니다.")
            return
        axis_obj.set_major_locator(MultipleLocator(step))

    @staticmethod
    def _format_tick_value(value: float, axis_style: AxisStyle) -> str:
        """Notation-aware plain-text/mathtext formatting for manually
        drawn tick labels (Origin-style outside polar scale)."""
        if axis_style.log_scale and value > 0:
            exp = math.log10(value)
            if abs(exp - round(exp)) < 1e-9:
                return f"$10^{{{int(round(exp))}}}$"
        notation = axis_style.tick_notation
        if notation == "scaled":
            return f"{value / 10.0 ** axis_style.tick_scale_pow:g}"
        if notation == "engineering":
            return EngFormatter(unit=axis_style.engineering_unit)(value)
        if notation == "scientific" and value != 0:
            m, e = f"{value:.10e}".split("e")
            return rf"${float(m):g}\times10^{{{int(e)}}}$"
        return f"{value:g}"

    # ------------------------------------------------------------ grid
    def _apply_grid(self, ax, panel_style: PanelStyle) -> None:
        grid = panel_style.grid
        if grid.show:
            ax.grid(True, color=grid.color, linewidth=grid.width, linestyle=LINE_STYLES.get(grid.style, "--"))
        else:
            ax.grid(False)

    # ------------------------------------------------------------ legend
    def _apply_legend(self, ax, ax2, panel_style: PanelStyle) -> None:
        legend = panel_style.legend
        if not legend.show:
            ax.legend_ = None
            return

        handles, labels = ax.get_legend_handles_labels()
        if ax2 is not None:
            h2, l2 = ax2.get_legend_handles_labels()
            handles += h2
            labels += l2

        if not handles:
            return

        kwargs = dict(fontsize=legend.font_size, ncol=legend.ncol, frameon=legend.frame_on)
        if legend.bbox_x is not None and legend.bbox_y is not None:
            kwargs["bbox_to_anchor"] = (legend.bbox_x, legend.bbox_y)
            kwargs["loc"] = "center"
        else:
            kwargs["loc"] = legend.loc
        leg = ax.legend(handles, labels, **kwargs)
        panel_idx = self._panel_by_axes.get(ax)
        if panel_idx is not None:
            self._legend_by_panel[panel_idx] = leg

    # ------------------------------------------------------------ annotations
    def _apply_annotations(self, ax, panel_style: PanelStyle) -> None:
        panel_idx = self._panel_by_axes.get(ax)
        if hasattr(ax, "text2D"):
            # 3D panel: data-coordinate placement doesn't apply — interpret
            # the annotation X/Y as axes fraction (0~1) on the 2D overlay.
            for note in panel_style.annotations:
                artist = ax.text2D(note.x, note.y, note.text, transform=ax.transAxes,
                                   fontsize=note.font_size, color=note.color)
                artist.set_gid(f"ann:{note.id}")
                if panel_idx is not None:
                    self._annotation_artists.append((artist, panel_idx, note.id))
            return
        for note in panel_style.annotations:
            if note.arrow:
                artist = ax.annotate(
                    note.text,
                    xy=(note.arrow_x, note.arrow_y),
                    xytext=(note.x, note.y),
                    fontsize=note.font_size,
                    color=note.color,
                    arrowprops=dict(arrowstyle="->", color=note.color),
                )
            else:
                artist = ax.text(note.x, note.y, note.text, fontsize=note.font_size, color=note.color)
            artist.set_gid(f"ann:{note.id}")
            if panel_idx is not None:
                self._annotation_artists.append((artist, panel_idx, note.id))
