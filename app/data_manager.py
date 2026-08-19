from __future__ import annotations

import numpy as np
import pandas as pd

from app.i18n import tr
from app.data_loader import load_table, numeric_column
from app.models import DataFile


class DataManager:
    """Holds every loaded file, keyed by its path.

    A series only stores (source_file, x_col, y_col) — this class is where
    that reference actually turns into numeric arrays, so multiple series
    (even across different files) can be combined on one plot freely.
    """

    def __init__(self) -> None:
        self.files: dict[str, DataFile] = {}

    def load_file(self, path: str, skip_rows: int = 0, has_header: bool = True) -> DataFile:
        result = load_table(path, skip_rows, has_header)
        data_file = DataFile(
            path=path,
            df=result.df,
            column_names=result.column_names,
            skip_rows=skip_rows,
            has_header=has_header,
        )
        self.files[path] = data_file
        return data_file

    def reload_file(self, path: str) -> DataFile:
        existing = self.files[path]
        return self.load_file(path, existing.skip_rows, existing.has_header)

    def remove_file(self, path: str) -> None:
        self.files.pop(path, None)

    def column_label(self, path: str, col_index: int) -> str:
        data_file = self.files.get(path)
        if data_file is None:
            return f"Col {col_index + 1}"
        return data_file.column_label(col_index)

    def column_count(self, path: str) -> int:
        data_file = self.files.get(path)
        return 0 if data_file is None else data_file.df.shape[1]

    def get_xy(self, path: str, x_col: int, y_col: int) -> tuple[np.ndarray, np.ndarray]:
        data_file = self.files[path]
        x = numeric_column(data_file.df, x_col)
        y = numeric_column(data_file.df, y_col)
        mask = x.notna() & y.notna()
        return x[mask].to_numpy(), y[mask].to_numpy()

    def get_xyz(self, path: str, x_col: int, y_col: int, z_col: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Three aligned numeric columns for heatmaps / 3D plots."""
        data_file = self.files[path]
        x = numeric_column(data_file.df, x_col)
        y = numeric_column(data_file.df, y_col)
        z = numeric_column(data_file.df, z_col)
        mask = x.notna() & y.notna() & z.notna()
        return x[mask].to_numpy(), y[mask].to_numpy(), z[mask].to_numpy()

    @staticmethod
    def try_regular_grid(x: np.ndarray, y: np.ndarray, z: np.ndarray):
        """If (x, y) form a complete regular sweep grid (the usual
        instrument map: every x visited for every y), return (X2d, Y2d,
        Z2d) meshes for pcolormesh/plot_surface. Otherwise None — the
        caller falls back to triangulation, which handles scattered
        points without scipy."""
        ux, uy = np.unique(x), np.unique(y)
        if len(ux) < 2 or len(uy) < 2 or len(ux) * len(uy) != len(z):
            return None
        xi = np.searchsorted(ux, x)
        yi = np.searchsorted(uy, y)
        flat = yi * len(ux) + xi
        if len(np.unique(flat)) != len(z):  # duplicates → not a clean grid
            return None
        Z = np.full((len(uy), len(ux)), np.nan)
        Z[yi, xi] = z
        X, Y = np.meshgrid(ux, uy)
        return X, Y, Z

    def get_bar_data(
        self, path: str, x_col: int, y_col: int, y_err_col: int | None = None,
    ) -> tuple[list, np.ndarray, np.ndarray | None, bool]:
        """Bar-plot flavor of get_xy: X may be *categorical* (text labels
        like sample names), which get_xy would silently drop as NaN.

        Returns (x_values, y, y_err, x_is_numeric). When every non-empty X
        cell parses as a number the X list holds floats (bars placed at
        real positions); otherwise it holds the raw strings in file order
        so multiple files can later be aligned by category name."""
        data_file = self.files[path]
        df = data_file.df
        if x_col < 0 or x_col >= df.shape[1]:
            raise ValueError(tr("{}번 열이 존재하지 않습니다.").format(x_col + 1))
        x_raw = df.iloc[:, x_col]
        y = numeric_column(df, y_col)
        y_err = numeric_column(df, y_err_col) if y_err_col is not None else None

        x_num = pd.to_numeric(x_raw, errors="coerce")
        x_nonempty = x_raw.notna() & (x_raw.astype(str).str.strip() != "")
        x_is_numeric = bool(x_nonempty.any()) and bool(x_num[x_nonempty].notna().all())

        mask = y.notna() & x_nonempty
        if y_err is not None:
            mask &= y_err.notna()

        if x_is_numeric:
            x_values = list(x_num[mask].astype(float))
        else:
            x_values = [str(v).strip() for v in x_raw[mask]]
        y_arr = y[mask].to_numpy()
        y_err_arr = np.abs(y_err[mask].to_numpy()) if y_err is not None else None
        return x_values, y_arr, y_err_arr, x_is_numeric

    def get_xy_err(
        self, path: str, x_col: int, y_col: int,
        x_err_col: int | None = None, y_err_col: int | None = None,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray | None, np.ndarray | None]:
        """Like get_xy, but also pulls optional error columns from the same
        file and keeps everything row-aligned — a row missing an error
        value is dropped from all four arrays, not just filled with NaN,
        since matplotlib's errorbar() can't handle NaN in xerr/yerr."""
        data_file = self.files[path]
        x = numeric_column(data_file.df, x_col)
        y = numeric_column(data_file.df, y_col)
        mask = x.notna() & y.notna()

        x_err = numeric_column(data_file.df, x_err_col) if x_err_col is not None else None
        y_err = numeric_column(data_file.df, y_err_col) if y_err_col is not None else None
        if x_err is not None:
            mask &= x_err.notna()
        if y_err is not None:
            mask &= y_err.notna()

        x_arr = x[mask].to_numpy()
        y_arr = y[mask].to_numpy()
        # Error bars are magnitudes by definition; instruments sometimes log
        # signed values, and matplotlib rejects negative xerr/yerr outright,
        # so take the absolute value instead of erroring the whole panel.
        x_err_arr = np.abs(x_err[mask].to_numpy()) if x_err is not None else None
        y_err_arr = np.abs(y_err[mask].to_numpy()) if y_err is not None else None
        return x_arr, y_arr, x_err_arr, y_err_arr
