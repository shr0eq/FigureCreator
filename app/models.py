"""Data classes describing everything needed to render one figure.

Nothing here touches Qt or Matplotlib directly — this module is the plain,
serializable state that the GUI edits and `plot_canvas.render()` reads from.
Keeping it framework-free is what makes JSON style-preset save/load and
undo/redo (both just snapshot this state) straightforward.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

import pandas as pd

# ---------------------------------------------------------------- constants

PLOT_TYPES = ("scatter", "line", "scatter_line", "bar", "heatmap", "surface")

# Panel projections: rect = normal cartesian axes, polar = angular plot
# (x column = angle, y column = radius), 3d = mplot3d axes (series need a
# Z column; "surface" plot type becomes a 3D surface).
PANEL_PROJECTIONS = ("rect", "polar", "3d")

COLORMAPS = (
    "viridis", "plasma", "inferno", "magma", "cividis",
    "coolwarm", "RdBu_r", "seismic", "jet", "hot", "gray",
)

# Color-cycle presets for new series. Okabe-Ito is the standard
# colorblind-safe palette; "origin" mimics OriginLab's default cycle.
COLOR_PALETTES = {
    "default": [
        "#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd",
        "#8c564b", "#e377c2", "#7f7f7f", "#bcbd22", "#17becf",
    ],
    "colorblind": [  # Okabe-Ito
        "#0072B2", "#E69F00", "#009E73", "#D55E00", "#CC79A7",
        "#56B4E9", "#F0E442", "#000000",
    ],
    "origin": [
        "#000000", "#FF0000", "#0000FF", "#008000", "#FF00FF",
        "#000080", "#800080", "#804000",
    ],
    "muted": [
        "#4878D0", "#EE854A", "#6ACC64", "#D65F5F", "#956CB4",
        "#8C613C", "#DC7EC0", "#797979", "#D5BB67", "#82C6E2",
    ],
    "high_contrast": [
        "#004488", "#DDAA33", "#BB5566", "#000000", "#66CCEE",
        "#EE6677", "#228833",
    ],
}

PALETTE_LABELS = {
    "default": "기본 (matplotlib tab10)",
    "colorblind": "컬러블라인드 안전 (Okabe-Ito)",
    "origin": "Origin 스타일",
    "muted": "Muted (차분한 톤)",
    "high_contrast": "고대비",
}

# Journal figure-width presets in inches (single, double column).
JOURNAL_PRESETS = {
    "Nature / Nature 자매지": (3.50, 7.20),
    "APS (PRL, PRB, PRM...)": (3.37, 6.97),
    "ACS (Nano Lett., ACS Nano...)": (3.25, 7.00),
    "Wiley (Adv. Mater., Small...)": (3.50, 7.20),
    "Elsevier (JMMM, APL Mater....)": (3.54, 6.69),
}

MARKER_SHAPES = {
    "circle": "o",
    "square": "s",
    "triangle_up": "^",
    "triangle_down": "v",
    "diamond": "D",
    "star": "*",
    "plus": "+",
    "cross": "x",
    "pentagon": "p",
    "hexagon": "h",
}

LINE_STYLES = {
    "solid": "-",
    "dashed": "--",
    "dashdot": "-.",
    "dotted": ":",
}

# How consecutive points are connected (Origin's "Connect" options).
# straight = plain segments; spline = Catmull-Rom through every point;
# bspline = Chaikin-smoothed (hugs but doesn't pass through points);
# steps_* = staircase (post/pre/mid).
LINE_CONNECTS = ("straight", "spline", "bspline", "steps_h", "steps_v", "steps_mid")

SIDES = ("left", "right", "top", "bottom")

LEGEND_LOCATIONS = (
    "best", "upper right", "upper left", "lower left", "lower right",
    "upper center", "lower center", "center left", "center right", "center",
)

TICK_DIRECTIONS = ("in", "out", "inout")

# Where the paper-style panel label (a, b, (a)...) sits, relative to the axes.
PANEL_LABEL_POSITIONS = ("left_out", "left_in", "right_out", "right_in")

# How an external image is placed inside its panel.
IMAGE_FIT_MODES = ("fit", "fill", "manual")

LAYOUT_MODES = ("grid", "free")

TICK_NOTATIONS = ("auto", "plain", "scientific", "engineering", "scaled")

DEFAULT_COLOR_CYCLE = COLOR_PALETTES["default"]


# ---------------------------------------------------------------- data source

@dataclass
class DataFile:
    """One loaded file: raw table plus the settings used to parse it."""

    path: str
    df: pd.DataFrame
    column_names: list[str] | None
    skip_rows: int = 0
    has_header: bool = True

    def column_label(self, col_index: int) -> str:
        if self.column_names and 0 <= col_index < len(self.column_names):
            name = self.column_names[col_index].strip()
            if name:
                return name
        return f"Col {col_index + 1}"


# ---------------------------------------------------------------- series

@dataclass
class SeriesStyle:
    color: str = "#1f77b4"
    plot_type: str = "scatter_line"  # PLOT_TYPES
    line_width: float = 1.5
    line_style: str = "solid"  # LINE_STYLES key
    line_connect: str = "straight"  # LINE_CONNECTS
    marker_shape: str = "circle"  # MARKER_SHAPES key
    marker_size: float = 6.0
    marker_open: bool = False
    marker_fill_color: str | None = "#ffffff"  # used only when marker_open; None = fully transparent
    marker_edge_width: float = 1.2
    visible: bool = True
    # Bar plot only. bar_width is the fraction (0~1) of this series' slot
    # within the group — when several bar series share a panel they are
    # automatically dodged side-by-side per x position (multi-file OK).
    bar_width: float = 1.0
    bar_edge_width: float = 0.0  # 0 = no outline
    bar_edge_color: str = "#000000"
    bar_alpha: float = 1.0
    # heatmap / 3D surface only
    colormap: str = "viridis"  # COLORMAPS
    # Manual color range for heatmap/surface; None = auto from data.
    cmap_vmin: float | None = None
    cmap_vmax: float | None = None
    show_colorbar: bool = True
    colorbar_tick_size: float = 9.0
    colorbar_label_size: float = 10.0
    colorbar_thickness: float = 0.04  # fraction of the parent axes
    colorbar_pad: float = 0.05  # gap to the axes — raise if it overlaps the Z label
    colorbar_outline_width: float = 1.0
    colorbar_tick_length: float = 3.0
    colorbar_tick_width: float = 1.0
    # Fill the area between the curve and its baseline (y=0, shifted by
    # the series' offset when XRD-stacked).
    fill_under: bool = False
    fill_alpha: float = 0.25


@dataclass
class FitConfig:
    enabled: bool = False
    mode: str = "ax+b"  # "ax+b" or "ax" (through origin)
    show_equation: bool = True
    equation_x: float = 0.05  # axes-fraction position of the equation text
    equation_y: float = 0.95
    line_width: float = 1.5
    extend_to_zero: bool = False  # short-dash segment from x=0 to data start
    extrapolate_min: float | None = None  # solid extrapolation left bound
    extrapolate_max: float | None = None  # solid extrapolation right bound


@dataclass
class ErrorBarStyle:
    enabled: bool = False
    x_err_col: int | None = None  # column index into the same source file; None = no X error
    y_err_col: int | None = None  # column index into the same source file; None = no Y error
    cap_size: float = 3.0
    line_width: float = 1.0
    color: str | None = None  # None = match series color
    every: int = 1  # draw an error bar every Nth point (markers/line still show every point)


@dataclass
class DataSeries:
    source_file: str  # key into DataManager.files (the file path)
    x_col: int
    y_col: int
    # Third data column for heatmap (color value) and 3D plots (z coord).
    z_col: int | None = None
    label: str = ""
    style: SeriesStyle = field(default_factory=SeriesStyle)
    fit: FitConfig = field(default_factory=FitConfig)
    error_bar: ErrorBarStyle = field(default_factory=ErrorBarStyle)
    y_axis: int = 0  # 0 = primary Y, 1 = secondary/double Y
    panel: int = 0  # which subplot panel this series is drawn on
    # Manual vertical offset added to every y value (data units) — the
    # XRD-style "stack curves so they don't overlap" trick. Combined with
    # the panel-level auto stack step when that is enabled.
    y_offset: float = 0.0
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])


# ---------------------------------------------------------------- axis / panel style

@dataclass
class AxisStyle:
    label: str = ""
    # Independent visibility switches: hide the axis title text and/or the
    # tick numbers while keeping ticks themselves — for "arb. unit" figures
    # where absolute values are meaningless.
    show_label: bool = True
    show_tick_labels: bool = True
    label_font_size: float = 13.0
    label_bold: bool = False
    # Gap between the axis title and the tick numbers (matplotlib
    # labelpad, points) / between tick numbers and the axis line.
    label_pad: float = 6.0
    tick_pad: float = 3.5
    tick_label_size: float = 11.0
    auto_range: bool = True
    min: float | None = None
    max: float | None = None
    log_scale: bool = False
    # How tick numbers are written. "auto" = matplotlib default (a shared
    # "1e-6"-style offset text floated above the axis). "plain" = full
    # decimal numbers, no offset text. "scientific" = every tick in its own
    # 1.5e-06 form. "engineering" = SI prefixes (µ, m, k, M...) baked into
    # each tick label instead of a separate offset. "scaled" = divide every
    # tick by 10**tick_scale_pow so e.g. 1e-6 shows as a plain "1" and the
    # user writes the "(µ)" unit into the axis label themselves.
    tick_notation: str = "auto"
    engineering_unit: str = ""
    tick_scale_pow: int = 0  # only for "scaled": displayed = value / 10**this
    # Major tick spacing in data units; None = matplotlib picks automatically.
    # Lets the user thin out crowded tick labels (e.g. step 100 instead of 50).
    tick_step: float | None = None


@dataclass
class LegendStyle:
    show: bool = True
    loc: str = "best"
    font_size: float = 10.0
    ncol: int = 1
    frame_on: bool = False
    bbox_x: float | None = None  # custom anchor, overrides `loc` when set
    bbox_y: float | None = None


@dataclass
class GridStyle:
    show: bool = False
    color: str = "#cccccc"
    width: float = 0.8
    style: str = "dashed"  # LINE_STYLES key


@dataclass
class RefLine:
    """Reference marker inside a panel: a vertical/horizontal line, or a
    shaded band between two positions — e.g. to highlight a peak position
    or a field range."""

    orientation: str = "v"  # "v" = vertical (x position), "h" = horizontal (y position)
    position: float = 0.0
    span: bool = False  # False = single line, True = shaded band position~position2
    position2: float = 1.0
    color: str = "#888888"
    line_style: str = "dashed"  # LINE_STYLES key (line mode)
    line_width: float = 1.0
    alpha: float = 0.25  # fill opacity (span mode)
    # Span only: fade the fill from `position` (full alpha) toward
    # `position2` (transparent) instead of a flat color.
    gradient: bool = False
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])


@dataclass
class Annotation:
    text: str
    x: float
    y: float
    font_size: float = 10.0
    color: str = "#000000"
    arrow: bool = False
    arrow_x: float = 0.0
    arrow_y: float = 0.0
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])


@dataclass
class BoxStyle:
    """The 'box' frame: which spines/ticks are drawn on which side."""

    spines: dict[str, bool] = field(default_factory=lambda: {s: True for s in SIDES})
    major_ticks: dict[str, bool] = field(
        default_factory=lambda: {"left": True, "bottom": True, "right": False, "top": False}
    )
    minor_ticks: dict[str, bool] = field(default_factory=lambda: {s: False for s in SIDES})
    tick_direction: str = "in"
    tick_length_major: float = 4.5
    tick_length_minor: float = 2.5
    tick_width: float = 1.0
    spine_width: float = 1.0


@dataclass
class PanelStyle:
    title: str = ""
    title_font_size: float = 13.0
    # rect (default) / polar / 3d — see PANEL_PROJECTIONS. Polar reads the
    # series X column as angle and Y as radius; 3d additionally uses z_col.
    projection: str = "rect"
    polar_degrees: bool = True  # angle column is in degrees (not radians)
    # Where the radial (amplitude) tick numbers go on a polar panel:
    # "inside" = matplotlib default (along the 22.5° spoke), "outside" =
    # Origin-style column outside the circle along the vertical diameter.
    polar_rlabel_mode: str = "inside"
    # Gap between the circle and the Origin-style outside r-scale
    # (axes-fraction units) — raise it if labels collide with the plot.
    polar_rlabel_pad: float = 0.08
    polar_theta_step: float = 45.0  # angular grid spacing in degrees
    # Broken Y axis (rect panels): the range (y_break_low, y_break_high)
    # is cut out and the two remaining segments are stacked with // marks.
    y_break_enabled: bool = False
    y_break_low: float = 1.0   # top of the lower segment
    y_break_high: float = 10.0  # bottom of the upper segment
    view_elev: float = 30.0  # 3d camera angles
    view_azim: float = -60.0
    x_axis: AxisStyle = field(default_factory=lambda: AxisStyle(label="X"))
    y_axis: AxisStyle = field(default_factory=lambda: AxisStyle(label="Y"))
    y2_axis: AxisStyle = field(default_factory=lambda: AxisStyle(label="Y2"))
    z_axis: AxisStyle = field(default_factory=lambda: AxisStyle(label="Z"))
    box: BoxStyle = field(default_factory=BoxStyle)
    legend: LegendStyle = field(default_factory=LegendStyle)
    grid: GridStyle = field(default_factory=GridStyle)
    annotations: list[Annotation] = field(default_factory=list)
    ref_lines: list[RefLine] = field(default_factory=list)
    # Auto waterfall stack (XRD-style): the Nth visible series on this
    # panel gets an extra N * stack_offset_step added to its y values,
    # on top of each series' own y_offset. Order = the series list order.
    stack_offset_enabled: bool = False
    stack_offset_step: float = 0.0
    # Paper-style panel label ("a", "(b)", ...). Free text so any journal
    # convention works; empty = no label on this panel.
    panel_label: str = ""
    panel_label_pos: str = "left_out"  # PANEL_LABEL_POSITIONS
    panel_label_size: float = 14.0
    panel_label_bold: bool = True
    panel_label_dx: float = 0.0  # axes-fraction fine-tune offsets
    panel_label_dy: float = 0.0
    # External image panel: when image_path is set the panel shows this
    # PNG/JPG/SVG instead of plotted series (axis frame hidden).
    image_path: str = ""
    image_fit: str = "fit"  # IMAGE_FIT_MODES: keep ratio / stretch / manual zoom
    image_zoom: float = 100.0  # % — only used when image_fit == "manual"
    # Free-layout rect in figure fraction (0~1), used when
    # FigureStyle.layout_mode == "free".
    free_x: float = 0.1
    free_y: float = 0.1
    free_w: float = 0.8
    free_h: float = 0.8


@dataclass
class FigureStyle:
    width_in: float = 6.0
    height_in: float = 4.5
    dpi: int = 300
    font_family: str = "Arial"
    panel_rows: int = 1
    panel_cols: int = 1
    hspace: float = 0.35
    wspace: float = 0.35
    # Linked axis limits across all panels (matplotlib sharex/sharey), with
    # duplicate tick numbers on interior panels hidden — most useful for a
    # single row (share_y, panels side by side) or single column (share_x,
    # panels stacked). Works for any grid shape, not just those.
    share_x: bool = False
    share_y: bool = False
    # Only meaningful while share_x/share_y is on: panels are drawn touching
    # (zero gap along the shared direction) and the shared axis label appears
    # once on the outside only — bottom row for X, leftmost column for Y.
    # The Origin-style "merged layers" look.
    share_joined: bool = False
    # "grid" = the classic rows x cols subplot grid. "free" = every panel
    # gets its own rect (free_x/y/w/h) — e.g. one tall panel on the left
    # plus two stacked panels on the right. Sharing/joining is grid-only.
    layout_mode: str = "grid"
    free_panel_count: int = 1
    # Grid-mode column/row size ratios (matplotlib width_ratios /
    # height_ratios). Empty = equal sizes. Edited by dragging the shared
    # boundary between two panels on the canvas; reset when the grid
    # shape changes.
    col_ratios: list[float] = field(default_factory=list)
    row_ratios: list[float] = field(default_factory=list)
    # Color cycle used when adding new series (COLOR_PALETTES key).
    palette: str = "default"
    panels: list[PanelStyle] = field(default_factory=lambda: [PanelStyle()])

    def ensure_panel_count(self) -> None:
        if self.layout_mode == "free":
            needed = max(1, self.free_panel_count)
        else:
            needed = self.panel_rows * self.panel_cols
        while len(self.panels) < needed:
            self.panels.append(PanelStyle())
        del self.panels[needed:]
