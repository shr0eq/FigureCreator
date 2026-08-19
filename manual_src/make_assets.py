"""Stage v6 app states offscreen and grab screenshots for the manual."""
import os, sys

sys.path.insert(0, "/Users/w.y.c/Desktop/Claude Code/Figure Creator/v6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QListWidgetItem
from PySide6.QtCore import Qt
app = QApplication([])

from app.main_window import MainWindow
from app.models import Annotation, DataSeries, RefLine

SP = "/private/tmp/claude-501/-Users-w-y-c-Desktop-Claude-Code/d23314d7-9051-47a8-a51a-da101a2f0c2c/scratchpad"
TD = "/Users/w.y.c/Desktop/Claude Code/Figure Creator/test_data_v6"
XR = f"{SP}/v3test"
OUT = f"{SP}/manual_v6"

w = MainWindow()
w.resize(1500, 950)
w.show()
app.processEvents()

def shot(widget, name):
    widget.grab().save(f"{OUT}/{name}.png")
    print("saved", name)

def canvas_shot(name, dpi=100):
    w.canvas.fig.savefig(f"{OUT}/{name}.png", dpi=dpi)
    print("saved", name)

def series(path, label, color, panel=0, x=0, y=1, z=None, **style):
    s = DataSeries(source_file=path, x_col=x, y_col=y, z_col=z, label=label, panel=panel)
    s.style.color = color
    for k, v in style.items():
        setattr(s.style, k, v)
    return s

# ---------- load files & populate UI lists ----------
files = [
    (f"{XR}/xrd_asdep.txt", 2, False), (f"{XR}/xrd_300C.txt", 2, False),
    (f"{TD}/역할테이블_테스트.csv", 0, True), (f"{TD}/맵_격자_R_vs_H_각도.csv", 0, True),
    (f"{TD}/각도의존성_1w_2w.csv", 0, True), (f"{TD}/폴라_로그진폭.csv", 0, True),
    (f"{TD}/축자르기_큰피크.csv", 0, True), (f"{XR}/bar_devA.csv", 0, True),
    (f"{XR}/bar_devB.csv", 0, True),
]
for path, skip, hdr in files:
    w.data_manager.load_file(path, skip, hdr)
    item = QListWidgetItem(os.path.basename(path))
    item.setData(Qt.UserRole, path)
    w.data_panel.file_list.addItem(item)
w.data_panel.file_list.setCurrentRow(2)  # 역할테이블_테스트.csv → role table visible
app.processEvents()
w.data_panel.role_table.cellWidget(2, 1).setCurrentText("Z")
w.data_panel.role_table.cellWidget(3, 1).setCurrentText("Y 오차")
app.processEvents()

# ---------- 01 overview: XRD stack + refs + fill ----------
p = w.figure_style.panels[0]
p.x_axis.label = r"2$\theta$ (deg.)"
p.y_axis.label = "Intensity (arb. units)"
p.y_axis.show_tick_labels = False
p.stack_offset_enabled = True
p.stack_offset_step = 2500.0
p.ref_lines.append(RefLine(orientation="v", position=38.4, color="#888888"))
p.ref_lines.append(RefLine(orientation="v", span=True, position=32.8, position2=33.8,
                           color="#2ca02c", alpha=0.15))
s1 = series(f"{XR}/xrd_asdep.txt", "as-deposited", "#000000", plot_type="line", fill_under=True, fill_alpha=0.15)
s2 = series(f"{XR}/xrd_300C.txt", "300 °C anneal", "#d62728", plot_type="line", fill_under=True, fill_alpha=0.15)
w.series_list = [s1, s2]
w.figure_style.width_in, w.figure_style.height_in = 6.0, 4.2
w.select_series(s1.id)
w.state_changed.emit(); w.render(); app.processEvents()
shot(w, "01_overview")
shot(w.data_panel, "02_data_panel")
canvas_shot("10_xrd_stack")

tabs = {w.tabs.tabText(i): (i, w.tabs.widget(i)) for i in range(w.tabs.count())}
for name, fname, sub in [("시리즈", "03_series_tab", 0), ("축·박스", "04_axis_tab", 1),
                         ("패널+", "05_panelplus_tab", 0), ("피겨·프리셋", "06_figure_tab", 0),
                         ("주석", "07_annot_tab", 1)]:
    i, widget = tabs[name]
    w.tabs.setCurrentIndex(i)
    if hasattr(widget, "sub_tabs"):
        widget.sub_tabs.setCurrentIndex(sub)
    app.processEvents()
    shot(widget, fname)

# ---------- canvases ----------
def reset_panel():
    from app.models import PanelStyle
    w.figure_style.panels[0] = PanelStyle()
    return w.figure_style.panels[0]

# bar
p = reset_panel()
p.x_axis.label = "Sample"; p.y_axis.label = r"Resistance ($\Omega$)"
bA = series(f"{XR}/bar_devA.csv", "Device A", "#1f77b4", plot_type="bar", bar_edge_width=0.8)
bA.error_bar.y_err_col = 2
bB = series(f"{XR}/bar_devB.csv", "Device B", "#ff7f0e", plot_type="bar", bar_edge_width=0.8)
bB.error_bar.y_err_col = 2
w.series_list = [bA, bB]
w.state_changed.emit(); w.render(); canvas_shot("11_bar")

# heatmap
p = reset_panel()
p.x_axis.label = r"$\mu_0 H$ (mT)"; p.y_axis.label = r"$\phi$ (deg.)"
h = series(f"{TD}/맵_격자_R_vs_H_각도.csv", "R (Ω)", "#000", x=0, y=1, z=2, plot_type="heatmap")
w.series_list = [h]
w.state_changed.emit(); w.render(); canvas_shot("12_heatmap")

# 3D surface
p = reset_panel()
p.projection = "3d"
p.x_axis.label = "H (mT)"; p.y_axis.label = r"$\phi$"; p.z_axis.label = "R"
srf = series(f"{TD}/맵_격자_R_vs_H_각도.csv", "R", "#000", x=0, y=1, z=2,
             plot_type="surface", colormap="plasma", colorbar_pad=0.1)
w.series_list = [srf]
w.state_changed.emit(); w.render(); canvas_shot("13_surface")

# polar outside (Origin style, log r)
p = reset_panel()
p.projection = "polar"; p.polar_rlabel_mode = "outside"
p.y_axis.log_scale = True; p.y_axis.label = "Amplitude (arb. units)"
w.figure_style.width_in, w.figure_style.height_in = 5.6, 4.8
pa = series(f"{TD}/폴라_로그진폭.csv", "A", "#0000CC", x=0, y=1, plot_type="line")
pb = series(f"{TD}/폴라_로그진폭.csv", "B", "#DD0000", x=0, y=2, plot_type="line")
w.series_list = [pa, pb]
w.state_changed.emit(); w.render(); canvas_shot("14_polar_outside")

# broken axis
p = reset_panel()
w.figure_style.width_in, w.figure_style.height_in = 5.5, 4.2
p.x_axis.label = "Position (nm)"; p.y_axis.label = "Intensity (cps)"
p.y_break_enabled = True; p.y_break_low = 25.0; p.y_break_high = 1100.0
bk = series(f"{TD}/축자르기_큰피크.csv", "scan", "#000000", plot_type="line")
w.series_list = [bk]
w.state_changed.emit(); w.render(); canvas_shot("15_broken")

# free layout with handles (widget grab to include overlay)
w.figure_style.layout_mode = "free"
w.figure_style.free_panel_count = 2
w.figure_style.ensure_panel_count()
from app.models import PanelStyle
w.figure_style.panels[0] = PanelStyle()
pa_, pb_ = w.figure_style.panels
pa_.free_x, pa_.free_y, pa_.free_w, pa_.free_h = 0.08, 0.12, 0.52, 0.8
pa_.panel_label = "a"; pa_.x_axis.label = r"2$\theta$ (deg.)"; pa_.y_axis.label = "Intensity"
pb_.free_x, pb_.free_y, pb_.free_w, pb_.free_h = 0.68, 0.3, 0.28, 0.45
pb_.panel_label = "b"; pb_.image_path = f"{XR}/device.png"
w.figure_style.width_in, w.figure_style.height_in = 7.0, 4.2
g = series(f"{XR}/xrd_asdep.txt", "XRD", "#000000", plot_type="line")
w.series_list = [g]
w.set_current_panel_index(1)
w.state_changed.emit(); w.render(); app.processEvents()
shot(w.canvas, "16_free_layout")

# connect modes (compact 2x3)
w.figure_style.layout_mode = "grid"
w.figure_style.panel_rows, w.figure_style.panel_cols = 2, 3
w.figure_style.ensure_panel_count()
for i in range(6):
    w.figure_style.panels[i] = PanelStyle()
from app.models import LINE_CONNECTS
w.series_list = []
for i, mode in enumerate(LINE_CONNECTS):
    s = series(f"{XR}/sparse.csv", mode, "#1f77b4", panel=i,
               plot_type="scatter_line", line_connect=mode, marker_size=3.5)
    w.series_list.append(s)
    w.figure_style.panels[i].title = mode
    w.figure_style.panels[i].legend.show = False
w.data_manager.load_file(f"{XR}/sparse.csv", 0, True)
w.figure_style.width_in, w.figure_style.height_in = 9.0, 4.6
w.state_changed.emit(); w.render(); canvas_shot("17_connect_modes", dpi=90)

# latex dialog
w._show_latex_help(); app.processEvents()
shot(w._latex_dialog, "18_latex_dialog")
w._latex_dialog.close()

print("DONE")
