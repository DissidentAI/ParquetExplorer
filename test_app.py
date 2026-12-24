import os
os.environ["QT_QPA_PLATFORM"] = "offscreen"
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from PySide6.QtTest import QTest

from app import QApplication, Window, EXAMPLE, Qt, Picker
from engine import Dataset, build_sql
from hub import Source, list_dataset


class EngineTest(unittest.TestCase):
    def setUp(self):
        self.stop = threading.Event()
        self.ds = Dataset([], "demo", self.stop)
        self.addCleanup(self.ds.close)

    def test_filters_and_order(self):
        sql = build_sql(["ticker", "volume"], [("ticker","contains","nvd"),("volume",">","18000")])
        p = self.ds.page(sql, order=(1, True))
        self.assertTrue(p.more)
        self.assertEqual(p.rows, sorted(p.rows, reverse=True))
        self.assertTrue(all(t=="NVDA" and v>18000 for t,v in p.rows))
        self.assertEqual(self.ds.page(build_sql([], [("ticker","=","' OR 1=1 --")])).rows, [])
        self.assertRaises(ValueError, self.ds.page, "SELECT 1; DROP TABLE data")

    def test_export_and_reopen(self):
        p = self.ds.page("SELECT * FROM data WHERE ticker='AAPL' LIMIT 225;")
        with tempfile.TemporaryDirectory() as tmp:
            for fmt in ("csv","json","sqlite","parquet"):
                self.ds.export(p, Path(tmp)/("a."+fmt), fmt)
            self.assertEqual(len((Path(tmp)/"a.csv").read_text().splitlines()), 226)
            self.assertEqual(len(json.loads((Path(tmp)/"a.json").read_text())), 225)
            db = sqlite3.connect(Path(tmp)/"a.sqlite")
            self.assertEqual(db.execute("SELECT COUNT(*) FROM data").fetchone()[0],225)
            db.close()
            path = Path(tmp)/"a.parquet"
            ds = Dataset([Source(str(path), path.stat().st_size)], "file", self.stop)
            try:
                self.assertEqual(ds.page(offset=200).rows[-1][0], "AAPL")
                self.assertEqual(ds.count,225)
                self.assertRaises(ValueError, ds.export, p, path, "parquet")
            finally:
                ds.close()

    @unittest.skipUnless(os.environ.get("TEST_HUB"), "Optional public network test")
    def test_hub(self):
        owner, files = list_dataset(EXAMPLE, self.stop)
        file = next(f for f in files if f.path.endswith("2026-03.parquet"))
        remote = Dataset([file], owner, self.stop)
        try:
            page = remote.page()
            self.assertIn("ticker",page.names)
            self.assertEqual(len(page.rows),100)
            self.assertLess(remote.fs.transferred, file.size)
            print(remote.count, remote.fs.transferred, file.size)
        finally:
            remote.close()


class WindowTest(unittest.TestCase):
    def test_gui(self):
        app = QApplication.instance() or QApplication([])
        window = Window()
        errors = []
        window.error = lambda exc: errors.append(str(exc))
        window.show()

        def wait():
            until = time.monotonic()+15
            while window.future and time.monotonic()<until:
                app.processEvents()
                time.sleep(0.01)
            self.assertFalse(errors)
            self.assertIsNone(window.future)

        try:
            wait()
            self.assertEqual(window.table.rowCount(),100)
            with patch("app.QDesktopServices.openUrl", return_value=True) as launch:
                window.coffee.click()
                launch.assert_called_once()
                self.assertEqual(launch.call_args.args[0].toString(),
                                 "https://gist.github.com/DissidentAI/13586888094ffe224583055533c2e876")
            window.next.click()
            wait()
            self.assertEqual(window.page.offset,100)
            window.value.setText("NVDA")
            window.add_filter()
            wait()
            self.assertEqual(window.page.rows[0][0],"NVDA")
            fields = window.fields
            QTest.mouseClick(fields.viewport(), Qt.LeftButton,
                             pos=fields.visualItemRect(fields.item(2)).center())
            window.apply.click()
            wait()
            self.assertNotIn("open", window.page.names)
            window.tabs.button(1).click()
            window.editor.setPlainText("SELECT count(*) FROM data")
            window.run_sql()
            wait()
            self.assertEqual(window.page.rows, [(12480,)])
            window.tabs.button(0).click()
            wait()
            self.assertEqual(len(window.page.names),6)
            window.tabs.button(2).click()
            self.assertTrue(window.schema.isVisible())
            picker = Picker("example", [Source("abc",1), Source("xyz",2)], window)
            self.assertEqual(picker.selected()[0].path, "xyz")
            picker.find("abc")
            self.assertFalse(picker.selected())
        finally:
            window.close()


if __name__ == "__main__":
    unittest.main()
