import unittest
from unittest.mock import patch
import sqlite3
import tempfile
from pathlib import Path
from hashlib import sha256
import update_data as m

ok = dict(status="ok")
err = dict(status="error", detail="HTTPError: 403")
class Policy(unittest.TestCase):
    def test_run101(self):
        self.assertTrue(m.decision([err]*8+[ok,ok],[err],True))
    def test_empty(self):
        self.assertFalse(m.decision([err],[err],True))
    def test_no_cache(self):
        self.assertFalse(m.decision([ok],[err],False))
    def test_bad_excel(self):
        self.assertFalse(m.decision([ok],[dict(status="error",detail="ValueError: bad")],True))
    def test_cache(self):
        with tempfile.TemporaryDirectory() as d:
            base=Path(d)
            f=base/"raw.xlsx"
            f.write_bytes(b"sample")
            db=sqlite3.connect(":memory:")
            db.executescript("create table steo_vintages(vintage_id,raw_path,sha256); create table steo_values(vintage_id,series); insert into steo_values values(1,'x');")
            db.execute("insert into steo_vintages values(1,?,?)",(f.name,sha256(f.read_bytes()).hexdigest()))
            self.assertTrue(m.verify_cache(db,base,{"x"}))
            f.write_bytes(b"changed")
            with self.assertRaises(RuntimeError):
                m.verify_cache(db,base,{"x"})
            db.close()
    def fetch(self):
        return m.prices_for("DCOILBRENTEU","2026-01-01","2026-01-31","testkey")
    @patch("update_data.download")
    def test_fallback(self, download):
        download.side_effect=[TimeoutError("testkey"),"observation_date,DCOILBRENTEU\n2026-01-05,77\n2027-01-01,99"]
        rows,details=self.fetch()
        self.assertEqual([r[1] for r in rows],[77])
        self.assertNotIn("testkey",str(details))
    @patch("update_data.download")
    def test_eia(self, download):
        download.return_value='{"response":{"data":[{"period":"2026-01-05","series":"RBRTE","value":"72","units":"$/BBL"}]}}'
        self.assertEqual(self.fetch()[0][0][1],72)
        self.assertEqual(download.call_count,1)
    @patch("update_data.download")
    def test_invalid(self, download):
        download.side_effect=["invalid","DATE,DCOILBRENTEU\n2026-01-05,inf"]
        self.assertFalse(self.fetch()[0])
