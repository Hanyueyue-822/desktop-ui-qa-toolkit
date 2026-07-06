import unittest

from batch_ocr import build_parser


class BatchOcrCliTests(unittest.TestCase):
    def test_parser_accepts_powershell_style_aliases(self):
        parser = build_parser()

        args = parser.parse_args(
            ["-Input", r"G:\images", "-Output", r"G:\out", "-Lang", "en", "-Preprocess"]
        )

        self.assertEqual(args.input, r"G:\images")
        self.assertEqual(args.output, r"G:\out")
        self.assertEqual(args.lang, "en")
        self.assertTrue(args.preprocess)


if __name__ == "__main__":
    unittest.main()
