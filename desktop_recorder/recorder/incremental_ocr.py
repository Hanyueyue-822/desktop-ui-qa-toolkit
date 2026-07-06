from __future__ import annotations

import argparse
import csv
from pathlib import Path
import sys


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Incremental LangTool OCR runner.")
    parser.add_argument("--langtool-root", required=True)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--lang", default="es")
    parser.add_argument("--checkpoint-every", type=int, default=5)
    parser.add_argument("--preprocess", action="store_true")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    langtool_root = Path(args.langtool_root)
    input_dir = Path(args.input)
    output_dir = Path(args.output)
    progress_path = output_dir / "progress.txt"

    sys.path.insert(0, str(langtool_root))
    from langtool_ocr.core import (
        build_detail_records,
        build_summary_record,
        create_paddle_ocr_engine,
        export_results,
        normalize_ocr_result,
        preprocess_image,
    )

    image_files = sorted(path for path in input_dir.glob("*.png") if path.is_file())
    output_dir.mkdir(parents=True, exist_ok=True)
    summary_records = _load_existing_records(output_dir / "summary.csv")
    detail_records = _load_existing_records(output_dir / "details.csv")
    processed_names = {record.get("file_name") for record in summary_records}
    progress_path.write_text(f"{len(processed_names)}/{len(image_files)}\n", encoding="utf-8")

    engine = create_paddle_ocr_engine(args.lang)

    for index, image_path in enumerate(image_files, start=1):
        if image_path.name in processed_names:
            continue

        try:
            ocr_input = preprocess_image(image_path) if args.preprocess else str(image_path)
            try:
                raw_result = engine.ocr(ocr_input, cls=True)
            except TypeError as exc:
                if "unexpected keyword argument 'cls'" not in str(exc):
                    raise
                raw_result = engine.ocr(ocr_input)
            blocks = normalize_ocr_result(raw_result)
            summary_records.append(build_summary_record(image_path, args.lang, blocks))
            detail_records.extend(build_detail_records(image_path, args.lang, blocks))
        except Exception as exc:
            summary_records.append(
                build_summary_record(
                    image_path,
                    args.lang,
                    [],
                    status="error",
                    error_message=str(exc),
                )
            )

        processed_names.add(image_path.name)
        if len(processed_names) % max(args.checkpoint_every, 1) == 0 or index == len(image_files):
            export_results(summary_records, detail_records, output_dir)
            progress_path.write_text(f"{len(processed_names)}/{len(image_files)}\n", encoding="utf-8")
            print(f"Processed {len(processed_names)}/{len(image_files)}", flush=True)

    return 0


def _load_existing_records(path: Path) -> list[dict[str, object]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


if __name__ == "__main__":
    raise SystemExit(main())
