"""Generate the Korean and English v7 overview screenshots for the manuals."""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("MPLCONFIGDIR", "/tmp/figure-creator-manual-mpl")

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT.parent
OUT = Path(__file__).resolve().parent
DATA = PROJECT / "test_data_v6" / "역할테이블_테스트.csv"
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QListWidgetItem

from app import i18n
from app.main_window import MainWindow
from app.models import DataSeries, RefLine


app = QApplication([])
i18n.set_language("en")
window = MainWindow()
window.resize(1500, 950)
window.show()
app.processEvents()

window.data_panel_action.setChecked(True)
window.splitter.setSizes([370, 700, 410])
data_file = window.data_manager.load_file(str(DATA), 0, True)
item = QListWidgetItem(DATA.name)
item.setData(Qt.UserRole, str(DATA))
window.data_panel.file_list.addItem(item)
window.data_panel.file_list.setCurrentItem(item)
app.processEvents()

for row, role in ((0, "X"), (1, "Y"), (2, "Y"), (3, "Y 오차")):
    combo = window.data_panel.role_table.cellWidget(row, 1)
    if combo is not None:
        combo.setCurrentText(role)

series_a = DataSeries(source_file=str(DATA), x_col=0, y_col=1, label="Voltage", panel=0)
series_a.style.color = "#1f77b4"
series_a.style.plot_type = "scatter_line"
series_b = DataSeries(source_file=str(DATA), x_col=0, y_col=2, label="Resistance", panel=0)
series_b.style.color = "#d62728"
series_b.style.plot_type = "line"
panel = window.figure_style.panels[0]
panel.x_axis.label = "Field (mT)"
panel.y_axis.label = "Signal (arb. units)"
panel.ref_lines.append(RefLine(orientation="v", span=True, position=-35, position2=20,
                               color="#2ca02c", alpha=0.12))
window.series_list = [series_a, series_b]
window.select_series(series_a.id)
window.state_changed.emit()
window.render()
app.processEvents()

for language, filename in (("en", "01_overview_en.png"), ("ko", "01_overview_ko.png")):
    i18n.set_language(language)
    window._retranslate_ui()
    window.data_panel_action.setChecked(True)
    window.splitter.setSizes([370, 700, 410])
    app.processEvents()
    if not window.grab().save(str(OUT / filename)):
        raise RuntimeError(f"Could not save {filename}")
    print(f"saved {filename}")

i18n.set_language("en")
window.close()
