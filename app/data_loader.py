from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from app.i18n import tr

SUPPORTED_SUFFIXES = (".csv", ".txt", ".xlsx", ".xls", ".xlsm")

# Korean lab instruments commonly export CP949 (Windows Korean) rather than
# UTF-8; latin-1 never fails and is the last resort.
_TEXT_ENCODINGS = ("utf-8-sig", "cp949", "latin-1")


class DataLoadError(Exception):
    pass


@dataclass
class LoadResult:
    df: pd.DataFrame
    column_names: list[str] | None  # None when the file has no header row


def load_table(path: str, skip_rows: int, has_header: bool) -> LoadResult:
    suffix = Path(path).suffix.lower()
    header_arg = 0 if has_header else None
    try:
        if suffix in (".csv", ".txt"):
            df = _read_text_table(path, skip_rows, header_arg)
        elif suffix in (".xlsx", ".xls", ".xlsm"):
            df = pd.read_excel(path, skiprows=skip_rows, header=header_arg)
        else:
            raise DataLoadError(tr("지원하지 않는 파일 형식입니다: {}").format(suffix))
    except DataLoadError:
        raise
    except Exception as exc:  # pandas can raise many different error types
        raise DataLoadError(tr("파일을 읽는 중 오류가 발생했습니다: {}").format(exc)) from exc

    if df.shape[0] == 0 or df.shape[1] == 0:
        raise DataLoadError(tr("읽어온 데이터가 없습니다. Header Skip Rows 값을 확인하세요."))

    column_names = [str(c) for c in df.columns] if has_header else None
    df.columns = range(df.shape[1])
    return LoadResult(df=df, column_names=column_names)


def _read_text_table(path: str, skip_rows: int, header_arg) -> pd.DataFrame:
    last_error: Exception | None = None
    for encoding in _TEXT_ENCODINGS:
        try:
            return pd.read_csv(
                path,
                skiprows=skip_rows,
                header=header_arg,
                sep=None,
                engine="python",
                encoding=encoding,
            )
        except UnicodeDecodeError as exc:
            last_error = exc
            continue
    raise DataLoadError(tr("파일 인코딩을 인식할 수 없습니다: {}").format(last_error))


def guess_skip_rows(path: str, max_scan: int = 200) -> int:
    """Count leading comment/blank lines (lab instruments commonly prefix
    metadata with '#') so newly-added files parse correctly without the
    user having to find the right Header Skip Rows value by trial and error."""
    suffix = Path(path).suffix.lower()
    if suffix not in (".csv", ".txt"):
        return 0

    lines: list[str] = []
    for encoding in _TEXT_ENCODINGS:
        try:
            with open(path, "r", encoding=encoding) as f:
                for _ in range(max_scan):
                    line = f.readline()
                    if not line:
                        break
                    lines.append(line)
            break
        except UnicodeDecodeError:
            lines = []
            continue

    skip = 0
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", "//", ";", "%")):
            skip += 1
            continue
        break
    return skip


def numeric_column(df: pd.DataFrame, col_index: int) -> pd.Series:
    if col_index < 0 or col_index >= df.shape[1]:
        raise DataLoadError(
            tr("{}번 열이 존재하지 않습니다 (파일에는 총 {}개 열이 있습니다).").format(col_index + 1, df.shape[1])
        )
    return pd.to_numeric(df.iloc[:, col_index], errors="coerce")
