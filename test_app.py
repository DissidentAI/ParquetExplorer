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
from session import Session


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

    def test_preview_keeps_full_export(self):
        sql = "SELECT repeat('x', 50000) AS body, [1,2,3] AS ids"
        result = self.ds.page(sql, preview=True)
        self.assertTrue(result.truncated)
        self.assertLess(len(result.rows[0][0]), 9000)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"test.json"
            self.ds.export(result, path, "json")
            self.assertEqual(len(json.loads(path.read_text())[0]["body"]), 50000)

    def test_large_local_selection_and_worker_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            inputs = []
            for idx in range(5):
                path = Path(tmp)/f"{idx}.parquet"
                self.ds.export(self.ds.page(f"SELECT {idx} AS file_id, i FROM range(100000) t(i)"),path,"parquet")
                inputs.append(Source(str(path),path.stat().st_size))
            session = Session(inputs,"many",self.stop)
            try:
                self.assertEqual(len(session.page().rows),100)
                self.assertEqual(session.count,500000)
                self.assertEqual(session.page("SELECT count(*) FROM data").rows,[(500000,)])
                self.stop.set()
                with self.assertRaises(InterruptedError):
                    session.page()
                self.stop.clear()
                self.assertEqual(session.page("SELECT max(file_id) FROM data").rows,[(4,)])
                session.process.terminate()
                session.process.join(5)
                with self.assertRaisesRegex(RuntimeError, "worker stopped"):
                    session.page()
                self.assertEqual(session.page("SELECT count(*) FROM data").rows,[(500000,)])
            finally:
                session.close()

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
            until = time.monotonic()+45
            while window.future and time.monotonic()<until:
                app.processEvents()
                time.sleep(0.01)
            self.assertFalse(errors)
            self.assertIsNone(window.future)

        try:
            wait()
            self.assertEqual(window.table.model().rowCount(),100)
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
            self.assertEqual(picker.bulk.text(),"Select all matches")
            picker.bulk.click()
            self.assertEqual([f.path for f in picker.selected()],["abc"])
            picker.find("")
            picker.bulk.click()
            self.assertEqual(len(picker.selected()),2)
            picker.bulk.click()
            self.assertFalse(picker.go.isEnabled())
            picker.find("no match")
            self.assertFalse(picker.bulk.isEnabled())
            self.assertTrue(window.sharing.isHidden())
            window.ds.repo = EXAMPLE
            with patch("app.QApplication.clipboard") as clipboard:
                window.copy_badge()
                markdown = clipboard.return_value.setText.call_args.args[0]
                window.share_dataset()
                url = clipboard.return_value.setText.call_args.args[0]
                self.assertEqual(url,"https://dissidentai.github.io/ParquetExplorer/?dataset="+EXAMPLE)
                self.assertIn("Open in ParquetExplorer",markdown)
                self.assertTrue(markdown.endswith("]("+url+")"))
        finally:
            window.close()


if __name__ == "__main__":
    unittest.main()
