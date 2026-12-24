"""A page is immutable while displayed. Format just the visible cells."""
from datetime import datetime
from PySide6.QtCore import Qt, QAbstractTableModel, QModelIndex
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QTableView, QAbstractItemView
from design import Cells, short_type


def display(value):
    if value is None:
        return "NULL"
    return value.isoformat(" ") if isinstance(value, datetime) else str(value)


class PageModel(QAbstractTableModel):
    page = None

    def replace(self, page):
        self.beginResetModel()
        self.page = page
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return len(self.page.rows) if self.page and not parent.isValid() else 0

    def columnCount(self, parent=QModelIndex()):
        return len(self.page.names) if self.page and not parent.isValid() else 0

    def headerData(self, section, orientation, role):
        if not self.page or role not in (Qt.DisplayRole, Qt.ToolTipRole):
            return None
        if orientation==Qt.Vertical:
            return f"{self.page.offset+section+1:,}"
        name, dtype = self.page.names[section], self.page.types[section]
        if role==Qt.ToolTipRole:
            return f"{name} · {dtype}\nClick to sort"
        order = self.page.order
        arrow = ("  ↓" if order[1] else "  ↑") if order and order[0]==section else ""
        return f"{name}{arrow}\n{short_type(dtype)}"

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or not self.page:
            return None
        column = index.column()
        value = self.page.rows[index.row()][column]
        if role==Qt.DisplayRole:
            return display(value)[:1024]
        if role==Qt.ToolTipRole:
            return display(value)[:2048]
        if role==Qt.UserRole and self.page.names[column].lower() in ("ticker","symbol"):
            if value is not None and len(str(value))<=9:
                return "symbol"
        if role==Qt.ForegroundRole and value is None:
            return QColor("#91a0b6")
        if role==Qt.TextAlignmentRole and not isinstance(value, (str, bytes, datetime, type(None))):
            return Qt.AlignRight | Qt.AlignVCenter
        return None


class Grid(QTableView):
    def __init__(self):
        super().__init__()
        self.setModel(PageModel(self))
        self.setAlternatingRowColors(True)
        self.setShowGrid(False)
        self.setSelectionMode(QAbstractItemView.ContiguousSelection)
        self.setWordWrap(False)
        self.setItemDelegate(Cells(self))
        self.horizontalHeader().setStretchLastSection(True)
        self.horizontalHeader().setMinimumSectionSize(65)
        self.horizontalHeader().setDefaultSectionSize(140)
        self.verticalHeader().setDefaultSectionSize(38)
        self.verticalHeader().setMinimumWidth(49)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)

    def set_page(self, page):
        self.model().replace(page)
        if not page:
            return
        metrics = self.fontMetrics()
        widths = []
        # Avoid measuring every column of a very wide file.
        for i, name in enumerate(page.names[:64]):
            width = max(103, metrics.horizontalAdvance(name[:42])+40)
            if "TIMESTAMP" in page.types[i]:
                width = max(width,232)
            for record in page.rows[:15]:
                width = max(width,metrics.horizontalAdvance(display(record[i])[:50])+30)
            widths.append(min(320,width))
        spare = max(0,self.width()-self.verticalHeader().width()-20-sum(widths))//max(1,len(widths))
        for i,width in enumerate(widths):
            self.setColumnWidth(i,width+spare)
        self.scrollToTop()

    def copy_text(self):
        for rect in self.selectionModel().selection():
            rows = self.model().page.rows[rect.top():rect.bottom()+1]
            return "\n".join("\t".join(map(display,r[rect.left():rect.right()+1])) for r in rows)
