import csv
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from langtool_ocr.core import (
    build_isolated_retry_attempts,
    configure_paddlex_runtime_env,
    get_default_detection_model_name,
    get_default_recognition_model_name,
    run_batch_ocr,
)


class FakeOcrEngine:
    def ocr(self, image, cls=True):
        return [
            [
                ([[0, 0], [10, 0], [10, 10], [0, 10]], ("hola", 0.95)),
                ([[0, 12], [40, 12], [40, 22], [0, 22]], ("mundo", 0.85)),
            ]
        ]


class SelectiveFailureEngine:
    def ocr(self, image, cls=True):
        image_name = Path(image).name
        if image_name == "broken.png":
            raise RuntimeError("ocr failed")
        return [[([[0, 0], [8, 0], [8, 8], [0, 8]], ("listo", 0.9))]]


class RunBatchOcrTests(unittest.TestCase):
    def test_turkish_uses_latin_recognition_model(self):
        self.assertEqual(get_default_recognition_model_name("tr"), "latin_PP-OCRv5_mobile_rec")

    def test_turkish_uses_stable_detection_model(self):
        self.assertEqual(get_default_detection_model_name("tr"), "PP-OCRv5_server_det")

    def test_isolated_retry_attempts_try_safer_modes(self):
        self.assertEqual(
            build_isolated_retry_attempts(preprocess=False, fast_detection=True),
            [
                ("primary", False, True),
                ("retry_without_fast_det", False, False),
                ("retry_preprocess_without_fast_det", True, False),
            ],
        )

    def test_configure_paddlex_runtime_env_uses_project_local_cache(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            with patch.dict(os.environ, {"HOME": r"C:\blocked", "USERPROFILE": r"C:\blocked"}, clear=False):
                paths = configure_paddlex_runtime_env(root)

                self.assertEqual(os.environ["HOME"], str(root / ".home"))
                self.assertEqual(os.environ["USERPROFILE"], str(root / ".home"))
                self.assertEqual(os.environ["PADDLE_PDX_CACHE_HOME"], str(root / ".paddlex-cache"))
                self.assertTrue(paths["home"].is_dir())
                self.assertTrue(paths["cache"].is_dir())

    def test_run_batch_ocr_exports_summary_and_details(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            input_dir = root / "input"
            output_dir = root / "output"
            input_dir.mkdir()
            output_dir.mkdir()
            (input_dir / "sample.png").write_bytes(b"fake png")

            result = run_batch_ocr(
                input_dir=input_dir,
                output_dir=output_dir,
                language="es",
                ocr_engine=FakeOcrEngine(),
            )

            self.assertTrue(result["excel_path"].exists())
            self.assertTrue(result["summary_csv_path"].exists())
            self.assertTrue(result["details_csv_path"].exists())
            self.assertTrue(result["failed_csv_path"].exists())
            self.assertEqual(len(result["summary_records"]), 1)
            self.assertEqual(len(result["detail_records"]), 2)

            with result["summary_csv_path"].open("r", encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(rows[0]["status"], "success")
            self.assertEqual(rows[0]["line_count"], "2")
            self.assertEqual(rows[0]["full_text"], "hola\nmundo")

    def test_run_batch_ocr_records_failures_and_continues(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            input_dir = root / "input"
            output_dir = root / "output"
            input_dir.mkdir()
            output_dir.mkdir()
            (input_dir / "broken.png").write_bytes(b"broken")
            (input_dir / "ok.png").write_bytes(b"ok")

            result = run_batch_ocr(
                input_dir=input_dir,
                output_dir=output_dir,
                language="es",
                ocr_engine=SelectiveFailureEngine(),
            )

            self.assertEqual(result["image_count"], 2)
            self.assertEqual(len(result["summary_records"]), 2)

            rows_by_name = {row["file_name"]: row for row in result["summary_records"]}
            self.assertEqual(rows_by_name["broken.png"]["status"], "error")
            self.assertIn("ocr failed", rows_by_name["broken.png"]["error_message"])
            self.assertEqual(rows_by_name["ok.png"]["status"], "success")
            self.assertEqual(rows_by_name["ok.png"]["full_text"], "listo")
            self.assertTrue((output_dir / "failed_images" / "broken.png").exists())

            with result["failed_csv_path"].open("r", encoding="utf-8-sig", newline="") as handle:
                failed_rows = list(csv.DictReader(handle))
            self.assertEqual(len(failed_rows), 1)
            self.assertEqual(failed_rows[0]["file_name"], "broken.png")


if __name__ == "__main__":
    unittest.main()
