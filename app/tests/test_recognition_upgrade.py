import unittest
from unittest.mock import patch

from app.services.inventory_service import _resolve_product
from app.services.medicine_recognition_service import recognize_medicine
from app.services.order_extraction_service import extract_simple_medicine_order
from app.services.prescription_ocr_service import parse_recognition


class RecognitionTests(unittest.TestCase):
    def test_misspellings_and_explicit_constraints(self):
        products = [
            {"product_id": 1, "product_name": "Paracetamol 500 mg tablet"},
            {"product_id": 2, "product_name": "Paracetamol 250 mg syrup"},
        ]
        exact, method, _ = _resolve_product(products, [], "Paracetamol 500 mg tablet")
        self.assertEqual(exact["product_id"], 1)
        self.assertEqual(method, "EXACT")
        identity, _, candidates = _resolve_product(products, [], "paracetamal 500 mg tablet")
        self.assertIsNone(identity)
        self.assertEqual([row["product_id"] for row in candidates], [1])
        self.assertEqual(_resolve_product(products, [], "paracetamal 100 mg tablet")[2], [])
        self.assertEqual(_resolve_product(products, [], "unrecognizable")[2], [])

    def test_active_ingredient_and_unicode_catalogue_alias(self):
        products = [{"product_id": 1, "product_name": "Example 500 mg tablet",
                     "active_ingredient": "Paracetamol"}]
        self.assertEqual(_resolve_product(products, [], "paracetamol")[0]["product_id"], 1)
        alias = "\u092a\u0948\u0930\u093e\u0938\u093f\u091f\u093e\u092e\u094b\u0932"
        aliases = [{"product_id": 1, "alias": alias, "alias_type": "VERIFIED"}]
        self.assertEqual(_resolve_product(products, aliases, alias)[1], "ALIAS")

    def test_voice_strength_does_not_imply_quantity(self):
        order = extract_simple_medicine_order("I need paracetamal five hundred milligram.")
        self.assertEqual(order.items[0].dosage, "500 mg")
        self.assertIsNone(order.items[0].quantity)

    def test_suggestions_preserve_original_and_require_review(self):
        with patch("app.services.medicine_recognition_service.lookup_medicine",
                   return_value={"status": "CANDIDATES", "candidates": [{"product_id": 1}]}):
            result = recognize_medicine("Paracetamal 500mg")
        self.assertEqual(result["original_input"], "Paracetamal 500mg")
        self.assertEqual(result["strengths"], ["500 mg"])
        self.assertTrue(result["requires_confirmation"])

    def test_open_cv_prepares_small_low_contrast_image(self):
        from importlib.util import find_spec
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from PIL import Image, ImageDraw
        from app.services.prescription_ocr_service import prepare_image

        if find_spec("cv2") is None:
            self.skipTest("Optional OpenCV wheel is unavailable.")
        with TemporaryDirectory() as directory:
            source = Path(directory) / "original.png"
            image = Image.new("RGB", (400, 200), (170, 170, 170))
            ImageDraw.Draw(image).rectangle((30, 25, 200, 140), fill=(150, 150, 150))
            image.save(source)
            original = source.read_bytes()
            prepared, changes = prepare_image(source, directory)
            self.assertEqual(changes, ["upscale", "local_contrast"])
            self.assertTrue(prepared.is_file())
            self.assertEqual(source.read_bytes(), original)

    def test_voice_silence_skips_loading_whisper(self):
        import numpy as np
        from app.services import speech_service

        with patch.object(speech_service, "decode_audio_compatible", return_value=np.zeros(16000)), \
             patch.object(speech_service, "get_speech_model") as load:
            result = speech_service.transcribe_audio(b"audio", "mr")
        load.assert_not_called()
        self.assertEqual(result["text"], "")
        self.assertEqual(result["segments"], [])

    def test_ocr_retains_bbox_and_word_confidence(self):
        result = parse_recognition("level\tpage_num\tblock_num\tpar_num\tline_num\tleft\ttop\twidth\theight\tconf\ttext\n"
                                   "5\t1\t1\t1\t1\t3\t4\t50\t15\t62\tExample")
        line = result["lines"][0]
        self.assertEqual(line["words"][0]["bbox"], [3, 4, 50, 15])
        self.assertTrue(line["uncertain"])
        self.assertEqual(result["status"], "UNVERIFIED")


if __name__ == "__main__":
    unittest.main()
