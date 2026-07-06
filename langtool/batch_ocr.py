from __future__ import annotations

import argparse
import sys
from pathlib import Path

from langtool_ocr.core import run_batch_ocr


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Batch OCR for PNG image folders with Excel and CSV exports."
    )
    parser.add_argument(
        "--input",
        "-Input",
        required=True,
        help="Folder containing PNG images.",
    )
    parser.add_argument(
        "--output",
        "-Output",
        default=str(Path(__file__).resolve().parent / "output"),
        help="Folder where Excel and CSV results will be written.",
    )
    parser.add_argument(
        "--lang",
        "-Lang",
        default="es",
        help="Batch language code for PaddleOCR. Use es for Spanish, en for English, ch for Chinese, tr for Turkish.",
    )
    parser.add_argument(
        "--preprocess",
        "-Preprocess",
        action="store_true",
        help="Apply simple grayscale and threshold preprocessing before OCR.",
    )
    parser.add_argument(
        "--fast-det",
        "-FastDet",
        action="store_true",
        help="Use the faster PP-OCRv5 mobile text detection model.",
    )
    parser.add_argument(
        "--enable-mkldnn",
        "-EnableMkldnn",
        action="store_true",
        help="Enable MKL-DNN CPU acceleration for Paddle inference.",
    )
    parser.add_argument(
        "--cpu-threads",
        "-CpuThreads",
        type=int,
        default=10,
        help="CPU thread count for Paddle inference.",
    )
    return parser


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(line_buffering=True)

    parser = build_parser()
    args = parser.parse_args()

    result = run_batch_ocr(
        input_dir=Path(args.input),
        output_dir=Path(args.output),
        language=args.lang,
        preprocess=args.preprocess,
        progress=True,
        fast_detection=args.fast_det,
        enable_mkldnn=args.enable_mkldnn,
        cpu_threads=args.cpu_threads,
    )

    success_count = sum(1 for row in result["summary_records"] if row["status"] == "success")
    error_count = sum(1 for row in result["summary_records"] if row["status"] == "error")

    print(f"Processed images: {result['image_count']}", flush=True)
    print(f"Successful images: {success_count}", flush=True)
    print(f"Failed images: {error_count}", flush=True)
    print(f"Excel: {result['excel_path']}", flush=True)
    print(f"Summary CSV: {result['summary_csv_path']}", flush=True)
    print(f"Details CSV: {result['details_csv_path']}", flush=True)
    print(f"Failed images CSV: {result['failed_csv_path']}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
