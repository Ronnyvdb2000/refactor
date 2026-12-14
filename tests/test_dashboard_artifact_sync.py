import io
import unittest
import zipfile
from dashboard.artifact_sync import destination, extract

class ArtifactSyncTests(unittest.TestCase):
    def test_paths(self):
        self.assertIsNone(destination("../pipeline_control.json"))
        self.assertIsNone(destination("secret.json"))
        self.assertEqual(destination("results/backtest-reports/a.json"), "backtest-reports/a.json")

    def test_extract(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("pipeline_control.json", '{"status":"ok"}')
            z.writestr("secret.txt", "ignored")
        self.assertEqual(extract(buf.getvalue()), {"pipeline_control.json":{"status":"ok"}})

    def test_duplicate(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("pipeline_control.json", "{}")
            z.writestr("results/pipeline_control.json", "{}")
        with self.assertRaises(ValueError):
            extract(buf.getvalue())
