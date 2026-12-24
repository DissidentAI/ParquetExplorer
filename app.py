"""ParquetExplorer desktop client."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import os
from pathlib import Path
import sys
import threading
import time

from PySide6.QtCore import Qt, QTimer, QSize
from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut, QColor, QFont
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QDialog, QFileDialog, QInputDialog, QVBoxLayout,
    QHBoxLayout, QLabel, QPushButton, QListWidget, QListWidgetItem, QLineEdit,
    QTableWidget, QTableWidgetItem, QPlainTextEdit, QComboBox, QMenu, QMessageBox,
    QWidget, QAbstractItemView, QHeaderView, QButtonGroup, QSizePolicy,
)

from design import STYLE, Fields, Cells, icon, short_type
from engine import Dataset, BASE_SQL, OPS, build_sql
from hub import Source, list_dataset

EXAMPLE = "DissidentAI/OHLCV-1m-PARQUET_1992_2026_MARKET_DATA"
LIMIT = 100
SUPPORT_URL = "https://gist.github.com/DissidentAI/13586888094ffe224583055533c2e876"


def size(n):
    for suffix in ("B", "KB", "MB", "GB", "TB"):
        if n < 1000 or suffix == "TB":
            return f"{n:.1f} {suffix}" if suffix != "B" else f"{n} B"
        n /= 1000


def label(text, style=""):
    w = QLabel(text)
    w.setTextFormat(Qt.PlainText)
    w.setObjectName(style)
    return w


def button(text, fn=None, style="", symbol=None, color="#475e79"):
    b = QPushButton(text)
    b.setObjectName(style)
    b.setCursor(Qt.PointingHandCursor)
    b.setAutoDefault(False)
    if fn:
        b.clicked.connect(fn)
    if symbol:
        b.setIcon(icon(symbol, color))
        b.setIconSize(QSize(18,18))
    return b


def row(*items, gap=9, name=""):
    parent = QWidget()
    parent.setObjectName(name)
    layout = QHBoxLayout(parent)
    layout.setContentsMargins(0,0,0,0)
    layout.setSpacing(gap)
    for item in items:
        if item is None:
            layout.addStretch()
        else:
            layout.addWidget(item)
    return parent


def compact(w):
    w.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    return w


def make_table():
    w = QTableWidget()
    w.setAlternatingRowColors(True)
    w.setShowGrid(False)
    w.setEditTriggers(QAbstractItemView.NoEditTriggers)
    w.setSelectionMode(QAbstractItemView.ContiguousSelection)
    w.setWordWrap(False)
    w.setItemDelegate(Cells(w))
    w.horizontalHeader().setStretchLastSection(True)
    w.horizontalHeader().setMinimumSectionSize(65)
    w.verticalHeader().setDefaultSectionSize(38)
    w.verticalHeader().setMinimumWidth(49)
    w.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
    return w


class Picker(QDialog):
    def __init__(self, owner, files, parent):
        super().__init__(parent)
        self.setWindowTitle("Choose Parquet files")
        self.resize(690, 540)
        box = QVBoxLayout(self)
        box.setContentsMargins(24,22,24,22)
        box.setSpacing(12)
        box.addWidget(label("Choose files", "title"))
        box.addWidget(compact(label(owner, "muted")))
        search = QLineEdit(placeholderText="Find a filename or folder…")
        box.addWidget(search)
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        for file in files:
            item = QListWidgetItem(f"{file.path}     ·     {size(file.size)}")
            item.setData(Qt.UserRole, file)
            self.list.addItem(item)
        box.addWidget(self.list)
        self.summary = label("", "muted")
        self.go = button("Open selection", self.accept, "primary")
        box.addWidget(row(self.summary, None, button("Cancel", self.reject), self.go))
        self.list.itemSelectionChanged.connect(self.update_count)
        self.list.itemDoubleClicked.connect(self.accept)
        search.textChanged.connect(self.find)
        self.list.setCurrentRow(len(files)-1)
        self.list.scrollToBottom()

    def find(self, value):
        self.list.clearSelection()
        for i in range(self.list.count()):
            item = self.list.item(i)
            item.setHidden(value.lower() not in item.data(Qt.UserRole).path.lower())

    def selected(self):
        return [i.data(Qt.UserRole) for i in self.list.selectedItems() if not i.isHidden()]

    def update_count(self):
        selected = self.selected()
        self.go.setEnabled(bool(selected))
        self.summary.setText(f"{len(selected):,} of {self.list.count():,} selected  ·  "
                             + size(sum(f.size for f in selected)))


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("ParquetExplorer")
        self.setWindowIcon(icon("logo", size=128))
        self.resize(1290, 798)
        self.setMinimumSize(945, 630)
        self.setAcceptDrops(True)
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.cancel = threading.Event()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.future = self.ds = self.page = None
        self.filters = []
        self.pending_close = False
        self.side = self.sidebar()
        main = QWidget()
        main.setObjectName("main")
        box = QVBoxLayout(main)
        box.setContentsMargins(28,24,28,17)
        box.setSpacing(14)
        self.heading = compact(label("ParquetExplorer", "title"))
        self.info = compact(label("", "muted"))
        self.export_btn = button("  Export", self.export_menu, "primary", "save", "white")
        self.origin = label("Offline", "ok")
        for w in (self.origin, self.export_btn):
            w.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.top = row(self.origin, self.heading, self.export_btn, gap=12)
        box.addWidget(self.top)
        box.addWidget(self.info)
        self.tabs = QButtonGroup(self)
        for idx, (name, sym) in enumerate([("Data", "grid"), ("SQL editor", "sql"), ("Schema", "schema")]):
            b = button(" "+name, None, "tab", sym)
            b.setCheckable(True)
            self.tabs.addButton(b, idx)
        self.tabs.button(0).setChecked(True)
        self.tabs.idClicked.connect(self.switch)
        self.reset = button("Reset view", self.reset_view)
        self.nav = row(*self.tabs.buttons(), None, self.reset, name="tabs")
        box.addWidget(self.nav)
        self.field = QComboBox()
        self.field.setMinimumWidth(126)
        self.field.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.op = QComboBox()
        self.op.addItems(OPS)
        self.value = QLineEdit(placeholderText="Enter a value…")
        self.value.setClearButtonEnabled(True)
        self.value.returnPressed.connect(self.add_filter)
        self.op.currentTextChanged.connect(lambda t: self.value.setEnabled("null" not in t))
        self.rules = QComboBox()
        self.rules.setMaximumWidth(260)
        self.remove = button("Remove", self.remove_filter)
        self.chips = row(self.rules, self.remove, None)
        self.chips.hide()
        self.bar = row(self.field, self.op, self.value,
                       button(" Add filter", self.add_filter, "plus", "add", "#127769"))
        box.addWidget(self.bar)
        box.addWidget(self.chips)
        self.editor = QPlainTextEdit()
        self.editor.setFixedHeight(110)
        self.editor.setTabChangesFocus(True)
        self.sql = row(self.editor, button("Run SQL", self.run_sql, "primary"))
        self.sql.hide()
        box.addWidget(self.sql)
        self.table = make_table()
        self.table.horizontalHeader().sectionClicked.connect(self.sort)
        self.schema = make_table()
        self.schema.hide()
        box.addWidget(self.table, 1)
        box.addWidget(self.schema, 1)
        self.status = compact(label("Ready", "muted"))
        self.stop = button("Cancel", self.abort)
        self.stop.hide()
        self.prev = button("", lambda: self.move(-LIMIT), "", "prev")
        self.next = button("", lambda: self.move(LIMIT), "", "next")
        self.prev.setToolTip("Previous 100 rows")
        self.prev.setFixedWidth(43)
        self.next.setFixedWidth(43)
        self.next.setToolTip("Next 100 rows")
        self.range = label("", "muted")
        self.pages = row(self.range, self.prev, self.next)
        self.pages.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        box.addWidget(row(self.status, self.stop, self.pages))
        self.setCentralWidget(row(self.side, main, gap=0))
        for key, fn in [(QKeySequence.Open, self.open_local), ("Ctrl+Return", self.run_sql),
                        (QKeySequence.Copy, self.copy_cells), ("Escape", self.abort)]:
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(fn)
        self.load([], "Market sample")

    def sidebar(self):
        panel = QWidget()
        panel.setObjectName("side")
        panel.setFixedWidth(244)
        box = QVBoxLayout(panel)
        box.setSpacing(10)
        box.setContentsMargins(18,24,18,19)
        mark = QLabel()
        mark.setPixmap(icon("logo", size=36).pixmap(36,36))
        box.addWidget(row(mark, label("ParquetExplorer", "brand"), None, gap=7))
        box.addSpacing(15)
        box.addWidget(button("  Open files", self.open_local, "", "open", "#7bf0d0"))
        box.addWidget(button("  Hugging Face", self.open_hub, "", "cloud", "#7bf0d0"))
        box.addSpacing(19)
        box.addWidget(label("SOURCE", "small"))
        self.current = compact(label("", "current"))
        box.addWidget(self.current)
        box.addSpacing(9)
        self.fields = QListWidget()
        self.fields.setItemDelegate(Fields(self.fields))
        self.fields.setSelectionMode(QAbstractItemView.NoSelection)
        self.fields.setMouseTracking(True)
        self.fields.itemClicked.connect(self.toggle)
        self.fields.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.all = button("Select all", self.select_all, "link")
        box.addWidget(row(label("COLUMNS", "small"), None, self.all))
        self.search = QLineEdit(placeholderText="Search columns…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.find_field)
        box.addWidget(self.search)
        box.addWidget(self.fields, 1)
        self.apply = button("  Apply columns", self.apply_fields, "", "filter", "#7bf0d0")
        box.addWidget(self.apply)
        self.coffee = button(" Buy me a coffee", self.open_support, "coffee", "coffee", "#15191e")
        self.coffee.setToolTip("View donation addresses on GitHub Gist")
        box.addWidget(self.coffee)
        box.addWidget(row(label("DuckDB  ·  UTC", "note"), None, label("v1.0.1", "note")))
        return panel

    def open_support(self):
        if not QDesktopServices.openUrl(QUrl(SUPPORT_URL)):
            self.error("Open this link in your browser to support the project:\n" + SUPPORT_URL)

    def toggle(self, item):
        item.setCheckState(Qt.Unchecked if item.checkState() == Qt.Checked else Qt.Checked)

    def select_all(self):
        for i in range(self.fields.count()):
            self.fields.item(i).setCheckState(Qt.Checked)

    def find_field(self, query):
        for i in range(self.fields.count()):
            item = self.fields.item(i)
            item.setHidden(query.lower() not in item.text().lower())

    def switch(self, idx):
        self.tabs.button(idx).setChecked(True)
        self.bar.setVisible(idx == 0)
        self.chips.setVisible(idx == 0 and bool(self.filters))
        self.sql.setVisible(idx == 1)
        self.table.setVisible(idx != 2)
        self.pages.setVisible(idx != 2)
        self.schema.setVisible(idx == 2)
        self.export_btn.setVisible(idx != 2)
        self.apply.setEnabled(idx == 0)
        if idx == 0 and self.page and self.page.sql != self.visual_query:
            self.work("Restoring filters…", lambda: self.ds.page(self.visual_query), self.show_page)

    def busy(self, state):
        for widget in (self.side, self.top, self.nav, self.bar, self.sql, self.pages, self.chips):
            widget.setEnabled(not state)
        self.stop.setVisible(state)
        self.stop.setEnabled(True)

    def work(self, msg, fn, done):
        if self.future:
            return
        self.cancel.clear()
        self.busy(True)
        self.status.setText(msg)
        self.started = time.perf_counter()
        self.done = done
        self.future = self.pool.submit(fn)
        self.timer.start(35)

    def abort(self):
        if self.future:
            self.cancel.set()
            if self.ds:
                self.ds.db.interrupt()
            self.stop.setEnabled(False)
            self.status.setText("Cancelling…")

    def poll(self):
        if not self.future.done():
            return
        self.timer.stop()
        task, self.future = self.future, None
        self.busy(False)
        try:
            result = task.result()
        except Exception as exc:
            self.status.setText("Cancelled" if self.cancel.is_set() else "Operation failed")
            if not self.cancel.is_set():
                self.error(exc)
        else:
            elapsed = (time.perf_counter()-self.started)*1000
            self.status.setText(f"Ready   ·   {elapsed:,.0f} ms")
            if not self.pending_close:
                self.done(result)
            elif isinstance(result, tuple) and isinstance(result[0], Dataset):
                result[0].close()
        if self.pending_close:
            self.close()

    def closeEvent(self, event):
        if self.future:
            self.pending_close = True
            self.abort()
            event.ignore()
            return
        self.pool.shutdown(wait=True)
        if self.ds:
            self.ds.close()
        event.accept()

    def error(self, reason):
        msg = QMessageBox(self)
        msg.setWindowTitle("ParquetExplorer")
        msg.setTextFormat(Qt.PlainText)
        msg.setText(str(reason)[:1200] or "Operation failed.")
        msg.exec()

    def dragEnterEvent(self, event):
        if not self.future and event.mimeData().hasUrls() and all(
            u.isLocalFile() and u.path().lower().endswith((".pq", ".parquet"))
            for u in event.mimeData().urls()
        ):
            event.acceptProposedAction()

    def dropEvent(self, event):
        self.local([u.toLocalFile() for u in event.mimeData().urls()])

    def open_local(self):
        if not self.future:
            paths, _ = QFileDialog.getOpenFileNames(self, "Open files", "", "Parquet (*.parquet *.pq)")
            if paths:
                self.local(paths)

    def local(self, paths):
        try:
            files = [Source(str(Path(p).resolve()), Path(p).stat().st_size) for p in paths]
        except OSError as e:
            self.error(e)
            return
        self.load(files, Path(paths[0]).name if len(paths)==1 else f"{len(paths)} local files")

    def open_hub(self):
        dialog = QInputDialog(self)
        dialog.setWindowTitle("Hugging Face")
        dialog.setLabelText("Public dataset URL or owner/name")
        dialog.setTextValue(EXAMPLE)
        dialog.setOkButtonText("Browse files")
        dialog.resize(640, 155)
        if dialog.exec():
            value = dialog.textValue()
            self.work("Finding Parquet files…", lambda: list_dataset(value, self.cancel), self.pick)

    def pick(self, result):
        owner, files = result
        picker = Picker(owner, files, self)
        if picker.exec() and picker.selected():
            selected = picker.selected()
            self.load(selected, Path(selected[0].path).name if len(selected)==1 else owner)

    def load(self, files, name):
        def read():
            ds = Dataset(files, name, self.cancel)
            try:
                return ds, ds.page()
            except BaseException:
                ds.close()
                raise
        self.work("Reading Parquet metadata and preview…" if files else "Loading sample…",
                  read, self.opened)

    def opened(self, result):
        if self.ds:
            self.ds.close()
        self.ds, page = result
        ds = self.ds
        self.heading.setText(ds.name)
        self.heading.setToolTip(ds.name)
        self.origin.setText("Hugging Face" if ds.fs else "Local" if ds.sources else "Demo")
        desc = (f"{len(ds.sources)} file{'s' if len(ds.sources)!=1 else ''}   ·   "
                f"{size(sum(f.size for f in ds.sources))}" if ds.sources else "Synthetic market data")
        self.info.setText(f"{ds.count:,} rows   ·   {len(ds.schema):,} columns   ·   {desc}")
        self.current.setText(self.current.fontMetrics().elidedText(ds.name, Qt.ElideMiddle, 180))
        self.current.setToolTip("\n".join(f.path for f in ds.sources) or "Built-in example")
        self.search.clear()
        self.field.clear()
        self.fields.clear()
        self.schema.setColumnCount(2)
        self.schema.setHorizontalHeaderLabels(["Column", "DuckDB type"])
        self.schema.setRowCount(len(ds.schema))
        self.schema.setColumnWidth(0, 320)
        for i, (name, dtype) in enumerate(ds.schema):
            self.field.addItem(name)
            item = QListWidgetItem(name)
            item.setData(Qt.UserRole, dtype)
            item.setToolTip(f"{name} · {dtype}")
            item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            item.setCheckState(Qt.Checked)
            self.fields.addItem(item)
            self.schema.setItem(i,0,QTableWidgetItem(name))
            self.schema.setItem(i,1,QTableWidgetItem(dtype))
        self.op.setCurrentIndex(0)
        self.value.clear()
        self.editor.setPlainText(BASE_SQL)
        self.filtered(page, [])

    def reset_view(self):
        self.select_all()
        self.search.clear()
        self.value.clear()
        self.op.setCurrentIndex(0)
        self.apply_fields([])

    def add_filter(self):
        field, op, value = self.field.currentText(), self.op.currentText(), self.value.text()
        self.apply_fields(self.filters + [(field, op, "" if "null" in op else value)])

    def remove_filter(self):
        rules = self.filters.copy()
        rules.pop(self.rules.currentIndex())
        self.apply_fields(rules)

    def apply_fields(self, filters=None):
        if not isinstance(filters, list):
            filters = self.filters
        cols = [self.fields.item(i).text() for i in range(self.fields.count())
                if self.fields.item(i).checkState()==Qt.Checked]
        if not cols:
            self.error("Select one or more columns.")
            return
        sql = build_sql([] if len(cols)==self.fields.count() else cols, filters)
        self.work("Applying filters…", lambda: self.ds.page(sql), lambda p: self.filtered(p,filters))

    def filtered(self, page, filters):
        self.visual_query = page.sql
        self.filters = filters
        self.rules.clear()
        self.rules.addItems([" ".join(rule) for rule in filters])
        self.rules.setCurrentIndex(len(filters)-1)
        self.value.clear()
        self.editor.setPlainText(page.sql)
        self.show_page(page)
        self.switch(0)

    def run_sql(self):
        if self.tabs.checkedId()==1:
            sql = self.editor.toPlainText()
            self.work("Running query…", lambda: self.ds.page(sql), self.show_page)

    def move(self, delta):
        page = self.page
        self.work("Reading rows…",
                  lambda: self.ds.page(page.sql, page.offset+delta, LIMIT, page.order), self.show_page)

    def sort(self, idx):
        if not self.future:
            page = self.page
            order = (idx, page.order==(idx, False))
            self.work("Sorting…", lambda: self.ds.page(page.sql, order=order), self.show_page)

    def show_page(self, page):
        self.page = page
        t = self.table
        t.setUpdatesEnabled(False)
        t.clear()
        t.setColumnCount(len(page.names))
        t.setRowCount(len(page.rows))
        t.setVerticalHeaderLabels([f"{page.offset+i+1:,}" for i in range(len(page.rows))])
        widths = []
        for i, (name, dtype) in enumerate(zip(page.names, page.types)):
            suffix = ""
            if page.order and page.order[0]==i:
                suffix = "  ↓" if page.order[1] else "  ↑"
            title = QTableWidgetItem(f"{name}{suffix}\n{short_type(dtype)}")
            title.setToolTip(f"{name} · {dtype}\nClick to sort")
            t.setHorizontalHeaderItem(i, title)
            width = max(103, t.fontMetrics().horizontalAdvance(name[:42])+40)
            widths.append(min(320, max(width, 232 if "TIMESTAMP" in dtype else 0)))
        for r, record in enumerate(page.rows):
            for c, value in enumerate(record):
                text = value.isoformat(" ") if isinstance(value, datetime) else str(value)
                if value is None:
                    text = "NULL"
                item = QTableWidgetItem(text[:1024])
                item.setData(Qt.UserRole+1, text)
                item.setToolTip(text[:2048])
                if value is None:
                    item.setForeground(QColor("#91a0b6"))
                elif page.names[c].lower() in ("ticker","symbol") and len(text)<=9:
                    item.setData(Qt.UserRole,"symbol")
                elif not isinstance(value, (str, bytes, datetime)):
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if r < 15:
                    widths[c] = min(320, max(widths[c], t.fontMetrics().horizontalAdvance(text[:50])+30))
                t.setItem(r,c,item)
        spare = max(0, t.width()-t.verticalHeader().width()-20-sum(widths))//max(1,len(widths))
        for i, width in enumerate(widths):
            t.setColumnWidth(i, width+spare)
        t.scrollToTop()
        t.setUpdatesEnabled(True)
        n = len(page.rows)
        self.range.setText(f"Rows {page.offset+1:,} – {page.offset+n:,}" if n else "No matching rows")
        self.prev.setEnabled(page.offset>0)
        self.next.setEnabled(page.more)
        if self.ds.fs:
            self.status.setText(self.status.text()+f"   ·   {size(self.ds.fs.transferred)} read")

    def copy_cells(self):
        table = self.schema if self.schema.isVisible() else self.table
        if not table.hasFocus():
            return
        for rect in table.selectedRanges():
            lines = []
            for r in range(rect.topRow(),rect.bottomRow()+1):
                cells = [table.item(r,c) for c in range(rect.leftColumn(),rect.rightColumn()+1)]
                lines.append("\t".join(i.data(Qt.UserRole+1) or i.text() for i in cells))
            QApplication.clipboard().setText("\n".join(lines))
            break

    def export_menu(self):
        menu = QMenu(self)
        for kind in ("parquet", "csv", "json", "sqlite"):
            action = menu.addAction(f"Export all results as {kind.upper()}")
            action.setData(kind)
        action = menu.exec(self.export_btn.mapToGlobal(self.export_btn.rect().bottomLeft()))
        if action:
            kind = action.data()
            dialog = QFileDialog(self, "Export full query result")
            dialog.setAcceptMode(QFileDialog.AcceptSave)
            dialog.setDefaultSuffix(kind)
            dialog.setNameFilter(f"{kind.upper()} (*.{kind})")
            dialog.selectFile("result."+kind)
            if dialog.exec():
                path = dialog.selectedFiles()[0]
                self.work("Exporting all result rows…", lambda: self.ds.export(self.page, path, kind),
                          lambda p: self.status.setText("Saved  ·  "+Path(p).name))


def main():
    smoke = "--smoke-test" in sys.argv
    if smoke:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
    app = QApplication(sys.argv)
    app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    window = Window()
    window.show()
    if smoke:
        def check():
            if window.future:
                QTimer.singleShot(40, check)
            else:
                ok = bool(window.page and len(window.page.rows)==100)
                window.close()
                app.exit(0 if ok else 1)
        QTimer.singleShot(50, check)
    elif len(sys.argv)>1:
        paths = [p for p in sys.argv[1:] if p.lower().endswith((".parquet", ".pq"))]
        def startup():
            if window.future:
                QTimer.singleShot(40, startup)
            elif paths:
                window.local(paths)
        QTimer.singleShot(50, startup)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
