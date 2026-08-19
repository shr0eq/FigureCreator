"""Lightweight in-app Korean/English localization.

Design
------
The UI is built in Korean exactly as before. Localization happens in two
layers so that the rest of the app barely changes:

1. A widget-tree *walker* (``translate_tree``) that, on demand, rewrites the
   visible text of every static widget (labels, buttons, group titles, tab
   texts, combo items, tooltips, tool-bar actions...). It stores each
   widget's original Korean text in a Qt dynamic property the first time it
   sees it, and always translates *from that stored source* — so switching
   back and forth between languages is lossless.

2. ``tr(korean)`` for the handful of strings that are produced at run time
   (status-bar messages, dialog titles, context menus, list-item text with
   interpolated numbers). Those call sites pass the Korean source and get
   back Korean or English depending on the current language.

Korean is the source language, so a missing translation simply falls back
to Korean — nothing ever breaks.
"""

from __future__ import annotations

from PySide6.QtCore import QObject, QSettings
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QAbstractButton,
    QComboBox,
    QGroupBox,
    QLabel,
    QLineEdit,
    QTabWidget,
    QToolBar,
    QWidget,
)

# ------------------------------------------------------------ language state

_LANG = "ko"                       # "ko" or "en"
LANGUAGES = (("ko", "한국어"), ("en", "English"))


def get_language() -> str:
    return _LANG


def set_language(lang: str) -> None:
    global _LANG
    _LANG = "en" if lang == "en" else "ko"


def load_saved_language() -> str:
    # v7 starts in English unless the user explicitly chooses otherwise.
    # A v7-specific key avoids inheriting the Korean default saved by older builds.
    lang = QSettings("FigureCreator", "FigureCreator").value("language_v7", "en")
    set_language(lang if lang in ("ko", "en") else "en")
    return _LANG


def save_language(lang: str) -> None:
    QSettings("FigureCreator", "FigureCreator").setValue("language_v7", "en" if lang == "en" else "ko")


def tr(src):
    """Translate a Korean source string for run-time messages."""
    if not isinstance(src, str) or _LANG == "ko":
        return src
    return _TR.get(src, src)


# ------------------------------------------------------------ widget-tree walker

_P_TEXT = "_i18n_src_text"
_P_TIP = "_i18n_src_tip"
_P_TITLE = "_i18n_src_title"
_P_PLACE = "_i18n_src_place"
_P_ITEMS = "_i18n_src_items"
_P_TABS = "_i18n_src_tabs"
_P_SKIP = "_i18n_skip"


def mark_no_translate(widget) -> None:
    """Exclude a widget from the walker — used for controls whose text is
    fully managed elsewhere (the language selector itself, combos whose
    items carry interpolated numbers)."""
    widget.setProperty(_P_SKIP, True)


def _src(obj, prop: str, current: str) -> str:
    stored = obj.property(prop)
    if stored is None:
        obj.setProperty(prop, current)
        return current
    return stored


def _translate_obj(obj) -> None:
    if obj.property(_P_SKIP):
        return

    if isinstance(obj, QGroupBox):
        obj.setTitle(tr(_src(obj, _P_TITLE, obj.title())))
    if isinstance(obj, (QAbstractButton, QLabel, QAction)):
        obj.setText(tr(_src(obj, _P_TEXT, obj.text())))
    if isinstance(obj, QLineEdit):
        ph = obj.placeholderText()
        if ph:
            obj.setPlaceholderText(tr(_src(obj, _P_PLACE, ph)))
    if isinstance(obj, QComboBox):
        src = obj.property(_P_ITEMS)
        if src is None:
            src = [obj.itemText(i) for i in range(obj.count())]
            obj.setProperty(_P_ITEMS, src)
        for i in range(min(obj.count(), len(src))):
            obj.setItemText(i, tr(src[i]))       # itemData is left untouched
    if isinstance(obj, QTabWidget):
        src = obj.property(_P_TABS)
        if src is None:
            src = [obj.tabText(i) for i in range(obj.count())]
            obj.setProperty(_P_TABS, src)
        for i in range(min(obj.count(), len(src))):
            obj.setTabText(i, tr(src[i]))

    if isinstance(obj, (QWidget, QAction)):
        tip = obj.toolTip()
        if tip:
            obj.setToolTip(tr(_src(obj, _P_TIP, tip)))


def translate_tree(root: QWidget) -> None:
    """Re-translate every static widget under ``root`` for the current
    language. Safe to call repeatedly and after language switches."""
    _translate_obj(root)
    for obj in root.findChildren(QObject):
        _translate_obj(obj)
    # Tool-bar QActions are associated, not always reported as children.
    for tb in root.findChildren(QToolBar):
        for act in tb.actions():
            _translate_obj(act)


# ------------------------------------------------------------ translations
# Korean source  ->  English.  Keys must match the source strings exactly.

_TR = {
    # ---- toolbar / main window
    "↺ 실행 취소": "↺ Undo",
    "↻ 다시 실행": "↻ Redo",
    "그림 복사": "Copy figure",
    "현재 그림을 출력 DPI 해상도의 PNG로 클립보드에 복사 (Ctrl/Cmd+Shift+C)":
        "Copy the current figure to the clipboard as a PNG at the export DPI (Ctrl/Cmd+Shift+C)",
    "𝑓ₓ 수식 문법": "𝑓ₓ Math syntax",
    "라벨/범례/주석에 쓸 수 있는 LaTeX(mathtext) 문법 모음 — 예시와 실제 렌더링":
        "LaTeX (mathtext) syntax for labels/legends/annotations — examples with live rendering",
    "🔍 영역 확대": "🔍 Zoom to region",
    "돋보기: 그래프 위에서 사각형을 드래그하면 그 영역이 축 범위가 됩니다.\n더블클릭 = 자동 범위 복원. 토글 없이 Cmd/Ctrl+드래그로도 동작 (일반 패널 전용)":
        "Magnifier: drag a rectangle over the plot to set the axis range to that region.\nDouble-click = restore auto range. Also works with Cmd/Ctrl+drag without toggling (rectangular panels only)",
    " 편집 패널: ": " Edit panel: ",
    "축·범례·주석 탭이 편집할 서브플롯 패널 선택":
        "Choose which subplot panel the Axis / Legend / Annotation tabs edit",
    " 미리보기 확대: ": " Preview zoom: ",
    "화면 표시 배율만 바꿉니다 — 저장 파일에는 영향 없음":
        "Changes on-screen display scale only — no effect on saved files",
    "창에 맞춤": "Fit to window",
    " 언어: ": " Language: ",
    "클릭: 패널 선택 (빈 곳 클릭 = 해제) · 곡선/막대 클릭: 시리즈 선택 · 주석·범례 드래그 이동\n우클릭: 스타일 복사/붙여넣기 · 복제 · 삭제 · Cmd/Ctrl+휠·핀치: 확대/축소\n3D 패널: 드래그=시점 회전 · Option+드래그=패널 이동\n그리드: 패널 사이 경계선 드래그로 행/열 크기 조절 (같은 크기에서 자석)\n자유 배치: 드래그 이동/크기 조절 (스냅: 정렬+크기 일치, Shift=비율 유지) · 방향키 이동 · Delete=삭제":
        "Click: select panel (click empty area = deselect) · Click a curve/bar: select series · Drag to move annotations/legend\n"
        "Right-click: copy/paste style · duplicate · delete · Cmd/Ctrl+wheel/pinch: zoom\n"
        "3D panel: drag = rotate view · Option+drag = move panel\n"
        "Grid: drag the boundary between panels to resize rows/columns (magnet at equal size)\n"
        "Free layout: drag to move/resize (snap: alignment + matching size, Shift = keep ratio) · arrow keys move · Delete removes",
    # ---- main-window tabs (kept short so all tabs fit the panel width)
    "시리즈": "Series",
    "축·박스": "Axis·Box",
    "패널+": "Panel+",
    "범례·그리드": "Legend·Grid",
    "피겨·프리셋": "Figure·Preset",
    "주석": "Notes",
    "내보내기": "Export",
    # ---- main-window status / messages
    "영역 확대는 일반(rect) 패널 전용입니다 — 3D/polar/이미지/축자르기 제외.":
        "Region zoom works on rectangular panels only — not 3D/polar/image/broken-axis.",
    "축 범위를 자동으로 복원했습니다.": "Axis range restored to auto.",
    "컬러바 설정 — 시리즈 탭 · 매핑·3D": "Colorbar settings — Series tab · Mapping / 3D",
    "그리드 모드에서는 패널 삭제 대신 행/열 수를 줄이세요.":
        "In grid mode, reduce the row/column count instead of deleting a panel.",
    "패널 삭제": "Delete panel",
    "패널 스타일 붙여넣기": "Paste panel style",
    "패널 복제 (스타일 그대로 새 패널)": "Duplicate panel (new panel with same style)",
    "자유 배치 모드에서만 가능합니다 (그리드는 행x열이 고정)":
        "Available only in free-layout mode (grid is fixed at rows × cols)",
    "자유 배치 모드에서만 가능합니다 — 그리드는 행/열 수로 조절":
        "Available only in free-layout mode — grids are adjusted by row/column count",
    "그리드 행/열 비율 초기화 (균등)": "Reset grid row/column ratios (equal)",
    # ---- ftemplates (main window)
    "시리즈 {}개": "{} series",
    "패널 {}개": "{} panels",
    "{}x{} in @ {} dpi(저장)": "{}x{} in @ {} dpi (save)",
    "선택: {}": "Selected: {}",
    "오류: {}": "Error: {}",
    "{} {} 편집 — 축·박스 탭": "Edit {} {} — Axis / Box tab",
    "영역 확대: X {}~{}, Y {}~{} (더블클릭=자동 범위 복원)":
        "Region zoom: X {}~{}, Y {}~{} (double-click = restore auto range)",
    "패널 {} 스타일 복사": "Copy style of panel {}",
    "패널 {} 삭제": "Delete panel {}",
    "패널 {} 스타일을 복사했습니다.": "Copied the style of panel {}.",
    "패널 {}에 스타일을 붙여넣었습니다.": "Pasted style onto panel {}.",
    "패널 {}을(를) 삭제하면 이 패널의 시리즈 {}개도 함께 제거됩니다. 계속할까요?":
        "Deleting panel {} will also remove its {} series. Continue?",
    "패널 {}을(를) 삭제했습니다.": "Deleted panel {}.",
    "패널 {}을(를) 복제했습니다 → 패널 {}.": "Duplicated panel {} → panel {}.",
    "그림을 클립보드로 복사했습니다 ({} dpi).": "Copied the figure to the clipboard ({} dpi).",
    "왼쪽 데이터 패널 접기": "Collapse the left data panel",
    "왼쪽 데이터 패널 펼치기": "Expand the left data panel",
    "설정을 찾지 못했습니다: {}": "Setting not found: {}",
    "설정으로 이동: {}": "Opened setting: {}",
    # ---- axis names / kinds (used in status)
    "X축": "X axis",
    "Y축": "Y axis",
    "Y2축": "Y2 axis",
    "라벨": "label",
    "눈금 숫자": "tick numbers",
    "편집 대상: Panel {}  (패널 전환은 상단 툴바에서)":
        "Editing: Panel {}  (switch panels from the top toolbar)",

    # ============================================================ data panel
    "파일": "Files",
    "파일 추가...": "Add file...",
    "폴더 추가...": "Add folder...",
    "선택 파일 제거": "Remove selected file",
    "전체 지우기": "Clear all",
    "읽기 설정 (값을 바꾸면 바로 다시 읽음)": "Read settings (changing a value re-reads immediately)",
    "파일 상단의 주석/메타데이터 줄 수 — 파일 추가 시 자동 추정됨":
        "Number of comment/metadata lines at the top of the file — auto-estimated when a file is added",
    "첫 행을 열 이름으로 사용": "Use the first row as column names",
    "파일을 추가하세요.": "Add a file.",
    "시리즈 추가 — 열 역할 지정 (Origin 방식)": "Add series — assign column roles",
    "각 열의 역할을 지정하세요. Y가 여러 개면 시리즈도 여러 개 생성됩니다. Z = heatmap/3D · X/Y 오차 = 오차 막대 (지정하면 자동 표시, 스타일은 시리즈 탭). X/Z/오차 역할 변경은 이 파일로 만든 기존 시리즈에도 즉시 반영됩니다.":
        "Assign a role to each column. Multiple Y columns create multiple series. Z = heatmap/3D · X/Y error = error bars (shown automatically once assigned; style them in the Series tab). Changing X/Z/error roles also updates existing series made from this file immediately.",
    "열": "Column",
    "역할": "Role",
    "지정한 역할로 시리즈 추가": "Add series with the assigned roles",
    "현재 편집 중인 패널에 추가됩니다 (툴바에서 패널 선택)":
        "Added to the currently edited panel (choose the panel in the toolbar)",
    "추가된 시리즈 (전체 파일 통합)": "Added series (all files)",
    "현재 편집 패널의 시리즈만 표시": "Show only series on the current panel",
    "패널이 많을 때 목록 정리용 — 툴바에서 선택한 패널 기준":
        "Tidies the list when there are many panels — based on the panel selected in the toolbar",
    "선택한 시리즈 제거": "Remove selected series",
    "파일 선택 (여러 개 선택 가능)": "Select files (multiple allowed)",
    "폴더 선택": "Select folder",
    "이 파일을 읽지 못했습니다. Header Skip Rows 값을 조정해 보세요 (주석/메타데이터 줄이 몇 줄인지 세어서 입력).":
        "Could not read this file. Try adjusting Header Skip Rows (count the comment/metadata lines and enter that number).",
    "파일 제거": "Remove file",
    "먼저 파일을 정상적으로 읽어야 시리즈를 추가할 수 있습니다.":
        "You must read a file successfully before adding series.",
    "역할이 'Y'인 열을 하나 이상 지정하세요.": "Assign at least one column the 'Y' role.",
    "불러온 모든 파일과 시리즈를 제거합니다. 계속할까요?":
        "This removes all loaded files and series. Continue?",
    # data-panel role values (display only; internal values stay Korean)
    "무시": "Ignore",
    "X 오차": "X error",
    "Y 오차": "Y error",
    # data-panel ftemplates
    "로드 완료: {}행 x {}열": "Loaded: {} rows x {} cols",
    "이 파일을 사용하는 시리즈 {}개도 함께 제거됩니다. 계속할까요?":
        "The {} series using this file will also be removed. Continue?",
    "역할 변경 적용: 이 파일의 시리즈 {}개에 반영됨":
        "Role change applied: updated {} series from this file",

    # ============================================================ series panel
    "수식 문법 사용 가능: 위첨자 $x^2$, 아래첨자 $R_{xy}$, 그리스문자 $\\mu$, $\\Omega$ 등":
        "Math syntax supported: superscript $x^2$, subscript $R_{xy}$, Greek letters $\\mu$, $\\Omega$, etc.",
    "scatter (점만)": "scatter (points only)",
    "line (선만)": "line (line only)",
    "scatter_line (점+선)": "scatter_line (points + line)",
    "bar (막대)": "bar",
    "heatmap (2D 매핑 — Z열 필요)": "heatmap (2D mapping — needs a Z column)",
    "surface (3D 표면 — 3D 패널 + Z열)": "surface (3D surface — 3D panel + Z column)",
    "직선 (기본)": "Straight (default)",
    "스플라인 — 부드럽게, 모든 점 통과": "Spline — smooth, passes through every point",
    "B-스플라인 — 가장 부드럽게, 점 근사": "B-spline — smoothest, approximates points",
    "계단 (가로 → 세로)": "Step (horizontal → vertical)",
    "계단 (세로 → 가로)": "Step (vertical → horizontal)",
    "계단 (점 중간에서 꺾임)": "Step (mid-point)",
    "좌측 '추가된 시리즈' 목록에서 시리즈를 선택하세요.":
        "Select a series from the 'Added series' list on the left.",
    "기본": "Basic",
    "범례 라벨:": "Legend label:",
    "표시": "Show",
    "색상:": "Color:",
    "종류:": "Type:",
    "매핑 / 3D (heatmap · surface · 3D 선/점)": "Mapping / 3D (heatmap · surface · 3D line/points)",
    "heatmap은 일반 패널에서 (X, Y, Z열)로 2D 컬러맵을 그립니다. surface·3D 선/점은 패널 종류를 '3d'로 바꾼 뒤 사용하세요 (패널+ 탭). 정규 격자 데이터가 아니어도 자동 삼각분할로 그려집니다.":
        "heatmap draws a 2D colormap from (X, Y, Z) columns on a normal panel. For surface and 3D line/points, switch the panel type to '3d' first (Panel+ tab). Irregular (non-gridded) data is drawn via automatic triangulation.",
    "사용 중인 Z 열: 없음": "Z column in use: none",
    "Z 열 지정은 왼쪽 데이터 패널의 역할 테이블에서 합니다":
        "Assign the Z column in the role table of the data panel on the left",
    "컬러맵:": "Colormap:",
    "컬러 범위 수동 (min/max)": "Manual color range (min/max)",
    "해제하면 데이터 최소~최대로 자동": "If off, uses the data min~max automatically",
    "컬러 min:": "Color min:",
    "컬러 max:": "Color max:",
    "컬러바 표시": "Show colorbar",
    "컬러바 숫자 크기:": "Colorbar number size:",
    "컬러바 라벨 크기:": "Colorbar label size:",
    "컬러바 두께 (패널 크기 대비 비율)": "Colorbar thickness (fraction of panel size)",
    "컬러바 두께:": "Colorbar thickness:",
    "패널과 컬러바 사이 간격 — Z축 라벨과 겹치면 키우세요":
        "Gap between panel and colorbar — increase it if it overlaps the Z-axis label",
    "컬러바 간격:": "Colorbar gap:",
    "컬러바 테두리 박스 선 굵기 (0 = 없음)": "Colorbar outline box line width (0 = none)",
    "컬러바 테두리 굵기:": "Colorbar outline width:",
    "컬러바 tick 길이:": "Colorbar tick length:",
    "컬러바 tick 굵기:": "Colorbar tick width:",
    "선": "Line",
    "굵기:": "Width:",
    "스타일:": "Style:",
    "점 사이를 잇는 방식 (Origin의 Connect 옵션). 스플라인은 데이터 점을 모두 지나고, B-스플라인은 더 매끄러운 대신 점을 스쳐 지나갑니다. 히스테리시스 루프에도 안전합니다.":
        "How points are connected. A spline passes through every data point; a B-spline is smoother but only skims past the points. Both are safe for hysteresis loops.",
    "연결 방식:": "Connect:",
    "선 아래 채우기 (커브~기준선 음영)": "Fill under line (shade curve to baseline)",
    "기준선은 y=0 (오프셋 스택 시 각 곡선의 오프셋 기준)":
        "Baseline is y=0 (each curve's offset when offset-stacked)",
    "채우기 불투명도:": "Fill opacity:",
    "심볼": "Symbol",
    "모양:": "Shape:",
    "크기:": "Size:",
    "Open (테두리만, 채우기 별도 지정)": "Open (outline only, fill set separately)",
    "채우기 색상:": "Fill color:",
    "투명하게 (배경 비침)": "Transparent (background shows through)",
    "테두리 굵기:": "Edge width:",
    "막대 (Bar) — 종류를 'bar'로 선택 시 적용": "Bar — applies when type is set to 'bar'",
    "같은 패널의 bar 시리즈들은 x 위치별로 자동으로 나란히(그룹) 배치됩니다 — 다른 파일에서 온 시리즈도 x 값/카테고리 이름 기준으로 정렬됩니다.":
        "Bar series on the same panel are automatically dodged side-by-side per x position — series from different files are aligned by x value / category name too.",
    "자기 슬롯 안에서 막대가 차지하는 비율 (1.0 = 꽉 채움)":
        "Fraction of its slot the bar fills (1.0 = full)",
    "막대 폭 비율:": "Bar width ratio:",
    "불투명도 (1.0 = 불투명)": "Opacity (1.0 = opaque)",
    "불투명도:": "Opacity:",
    "0이면 테두리 없음": "0 means no outline",
    "테두리 색상:": "Edge color:",
    "축 / 패널 배치": "Axis / panel placement",
    "Primary Y (왼쪽)": "Primary Y (left)",
    "Secondary Y (오른쪽, Double-Y)": "Secondary Y (right, double-Y)",
    "서브플롯 패널:": "Subplot panel:",
    "이 시리즈의 모든 y 값에 더해지는 오프셋 (XRD처럼 곡선을 위로 띄울 때). 패널 단위 자동 스택은 '축·박스' 탭의 오프셋 스택 참조.":
        "Offset added to every y value of this series (to lift curves, XRD-style). For a per-panel automatic stack, see the offset stack in the Axis / Box tab.",
    "Y 오프셋:": "Y offset:",
    "오차 막대 표시 스타일": "Error bar display style",
    "오차 열 지정은 왼쪽 데이터 패널의 역할 테이블(X 오차 / Y 오차)에서 합니다. 열이 지정되면 자동으로 표시됩니다.":
        "Assign error columns in the role table of the data panel on the left (X error / Y error). Error bars appear automatically once a column is assigned.",
    "사용 중인 오차 열: 없음": "Error columns in use: none",
    "이 시리즈의 오차 열 해제": "Clear this series' error columns",
    "캡 크기:": "Cap size:",
    "선 굵기:": "Line width:",
    "데이터가 빽빽할 때 N개마다 하나씩만 오차막대 표시":
        "When data is dense, draw an error bar only every Nth point",
    "N개마다 표시:": "Show every N:",
    "시리즈 색상과 동일": "Same as series color",
    "오차막대 색상:": "Error bar color:",
    "활성화": "Enable",
    "모드:": "Mode:",
    "그래프에 수식/R² 표시": "Show equation / R² on the plot",
    "수식 텍스트의 가로 위치 (axes 비율 0~1)": "Horizontal position of the equation text (axes fraction 0~1)",
    "수식 위치 X:": "Equation X:",
    "수식 텍스트의 세로 위치 (axes 비율 0~1)": "Vertical position of the equation text (axes fraction 0~1)",
    "수식 위치 Y:": "Equation Y:",
    "x=0부터 데이터 시작점까지 Short Dash로 연장": "Extend from x=0 to the first data point with a short dash",
    "왼쪽 외삽:": "Extrapolate left:",
    "오른쪽 외삽:": "Extrapolate right:",
    "Fit 선 굵기:": "Fit line width:",
    "선·심볼": "Line / Symbol",
    "막대": "Bar",
    "오차": "Error",
    "매핑·3D": "Mapping / 3D",
    # series-panel dialog titles / ftemplates
    "오차막대 색상 선택": "Choose error bar color",
    "막대 테두리 색상 선택": "Choose bar edge color",
    "채우기 색상 선택": "Choose fill color",
    "색상 선택": "Choose color",
    "사용 중인 오차 열: ": "Error columns in use: ",
    "X 오차 = {}번 열": "X error = column {}",
    "Y 오차 = {}번 열": "Y error = column {}",
    "없음": "none",
    "편집 중: {}  ({})": "Editing: {}  ({})",
    "사용 중인 Z 열: ": "Z column in use: ",
    "{}번 열": "column {}",
    "없음 (왼쪽 데이터 패널에서 Z 역할 지정)": "none (assign the Z role in the data panel on the left)",

    # ============================================================ axis panel
    "auto (기본, 위에 1e-6 식 표시)": "auto (default, shows a 1e-6-style factor above)",
    "plain (지수 없이 그대로)": "plain (full decimals, no exponent)",
    "scientific (매 눈금마다 지수)": "scientific (exponent on every tick)",
    "engineering (µ, m, k, M 단위 접두사)": "engineering (µ, m, k, M SI prefixes)",
    "scaled (배율 지정 — 10^n 으로 나눠서 표시)": "scaled (divide every tick by 10^n)",
    "패널 제목:": "Panel title:",
    "X 축": "X axis",
    "Y 축 (Primary)": "Y axis (Primary)",
    "Y2 축 (Secondary / Double-Y)": "Y2 axis (Secondary / double-Y)",
    "Z 축 (3D 패널 전용)": "Z axis (3D panels only)",
    "라벨:": "Label:",
    "라벨 표시": "Show label",
    "끄면 축 제목 텍스트를 숨깁니다 (라벨 내용은 유지)":
        "If off, hides the axis title text (the label text is kept)",
    "눈금 숫자 표시": "Show tick numbers",
    "끄면 눈금 선은 남기고 숫자만 숨깁니다 — arb. unit 그림용":
        "If off, keeps the tick marks but hides the numbers — for arb.-unit figures",
    "라벨 글자크기:": "Label font size:",
    "굵게": "Bold",
    "눈금 글자크기:": "Tick font size:",
    "축 라벨(제목)과 눈금 숫자 사이 간격 (pt)": "Gap between axis label (title) and tick numbers (pt)",
    "라벨 간격:": "Label gap:",
    "눈금 숫자와 축 선 사이 간격 (pt)": "Gap between tick numbers and the axis line (pt)",
    "눈금 숫자 간격:": "Tick number gap:",
    "눈금 표기:": "Tick notation:",
    "예: V, A, Ω (engineering 모드에서만 사용)": "e.g. V, A, Ω (used only in engineering mode)",
    "단위 표시:": "Unit:",
    "scaled 모드 전용. 예: -6 → 1e-6이 '1'로 표시됨. 라벨에 (µ) 등 단위는 직접 입력.":
        "For scaled mode only. e.g. -6 → 1e-6 shows as '1'. Add the unit like (µ) into the label yourself.",
    "배율 order 10^:": "Scale order 10^:",
    "비우면 자동 (예: 0.5, 100, 5e-7)": "Leave blank for auto (e.g. 0.5, 100, 5e-7)",
    "Major tick 사이 간격 (데이터 단위). 숫자가 빽빽할 때 간격을 키워서 정리":
        "Spacing between major ticks (data units). Increase it to thin out crowded numbers",
    "눈금 간격:": "Tick spacing:",
    "자동 범위": "Auto range",
    "Y축 자르기 (Broken Axis, //)": "Broken Y axis (//)",
    "지정한 구간을 잘라내고 아래·위 두 구간을 // 표시로 이어 붙입니다. 값 차이가 큰 데이터용. 일반(rect) 패널 전용 — Double-Y·bar·heatmap과는 함께 쓸 수 없습니다.":
        "Cuts out the given range and joins the lower and upper segments with // marks. For data with large value gaps. Rectangular panels only — cannot be combined with double-Y, bar, or heatmap.",
    "축 자르기 사용": "Enable broken axis",
    "아래 구간이 여기까지 표시됩니다": "The lower segment is shown up to here",
    "자르기 시작 (아래 구간 끝):": "Break start (top of lower segment):",
    "위 구간이 여기부터 표시됩니다": "The upper segment starts here",
    "자르기 끝 (위 구간 시작):": "Break end (bottom of upper segment):",
    "오프셋 스택 (XRD 스타일)": "Offset stack (XRD style)",
    "이 패널의 N번째 시리즈 y 값에 N × 간격을 자동으로 더해 곡선들이 겹치지 않게 위로 쭈르륵 나열합니다 (시리즈 목록 순서). 개별 미세조정은 '시리즈' 탭의 Y 오프셋과 합산됩니다.":
        "Automatically adds N × step to the Nth series' y values on this panel so curves stack upward without overlapping (in series-list order). Per-series fine-tuning adds to the Y offset in the Series tab.",
    "자동 오프셋 스택 사용": "Enable automatic offset stack",
    "예: 1000, 0.5, 2e4 (데이터 단위)": "e.g. 1000, 0.5, 2e4 (data units)",
    "시리즈 간 간격:": "Step between series:",
    "박스 (Spine / Tick)": "Box (Spine / Tick)",
    "Tick 방향:": "Tick direction:",
    "Major tick 길이:": "Major tick length:",
    "Minor tick 길이:": "Minor tick length:",
    "Tick 굵기:": "Tick width:",
    "Spine 굵기:": "Spine width:",
    "박스": "Box",
    "고급": "Advanced",

    # ============================================================ panel+ panel
    "일반 (직교 좌표)": "Normal (Cartesian)",
    "Angular / Polar (X열=각도, Y열=반지름)": "Angular / Polar (X col = angle, Y col = radius)",
    "3D (시리즈에 Z열 필요)": "3D (series need a Z column)",
    "왼쪽 위 (축 바깥)": "Top-left (outside axes)",
    "오른쪽 위 (축 바깥)": "Top-right (outside axes)",
    "왼쪽 위 (축 안)": "Top-left (inside axes)",
    "오른쪽 위 (축 안)": "Top-right (inside axes)",
    "fit — 비율 유지 (패널 안에 맞춤)": "fit — keep ratio (fit inside panel)",
    "fill — 패널에 꽉 채움 (비율 무시)": "fill — fill the panel (ignore ratio)",
    "manual — 배율 직접 지정": "manual — set the zoom yourself",
    "종류·배치": "Type / Layout",
    "라벨·이미지": "Label / Image",
    "패널 종류": "Panel type",
    "종류:": "Type:",
    "각도 열이 도(°) 단위 (해제 시 라디안)": "Angle column is in degrees (°) (unchecked = radians)",
    "안쪽 (기본 — 22.5° 방향)": "Inside (default — along 22.5°)",
    "바깥 세로축 (Origin 스타일)": "Outside vertical axis",
    "반지름(진폭) 눈금 숫자를 원 안쪽에 둘지, 원 밖 세로 방향으로 나열할지":
        "Whether the radial (amplitude) tick numbers sit inside the circle or run vertically outside it",
    "r 눈금 위치:": "r tick position:",
    "바깥 세로축과 원 사이 간격 (컬러바 간격처럼 그림 비율 단위). 라벨이 각도 눈금과 겹치면 키우세요.":
        "Gap between the outside vertical axis and the circle (figure-fraction units, like the colorbar gap). Increase it if the labels collide with the angular ticks.",
    "바깥 축 간격:": "Outside axis gap:",
    "각도 눈금/그리드 간격 (도). 예: 30 → 0°, 30°, 60°...":
        "Angular tick / grid spacing (degrees). e.g. 30 → 0°, 30°, 60°...",
    "각도 눈금 간격(°):": "Angular tick spacing (°):",
    "반지름 눈금 간격·범위는 축·박스 탭의 Y축 '눈금 간격'과 '자동 범위'에서 조절합니다.":
        "Radial tick spacing and range are set from the Y-axis 'Tick spacing' and 'Auto range' in the Axis / Box tab.",
    "3D 시점 고도(elev):": "3D view elevation (elev):",
    "3D 시점 방위(azim):": "3D view azimuth (azim):",
    "polar: X열=각도, Y열=반지름. 3D: 시리즈 탭에서 Z열 지정 — scatter/line은 3D 곡선, surface는 3D 표면. heatmap은 일반 패널에서 사용.":
        "polar: X col = angle, Y col = radius. 3D: assign a Z column in the Series tab — scatter/line become 3D curves, surface becomes a 3D surface. heatmap stays on a normal panel.",
    "패널 라벨 (논문 스타일 a, b, c...)": "Panel label (paper-style a, b, c...)",
    "원하는 텍스트를 그대로 입력하세요 — a / (a) / A / (i) 등. 비우면 표시 안 함.":
        "Type any text you like — a / (a) / A / (i), etc. Leave blank to hide.",
    "라벨 텍스트:": "Label text:",
    "위치:": "Position:",
    "글자 크기:": "Font size:",
    "위치 미세조정 X:": "Fine-tune X:",
    "위치 미세조정 Y:": "Fine-tune Y:",
    "외부 이미지 패널 (PNG / JPG / SVG)": "External image panel (PNG / JPG / SVG)",
    "이미지를 지정하면 이 패널은 데이터 대신 그 이미지를 표시합니다 (소자 모식도, TEM 사진 등 — 그래프 패널과 혼합 구성). 패널 라벨·주석은 이미지 위에도 표시됩니다.":
        "When an image is set, this panel shows that image instead of data (a device schematic, a TEM image, etc. — mixed with plot panels). Panel labels and annotations still show on top of the image.",
    "(이미지 없음 — 일반 그래프 패널)": "(no image — normal plot panel)",
    "찾기...": "Browse...",
    "해제": "Clear",
    "크기 맞춤:": "Fit mode:",
    "manual 모드 전용 — 그림이 차지하는 영역 자체가 배율만큼 커지거나 작아집니다. 100% 초과 시 이웃 패널과 겹칠 수 있습니다.":
        "For manual mode only — the area the image occupies grows or shrinks by the zoom. Above 100% it may overlap neighboring panels.",
    "배율:": "Zoom:",
    "패널 위치·크기 (자유 배치 모드 전용)": "Panel position / size (free-layout mode only)",
    "피겨·프리셋 탭에서 레이아웃을 '자유 배치'로 바꾸면 활성화됩니다. 값은 전체 그림에 대한 비율(0~1): x·y는 패널 왼쪽 아래 모서리.":
        "Enabled when you switch the layout to 'free' in the Figure / Presets tab. Values are figure fractions (0~1): x·y is the panel's bottom-left corner.",
    "X 위치:": "X position:",
    "Y 위치:": "Y position:",
    "너비:": "Width:",
    "높이:": "Height:",
    "패널 이미지 선택": "Choose panel image",

    # ============================================================ figure panel
    "권장 최대 높이: 대부분 저널 9.0~9.5 in. 해상도: 300 dpi(최소) / 600 dpi(선호).\nNature 3.50/7.20 · APS 3.37/6.97 · ACS 3.25/7.00 · Wiley 3.50/7.20 · Elsevier 3.54/6.69 (단단/양단, inch)":
        "Recommended max height: most journals 9.0~9.5 in. Resolution: 300 dpi (min) / 600 dpi (preferred).\nNature 3.50/7.20 · APS 3.37/6.97 · ACS 3.25/7.00 · Wiley 3.50/7.20 · Elsevier 3.54/6.69 (single/double column, inch)",
    "크기 / 해상도": "Size / Resolution",
    "가로 (inch):": "Width (inch):",
    "세로 (inch):": "Height (inch):",
    "저장/클립보드 복사에 쓰이는 해상도 — 화면 미리보기 배율은 툴바의 확대 슬라이더":
        "Resolution used for saving / clipboard copy — the on-screen preview scale is the toolbar zoom slider",
    "출력 DPI:": "Export DPI:",
    "저널 프리셋 선택...": "Choose a journal preset...",
    "저널 규격:": "Journal spec:",
    "글꼴:": "Font:",
    "새 시리즈를 추가할 때 사용할 색상 순환 팔레트": "Color-cycle palette used when adding new series",
    "색상 팔레트:": "Color palette:",
    "기존 시리즈에 팔레트 다시 칠하기": "Recolor existing series with the palette",
    "현재 팔레트 순서대로 모든 시리즈 색을 다시 배정합니다":
        "Reassigns every series' color in the current palette order",
    "크기·스타일": "Size / Style",
    "서브플롯 레이아웃 (Multi-panel)": "Subplot layout (multi-panel)",
    "균등 그리드 (행 x 열)": "Even grid (rows × cols)",
    "자유 배치 (패널별 위치·크기 직접 지정)": "Free layout (set each panel's position/size)",
    "레이아웃 방식:": "Layout mode:",
    "자유 배치: 예) 왼쪽 큰 패널 1개 + 오른쪽 위아래 2개. 각 패널의 위치·크기는 '패널+' 탭에서 조정합니다. 축 공유/패널 붙이기는 그리드 전용.":
        "Free layout: e.g. one large panel on the left + two stacked on the right. Adjust each panel's position/size in the Panel+ tab. Axis sharing / joining is grid-only.",
    "패널 개수 (자유 배치):": "Panel count (free layout):",
    "행(rows):": "Rows:",
    "열(cols):": "Cols:",
    "행 간격:": "Row gap:",
    "열 간격:": "Column gap:",
    "X축 공유 (열이 1개일 때 — 패널을 위아래로 쌓을 때 유용)":
        "Share X axis (useful with 1 column — panels stacked vertically)",
    "Y축 공유 (행이 1개일 때 — 패널을 옆으로 나열할 때 유용)":
        "Share Y axis (useful with 1 row — panels side by side)",
    "공유 시 패널들의 축 범위가 함께 움직이고, 안쪽 패널의 중복 눈금 숫자는 자동으로 숨겨집니다.":
        "When shared, panels' axis ranges move together and duplicate tick numbers on interior panels are hidden automatically.",
    "패널 붙이기 (간격 0, 라벨은 바깥쪽에만)": "Join panels (zero gap, labels on the outside only)",
    "축 공유가 켜진 방향으로 패널 사이 간격을 0으로 붙이고, 공유 축 라벨은 맨 아래(X 공유)/맨 왼쪽(Y 공유)에만 한 번 표시 — Origin의 merged layer 스타일":
        "Butts panels together (zero gap) along the shared direction, and shows the shared axis label once — at the bottom (share X) / far left (share Y).",
    "X/Y축 공유가 켜져 있을 때만 적용됩니다. 행/열 간격 값은 무시되고 0으로 붙습니다.":
        "Applies only when X/Y axis sharing is on. Row/column gap values are ignored and set to 0.",
    "레이아웃": "Layout",
    "스타일 프리셋": "Style presets",
    "스타일만 저장/적용 (데이터 없음) — v1 프리셋 JSON과 호환됩니다.":
        "Saves/applies style only (no data) — compatible with v1 preset JSON.",
    "프리셋 저장...": "Save preset...",
    "프리셋 불러오기...": "Load preset...",
    "저장": "Save",
    "프로젝트 (데이터 참조 + 시리즈 + 스타일 전체)": "Project (data references + series + full style)",
    "프로젝트 저장...": "Save project...",
    "프로젝트 불러오기...": "Load project...",
    # figure-panel dialog titles / messages
    "스타일 프리셋 저장": "Save style preset",
    "스타일 프리셋 불러오기": "Load style preset",
    "프로젝트 저장": "Save project",
    "프로젝트 불러오기": "Load project",
    "불러오기 실패": "Load failed",
    "데이터 파일 없음": "Data file missing",
    "다음 파일을 찾을 수 없어 다시 불러와야 합니다:\n{}":
        "This file could not be found and needs to be reloaded:\n{}",
    # journal preset item ftemplates
    "단단": "single",
    "양단": "double",
    # journal names
    "Nature / Nature 자매지": "Nature / Nature family journals",

    # ============================================================ legend / grid panel
    "범례 (Legend)": "Legend",
    "위치:": "Position:",
    "글자크기:": "Font size:",
    "열 개수:": "Columns:",
    "테두리 표시": "Show frame",
    "직접 위치 지정 (axes 비율 0~1)": "Set position manually (axes fraction 0~1)",
    "그리드 (Grid)": "Grid",
    "그리드 색상 선택": "Choose grid color",

    # ============================================================ annotation panel
    "주석 목록": "Annotation list",
    "추가": "Add",
    "제거": "Remove",
    "선택한 주석 편집": "Edit selected annotation",
    "텍스트:": "Text:",
    "X (데이터 좌표):": "X (data coords):",
    "Y (데이터 좌표):": "Y (data coords):",
    "글자크기:": "Font size:",
    "화살표 사용": "Use arrow",
    "화살표 끝 X:": "Arrow tip X:",
    "화살표 끝 Y:": "Arrow tip Y:",
    "텍스트 주석": "Text annotations",
    "참조선·영역": "Ref. lines / spans",
    "참조선 / 영역 강조": "Reference lines / spans",
    "peak 위치 같은 지점에 세로/가로 기준선을 긋거나, 두 위치 사이를 음영 처리합니다. 위치는 데이터 좌표 (polar 패널: 세로선=각도).":
        "Draw a vertical/horizontal reference line at a point (e.g. a peak position) or shade the band between two positions. Positions are in data coordinates (polar panel: a vertical line = angle).",
    "선 추가": "Add line",
    "영역 추가": "Add span",
    "세로 (x 위치)": "Vertical (x position)",
    "가로 (y 위치)": "Horizontal (y position)",
    "방향:": "Orientation:",
    "영역(음영) 모드에서 반대쪽 끝 위치": "The other end position in span (shaded) mode",
    "위치 2 (영역):": "Position 2 (span):",
    "선 스타일:": "Line style:",
    "영역(음영) 모드의 채우기 불투명도": "Fill opacity in span (shaded) mode",
    "영역 불투명도:": "Span opacity:",
    "그라데이션 (위치→위치2 로 갈수록 투명)": "Gradient (fades from position to position 2)",
    "영역 모드 전용 — 위치 쪽이 진하고 위치2 쪽으로 갈수록 옅어짐":
        "Span mode only — solid at 'position', fading toward 'position 2'",
    "참조선 색상 선택": "Choose reference-line color",
    # annotation ref-line list labels
    "영역": "span",
    "세로": "vertical",
    "가로": "horizontal",

    # ============================================================ export panel
    "저장 크기는 '피겨·프리셋' 탭의 가로/세로(inch)를 그대로 사용합니다 (자르기 없이 정확한 크기로 저장). DPI도 같은 탭의 출력 DPI 값을 사용합니다 (벡터 형식은 폰트/선 정밀도에는 영향, 파일 크기에는 영향 없음).":
        "The saved size uses the width/height (inch) from the Figure / Presets tab exactly (no cropping, saved at the precise size). The DPI also comes from that tab's export DPI (for vector formats it affects font/line precision, not file size).",
    "내보낼 형식 선택": "Choose formats to export",
    "Figure 내보내기...": "Export figure...",
    "클립보드로 복사 (출력 DPI)": "Copy to clipboard (export DPI)",
    "저장 폴더 열기": "Open save folder",
    "안내": "Notice",
    "내보낼 내용이 없습니다. 데이터 시리즈나 이미지 패널을 먼저 추가하세요.":
        "There is nothing to export. Add a data series or an image panel first.",
    "내보낼 형식을 하나 이상 선택하세요.": "Select at least one format to export.",
    "Figure 저장": "Save figure",
    "내보내기 결과": "Export result",
    "저장됨:\n": "Saved:\n",
    "실패:\n": "Failed:\n",

    # ============================================================ latex help
    "알아두면 좋은 LaTeX 문법 (mathtext)": "Handy LaTeX syntax (mathtext)",
    "팁: 라벨·범례·주석·패널 제목 어디든 $...$ 로 감싼 부분만 수식으로 처리됩니다.\n중괄호 {}로 묶으면 여러 글자를 한 덩어리로: $10^{-6}$ (O) vs $10^-6$ (X).\n백슬래시 명령 뒤에는 공백이나 중괄호: $\\mu_0$, $\\theta$.":
        "Tip: in any label / legend / annotation / panel title, only the part wrapped in $...$ is treated as math.\nUse braces {} to group several characters: $10^{-6}$ (OK) vs $10^-6$ (wrong).\nAfter a backslash command, add a space or braces: $\\mu_0$, $\\theta$.",
    "입력 (복사해서 사용)": "Input (copy and use)",
    "실제 렌더링": "Rendered result",
    "(렌더 실패)": "(render failed)",
    "위첨자": "Superscript",
    "아래첨자": "Subscript",
    "위+아래 동시": "Super + subscript",
    "그리스 문자": "Greek letters",
    "자주 쓰는 조합": "Common combinations",
    "분수": "Fraction",
    "제곱근": "Square root",
    "벡터 / 단위벡터": "Vector / unit vector",
    "연산 기호": "Operators",
    "단위 표기": "Units",
    "굵게 / 곧게(upright)": "Bold / upright",
    "일반 텍스트와 혼용": "Mixed with plain text",

    # ============================================================ plot canvas / loaders
    "{}축 눈금 간격 {}이(가) 데이터 범위에 비해 너무 작아 무시했습니다.":
        "The {}-axis tick spacing {} is too small for the data range and was ignored.",
    "눈금 간격이 데이터 범위에 비해 너무 작아 무시했습니다.":
        "The tick spacing is too small for the data range and was ignored.",
    "읽어온 데이터가 없습니다. Header Skip Rows 값을 확인하세요.":
        "No data was read. Check the Header Skip Rows value.",
    "지원하지 않는 파일 형식입니다: {}": "Unsupported file format: {}",
    "파일을 읽는 중 오류가 발생했습니다: {}": "An error occurred while reading the file: {}",
    "파일 인코딩을 인식할 수 없습니다: {}": "Could not detect the file encoding: {}",
    "{}번 열이 존재하지 않습니다 (파일에는 총 {}개 열이 있습니다).":
        "Column {} does not exist (the file has {} columns in total).",
    "{}번 열이 존재하지 않습니다.": "Column {} does not exist.",
    "Linear fit에는 최소 2개의 데이터 포인트가 필요합니다.": "A linear fit needs at least 2 data points.",

    # ============================================================ color palette labels (models.py)
    "기본 (matplotlib tab10)": "Default (matplotlib tab10)",
    "컬러블라인드 안전 (Okabe-Ito)": "Colorblind-safe (Okabe-Ito)",
    "Origin 스타일": "Origin style",
    "Muted (차분한 톤)": "Muted (soft tones)",
    "고대비": "High contrast",
}
