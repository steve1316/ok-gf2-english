import re
import unittest
from types import SimpleNamespace

from src.patches import ocr_text_fix_patch as patch


class TestOcrTextFix(unittest.TestCase):
    """assets/ocr_fix/ocr_text_fix.json 的错字兼容（移植自 ok-end-field）。"""

    def setUp(self):
        self._saved = dict(patch._CHAR_CONFUSION)
        patch.reload_ocr_text_fix()

    def tearDown(self):
        patch._CHAR_CONFUSION = self._saved

    def test_regex_escape_and_class_are_safe(self):
        patched = patch._apply_confusion_to_match(re.compile(r"^\d+[镜鏡]像$"))
        self.assertTrue(patched.match("12镜像"))
        self.assertTrue(patched.match("12鏡像"))
        self.assertIsNone(patched.match("像冗余"))

    def test_installed_patch_applies_to_ocr(self):
        from ok.task.task import OCR

        patch.install_ocr_text_fix_patch()
        stub = SimpleNamespace(executor=SimpleNamespace(ocr_po_translation=None))
        result = OCR.fix_match_regex(stub, "镜像冗余")
        self.assertIn("鏡像冗余", result)


if __name__ == "__main__":
    unittest.main()
