from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import pandas as pd

SUMMARY_COLUMNS = [
    "file_name",
    "file_path",
    "language",
    "full_text",
    "avg_confidence",
    "line_count",
    "status",
    "error_message",
]

DETAIL_COLUMNS = [
    "file_name",
    "file_path",
    "language",
    "block_index",
    "text",
    "confidence",
    "polygon",
]

FAILED_IMAGE_COLUMNS = [
    "file_name",
    "file_path",
    "language",
    "error_message",
    "copied_path",
]

ILLEGAL_EXCEL_CHAR_RE = re.compile(r"[\x00-\x08\x0b-\x0c\x0e-\x1f]")
ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


def clean_cell_text(value: Any) -> str:
    text = "" if value is None else str(value)
    text = ANSI_ESCAPE_RE.sub("", text)
    return ILLEGAL_EXCEL_CHAR_RE.sub("", text)


def list_image_files(input_dir: Path) -> list[Path]:
    return sorted(path for path in input_dir.glob("*.png") if path.is_file())


def normalize_ocr_result(raw_result: Any) -> list[dict[str, Any]]:
    if not raw_result:
        return []

    blocks: list[dict[str, Any]] = []
    pages = raw_result if isinstance(raw_result, list) else [raw_result]

    for page in pages:
        if isinstance(page, dict):
            texts = page.get("rec_texts") or []
            scores = page.get("rec_scores") or []
            polygons = page.get("rec_polys") or page.get("dt_polys") or []
            for text_value, confidence, polygon in zip(texts, scores, polygons):
                blocks.append(
                    {
                        "text": str(text_value or "").strip(),
                        "confidence": float(confidence or 0.0),
                        "polygon": polygon,
                    }
                )
            continue

        if not isinstance(page, list):
            continue
        for item in page:
            if not isinstance(item, (list, tuple)) or len(item) != 2:
                continue
            polygon, payload = item
            if not isinstance(payload, (list, tuple)) or len(payload) != 2:
                continue
            text_value, confidence = payload
            blocks.append(
                {
                    "text": str(text_value or "").strip(),
                    "confidence": float(confidence or 0.0),
                    "polygon": polygon,
                }
            )

    return blocks


def polygon_to_text(polygon: Any) -> str:
    if polygon is None:
        return ""
    if hasattr(polygon, "tolist"):
        polygon = polygon.tolist()
    if not isinstance(polygon, (list, tuple)):
        return ""
    parts = []
    for point in polygon:
        if hasattr(point, "tolist"):
            point = point.tolist()
        if isinstance(point, (list, tuple)) and len(point) >= 2:
            parts.append(f"{point[0]},{point[1]}")
    return " | ".join(parts)


def build_summary_record(
    image_path: Path,
    language: str,
    blocks: list[dict[str, Any]],
    *,
    status: str = "success",
    error_message: str = "",
) -> dict[str, Any]:
    text_lines = [clean_cell_text(block["text"]) for block in blocks if block["text"]]
    confidences = [block["confidence"] for block in blocks]
    avg_confidence = round(sum(confidences) / len(confidences), 4) if confidences else 0.0
    return {
        "file_name": clean_cell_text(image_path.name),
        "file_path": str(image_path),
        "language": language,
        "full_text": "\n".join(text_lines),
        "avg_confidence": avg_confidence,
        "line_count": len(text_lines),
        "status": status,
        "error_message": clean_cell_text(error_message),
    }


def build_detail_records(image_path: Path, language: str, blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "file_name": clean_cell_text(image_path.name),
            "file_path": str(image_path),
            "language": language,
            "block_index": index,
            "text": clean_cell_text(block["text"]),
            "confidence": block["confidence"],
            "polygon": clean_cell_text(polygon_to_text(block["polygon"])),
        }
        for index, block in enumerate(blocks, start=1)
    ]


def make_json_safe(value: Any) -> Any:
    if hasattr(value, "tolist"):
        value = value.tolist()
    if isinstance(value, dict):
        return {str(key): make_json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [make_json_safe(item) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def preprocess_image(image_path: Path) -> Any:
    try:
        import cv2
    except ImportError as exc:
        raise RuntimeError("OpenCV is not installed. Install opencv-python-headless to use --preprocess.") from exc

    image = cv2.imread(str(image_path))
    if image is None:
        raise RuntimeError(f"Unable to read image: {image_path}")

    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    _, thresholded = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return thresholded


def format_duration(seconds: float) -> str:
    seconds = max(0, int(round(seconds)))
    minutes, secs = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}h {minutes}m {secs}s"
    if minutes:
        return f"{minutes}m {secs}s"
    return f"{secs}s"


def get_default_recognition_model_name(language: str) -> str | None:
    if language == "ch":
        return "PP-OCRv5_server_rec"
    if language == "en":
        return "en_PP-OCRv5_mobile_rec"
    if language in {"es", "tr"}:
        return "latin_PP-OCRv5_mobile_rec"
    return None


def get_default_detection_model_name(language: str) -> str:
    if language == "tr":
        return "PP-OCRv5_server_det"
    return "PP-OCRv5_mobile_det"


def configure_paddlex_runtime_env(project_root: Path | None = None) -> dict[str, Path]:
    root = Path(project_root) if project_root else Path(__file__).resolve().parents[1]
    home = root / ".home"
    cache = root / ".paddlex-cache"
    home.mkdir(parents=True, exist_ok=True)
    cache.mkdir(parents=True, exist_ok=True)

    os.environ["HOME"] = str(home)
    os.environ["USERPROFILE"] = str(home)
    os.environ["PADDLE_PDX_CACHE_HOME"] = str(cache)
    os.environ.setdefault("PADDLE_PDX_MODEL_SOURCE", "bos")
    os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
    return {"home": home, "cache": cache}


def create_paddle_ocr_engine(
    language: str,
    *,
    fast_detection: bool = False,
    enable_mkldnn: bool = False,
    cpu_threads: int = 10,
) -> Any:
    configure_paddlex_runtime_env()
    try:
        from paddleocr import PaddleOCR
    except ImportError as exc:
        raise RuntimeError(
            "PaddleOCR is not installed. Install dependencies from requirements.txt before running live OCR."
        ) from exc

    kwargs: dict[str, Any] = {}
    if fast_detection:
        recognition_model_name = get_default_recognition_model_name(language)
        if recognition_model_name is None:
            raise RuntimeError(f"Fast detection is not configured for language: {language}")
        kwargs["text_detection_model_name"] = get_default_detection_model_name(language)
        kwargs["text_recognition_model_name"] = recognition_model_name

    return PaddleOCR(
        lang=language,
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
        enable_mkldnn=enable_mkldnn,
        cpu_threads=cpu_threads,
        **kwargs,
    )


def run_image_ocr_with_engine(engine: Any, image_path: Path, *, preprocess: bool = False) -> list[dict[str, Any]]:
    ocr_input = preprocess_image(image_path) if preprocess else str(image_path)
    try:
        raw_result = engine.ocr(ocr_input, cls=True)
    except TypeError as exc:
        if "unexpected keyword argument 'cls'" not in str(exc):
            raise
        raw_result = engine.ocr(ocr_input)
    return normalize_ocr_result(raw_result)


def run_single_image_ocr(
    image_path: str | Path,
    *,
    language: str = "es",
    preprocess: bool = False,
    fast_detection: bool = False,
    enable_mkldnn: bool = False,
    cpu_threads: int = 10,
) -> list[dict[str, Any]]:
    engine = create_paddle_ocr_engine(
        language,
        fast_detection=fast_detection,
        enable_mkldnn=enable_mkldnn,
        cpu_threads=cpu_threads,
    )
    blocks = run_image_ocr_with_engine(engine, Path(image_path), preprocess=preprocess)
    return [
        {
            "text": block["text"],
            "confidence": block["confidence"],
            "polygon": make_json_safe(block["polygon"]),
        }
        for block in blocks
    ]


def run_single_image_ocr_isolated(
    image_path: Path,
    *,
    language: str,
    preprocess: bool,
    fast_detection: bool,
    enable_mkldnn: bool,
    cpu_threads: int,
    timeout_seconds: int,
) -> list[dict[str, Any]]:
    project_root = Path(__file__).resolve().parents[1]
    with tempfile.NamedTemporaryFile(delete=False, suffix=".json") as handle:
        result_path = Path(handle.name)

    command = [
        sys.executable,
        "-m",
        "langtool_ocr.core",
        "--single-image",
        str(image_path),
        "--result-json",
        str(result_path),
        "--lang",
        language,
        "--cpu-threads",
        str(cpu_threads),
    ]
    if preprocess:
        command.append("--preprocess")
    if fast_detection:
        command.append("--fast-det")
    if enable_mkldnn:
        command.append("--enable-mkldnn")

    env = os.environ.copy()
    env["PYTHONPATH"] = str(project_root)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"

    try:
        completed = subprocess.run(
            command,
            cwd=str(project_root),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_seconds,
        )
        if completed.returncode != 0:
            output = "\n".join(part for part in [completed.stdout, completed.stderr] if part).strip()
            output = output[-2000:] if output else "no subprocess output"
            raise RuntimeError(f"OCR subprocess exited {completed.returncode}: {output}")
        with result_path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"OCR subprocess timed out after {timeout_seconds}s") from exc
    finally:
        try:
            result_path.unlink(missing_ok=True)
        except OSError:
            pass


def build_isolated_retry_attempts(preprocess: bool, fast_detection: bool) -> list[tuple[str, bool, bool]]:
    attempts = [("primary", preprocess, fast_detection)]
    if fast_detection:
        attempts.append(("retry_without_fast_det", preprocess, False))
    if not preprocess:
        attempts.append(("retry_preprocess_without_fast_det", True, False))

    unique_attempts = []
    seen = set()
    for attempt in attempts:
        key = attempt[1:]
        if key in seen:
            continue
        seen.add(key)
        unique_attempts.append(attempt)
    return unique_attempts


def run_single_image_ocr_isolated_with_retries(
    image_path: Path,
    *,
    language: str,
    preprocess: bool,
    fast_detection: bool,
    enable_mkldnn: bool,
    cpu_threads: int,
    timeout_seconds: int,
    progress: bool = False,
) -> tuple[list[dict[str, Any]], str]:
    errors = []
    for label, attempt_preprocess, attempt_fast_detection in build_isolated_retry_attempts(preprocess, fast_detection):
        if progress and label != "primary":
            print(f"Retry OCR ({label}): {image_path.name}", flush=True)
        try:
            blocks = run_single_image_ocr_isolated(
                image_path,
                language=language,
                preprocess=attempt_preprocess,
                fast_detection=attempt_fast_detection,
                enable_mkldnn=enable_mkldnn,
                cpu_threads=cpu_threads,
                timeout_seconds=timeout_seconds,
            )
            return blocks, label
        except Exception as exc:
            errors.append(f"{label}: {exc}")
    raise RuntimeError(" | ".join(errors))


def export_results(
    summary_records: list[dict[str, Any]],
    detail_records: list[dict[str, Any]],
    output_dir: Path,
) -> dict[str, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)

    summary_df = pd.DataFrame(summary_records, columns=SUMMARY_COLUMNS)
    details_df = pd.DataFrame(detail_records, columns=DETAIL_COLUMNS)
    failed_records = export_failed_images(summary_records, output_dir)
    failed_df = pd.DataFrame(failed_records, columns=FAILED_IMAGE_COLUMNS)

    excel_path = output_dir / "ocr_results.xlsx"
    summary_csv_path = output_dir / "summary.csv"
    details_csv_path = output_dir / "details.csv"
    failed_csv_path = output_dir / "failed_images.csv"

    with pd.ExcelWriter(excel_path, engine="openpyxl") as writer:
        summary_df.to_excel(writer, sheet_name="summary", index=False)
        details_df.to_excel(writer, sheet_name="details", index=False)
        failed_df.to_excel(writer, sheet_name="failed_images", index=False)

    summary_df.to_csv(summary_csv_path, index=False, encoding="utf-8-sig")
    details_df.to_csv(details_csv_path, index=False, encoding="utf-8-sig")
    failed_df.to_csv(failed_csv_path, index=False, encoding="utf-8-sig")

    return {
        "excel_path": excel_path,
        "summary_csv_path": summary_csv_path,
        "details_csv_path": details_csv_path,
        "failed_csv_path": failed_csv_path,
    }


def export_failed_images(summary_records: list[dict[str, Any]], output_dir: Path) -> list[dict[str, Any]]:
    failed_dir = output_dir / "failed_images"
    failed_records = []
    for row in summary_records:
        if row.get("status") != "error":
            continue
        source_path = Path(str(row.get("file_path", "")))
        copied_path = ""
        if source_path.exists():
            failed_dir.mkdir(parents=True, exist_ok=True)
            destination = failed_dir / source_path.name
            if destination.exists():
                destination = failed_dir / f"{source_path.stem}_{len(failed_records) + 1}{source_path.suffix}"
            shutil.copy2(source_path, destination)
            copied_path = str(destination)
        failed_records.append(
            {
                "file_name": row.get("file_name", ""),
                "file_path": row.get("file_path", ""),
                "language": row.get("language", ""),
                "error_message": row.get("error_message", ""),
                "copied_path": copied_path,
            }
        )
    return failed_records


def run_batch_ocr(
    *,
    input_dir: str | Path,
    output_dir: str | Path,
    language: str = "es",
    preprocess: bool = False,
    ocr_engine: Any | None = None,
    progress: bool = False,
    fast_detection: bool = False,
    enable_mkldnn: bool = False,
    cpu_threads: int = 10,
    isolate_images: bool | None = None,
    image_timeout_seconds: int = 120,
) -> dict[str, Any]:
    input_path = Path(input_dir)
    output_path = Path(output_dir)
    image_files = list_image_files(input_path)
    use_isolated_images = (language == "tr") if isolate_images is None else isolate_images

    if progress:
        print(f"Found PNG images: {len(image_files)}", flush=True)
        print(f"Input: {input_path}", flush=True)
        print(f"Output: {output_path}", flush=True)
        if use_isolated_images:
            print(f"Isolated image OCR enabled. Per-image timeout: {image_timeout_seconds}s", flush=True)

    if ocr_engine is not None:
        use_isolated_images = False

    engine = None
    if not use_isolated_images:
        engine = ocr_engine or create_paddle_ocr_engine(
            language,
            fast_detection=fast_detection,
            enable_mkldnn=enable_mkldnn,
            cpu_threads=cpu_threads,
        )
    summary_records: list[dict[str, Any]] = []
    detail_records: list[dict[str, Any]] = []
    batch_start = time.perf_counter()

    for index, image_path in enumerate(image_files, start=1):
        item_start = time.perf_counter()
        if progress:
            print(f"[{index}/{len(image_files)}] OCR start: {image_path.name}", flush=True)
        try:
            if use_isolated_images:
                blocks, attempt_label = run_single_image_ocr_isolated_with_retries(
                    image_path,
                    language=language,
                    preprocess=preprocess,
                    fast_detection=fast_detection,
                    enable_mkldnn=enable_mkldnn,
                    cpu_threads=cpu_threads,
                    timeout_seconds=image_timeout_seconds,
                    progress=progress,
                )
                if progress and attempt_label != "primary":
                    print(f"Recovered OCR with {attempt_label}: {image_path.name}", flush=True)
            else:
                blocks = run_image_ocr_with_engine(engine, image_path, preprocess=preprocess)
            summary_records.append(build_summary_record(image_path, language, blocks))
            detail_records.extend(build_detail_records(image_path, language, blocks))
        except Exception as exc:
            summary_records.append(
                build_summary_record(
                    image_path,
                    language,
                    [],
                    status="error",
                    error_message=str(exc),
                )
            )
        finally:
            if progress:
                elapsed = time.perf_counter() - batch_start
                item_elapsed = time.perf_counter() - item_start
                avg_elapsed = elapsed / index
                remaining = avg_elapsed * (len(image_files) - index)
                print(
                    f"[{index}/{len(image_files)}] Done: {image_path.name} "
                    f"| this {format_duration(item_elapsed)} "
                    f"| avg {format_duration(avg_elapsed)} "
                    f"| ETA {format_duration(remaining)}",
                    flush=True,
                )

    export_paths = export_results(summary_records, detail_records, output_path)
    if progress:
        error_count = sum(1 for row in summary_records if row["status"] == "error")
        if image_files:
            error_rate = error_count / len(image_files)
            print(f"OCR error images: {error_count}/{len(image_files)} ({error_rate:.1%})", flush=True)
            if error_rate >= 0.05:
                print("WARNING: OCR failure rate is high; review summary.csv before trusting QA results.", flush=True)
        print(f"Exported results in {format_duration(time.perf_counter() - batch_start)}", flush=True)
    return {
        **export_paths,
        "summary_records": summary_records,
        "detail_records": detail_records,
        "image_count": len(image_files),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--single-image", required=True)
    parser.add_argument("--result-json", required=True)
    parser.add_argument("--lang", default="es")
    parser.add_argument("--preprocess", action="store_true")
    parser.add_argument("--fast-det", action="store_true")
    parser.add_argument("--enable-mkldnn", action="store_true")
    parser.add_argument("--cpu-threads", type=int, default=10)
    args = parser.parse_args()

    blocks = run_single_image_ocr(
        args.single_image,
        language=args.lang,
        preprocess=args.preprocess,
        fast_detection=args.fast_det,
        enable_mkldnn=args.enable_mkldnn,
        cpu_threads=args.cpu_threads,
    )
    with Path(args.result_json).open("w", encoding="utf-8") as handle:
        json.dump(blocks, handle, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
