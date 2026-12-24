"""Native Qt styling and vector artwork."""
from PySide6.QtCore import Qt, QPointF, QRectF, QSize
from PySide6.QtGui import QIcon, QPainter, QPen, QPixmap, QColor, QPolygonF, QFont
from PySide6.QtWidgets import QStyledItemDelegate, QStyle

ICONS = {
    "coffee": [[(3,8),(17,8),(17,18),(15,21),(5,21),(3,18),(3,8)],
               [(17,9),(20,9),(22,11),(22,14),(20,16),(17,16)],
               [(6,2),(6,5)],[(10,2),(10,5)],[(14,2),(14,5)]],
    "open": [[(2,18),(2,5),(9,5),(11,8),(21,8),(21,11)],[(2,19),(5,11),(23,11),(20,19),(2,19)]],
    "cloud": [[(6,18),(4,18),(2,16),(2,12),(5,10),(6,10),(7,6),(10,4),(14,4),(17,6),(18,10),(20,10),(22,12),(22,16),(20,18),(18,18)],[(12,12),(12,21)],[(8,17),(12,21),(16,17)]],
    "save": [[(12,2),(12,15)],[(7,10),(12,15),(17,10)],[(3,15),(3,21),(21,21),(21,15)]],
    "grid": [[(3,3),(21,3),(21,21),(3,21),(3,3)],[(3,9),(21,9)],[(3,15),(21,15)],[(10,9),(10,21)]],
    "sql": [[(8,6),(2,12),(8,18)],[(16,6),(22,12),(16,18)],[(14,3),(10,21)]],
    "schema": [[(3,4),(7,4),(7,8),(3,8),(3,4)],[(3,16),(7,16),(7,20),(3,20),(3,16)],[(11,6),(21,6)],[(11,18),(21,18)]],
    "filter": [[(2,5),(22,5)],[(6,12),(18,12)],[(10,19),(14,19)]],
    "next": [[(9,5),(16,12),(9,19)]],
    "prev": [[(15,5),(8,12),(15,19)]],
    "add": [[(4,12),(20,12)],[(12,4),(12,20)]],
    "file": [[(5,2),(14,2),(20,8),(20,22),(5,22),(5,2)],[(14,2),(14,8),(20,8)],[(9,12),(16,12)],[(9,16),(15,16)]],
}


def icon(key, color="#ffffff", size=18):
    pix = QPixmap(size*3, size*3)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(size/8, size/8)
    if key == "logo":
        p.setPen(Qt.NoPen)
        for y, shade in [(10, "#3994ed"), (5, "#13c6b0"), (0, "#7af4d3")]:
            p.setBrush(QColor(shade))
            p.drawPolygon(QPolygonF([QPointF(1, y+6.6), QPointF(12,y+1),
                                     QPointF(23,y+6.6), QPointF(12,y+12.2)]))
    else:
        p.setPen(QPen(QColor(color), 1.9, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        for line in ICONS[key]:
            p.drawPolyline(QPolygonF([QPointF(x,y) for x,y in line]))
    p.end()
    pix.setDevicePixelRatio(3)
    return QIcon(pix)


def short_type(name):
    if name.startswith("DECIMAL"):
        return "decimal"
    if name == "TIMESTAMP WITH TIME ZONE":
        return "timestamptz"
    return name.lower() if len(name) < 15 else name[:12].lower() + "…"


class Fields(QStyledItemDelegate):
    def sizeHint(self, opt, index):
        return QSize(140, 37)

    def paint(self, p, opt, index):
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        r = opt.rect
        if opt.state & QStyle.State_MouseOver:
            p.fillRect(r, QColor("#243652"))
        yes = index.data(Qt.CheckStateRole) == Qt.Checked.value
        x, y = r.left()+3, r.center().y()
        p.setPen(QColor("#42d3b4" if yes else "#8291a7"))
        p.setBrush(QColor("#42d3b4" if yes else "#1c2a43"))
        p.drawRoundedRect(QRectF(x, y-7, 14, 14), 3, 3)
        if yes:
            p.setPen(QPen(QColor("#122637"),1.8))
            p.drawPolyline(QPolygonF([QPointF(x+3,y),QPointF(x+6,y+3),QPointF(x+11,y-3)]))
        p.setPen(QColor("#e2eaf5"))
        text = opt.fontMetrics.elidedText(index.data(), Qt.ElideRight, r.width()-110)
        p.drawText(r.adjusted(28,0,-2,0), Qt.AlignVCenter, text)
        p.setPen(QColor("#99afc9"))
        f = QFont(opt.font)
        f.setPixelSize(11)
        p.setFont(f)
        p.drawText(r.adjusted(0,0,-4,0), Qt.AlignRight | Qt.AlignVCenter, short_type(index.data(Qt.UserRole)))
        p.restore()


class Cells(QStyledItemDelegate):
    def paint(self, p, opt, index):
        if index.data(Qt.UserRole) != "symbol" or opt.state & QStyle.State_Selected:
            return super().paint(p, opt, index)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        text = index.data()
        p.fillRect(opt.rect, QColor("#f8fafd" if index.row()%2 else "#ffffff"))
        p.setPen(QColor("#eaf0f6"))
        p.drawLine(opt.rect.bottomLeft(), opt.rect.bottomRight())
        w = min(opt.rect.width()-8, max(58, opt.fontMetrics.horizontalAdvance(text)+20))
        x = opt.rect.center().x() - w/2
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#dcf6ef"))
        p.drawRoundedRect(QRectF(x, opt.rect.center().y()-11, w, 23), 6, 6)
        p.setPen(QColor("#057361"))
        f = QFont(opt.font)
        f.setBold(True)
        f.setPixelSize(12)
        p.setFont(f)
        p.drawText(opt.rect, Qt.AlignCenter, text)
        p.restore()


STYLE = """
QWidget {font-size:14px; color:#1b3049;}
QMainWindow, QDialog, #main {background:#f5f8fc;}
QLabel {background:transparent;}
#side {background:#101d32;}
#side QLabel {color:#ebf3ff;}
#side #brand {font-size:19px; font-weight:700; letter-spacing:-0.6px;}
#side #small {font-size:11px; color:#96abc4; font-weight:650; letter-spacing:1.6px;}
#side #note {font-size:12px; color:#91a7c3;}
#side QListWidget {background:transparent; color:white; border:none; outline:none;}
#side #current {background:#1b3548; border:1px solid #29505a; border-radius:8px;
    color:#8ef3d8; font-size:13px; font-weight:600; padding:10px;}
#title {font-size:25px; font-weight:700; letter-spacing:-0.6px; color:#17283f;}
#muted {color:#61728b; font-size:13px;}
#ok {color:#087966; background:#d8f6ec; border-radius:6px; padding:4px 9px; font-size:12px; font-weight:600;}
QPushButton, QLineEdit, QComboBox {border:1px solid #d5deea; background:white;
    border-radius:7px; padding:0 12px; min-height:35px;}
QPushButton {font-weight:600;}
QPushButton:hover {background:#edf4fb; border-color:#a8bed1;}
QPushButton:disabled {color:#9daec0;}
QPushButton#primary {background:#087e70; color:white; border:none; padding:2px 18px;}
QPushButton#primary:hover {background:#086a5f;}
QPushButton#primary:disabled {background:#9cbbb8;}
QPushButton#plus {background:#e2f5f0; border-color:#bbe4d9; color:#116b60;}
QPushButton#plus:hover {background:#c9efe6;}
#side QPushButton {background:#1e304a; color:#edf5ff; border:1px solid #30435e; text-align:left; padding:2px 14px;}
#side QPushButton:hover {background:#2c4363;}
#side QPushButton#coffee {background:#ffdd00; color:#15191e; border:none; font-weight:700; text-align:center; min-height:40px;}
#side QPushButton#coffee:hover {background:#ffea61;}
#side QPushButton#link {background:transparent; border:none; color:#54dfc2; padding:0; font-size:12px;}
#side QLineEdit {color:white; background:#192a43; border:1px solid #30435e; min-height:32px; font-size:13px;}
QLineEdit:focus,QComboBox:focus {border:1px solid #139787;}
QComboBox {padding-right:21px;}
QComboBox QAbstractItemView, QMenu {background:white; selection-background-color:#ddf6f1; selection-color:#145649;}
QMenu::item {padding:8px 22px;}
#tabs {border-bottom:1px solid #d9e2ed;}
QPushButton#tab {background:transparent; color:#68788e; border:none; border-radius:0; padding:3px 12px;
    border-bottom:3px solid transparent;}
QPushButton#tab:checked {color:#057966; border-bottom-color:#0a9980;}
QPushButton#tab:hover {background:#ebf1f8;}
QTableWidget, QDialog QListWidget {background:white; alternate-background-color:#f8fafd;
    border:1px solid #dce4ee; border-radius:9px; outline:none; selection-background-color:#bdece4;
    selection-color:#174241; padding:1px;}
QTableWidget::item {padding:0 10px; border-bottom:1px solid #eaf0f6;}
QHeaderView {background:#eef3f8; border:none;}
QHeaderView::section {background:#eef3f8; padding:5px 8px; border:0;
    border-right:1px solid #dfe7ef; border-bottom:1px solid #dfe7ef; color:#324966; font-weight:600; font-size:13px;}
QHeaderView::section:vertical {color:#75869b; font-size:12px; font-weight:400;}
QTableCornerButton::section {background:#eef3f8; border:none;}
QPlainTextEdit {background:#14253b; border-radius:8px; padding:9px; color:#b3f7de;
    font-family:Consolas, Menlo, monospace; font-size:15px;}
QDialog QListWidget::item {padding:7px;}
QScrollBar:vertical {width:11px; background:transparent;}
QScrollBar:horizontal {height:11px; background:transparent;}
QScrollBar::handle {background:#a1b3c9; border-radius:4px; min-height:25px; min-width:25px;}
QScrollBar::add-line, QScrollBar::sub-line {height:0;width:0;}
"""
