"""JSON save/load for style presets (FigureStyle) and full projects
(FigureStyle + series list + which files they came from).

Presets deliberately hold no reference to actual data, so one preset (e.g.
"Nature single-column") can be applied to any dataset. Projects additionally
remember file paths + column choices so a whole figure can be reopened later
— but not the data itself, which is re-read from disk on load.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

from app.models import (
    Annotation,
    AxisStyle,
    BoxStyle,
    DataSeries,
    ErrorBarStyle,
    FigureStyle,
    FitConfig,
    GridStyle,
    LegendStyle,
    PanelStyle,
    RefLine,
    SeriesStyle,
)


def _axis_from_dict(d: dict) -> AxisStyle:
    return AxisStyle(**d)


def _box_from_dict(d: dict) -> BoxStyle:
    return BoxStyle(**d)


def _legend_from_dict(d: dict) -> LegendStyle:
    return LegendStyle(**d)


def _grid_from_dict(d: dict) -> GridStyle:
    return GridStyle(**d)


def _annotation_from_dict(d: dict) -> Annotation:
    return Annotation(**d)


def _panel_from_dict(d: dict) -> PanelStyle:
    return PanelStyle(
        title=d.get("title", ""),
        title_font_size=d.get("title_font_size", 13.0),
        projection=d.get("projection", "rect"),
        polar_degrees=d.get("polar_degrees", True),
        polar_rlabel_mode=d.get("polar_rlabel_mode", "inside"),
        polar_rlabel_pad=d.get("polar_rlabel_pad", 0.08),
        polar_theta_step=d.get("polar_theta_step", 45.0),
        y_break_enabled=d.get("y_break_enabled", False),
        y_break_low=d.get("y_break_low", 1.0),
        y_break_high=d.get("y_break_high", 10.0),
        view_elev=d.get("view_elev", 30.0),
        view_azim=d.get("view_azim", -60.0),
        x_axis=_axis_from_dict(d["x_axis"]),
        y_axis=_axis_from_dict(d["y_axis"]),
        y2_axis=_axis_from_dict(d["y2_axis"]),
        z_axis=_axis_from_dict(d["z_axis"]) if "z_axis" in d else AxisStyle(label="Z"),
        box=_box_from_dict(d["box"]),
        legend=_legend_from_dict(d["legend"]),
        grid=_grid_from_dict(d["grid"]),
        annotations=[_annotation_from_dict(a) for a in d.get("annotations", [])],
        ref_lines=[RefLine(**r) for r in d.get("ref_lines", [])],
        stack_offset_enabled=d.get("stack_offset_enabled", False),
        stack_offset_step=d.get("stack_offset_step", 0.0),
        panel_label=d.get("panel_label", ""),
        panel_label_pos=d.get("panel_label_pos", "left_out"),
        panel_label_size=d.get("panel_label_size", 14.0),
        panel_label_bold=d.get("panel_label_bold", True),
        panel_label_dx=d.get("panel_label_dx", 0.0),
        panel_label_dy=d.get("panel_label_dy", 0.0),
        image_path=d.get("image_path", ""),
        image_fit=d.get("image_fit", "fit"),
        image_zoom=d.get("image_zoom", 100.0),
        free_x=d.get("free_x", 0.1),
        free_y=d.get("free_y", 0.1),
        free_w=d.get("free_w", 0.8),
        free_h=d.get("free_h", 0.8),
    )


def figure_style_from_dict(d: dict) -> FigureStyle:
    return FigureStyle(
        width_in=d.get("width_in", 6.0),
        height_in=d.get("height_in", 4.5),
        dpi=d.get("dpi", 300),
        font_family=d.get("font_family", "Arial"),
        panel_rows=d.get("panel_rows", 1),
        panel_cols=d.get("panel_cols", 1),
        hspace=d.get("hspace", 0.35),
        wspace=d.get("wspace", 0.35),
        share_x=d.get("share_x", False),
        share_y=d.get("share_y", False),
        share_joined=d.get("share_joined", False),
        layout_mode=d.get("layout_mode", "grid"),
        free_panel_count=d.get("free_panel_count", 1),
        col_ratios=list(d.get("col_ratios", [])),
        row_ratios=list(d.get("row_ratios", [])),
        palette=d.get("palette", "default"),
        panels=[_panel_from_dict(p) for p in d.get("panels", [])],
    )


def save_style_preset(figure_style: FigureStyle, path: str) -> None:
    Path(path).write_text(json.dumps(dataclasses.asdict(figure_style), indent=2, ensure_ascii=False), encoding="utf-8")


def load_style_preset(path: str) -> FigureStyle:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return figure_style_from_dict(data)


# ------------------------------------------------------------ full project

def series_from_dict(d: dict) -> DataSeries:
    return DataSeries(
        source_file=d["source_file"],
        x_col=d["x_col"],
        y_col=d["y_col"],
        z_col=d.get("z_col"),
        label=d.get("label", ""),
        style=SeriesStyle(**d.get("style", {})),
        fit=FitConfig(**d.get("fit", {})),
        error_bar=ErrorBarStyle(**d.get("error_bar", {})),
        y_axis=d.get("y_axis", 0),
        panel=d.get("panel", 0),
        y_offset=d.get("y_offset", 0.0),
        id=d.get("id") or DataSeries.__dataclass_fields__["id"].default_factory(),
    )


def save_project(figure_style: FigureStyle, series_list: list[DataSeries], path: str) -> None:
    payload = {
        "figure_style": dataclasses.asdict(figure_style),
        "series": [dataclasses.asdict(s) for s in series_list],
    }
    Path(path).write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def load_project(path: str) -> tuple[FigureStyle, list[DataSeries]]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    figure_style = figure_style_from_dict(data["figure_style"])
    series_list = [series_from_dict(s) for s in data.get("series", [])]
    return figure_style, series_list
