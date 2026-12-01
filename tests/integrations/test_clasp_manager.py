import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


SERVER_DIR = Path(__file__).resolve().parents[2] / "server" / "src"
sys.path.insert(0, str(SERVER_DIR))

from nora.adapters.google_apps_script.clasp_manager import validate_dynamic_file


class ValidateDynamicFileTests(unittest.TestCase):
    def test_accepts_javascript_source_for_gas(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            gas_root = Path(temp_dir)
            dynamic_dir = gas_root / "src" / "dynamic"
            dynamic_dir.mkdir(parents=True)
            source = dynamic_dir / "analysis.js"
            source.write_text("function inspectData() { return true; }", encoding="utf-8")

            with patch(
                "nora.adapters.google_apps_script.clasp_manager.GAS_ROOT",
                gas_root,
            ):
                result = validate_dynamic_file(source)

        self.assertTrue(result["approved"])

    def test_rejects_legacy_gs_source_extension(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            gas_root = Path(temp_dir)
            dynamic_dir = gas_root / "src" / "dynamic"
            dynamic_dir.mkdir(parents=True)
            source = dynamic_dir / "analysis.gs"
            source.write_text("function inspectData() { return true; }", encoding="utf-8")

            with patch(
                "nora.adapters.google_apps_script.clasp_manager.GAS_ROOT",
                gas_root,
            ):
                result = validate_dynamic_file(source)

        self.assertFalse(result["approved"])
        self.assertEqual(result["reason"], "Dosya uzantısı .js olmalıdır")
