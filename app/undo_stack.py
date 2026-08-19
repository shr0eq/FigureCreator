"""Snapshot-based undo/redo over (FigureStyle, series list).

v2: adds *coalescing* — rapid consecutive edits of the same control (same
`key`, e.g. dragging a spinbox) collapse into a single undo step, so one
Cmd+Z returns to the state before the whole burst instead of stepping
through every intermediate value. Pushes with key=None never coalesce.
"""

from __future__ import annotations

import dataclasses
import time

from app.models import DataSeries, FigureStyle
from app.presets import figure_style_from_dict, series_from_dict

Snapshot = tuple[dict, list[dict]]


class UndoStack:
    def __init__(self, max_depth: int = 80, coalesce_secs: float = 1.2) -> None:
        self._past: list[Snapshot] = []
        self._future: list[Snapshot] = []
        self._max_depth = max_depth
        self._coalesce_secs = coalesce_secs
        self._last_key: str | None = None
        self._last_time = 0.0

    @property
    def can_undo(self) -> bool:
        return bool(self._past)

    @property
    def can_redo(self) -> bool:
        return bool(self._future)

    def clear(self) -> None:
        self._past.clear()
        self._future.clear()
        self._last_key = None

    def push(self, figure_style: FigureStyle, series_list: list[DataSeries], key: str | None = None) -> None:
        now = time.monotonic()
        if (
            key is not None
            and key == self._last_key
            and now - self._last_time < self._coalesce_secs
            and self._past
        ):
            # Same control edited again within the window: keep the snapshot
            # from the start of the burst, just extend the window.
            self._last_time = now
            self._future.clear()
            return

        self._past.append(self._snapshot(figure_style, series_list))
        if len(self._past) > self._max_depth:
            self._past.pop(0)
        self._future.clear()
        self._last_key = key
        self._last_time = now

    def undo(self, figure_style: FigureStyle, series_list: list[DataSeries]):
        if not self._past:
            return None
        self._future.append(self._snapshot(figure_style, series_list))
        self._last_key = None  # never coalesce across an undo boundary
        return self._restore(self._past.pop())

    def redo(self, figure_style: FigureStyle, series_list: list[DataSeries]):
        if not self._future:
            return None
        self._past.append(self._snapshot(figure_style, series_list))
        self._last_key = None
        return self._restore(self._future.pop())

    @staticmethod
    def _snapshot(figure_style: FigureStyle, series_list: list[DataSeries]) -> Snapshot:
        return (
            dataclasses.asdict(figure_style),
            [dataclasses.asdict(s) for s in series_list],
        )

    @staticmethod
    def _restore(snapshot: Snapshot) -> tuple[FigureStyle, list[DataSeries]]:
        style_dict, series_dicts = snapshot
        return figure_style_from_dict(style_dict), [series_from_dict(d) for d in series_dicts]
