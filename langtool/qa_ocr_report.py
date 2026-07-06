from __future__ import annotations

import argparse
import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.table import Table, TableStyleInfo

MAX_FULL_FORMAT_ROWS = 2500
MAX_TABLE_FORMAT_ROWS = 5000

from qa_manual_pass_rules import apply_manual_pass_rules, load_manual_pass_rules


DEFAULT_TARGET_LANG = "es"
SPANISH_COLUMN = "西班牙语"
CHINESE_COLUMN = "中文"
ENGLISH_COLUMN = "英文"
KEY_COLUMN = "Key"
MODULE_COLUMN = "所属模块/页面"
ALLOW_ABBREV_COLUMN = "是否允许简写"
NOTES_COLUMN = "备注"


@dataclass(frozen=True)
class LanguageConfig:
    code: str
    display_name: str
    column: str
    standard_label: str
    original_key_label: str
    key_misfire_label: str
    key_misfire_category: str
    key_misfire_sheet: str
    match_source_label: str
    high_conf_source_label: str


LANGUAGE_CONFIGS = {
    "es": LanguageConfig(
        code="es",
        display_name="西语",
        column="西班牙语",
        standard_label="标准西语",
        original_key_label="西语原匹配Key",
        key_misfire_label="西语OCR匹配Key误判",
        key_misfire_category="西语OCR自己匹配Key错误导致的误报",
        key_misfire_sheet="西语Key误匹配",
        match_source_label="西语文本匹配",
        high_conf_source_label="西语文本高置信匹配",
    ),
    "tr": LanguageConfig(
        code="tr",
        display_name="土耳其语",
        column="土耳其语",
        standard_label="标准土耳其语",
        original_key_label="土耳其语原匹配Key",
        key_misfire_label="土耳其语OCR匹配Key误判",
        key_misfire_category="土耳其语OCR自己匹配Key错误导致的误报",
        key_misfire_sheet="目标语言Key误匹配",
        match_source_label="土耳其语文本匹配",
        high_conf_source_label="土耳其语文本高置信匹配",
    ),
    "en": LanguageConfig(
        code="en",
        display_name="英文",
        column="英文",
        standard_label="标准英文",
        original_key_label="英文原匹配Key",
        key_misfire_label="英文OCR匹配Key误判",
        key_misfire_category="英文OCR自己匹配Key错误导致的误报",
        key_misfire_sheet="目标语言Key误匹配",
        match_source_label="英文文本匹配",
        high_conf_source_label="英文文本高置信匹配",
    ),
}

ACTIVE_LANGUAGE = LANGUAGE_CONFIGS[DEFAULT_TARGET_LANG]


def resolve_language_config(target_lang: str | None, target_column: str | None = None) -> LanguageConfig:
    code = (target_lang or DEFAULT_TARGET_LANG).strip().lower() or DEFAULT_TARGET_LANG
    base = LANGUAGE_CONFIGS.get(code)
    column = (target_column or "").strip()
    if base is None:
        display = column or code
        return LanguageConfig(
            code=code,
            display_name=display,
            column=column or code,
            standard_label=f"标准{display}",
            original_key_label=f"{display}原匹配Key",
            key_misfire_label=f"{display}OCR匹配Key误判",
            key_misfire_category=f"{display}OCR自己匹配Key错误导致的误报",
            key_misfire_sheet="目标语言Key误匹配",
            match_source_label=f"{display}文本匹配",
            high_conf_source_label=f"{display}文本高置信匹配",
        )
    if not column or column == base.column:
        return base
    display = base.display_name
    return LanguageConfig(
        code=base.code,
        display_name=display,
        column=column,
        standard_label=f"标准{display}",
        original_key_label=f"{display}原匹配Key",
        key_misfire_label=f"{display}OCR匹配Key误判",
        key_misfire_category=f"{display}OCR自己匹配Key错误导致的误报",
        key_misfire_sheet=base.key_misfire_sheet,
        match_source_label=f"{display}文本匹配",
        high_conf_source_label=f"{display}文本高置信匹配",
    )


def set_active_language(config: LanguageConfig) -> None:
    global ACTIVE_LANGUAGE, SPANISH_COLUMN
    ACTIVE_LANGUAGE = config
    SPANISH_COLUMN = config.column

RISK_COLUMNS = [
    "risk_level",
    "risk_score",
    "risk_types",
    "file_name",
    "block_index",
    "text",
    "confidence",
    "matched_key",
    "target_lang",
    "matched_target",
    "matched_spanish",
    "matched_chinese",
    "matched_english",
    "match_score",
    "allow_abbrev",
    "module",
    "english_match_key",
    "english_match_score",
    "crop_path",
    "annotated_path",
    "polygon",
    "file_path",
]

DISPLAY_COLUMNS = [
    "风险等级",
    "风险分",
    "目标语言",
    "问题类型",
    "人工结论",
    "复审状态",
    "复审后风险",
    "建议处理",
    "可能原因",
    "优先动作",
    "截图文件",
    "文字块序号",
    "OCR识别文本",
    "OCR置信度",
    "匹配Key",
    "人工指定Key",
    "中文基准Key",
    "最终Key来源",
    "质检分类",
    "人工规则来源",
    "人工规则原因",
    "目标语言原匹配Key",
    "标准译文",
    "中文",
    "英文",
    "匹配分数",
    "中文基准对齐分数",
    "中文基准文本",
    "中文基准状态",
    "是否允许简写",
    "所属模块/页面",
    "疑似英文Key",
    "英文匹配分数",
    "裁剪图路径",
    "标注图路径",
    "坐标",
    "截图原路径",
    "人工来源Sheet",
]

RISK_TYPE_LABELS = {
    "contains_ellipsis": "出现省略号",
    "possible_prefix_truncation": "疑似尾部截断",
    "possible_untranslated_english": "疑似仍显示英文",
    "low_confidence": "OCR低置信度",
    "near_match_difference": "与标准译文近似但不一致",
    "accent_or_punctuation_difference": "重音/标点差异",
    "unmatched_ui_text": "未匹配到翻译表",
    "spanish_key_match_misfire": "目标语言OCR匹配Key误判",
    "baseline_unconfirmed": "中文基准无法确认，需要人工看图",
    "dynamic_content": "动态内容，无需修改",
    "manual_pass_rule": "人工规则通过",
}

RISK_LEVEL_LABELS = {
    "High": "高",
    "Medium": "中",
    "Low": "低",
    "Pass": "通过",
}


@dataclass(frozen=True)
class TranslationEntry:
    key: str
    chinese: str
    english: str
    spanish: str
    module: str
    allow_abbrev: str
    notes: str
    norm_spanish: str
    norm_english: str
    norm_chinese: str


@dataclass(frozen=True)
class MatchResult:
    spanish_entry: TranslationEntry | None
    spanish_score: float
    english_entry: TranslationEntry | None
    english_score: float
    exact_spanish: bool
    exact_english: bool
    prefix_entry: TranslationEntry | None


@dataclass(frozen=True)
class ChineseKeyMatch:
    entry: TranslationEntry | None
    score: float
    status: str
    candidate_count: int


@dataclass(frozen=True)
class BaselineAnchor:
    file_name: str
    block_index: int | str
    text: str
    confidence: float
    polygon: str
    bbox: tuple[int, int, int, int]
    entry: TranslationEntry
    key_score: float
    key_status: str


@dataclass(frozen=True)
class BaselineAlignment:
    anchor: BaselineAnchor | None
    score: float
    status: str


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Build a target-language UI OCR QA workbook from OCR CSVs, screenshots, and a translation table."
    )
    parser.add_argument("--ocr-dir", required=True, help="Folder containing summary.csv and details.csv.")
    parser.add_argument("--translations", required=True, help="Translation table XLSX.")
    parser.add_argument(
        "--target-lang",
        default=DEFAULT_TARGET_LANG,
        help="Target language code for QA, for example es or tr.",
    )
    parser.add_argument(
        "--target-column",
        default="",
        help="Optional translation table column for the target language. Overrides the configured column for --target-lang.",
    )
    parser.add_argument(
        "--screenshots",
        default="",
        help="Optional screenshot folder. If omitted, file_path from details.csv is used.",
    )
    parser.add_argument("--output", default="", help="Output QA workbook path.")
    parser.add_argument(
        "--manual-review",
        default="",
        help="Optional previous QA workbook containing manual review columns such as 人工结论 or 人工建议.",
    )
    parser.add_argument(
        "--manual-pass-rules",
        default="",
        help="Optional reviewed QA workbook. Rows marked as no-change/false-positive are reused as auto-pass rules.",
    )
    parser.add_argument(
        "--baseline-ocr-dir",
        default="",
        help="Optional Chinese OCR output folder used to align target-language blocks to stable UI keys.",
    )
    parser.add_argument(
        "--baseline-screenshots",
        default="",
        help="Optional Chinese screenshot folder. Reserved for future visual checks; baseline OCR coordinates are used by default.",
    )
    parser.add_argument("--low-confidence", type=float, default=0.70)
    parser.add_argument(
        "--max-crops",
        type=int,
        default=1000,
        help="Maximum number of crop images to write for risky blocks.",
    )
    parser.add_argument(
        "--annotate-low-risk",
        action="store_true",
        help="Include low-risk boxes in annotated screenshots.",
    )
    return parser


def normalize_text(value: Any) -> str:
    text = "" if pd.isna(value) else str(value)
    text = text.strip().lower().replace("…", "...")
    text = text.replace("ı", "i").replace("İ", "i")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def normalize_chinese_text(value: Any) -> str:
    text = "" if pd.isna(value) else str(value)
    text = unicodedata.normalize("NFKC", text).strip().lower()
    text = re.sub(r"\s+", "", text)
    return re.sub(r"[^\u4e00-\u9fffA-Za-z0-9_$%{}]+", "", text)


def chinese_signal_length(value: str) -> int:
    return len(re.findall(r"[\u4e00-\u9fffA-Za-z0-9]", value))


def has_letters(norm_text: str) -> bool:
    return bool(re.search(r"[a-z]", norm_text))


def looks_like_dynamic_or_noise(norm_text: str) -> bool:
    if not norm_text:
        return True
    if len(norm_text) <= 1:
        return True
    if not has_letters(norm_text):
        return True
    if re.fullmatch(r"[a-z]?\d[\d\s./:-]*", norm_text):
        return True
    return False


def is_standard_text_with_dynamic_tail(norm_text: str, standard_norm_text: str) -> bool:
    if not norm_text or not standard_norm_text or norm_text == standard_norm_text:
        return False
    if standard_norm_text not in norm_text:
        return False
    remainder = norm_text.replace(standard_norm_text, " ", 1).strip()
    if not remainder:
        return False
    # UI rows often append counts, ages, dates, identifiers, or page positions after a fixed label.
    if re.fullmatch(r"[0-9\s./:_-]+", remainder):
        return True
    tokens = remainder.split()
    alpha_tokens = [token for token in tokens if re.search(r"[a-z]", token)]
    return len(alpha_tokens) == 0 and any(re.search(r"\d", token) for token in tokens)


def to_string(value: Any) -> str:
    if pd.isna(value):
        return ""
    return str(value).strip()


def read_translations(path: Path, language: LanguageConfig | None = None) -> list[TranslationEntry]:
    language = language or ACTIVE_LANGUAGE
    table = pd.read_excel(path, sheet_name=0)
    required = [KEY_COLUMN, CHINESE_COLUMN, ENGLISH_COLUMN, language.column]
    missing = [name for name in required if name not in table.columns]
    if missing:
        raise RuntimeError(f"Translation table is missing columns: {', '.join(missing)}")

    entries: list[TranslationEntry] = []
    for _, row in table.iterrows():
        spanish = to_string(row.get(language.column))
        if not spanish:
            continue
        entry = TranslationEntry(
            key=to_string(row.get(KEY_COLUMN)),
            chinese=to_string(row.get(CHINESE_COLUMN)),
            english=to_string(row.get(ENGLISH_COLUMN)),
            spanish=spanish,
            module=to_string(row.get(MODULE_COLUMN)),
            allow_abbrev=to_string(row.get(ALLOW_ABBREV_COLUMN)),
            notes=to_string(row.get(NOTES_COLUMN)),
            norm_spanish=normalize_text(spanish),
            norm_english=normalize_text(row.get(ENGLISH_COLUMN)),
            norm_chinese=normalize_chinese_text(row.get(CHINESE_COLUMN)),
        )
        if entry.norm_spanish:
            entries.append(entry)
    return entries


def parse_polygon(value: Any) -> list[tuple[int, int]]:
    points: list[tuple[int, int]] = []
    for pair in str(value or "").split("|"):
        bits = [part.strip() for part in pair.split(",")]
        if len(bits) < 2:
            continue
        try:
            points.append((int(round(float(bits[0]))), int(round(float(bits[1])))))
        except ValueError:
            continue
    return points


def polygon_bbox(points: list[tuple[int, int]]) -> tuple[int, int, int, int] | None:
    if not points:
        return None
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    return min(xs), min(ys), max(xs), max(ys)


def sequence_ratio(left: str, right: str) -> float:
    if not left or not right:
        return 0.0
    return SequenceMatcher(None, left, right).ratio()


def best_entry(norm_text: str, entries: list[TranslationEntry], attr: str) -> tuple[TranslationEntry | None, float]:
    best: TranslationEntry | None = None
    best_score = 0.0
    for entry in entries:
        target = getattr(entry, attr)
        score = sequence_ratio(norm_text, target)
        if score > best_score:
            best = entry
            best_score = score
    return best, best_score


def build_matcher(entries: list[TranslationEntry]):
    spanish_exact: dict[str, TranslationEntry] = {}
    english_exact: dict[str, TranslationEntry] = {}
    for entry in entries:
        spanish_exact.setdefault(entry.norm_spanish, entry)
        if entry.norm_english:
            english_exact.setdefault(entry.norm_english, entry)

    cache: dict[str, MatchResult] = {}

    def match(norm_text: str) -> MatchResult:
        if norm_text in cache:
            return cache[norm_text]

        exact_spanish_entry = spanish_exact.get(norm_text)
        exact_english_entry = english_exact.get(norm_text)
        prefix_candidates = [
            entry
            for entry in entries
            if len(norm_text) >= 4
            and entry.norm_spanish.startswith(norm_text)
            and len(entry.norm_spanish) >= len(norm_text) + 2
        ]
        prefix_entry = min(prefix_candidates, key=lambda entry: len(entry.norm_spanish), default=None)

        if exact_spanish_entry is not None:
            spanish_entry, spanish_score = exact_spanish_entry, 1.0
        else:
            spanish_entry, spanish_score = best_entry(norm_text, entries, "norm_spanish")

        if exact_english_entry is not None:
            english_entry, english_score = exact_english_entry, 1.0
        else:
            english_entry, english_score = best_entry(norm_text, entries, "norm_english")

        result = MatchResult(
            spanish_entry=spanish_entry,
            spanish_score=spanish_score,
            english_entry=english_entry,
            english_score=english_score,
            exact_spanish=exact_spanish_entry is not None,
            exact_english=exact_english_entry is not None,
            prefix_entry=prefix_entry,
        )
        cache[norm_text] = result
        return result

    return match


def build_chinese_key_matcher(entries: list[TranslationEntry]):
    exact: dict[str, list[TranslationEntry]] = {}
    searchable = [entry for entry in entries if entry.norm_chinese]
    for entry in searchable:
        exact.setdefault(entry.norm_chinese, []).append(entry)

    cache: dict[str, ChineseKeyMatch] = {}

    def from_candidates(candidates: list[TranslationEntry], score: float, status: str) -> ChineseKeyMatch:
        unique_keys = {entry.key for entry in candidates if entry.key}
        if not candidates:
            return ChineseKeyMatch(None, 0.0, "no_match", 0)
        if len(unique_keys) > 1:
            return ChineseKeyMatch(candidates[0], score, "ambiguous", len(unique_keys))
        return ChineseKeyMatch(candidates[0], score, status, len(unique_keys))

    def match(text: Any) -> ChineseKeyMatch:
        norm_text = normalize_chinese_text(text)
        if norm_text in cache:
            return cache[norm_text]
        if chinese_signal_length(norm_text) < 2:
            result = ChineseKeyMatch(None, 0.0, "no_signal", 0)
            cache[norm_text] = result
            return result

        exact_candidates = exact.get(norm_text, [])
        if exact_candidates:
            result = from_candidates(exact_candidates, 1.0, "confirmed")
            cache[norm_text] = result
            return result

        scored: list[tuple[float, TranslationEntry]] = []
        for entry in searchable:
            score = sequence_ratio(norm_text, entry.norm_chinese)
            if norm_text in entry.norm_chinese or entry.norm_chinese in norm_text:
                shorter = max(1, min(len(norm_text), len(entry.norm_chinese)))
                longer = max(len(norm_text), len(entry.norm_chinese))
                score = max(score, 0.78 + 0.18 * (shorter / longer))
            if score >= 0.78:
                scored.append((score, entry))

        if not scored:
            result = ChineseKeyMatch(None, 0.0, "no_match", 0)
            cache[norm_text] = result
            return result

        scored.sort(key=lambda item: item[0], reverse=True)
        best_score = scored[0][0]
        min_score = 0.92 if chinese_signal_length(norm_text) <= 2 else 0.82
        if best_score < min_score:
            result = ChineseKeyMatch(None, best_score, "low_score", 0)
            cache[norm_text] = result
            return result

        near_best = [entry for score, entry in scored if best_score - score <= 0.03]
        result = from_candidates(near_best, best_score, "confirmed")
        cache[norm_text] = result
        return result

    return match


def overlap_ratio(a1: int, a2: int, b1: int, b2: int) -> float:
    overlap = max(0, min(a2, b2) - max(a1, b1))
    denom = max(1, min(a2 - a1, b2 - b1))
    return overlap / denom


def bbox_center(bbox: tuple[int, int, int, int]) -> tuple[float, float]:
    x1, y1, x2, y2 = bbox
    return (x1 + x2) / 2, (y1 + y2) / 2


def build_baseline_anchors(
    baseline_ocr_dir: Path | None,
    entries: list[TranslationEntry],
    language: LanguageConfig | None = None,
) -> tuple[dict[str, list[BaselineAnchor]], pd.DataFrame]:
    language = language or ACTIVE_LANGUAGE
    if baseline_ocr_dir is None:
        return {}, pd.DataFrame()
    details_path = baseline_ocr_dir / "details.csv"
    if not details_path.exists():
        raise RuntimeError(f"Baseline OCR details.csv not found: {details_path}")

    key_match = build_chinese_key_matcher(entries)
    details_df = pd.read_csv(details_path)
    anchors_by_file: dict[str, list[BaselineAnchor]] = {}
    rows: list[dict[str, Any]] = []
    for _, row in details_df.iterrows():
        points = parse_polygon(row.get("polygon"))
        bbox = polygon_bbox(points)
        result = key_match(row.get("text"))
        entry = result.entry
        rows.append(
            {
                "截图文件": row.get("file_name", ""),
                "文字块序号": row.get("block_index", ""),
                "中文OCR文本": row.get("text", ""),
                "OCR置信度": row.get("confidence", ""),
                "基准Key": entry.key if entry else "",
                "标准中文": entry.chinese if entry else "",
                language.standard_label: entry.spanish if entry else "",
                "Key匹配分数": round(result.score, 4),
                "Key匹配状态": result.status,
                "候选Key数": result.candidate_count,
                "坐标": row.get("polygon", ""),
                "截图原路径": row.get("file_path", ""),
            }
        )
        if bbox is None or entry is None or result.status != "confirmed":
            continue
        anchor = BaselineAnchor(
            file_name=str(row.get("file_name", "")),
            block_index=block_key(row.get("file_name"), row.get("block_index"))[1],
            text=to_string(row.get("text")),
            confidence=float(row.get("confidence") or 0.0),
            polygon=to_string(row.get("polygon")),
            bbox=bbox,
            entry=entry,
            key_score=result.score,
            key_status=result.status,
        )
        anchors_by_file.setdefault(anchor.file_name, []).append(anchor)
    return anchors_by_file, pd.DataFrame(rows)


def align_to_baseline(row: pd.Series, anchors_by_file: dict[str, list[BaselineAnchor]]) -> BaselineAlignment:
    points = parse_polygon(row.get("polygon"))
    es_bbox = polygon_bbox(points)
    if es_bbox is None:
        return BaselineAlignment(None, 0.0, "no_bbox")

    anchors = anchors_by_file.get(str(row.get("file_name")), [])
    if not anchors:
        return BaselineAlignment(None, 0.0, "no_baseline_for_screenshot")

    ex1, ey1, ex2, ey2 = es_bbox
    ecx, ecy = bbox_center(es_bbox)
    candidates: list[tuple[float, BaselineAnchor]] = []
    for anchor in anchors:
        bx1, by1, bx2, by2 = anchor.bbox
        bcx, bcy = bbox_center(anchor.bbox)
        y_score = overlap_ratio(ey1, ey2, by1, by2)
        if y_score == 0:
            y_score = max(0.0, 1 - abs(ecy - bcy) / 48)
        left_score = max(0.0, 1 - abs(ex1 - bx1) / 180)
        center_score = max(0.0, 1 - abs(ecx - bcx) / 260)
        x_overlap = overlap_ratio(ex1, ex2, bx1, bx2)
        x_score = max(left_score, center_score, x_overlap)
        distance_score = max(0.0, 1 - (((ecx - bcx) / 300) ** 2 + ((ecy - bcy) / 80) ** 2) ** 0.5)
        score = 0.46 * y_score + 0.34 * x_score + 0.20 * distance_score
        if y_score >= 0.45 and score >= 0.58:
            candidates.append((score, anchor))

    if not candidates:
        return BaselineAlignment(None, 0.0, "no_nearby_baseline")

    candidates.sort(key=lambda item: item[0], reverse=True)
    if len(candidates) > 1 and candidates[0][0] - candidates[1][0] < 0.08:
        return BaselineAlignment(candidates[0][1], candidates[0][0], "ambiguous_position")
    return BaselineAlignment(candidates[0][1], candidates[0][0], "confirmed")


def match_against_entry(
    norm_text: str,
    entry: TranslationEntry,
    original_match: MatchResult,
) -> MatchResult:
    exact_spanish = norm_text == entry.norm_spanish
    spanish_score = 1.0 if exact_spanish else sequence_ratio(norm_text, entry.norm_spanish)
    prefix_entry = None
    if len(norm_text) >= 4 and entry.norm_spanish.startswith(norm_text) and len(entry.norm_spanish) >= len(norm_text) + 2:
        prefix_entry = entry

    baseline_english_score = sequence_ratio(norm_text, entry.norm_english)
    if baseline_english_score >= original_match.english_score:
        english_entry = entry
        english_score = baseline_english_score
        exact_english = norm_text == entry.norm_english
    else:
        english_entry = original_match.english_entry
        english_score = original_match.english_score
        exact_english = original_match.exact_english

    return MatchResult(
        spanish_entry=entry,
        spanish_score=spanish_score,
        english_entry=english_entry,
        english_score=english_score,
        exact_spanish=exact_spanish,
        exact_english=exact_english,
        prefix_entry=prefix_entry,
    )


def risk_level_from_score(score: int) -> str:
    if score >= 40:
        return "High"
    if score >= 20:
        return "Medium"
    if score >= 10:
        return "Low"
    return "Pass"


def relabel_classification(classified: dict[str, Any]) -> None:
    risk_types = [item for item in str(classified.get("risk_types", "")).split("; ") if item]
    allow_abbrev = str(classified.get("allow_abbrev", ""))
    classified["risk_level"] = risk_level_from_score(int(classified.get("risk_score") or 0))
    classified["risk_level_label"] = RISK_LEVEL_LABELS.get(classified["risk_level"], classified["risk_level"])
    classified["risk_types_label"] = translate_risk_types(risk_types)
    likely_cause, suggested_action, priority_action = build_resolution_guidance(risk_types, allow_abbrev)
    classified["likely_cause"] = likely_cause
    classified["suggested_action"] = suggested_action
    classified["priority_action"] = priority_action


def append_risk_type(classified: dict[str, Any], risk_type: str, min_score: int) -> None:
    risk_types = [item for item in str(classified.get("risk_types", "")).split("; ") if item]
    if risk_type not in risk_types:
        risk_types.append(risk_type)
    classified["risk_types"] = "; ".join(risk_types)
    classified["risk_score"] = max(int(classified.get("risk_score") or 0), min_score)
    relabel_classification(classified)


def determine_review_category(
    classified: dict[str, Any],
    original: dict[str, Any],
    language: LanguageConfig | None = None,
) -> str:
    language = language or ACTIVE_LANGUAGE
    risk_types = set(str(classified.get("risk_types", "")).split("; "))
    if "dynamic_content" in risk_types:
        return "动态内容/无需修改"
    if "baseline_unconfirmed" in risk_types:
        return "中文基准无法确认，需要人工看图"
    if "spanish_key_match_misfire" in risk_types:
        return language.key_misfire_category
    if "possible_untranslated_english" in risk_types:
        return "真实未翻译"
    if "contains_ellipsis" in risk_types or "possible_prefix_truncation" in risk_types:
        return "真实截断/遮挡"
    if "near_match_difference" in risk_types or "accent_or_punctuation_difference" in risk_types or "unmatched_ui_text" in risk_types:
        return "翻译不一致"
    if classified.get("risk_level") in {"High", "Medium"}:
        return "需要人工看图"
    if original.get("risk_level") in {"High", "Medium"} and classified.get("risk_level") in {"Pass", "Low"}:
        return "中文基准修正后风险降低"
    return "通过/暂无问题"


def translate_risk_types(risk_types: list[str]) -> str:
    labels = dict(RISK_TYPE_LABELS)
    labels["spanish_key_match_misfire"] = ACTIVE_LANGUAGE.key_misfire_label
    labels["near_match_difference"] = f"与{ACTIVE_LANGUAGE.standard_label}近似但不一致"
    return "；".join(labels.get(code, code) for code in risk_types)


def build_resolution_guidance(risk_types: list[str], allow_abbrev: str) -> tuple[str, str, str]:
    codes = set(risk_types)
    abbrev_allowed = allow_abbrev == "是"
    lang_name = ACTIVE_LANGUAGE.display_name
    standard_label = ACTIVE_LANGUAGE.standard_label

    if "spanish_key_match_misfire" in codes:
        return (
            f"{lang_name}OCR文本自身匹配到了错误Key，中文基准按同截图近似坐标修正后未发现同等级真实问题。",
            "按中文基准Key复核即可；通常不需要改UI或翻译资源，但建议抽看裁剪图确认坐标对齐正确。",
            "按中文基准忽略原误判",
        )

    if "baseline_unconfirmed" in codes:
        return (
            f"该{lang_name}文字块未能稳定对齐到中文基准Key，可能是截图步骤差异、坐标偏移较大、动态内容或中文OCR未识别。",
            "打开裁剪图和标注图人工确认；若是固定UI文案，可补充基准Key或调整录制步骤后重跑。",
            "人工看图确认Key",
        )

    if "dynamic_content" in codes:
        return (
            "标准UI文案本身匹配，额外部分是数量、年龄、日期、编号等动态内容。",
            "无需修改翻译或控件；仅在动态值遮挡固定文案时再人工复核。",
            "无需处理",
        )

    if "possible_untranslated_english" in codes:
        return (
            f"界面可能仍显示英文资源，或语言资源绑定没有切到{lang_name}。",
            f"优先检查该控件的资源Key绑定和语言切换逻辑；如果Key正确但翻译表是英文，需要把该Key替换为{lang_name}翻译。",
            "修资源绑定/替换翻译",
        )

    if "contains_ellipsis" in codes or "possible_prefix_truncation" in codes:
        if abbrev_allowed:
            return (
                "控件宽度可能不足，也可能是该Key被允许使用简写。",
                f"先看裁剪图确认是否为产品允许的简写；若不是预期简写，优先拉大控件或调整布局，空间固定时再缩短{lang_name}翻译。",
                "确认简写；必要时拉大控件",
            )
        return (
            f"{lang_name}文本比控件可显示区域长，疑似被裁切或被省略号截断。",
            f"优先拉大控件、调整布局或允许自动换行；如果界面空间无法调整，再和产品确认更短的{lang_name}翻译。",
            "拉大控件/调整布局",
        )

    if "low_confidence" in codes:
        return (
            "OCR置信度较低，可能是字体太小、背景干扰、遮挡，或只是OCR误识别。",
            "先打开裁剪图人工确认；如果肉眼也不清楚，检查字号、颜色对比、遮挡层级；如果肉眼正常，可暂时按OCR误报处理。",
            "人工看裁剪图",
        )

    if "near_match_difference" in codes:
        return (
            f"OCR文本和{standard_label}很接近，但存在少字、错字、重音符号或尾部差异。",
            f"对照裁剪图和{standard_label}；如果界面真实少字或尾部缺失，按截断处理；如果只是OCR漏重音或误识别，标记为误报。",
            "对照裁剪图复核",
        )

    if "accent_or_punctuation_difference" in codes:
        return (
            "文字内容基本一致，但重音符号、大小写或标点和翻译表不完全一致。",
            f"检查界面真实显示；如果界面缺少{lang_name}重音/特殊字符，修翻译或字体渲染；如果只是OCR漏识别，可忽略。",
            "检查重音/标点",
        )

    if "unmatched_ui_text" in codes:
        return (
            "该OCR文本没有匹配到翻译表，可能是动态数据、患者信息、图标误识别，或新增未入表文案。",
            "先判断是否为动态内容；如果是固定UI文案，应补充到翻译表或检查该文本是否漏翻。",
            "判断动态文本/补翻译表",
        )

    return ("未发现明显风险。", "无需处理。", "无")


def block_key(file_name: Any, block_index: Any) -> tuple[str, int | str]:
    try:
        normalized_index: int | str = int(block_index)
    except (TypeError, ValueError):
        normalized_index = str(block_index)
    return str(file_name), normalized_index


def normalize_manual_value(value: Any) -> str:
    return "" if pd.isna(value) else str(value).strip()


def review_status_from_text(text: str) -> tuple[str, str]:
    if not text:
        return "", ""
    if any(token in text for token in ["OCR误报", "无需处理", "动态文本", "正常", "忽略"]):
        return "已确认无需处理", "已忽略"
    if "真实问题" in text or any(token in text for token in ["拉大控件", "缩短翻译", "资源未翻译", "翻译需优化"]):
        return "已确认真实问题", "确认"
    if "待确认" in text:
        return "待确认", "待确认"
    return "已有人工备注", "待确认"


def extract_manual_key(text: str) -> str:
    if not text:
        return ""
    patterns = [
        r"(?i)key\s*(?:应该为|为)?\s*[：:]?\s*([A-Za-z_$][A-Za-z0-9_.$-]*)",
    ]
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            return match.group(1).strip(" ，,。;；")
    return ""


def load_manual_reviews(path: Path | None) -> dict[tuple[str, int | str], dict[str, str]]:
    if path is None or not path.exists():
        return {}

    reviews: dict[tuple[str, int | str], dict[str, str]] = {}
    workbook = load_workbook(path, read_only=True, data_only=True)
    manual_columns = ["人工结论", "人工建议", "人工备注"]
    for sheet in workbook.worksheets:
        rows = sheet.iter_rows(values_only=True)
        try:
            headers = [str(value or "").strip() for value in next(rows)]
        except StopIteration:
            continue
        if "截图文件" not in headers or "文字块序号" not in headers:
            continue
        present_manual = [column for column in manual_columns if column in headers]
        if not present_manual:
            continue

        file_idx = headers.index("截图文件")
        block_idx = headers.index("文字块序号")
        text_idx = headers.index("OCR识别文本") if "OCR识别文本" in headers else None
        key_idx = headers.index("匹配Key") if "匹配Key" in headers else None
        sheet_name = sheet.title

        for values in rows:
            if not values or len(values) <= max(file_idx, block_idx):
                continue
            file_name = values[file_idx]
            block_index = values[block_idx]
            if file_name in (None, "") or block_index in (None, ""):
                continue
            manual_parts = []
            for column in present_manual:
                idx = headers.index(column)
                if idx < len(values):
                    manual_value = normalize_manual_value(values[idx])
                    if manual_value:
                        manual_parts.append(manual_value)
            if not manual_parts:
                continue
            key = block_key(file_name, block_index)
            existing = reviews.get(key, {})
            manual_text = "；".join(dict.fromkeys([*(existing.get("人工结论", "").split("；") if existing.get("人工结论") else []), *manual_parts]))
            status, post_risk = review_status_from_text(manual_text)
            corrected_key = extract_manual_key(manual_text)
            reviews[key] = {
                "人工结论": manual_text,
                "人工指定Key": corrected_key,
                "复审状态": status,
                "复审后风险": post_risk,
                "人工来源Sheet": "；".join(
                    dict.fromkeys(
                        [*(existing.get("人工来源Sheet", "").split("；") if existing.get("人工来源Sheet") else []), sheet_name]
                    )
                ),
                "原OCR文本": normalize_manual_value(values[text_idx]) if text_idx is not None and text_idx < len(values) else "",
                "原匹配Key": normalize_manual_value(values[key_idx]) if key_idx is not None and key_idx < len(values) else "",
            }
    return reviews


def apply_manual_reviews(report_df: pd.DataFrame, reviews: dict[tuple[str, int | str], dict[str, str]]) -> pd.DataFrame:
    report_df = report_df.copy()
    manual_rows = []
    for _, row in report_df.iterrows():
        review = reviews.get(block_key(row.get("file_name"), row.get("block_index")), {})
        manual_rows.append(
            {
                "manual_review": review.get("人工结论", ""),
                "manual_corrected_key": review.get("人工指定Key", ""),
                "review_status": review.get("复审状态", ""),
                "post_review_risk": review.get("复审后风险", ""),
                "manual_source_sheet": review.get("人工来源Sheet", ""),
                "manual_original_text": review.get("原OCR文本", ""),
                "manual_original_key": review.get("原匹配Key", ""),
            }
        )
    return pd.concat([report_df.reset_index(drop=True), pd.DataFrame(manual_rows)], axis=1)


def classify_block(row: pd.Series, match_result: MatchResult, low_confidence: float) -> dict[str, Any]:
    raw_text = to_string(row.get("text"))
    norm_text = normalize_text(raw_text)
    confidence = float(row.get("confidence") or 0.0)
    risk_score = 0
    risk_types: list[str] = []

    contains_ellipsis = "..." in raw_text or "…" in raw_text
    is_noise = looks_like_dynamic_or_noise(norm_text)
    matched = match_result.spanish_entry
    prefix_entry = match_result.prefix_entry
    allow_abbrev = prefix_entry.allow_abbrev if prefix_entry else (matched.allow_abbrev if matched else "")
    abbrev_allowed = allow_abbrev == "是"

    if contains_ellipsis:
        risk_types.append("contains_ellipsis")
        risk_score += 40 if not abbrev_allowed else 20

    if prefix_entry is not None and not contains_ellipsis:
        risk_types.append("possible_prefix_truncation")
        risk_score += 35 if not abbrev_allowed else 15

    english_is_better = (
        match_result.english_entry is not None
        and match_result.english_score >= 0.93
        and match_result.english_score > match_result.spanish_score + 0.08
    )
    if english_is_better and not match_result.exact_spanish:
        risk_types.append("possible_untranslated_english")
        risk_score += 45

    if confidence < low_confidence and not is_noise:
        risk_types.append("low_confidence")
        risk_score += 25

    if (
        not match_result.exact_spanish
        and 0.78 <= match_result.spanish_score < 0.97
        and not contains_ellipsis
        and not is_noise
    ):
        risk_types.append("near_match_difference")
        risk_score += 18

    if (
        matched is not None
        and match_result.spanish_score == 1.0
        and normalize_text(raw_text) == matched.norm_spanish
        and raw_text.strip() != matched.spanish.strip()
    ):
        risk_types.append("accent_or_punctuation_difference")
        risk_score += 8

    if not risk_types and not is_noise and match_result.spanish_score < 0.68 and match_result.english_score < 0.85:
        risk_types.append("unmatched_ui_text")
        risk_score += 12

    if risk_score >= 40:
        risk_level = "High"
    elif risk_score >= 20:
        risk_level = "Medium"
    elif risk_score >= 10:
        risk_level = "Low"
    else:
        risk_level = "Pass"

    selected_entry = prefix_entry or matched
    if (
        selected_entry is not None
        and not risk_types
        and is_standard_text_with_dynamic_tail(norm_text, selected_entry.norm_spanish)
    ):
        risk_types.append("dynamic_content")

    if (
        selected_entry is not None
        and "near_match_difference" in risk_types
        and is_standard_text_with_dynamic_tail(norm_text, selected_entry.norm_spanish)
    ):
        risk_types = [risk_type for risk_type in risk_types if risk_type != "near_match_difference"]
        risk_types.append("dynamic_content")
        risk_score = max(0, risk_score - 18)

    if risk_types == ["dynamic_content"]:
        risk_score = 0

    risk_level = risk_level_from_score(risk_score)

    likely_cause, suggested_action, priority_action = build_resolution_guidance(risk_types, allow_abbrev)
    return {
        "risk_level": risk_level,
        "risk_level_label": RISK_LEVEL_LABELS.get(risk_level, risk_level),
        "target_lang": ACTIVE_LANGUAGE.code,
        "risk_score": risk_score,
        "risk_types": "; ".join(risk_types),
        "risk_types_label": translate_risk_types(risk_types),
        "likely_cause": likely_cause,
        "suggested_action": suggested_action,
        "priority_action": priority_action,
        "matched_key": selected_entry.key if selected_entry else "",
        "matched_target": selected_entry.spanish if selected_entry else "",
        "matched_spanish": selected_entry.spanish if selected_entry else "",
        "matched_chinese": selected_entry.chinese if selected_entry else "",
        "matched_english": selected_entry.english if selected_entry else "",
        "match_score": round(match_result.spanish_score, 4),
        "allow_abbrev": selected_entry.allow_abbrev if selected_entry else "",
        "module": selected_entry.module if selected_entry else "",
        "english_match_key": match_result.english_entry.key if match_result.english_entry else "",
        "english_match_score": round(match_result.english_score, 4),
    }


def resolve_image_path(row: pd.Series, screenshots_dir: Path | None) -> Path:
    if screenshots_dir is not None:
        return screenshots_dir / str(row["file_name"])
    return Path(str(row.get("file_path", "")))


def safe_name(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", value)


def imread_unicode(path: Path):
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
    except OSError:
        return None
    if data.size == 0:
        return None
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def imwrite_unicode(path: Path, image: Any) -> bool:
    suffix = path.suffix or ".png"
    ok, data = cv2.imencode(suffix, image)
    if not ok:
        return False
    try:
        data.tofile(str(path))
    except OSError:
        return False
    return True


def write_visual_artifacts(
    report_df: pd.DataFrame,
    screenshots_dir: Path | None,
    crops_dir: Path,
    annotated_dir: Path,
    max_crops: int,
    annotate_low_risk: bool,
) -> pd.DataFrame:
    crops_dir.mkdir(parents=True, exist_ok=True)
    annotated_dir.mkdir(parents=True, exist_ok=True)
    report_df = report_df.copy()
    report_df["crop_path"] = ""
    report_df["annotated_path"] = ""

    risky = report_df[report_df["risk_level"].isin(["High", "Medium", "Low"])]
    if not annotate_low_risk:
        annotated_source = report_df[report_df["risk_level"].isin(["High", "Medium"])]
    else:
        annotated_source = risky

    images: dict[str, Any] = {}
    annotated_paths: dict[str, str] = {}

    for file_name, group in annotated_source.groupby("file_name"):
        image_path = resolve_image_path(group.iloc[0], screenshots_dir)
        image = imread_unicode(image_path)
        if image is None:
            continue
        canvas = image.copy()
        for _, row in group.iterrows():
            bbox = polygon_bbox(parse_polygon(row.get("polygon")))
            if bbox is None:
                continue
            x1, y1, x2, y2 = bbox
            color = (0, 0, 255) if row["risk_level"] == "High" else (0, 180, 255)
            if row["risk_level"] == "Low":
                color = (255, 160, 0)
            cv2.rectangle(canvas, (x1, y1), (x2, y2), color, 2)
            label = f"{row['risk_level']} {int(row['risk_score'])}"
            cv2.putText(
                canvas,
                label,
                (x1, max(12, y1 - 4)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.45,
                color,
                1,
                cv2.LINE_AA,
            )
        out_path = annotated_dir / f"{safe_name(str(file_name))}"
        imwrite_unicode(out_path, canvas)
        annotated_paths[str(file_name)] = str(out_path)

    for index, row in report_df.iterrows():
        file_name = str(row["file_name"])
        if file_name in annotated_paths:
            report_df.at[index, "annotated_path"] = annotated_paths[file_name]

    crop_source = report_df[report_df["risk_level"].isin(["High", "Medium", "Low"])].head(max_crops)
    for index, row in crop_source.iterrows():
        file_name = str(row["file_name"])
        image_path = resolve_image_path(row, screenshots_dir)
        cache_key = str(image_path)
        if cache_key not in images:
            images[cache_key] = imread_unicode(image_path)
        image = images[cache_key]
        if image is None:
            continue
        bbox = polygon_bbox(parse_polygon(row.get("polygon")))
        if bbox is None:
            continue
        height, width = image.shape[:2]
        x1, y1, x2, y2 = bbox
        pad = 8
        x1 = max(0, x1 - pad)
        y1 = max(0, y1 - pad)
        x2 = min(width, x2 + pad)
        y2 = min(height, y2 + pad)
        if x2 <= x1 or y2 <= y1:
            continue
        crop = image[y1:y2, x1:x2]
        crop_name = f"{safe_name(file_name)}_block_{int(row['block_index']):04d}.png"
        crop_path = crops_dir / crop_name
        imwrite_unicode(crop_path, crop)
        report_df.at[index, "crop_path"] = str(crop_path)

    return report_df


def build_translation_coverage(
    entries: list[TranslationEntry],
    details_df: pd.DataFrame,
    language: LanguageConfig | None = None,
) -> pd.DataFrame:
    language = language or ACTIVE_LANGUAGE
    ocr_norm_counts = details_df["text"].fillna("").map(normalize_text).value_counts().to_dict()
    unique_ocr = [text for text in ocr_norm_counts.keys() if text]
    rows = []
    for entry in entries:
        exact_count = int(ocr_norm_counts.get(entry.norm_spanish, 0))
        prefix_seen = any(
            len(text) >= 4 and entry.norm_spanish.startswith(text) and len(entry.norm_spanish) >= len(text) + 2
            for text in unique_ocr
        )
        best_text = ""
        best_score = 0.0
        for text in unique_ocr:
            score = sequence_ratio(text, entry.norm_spanish)
            if score > best_score:
                best_score = score
                best_text = text
        rows.append(
            {
                "Key": entry.key,
                "中文": entry.chinese,
                "英文": entry.english,
                language.column: entry.spanish,
                "所属模块/页面": entry.module,
                "是否允许简写": entry.allow_abbrev,
                "ocr_exact_count": exact_count,
                "ocr_prefix_seen": prefix_seen,
                "best_ocr_norm_text": best_text,
                "best_ocr_score": round(best_score, 4),
            }
        )
    return pd.DataFrame(rows)


def make_overview(
    report_df: pd.DataFrame,
    summary_df: pd.DataFrame,
    entries: list[TranslationEntry],
    language: LanguageConfig | None = None,
) -> pd.DataFrame:
    language = language or ACTIVE_LANGUAGE
    metrics = [
        ("目标语言", language.display_name),
        ("目标语言列", language.column),
        ("summary中的截图数量", len(summary_df)),
        ("OCR文字块数量", len(report_df)),
        (f"翻译表中有{language.display_name}的条目数", len(entries)),
        ("高风险文字块", int((report_df["risk_level"] == "High").sum())),
        ("中风险文字块", int((report_df["risk_level"] == "Medium").sum())),
        ("低风险文字块", int((report_df["risk_level"] == "Low").sum())),
        ("通过文字块", int((report_df["risk_level"] == "Pass").sum())),
        (
            "已导入人工结论文字块",
            int(report_df.get("manual_review", pd.Series([""] * len(report_df))).astype(str).str.strip().ne("").sum()),
        ),
        (
            "人工确认无需处理文字块",
            int(
                report_df.get("review_status", pd.Series([""] * len(report_df)))
                .astype(str)
                .str.contains("无需处理", na=False)
                .sum()
            ),
        ),
        (
            "人工确认真实问题文字块",
            int(
                report_df.get("review_status", pd.Series([""] * len(report_df)))
                .astype(str)
                .str.contains("真实问题", na=False)
                .sum()
            ),
        ),
        ("出现省略号的文字块", int(report_df["risk_types"].str.contains("contains_ellipsis", na=False).sum())),
        (
            "疑似尾部截断文字块",
            int(report_df["risk_types"].str.contains("possible_prefix_truncation", na=False).sum()),
        ),
        (
            "疑似仍显示英文文字块",
            int(report_df["risk_types"].str.contains("possible_untranslated_english", na=False).sum()),
        ),
        ("OCR低置信度文字块", int(report_df["risk_types"].str.contains("low_confidence", na=False).sum())),
        (
            "中文基准确认对齐文字块",
            int(report_df.get("baseline_status", pd.Series([""] * len(report_df))).astype(str).eq("confirmed").sum()),
        ),
        (
            f"{language.display_name}Key误匹配误报文字块",
            int(report_df["risk_types"].str.contains("spanish_key_match_misfire", na=False).sum()),
        ),
        (
            "人工规则自动通过文字块",
            int(report_df.get("manual_pass_rule_applied", pd.Series([False] * len(report_df))).fillna(False).astype(bool).sum()),
        ),
        (
            "中文基准无法确认文字块",
            int(report_df["risk_types"].str.contains("baseline_unconfirmed", na=False).sum()),
        ),
    ]
    return pd.DataFrame(metrics, columns=["指标", "数量"])


def to_display_df(df: pd.DataFrame, language: LanguageConfig | None = None) -> pd.DataFrame:
    language = language or ACTIVE_LANGUAGE
    mapping = {
        "risk_level_label": "风险等级",
        "risk_score": "风险分",
        "target_lang": "目标语言",
        "risk_types_label": "问题类型",
        "manual_review": "人工结论",
        "review_status": "复审状态",
        "post_review_risk": "复审后风险",
        "suggested_action": "建议处理",
        "likely_cause": "可能原因",
        "priority_action": "优先动作",
        "file_name": "截图文件",
        "block_index": "文字块序号",
        "text": "OCR识别文本",
        "confidence": "OCR置信度",
        "matched_key": "匹配Key",
        "manual_corrected_key": "人工指定Key",
        "baseline_key": "中文基准Key",
        "final_key_source": "最终Key来源",
        "review_category": "质检分类",
        "manual_pass_rule_source": "人工规则来源",
        "manual_pass_rule_reason": "人工规则原因",
        "original_matched_key": "目标语言原匹配Key",
        "matched_target": "标准译文",
        "matched_spanish": "标准译文",
        "matched_chinese": "中文",
        "matched_english": "英文",
        "match_score": "匹配分数",
        "baseline_alignment_score": "中文基准对齐分数",
        "baseline_text": "中文基准文本",
        "baseline_status": "中文基准状态",
        "allow_abbrev": "是否允许简写",
        "module": "所属模块/页面",
        "english_match_key": "疑似英文Key",
        "english_match_score": "英文匹配分数",
        "crop_path": "裁剪图路径",
        "annotated_path": "标注图路径",
        "polygon": "坐标",
        "file_path": "截图原路径",
        "manual_source_sheet": "人工来源Sheet",
    }
    available = [column for column in mapping if column in df.columns]
    display = df[available].rename(columns=mapping)
    display_columns = [
        language.original_key_label if column == "目标语言原匹配Key" else language.standard_label if column == "标准译文" else column
        for column in DISPLAY_COLUMNS
    ]
    display = display.rename(columns={"目标语言原匹配Key": language.original_key_label, "标准译文": language.standard_label})
    return display[[column for column in display_columns if column in display.columns]]


def to_coverage_display_df(df: pd.DataFrame) -> pd.DataFrame:
    return df.rename(
        columns={
            "ocr_exact_count": "OCR精确出现次数",
            "ocr_prefix_seen": "OCR中出现疑似前缀截断",
            "best_ocr_norm_text": "最接近OCR文本_标准化",
            "best_ocr_score": "最高OCR相似度",
        }
    )


def risk_rank(value: str) -> int:
    return {"Pass": 0, "Low": 1, "Medium": 2, "High": 3}.get(value, 0)


def post_review_summary(values: pd.Series) -> str:
    cleaned = [str(value).strip() for value in values if str(value).strip() and str(value) != "nan"]
    if not cleaned:
        return ""
    counts = pd.Series(cleaned).value_counts()
    return "；".join(f"{label}({count})" for label, count in counts.items())


def build_issue_groups(report_df: pd.DataFrame, language: LanguageConfig | None = None) -> pd.DataFrame:
    language = language or ACTIVE_LANGUAGE
    actionable_categories = {
        "真实截断/遮挡",
        "真实未翻译",
        "中文基准无法确认，需要人工看图",
        "需要人工看图",
    }
    candidates = report_df[
        report_df["review_category"].isin(actionable_categories)
        | ((report_df["review_category"] == "翻译不一致") & report_df["risk_level"].isin(["High", "Medium"]))
    ].copy()
    if candidates.empty:
        return pd.DataFrame()

    candidates["group_text"] = candidates["text"].fillna("").astype(str).str.strip()
    candidates["group_key"] = candidates["matched_key"].fillna("").astype(str).str.strip()
    candidates["group_spanish"] = candidates.get("matched_target", candidates["matched_spanish"]).fillna("").astype(str).str.strip()
    candidates["group_type"] = candidates["risk_types_label"].fillna("").astype(str).str.strip()
    group_columns = ["group_type", "group_text", "group_key", "group_spanish"]

    rows = []
    for _, group in candidates.groupby(group_columns, dropna=False, sort=False):
        sorted_group = group.sort_values(["risk_score", "confidence"], ascending=[False, True])
        sample = sorted_group.iloc[0]
        max_risk = sorted_group["risk_level"].map(risk_rank).max()
        risk_level = {3: "高", 2: "中", 1: "低", 0: "通过"}[int(max_risk)]
        manual_summary = post_review_summary(group.get("manual_review", pd.Series(dtype=str)))
        status_summary = post_review_summary(group.get("review_status", pd.Series(dtype=str)))
        corrected_key_summary = post_review_summary(group.get("manual_corrected_key", pd.Series(dtype=str)))
        rows.append(
            {
                "聚合风险等级": risk_level,
                "最高风险分": int(sorted_group["risk_score"].max()),
                "问题类型": sample.get("risk_types_label", ""),
                "质检分类": sample.get("review_category", ""),
                "出现次数": len(group),
                "涉及截图数": group["file_name"].nunique(),
                "OCR识别文本": sample.get("text", ""),
                "匹配Key": sample.get("matched_key", ""),
                "人工指定Key汇总": corrected_key_summary,
                language.standard_label: sample.get("matched_target", sample.get("matched_spanish", "")),
                "中文": sample.get("matched_chinese", ""),
                "英文": sample.get("matched_english", ""),
                "是否允许简写": sample.get("allow_abbrev", ""),
                "所属模块/页面": sample.get("module", ""),
                "建议处理": sample.get("suggested_action", ""),
                "优先动作": sample.get("priority_action", ""),
                "人工结论汇总": manual_summary,
                "复审状态汇总": status_summary,
                "示例截图": sample.get("file_name", ""),
                "示例文字块序号": sample.get("block_index", ""),
                "示例裁剪图": sample.get("crop_path", ""),
                "示例标注图": sample.get("annotated_path", ""),
                "示例截图原路径": sample.get("file_path", ""),
            }
        )

    result = pd.DataFrame(rows)
    if result.empty:
        return result
    risk_order = {"高": 3, "中": 2, "低": 1, "通过": 0}
    result["_risk_order"] = result["聚合风险等级"].map(risk_order).fillna(0)
    result = result.sort_values(["_risk_order", "最高风险分", "出现次数"], ascending=[False, False, False])
    return result.drop(columns=["_risk_order"])


def build_manual_review_summary(report_df: pd.DataFrame, language: LanguageConfig | None = None) -> pd.DataFrame:
    language = language or ACTIVE_LANGUAGE
    if "manual_review" not in report_df.columns:
        report_df = report_df.copy()
        report_df["manual_review"] = ""
    reviewed = report_df[report_df["manual_review"].astype(str).str.strip() != ""].copy()
    if reviewed.empty:
        return pd.DataFrame(
            columns=[
                "人工结论",
                "复审状态",
                "复审后风险",
                "出现次数",
                "涉及截图数",
                "示例截图",
                "示例OCR识别文本",
                "示例匹配Key",
                "示例人工指定Key",
                f"示例{language.standard_label}",
                "示例裁剪图",
            ]
        )
    rows = []
    for manual_text, group in reviewed.groupby("manual_review", dropna=False):
        sample = group.iloc[0]
        rows.append(
            {
                "人工结论": manual_text,
                "复审状态": sample.get("review_status", ""),
                "复审后风险": sample.get("post_review_risk", ""),
                "出现次数": len(group),
                "涉及截图数": group["file_name"].nunique(),
                "示例截图": sample.get("file_name", ""),
                "示例OCR识别文本": sample.get("text", ""),
                "示例匹配Key": sample.get("matched_key", ""),
                "示例人工指定Key": sample.get("manual_corrected_key", ""),
                f"示例{language.standard_label}": sample.get("matched_target", sample.get("matched_spanish", "")),
                "示例裁剪图": sample.get("crop_path", ""),
            }
        )
    return pd.DataFrame(rows).sort_values(["出现次数"], ascending=False)


def extract_placeholders(value: Any) -> set[str]:
    text = to_string(value)
    patterns = [
        r"\{[^}]+\}",
        r"%[sdif]",
        r"\$\w+",
        r"\\n",
        r"\[[^\]]+\]",
    ]
    found: set[str] = set()
    for pattern in patterns:
        found.update(re.findall(pattern, text))
    return found


def contains_chinese(value: Any) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", to_string(value)))


def build_translation_quality_review(
    translation_path: Path,
    report_df: pd.DataFrame,
    language: LanguageConfig | None = None,
) -> pd.DataFrame:
    language = language or ACTIVE_LANGUAGE
    table = pd.read_excel(translation_path, sheet_name=0)
    for column in [KEY_COLUMN, CHINESE_COLUMN, ENGLISH_COLUMN, language.column, MODULE_COLUMN, ALLOW_ABBREV_COLUMN, NOTES_COLUMN]:
        if column not in table.columns:
            table[column] = ""

    norm_english_to_target_count: dict[str, int] = {}
    for _, row in table.iterrows():
        norm_en = normalize_text(row.get(ENGLISH_COLUMN))
        norm_target = normalize_text(row.get(language.column))
        if not norm_en or not norm_target:
            continue
        norm_english_to_target_count.setdefault(norm_en, set()).add(norm_target)  # type: ignore[union-attr]
    inconsistent_english = {
        norm_en for norm_en, values in norm_english_to_target_count.items() if len(values) > 1  # type: ignore[arg-type]
    }

    matched_key_counts = report_df["matched_key"].fillna("").astype(str).value_counts().to_dict()
    risky_key_counts = (
        report_df[report_df["risk_level"].isin(["High", "Medium"])]["matched_key"].fillna("").astype(str).value_counts().to_dict()
    )
    manual_issue_df = report_df[
        report_df.get("manual_review", pd.Series([""] * len(report_df))).astype(str).str.contains(
            "翻译|资源未翻译", na=False
        )
    ].copy()
    if not manual_issue_df.empty:
        corrected = manual_issue_df.get("manual_corrected_key", pd.Series([""] * len(manual_issue_df))).fillna("").astype(str)
        matched = manual_issue_df["matched_key"].fillna("").astype(str)
        manual_issue_df["review_key"] = corrected.where(corrected.str.strip() != "", matched)
        manual_translation_issue_counts = manual_issue_df["review_key"].value_counts().to_dict()
    else:
        manual_translation_issue_counts = {}

    rows = []
    for _, row in table.iterrows():
        key = to_string(row.get(KEY_COLUMN))
        chinese = to_string(row.get(CHINESE_COLUMN))
        english = to_string(row.get(ENGLISH_COLUMN))
        target = to_string(row.get(language.column))
        module = to_string(row.get(MODULE_COLUMN))
        allow_abbrev = to_string(row.get(ALLOW_ABBREV_COLUMN))
        notes = to_string(row.get(NOTES_COLUMN))
        norm_en = normalize_text(english)
        norm_target = normalize_text(target)
        score = 0
        issue_types: list[str] = []
        suggestions: list[str] = []

        if not target:
            issue_types.append(f"{language.display_name}为空")
            suggestions.append(f"补充{language.display_name}翻译。")
            score += 60

        if target and english and norm_target == norm_en and language.code != "en":
            issue_types.append(f"{language.display_name}与英文相同/疑似未翻译")
            suggestions.append(f"请替换为自然{language.display_name}；若产品允许保留英文，需要在备注中标明。")
            score += 45

        if contains_chinese(target):
            issue_types.append(f"{language.display_name}中包含中文")
            suggestions.append("检查是否漏翻或复制错列。")
            score += 50

        english_placeholders = extract_placeholders(english)
        target_placeholders = extract_placeholders(target)
        if english_placeholders != target_placeholders:
            issue_types.append("占位符不一致")
            suggestions.append(f"保持英文/{language.display_name}中的变量占位符一致，避免运行时格式化错误。")
            score += 35

        target_len = len(target)
        english_len = len(english)
        length_ratio = round(target_len / english_len, 2) if english_len else 0
        if target_len >= 34 and allow_abbrev != "是":
            issue_types.append(f"{language.display_name}较长，UI截断风险高")
            suggestions.append("优先确认控件是否可自适应/换行；若空间固定，考虑更短译法。")
            score += 20
        if english_len >= 8 and length_ratio >= 1.6 and target_len >= 24:
            issue_types.append(f"{language.display_name}明显长于英文")
            suggestions.append("重点检查按钮、标签、表头等窄控件。")
            score += 15

        if norm_en in inconsistent_english:
            issue_types.append(f"同一英文存在多种{language.display_name}译法")
            suggestions.append("统一术语，除非不同模块确实需要不同译法。")
            score += 10

        if key and risky_key_counts.get(key, 0):
            issue_types.append("OCR报告中关联过中高风险")
            suggestions.append("结合QA报告裁剪图复核该Key是否显示异常。")
            score += min(20, 5 + risky_key_counts.get(key, 0))

        if key and manual_translation_issue_counts.get(key, 0):
            issue_types.append("人工复审提到翻译/资源问题")
            suggestions.append("优先处理人工已确认的问题。")
            score += 30

        if not issue_types:
            continue

        if score >= 50:
            level = "高"
        elif score >= 25:
            level = "中"
        else:
            level = "低"

        rows.append(
            {
                "风险等级": level,
                "风险分": score,
                "问题类型": "；".join(dict.fromkeys(issue_types)),
                "建议处理": "；".join(dict.fromkeys(suggestions)),
                "Key": key,
                "中文": chinese,
                "英文": english,
                language.column: target,
                "所属模块/页面": module,
                "是否允许简写": allow_abbrev,
                "OCR出现次数": int(matched_key_counts.get(key, 0)),
                "OCR中高风险次数": int(risky_key_counts.get(key, 0)),
                "人工翻译/资源问题次数": int(manual_translation_issue_counts.get(key, 0)),
                f"{language.display_name}长度": target_len,
                "英文长度": english_len,
                f"{language.display_name}/英文长度比": length_ratio,
                "备注": notes,
            }
        )

    result = pd.DataFrame(rows)
    if result.empty:
        return result
    order = {"高": 3, "中": 2, "低": 1}
    result["_risk_order"] = result["风险等级"].map(order)
    result = result.sort_values(
        ["_risk_order", "人工翻译/资源问题次数", "OCR中高风险次数", "风险分", "OCR出现次数"],
        ascending=[False, False, False, False, False],
    )
    return result.drop(columns=["_risk_order"])


def add_table_if_possible(sheet, name: str) -> None:
    if sheet.max_row < 2 or sheet.max_column < 1:
        return
    ref = f"A1:{sheet.cell(row=sheet.max_row, column=sheet.max_column).coordinate}"
    table = Table(displayName=name, ref=ref)
    style = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True, showColumnStripes=False)
    table.tableStyleInfo = style
    sheet.add_table(table)


def format_workbook(path: Path) -> None:
    workbook = load_workbook(path)
    fills = {
        "High": PatternFill("solid", fgColor="FCE4E4"),
        "Medium": PatternFill("solid", fgColor="FFF2CC"),
        "Low": PatternFill("solid", fgColor="DDEBF7"),
        "Pass": PatternFill("solid", fgColor="E2F0D9"),
        "高": PatternFill("solid", fgColor="FCE4E4"),
        "中": PatternFill("solid", fgColor="FFF2CC"),
        "低": PatternFill("solid", fgColor="DDEBF7"),
        "通过": PatternFill("solid", fgColor="E2F0D9"),
    }
    for sheet in workbook.worksheets:
        formatted_max_row = min(sheet.max_row, MAX_FULL_FORMAT_ROWS)
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="1F4E78")
            cell.alignment = Alignment(vertical="center", wrap_text=True)
        for column_cells in sheet.columns:
            header = str(column_cells[0].value or "")
            width = min(max(len(header) + 2, 12), 42)
            if header in {
                "text",
                "matched_spanish",
                "matched_chinese",
                "matched_english",
                "risk_types",
                "备注",
                "OCR识别文本",
                "标准译文",
                "标准土耳其语",
                "标准西语",
                "中文",
                "英文",
                "问题类型",
                "建议处理",
                "可能原因",
                "人工结论",
                "质检分类",
                "中文基准文本",
                "人工结论汇总",
                "复审状态汇总",
                "问题类型",
            }:
                width = 34
            if header in {"crop_path", "annotated_path", "file_path", "裁剪图路径", "标注图路径", "截图原路径"}:
                width = 48
            sheet.column_dimensions[column_cells[0].column_letter].width = width

        risk_col = None
        for idx, cell in enumerate(sheet[1], start=1):
            if cell.value in {"risk_level", "风险等级"}:
                risk_col = idx
                break
        if risk_col:
            for row_idx in range(2, formatted_max_row + 1):
                risk = sheet.cell(row=row_idx, column=risk_col).value
                if risk in fills:
                    for col_idx in range(1, sheet.max_column + 1):
                        sheet.cell(row=row_idx, column=col_idx).fill = fills[risk]

        for row in sheet.iter_rows(max_row=formatted_max_row):
            for cell in row:
                cell.alignment = Alignment(vertical="top", wrap_text=True)
                if isinstance(cell.value, str) and re.match(r"^[A-Z]:\\", cell.value):
                    cell.hyperlink = cell.value
                    cell.style = "Hyperlink"

    for idx, sheet in enumerate(workbook.worksheets, start=1):
        if sheet.max_row > MAX_TABLE_FORMAT_ROWS:
            continue
        try:
            add_table_if_possible(sheet, f"Table{idx}")
        except ValueError:
            pass

    workbook.save(path)


def main() -> int:
    args = build_parser().parse_args()
    language = resolve_language_config(args.target_lang, args.target_column)
    set_active_language(language)
    ocr_dir = Path(args.ocr_dir)
    details_path = ocr_dir / "details.csv"
    summary_path = ocr_dir / "summary.csv"
    screenshots_dir = Path(args.screenshots) if args.screenshots else None
    output_path = Path(args.output) if args.output else ocr_dir / "qa_report.xlsx"
    manual_review_path = Path(args.manual_review) if args.manual_review else ocr_dir / "qa_report_cn.xlsx"
    if not manual_review_path.exists():
        manual_review_path = None
    crops_dir = ocr_dir / "qa_crops"
    annotated_dir = ocr_dir / "qa_annotated"

    details_df = pd.read_csv(details_path)
    summary_df = pd.read_csv(summary_path)
    entries = read_translations(Path(args.translations), language)
    match = build_matcher(entries)
    baseline_ocr_dir = Path(args.baseline_ocr_dir) if args.baseline_ocr_dir else None
    baseline_anchors, baseline_df = build_baseline_anchors(baseline_ocr_dir, entries, language)

    classified_rows: list[dict[str, Any]] = []
    for _, row in details_df.iterrows():
        norm_text = normalize_text(row.get("text"))
        match_result = match(norm_text)
        original_classified = classify_block(row, match_result, args.low_confidence)
        classified = dict(original_classified)
        alignment = align_to_baseline(row, baseline_anchors) if baseline_anchors else BaselineAlignment(None, 0.0, "not_enabled")

        original_key = to_string(original_classified.get("matched_key"))
        classified.update(
            {
                "original_matched_key": original_key,
                "original_matched_spanish": original_classified.get("matched_spanish", ""),
                "original_match_score": original_classified.get("match_score", ""),
                "baseline_key": "",
                "baseline_text": "",
                "baseline_block_index": "",
                "baseline_alignment_score": round(alignment.score, 4),
                "baseline_key_score": "",
                "baseline_status": alignment.status,
                "final_key_source": language.match_source_label,
            }
        )

        if alignment.anchor is not None:
            anchor = alignment.anchor
            classified.update(
                {
                    "baseline_key": anchor.entry.key,
                    "baseline_text": anchor.text,
                    "baseline_block_index": anchor.block_index,
                    "baseline_key_score": round(anchor.key_score, 4),
                }
            )

        original_match_score = float(original_classified.get("match_score") or 0.0)
        trust_original_key = (
            alignment.anchor is not None
            and original_key
            and original_key != alignment.anchor.entry.key
            and original_match_score >= 0.97
            and original_classified.get("risk_level") in {"Pass", "Low"}
        )

        if alignment.status == "confirmed" and alignment.anchor is not None and not trust_original_key:
            baseline_match = match_against_entry(norm_text, alignment.anchor.entry, match_result)
            classified = {
                **row.to_dict(),
                **classify_block(row, baseline_match, args.low_confidence),
                **{
                    "original_matched_key": original_key,
                    "original_matched_spanish": original_classified.get("matched_spanish", ""),
                    "original_match_score": original_classified.get("match_score", ""),
                    "baseline_key": alignment.anchor.entry.key,
                    "baseline_text": alignment.anchor.text,
                    "baseline_block_index": alignment.anchor.block_index,
                    "baseline_alignment_score": round(alignment.score, 4),
                    "baseline_key_score": round(alignment.anchor.key_score, 4),
                    "baseline_status": alignment.status,
                    "final_key_source": "中文基准坐标对齐",
                },
            }
            final_key = to_string(classified.get("matched_key"))
            if original_key and final_key and original_key != final_key and original_classified.get("risk_level") in {"High", "Medium"} and classified.get("risk_level") in {"Pass", "Low"}:
                append_risk_type(classified, "spanish_key_match_misfire", 10)
        elif trust_original_key:
            classified["baseline_status"] = "ignored_original_exact_match"
            classified["final_key_source"] = language.high_conf_source_label
        elif baseline_anchors and original_classified.get("risk_level") in {"High", "Medium"}:
            append_risk_type(classified, "baseline_unconfirmed", max(20, int(classified.get("risk_score") or 0)))

        classified["review_category"] = determine_review_category(classified, original_classified, language)
        classified_rows.append({**row.to_dict(), **classified})

    report_df = pd.DataFrame(classified_rows)
    manual_reviews = load_manual_reviews(manual_review_path)
    report_df = apply_manual_reviews(report_df, manual_reviews)
    manual_pass_rules = load_manual_pass_rules(Path(args.manual_pass_rules) if args.manual_pass_rules else None)
    report_df = apply_manual_pass_rules(report_df, manual_pass_rules)
    report_df = write_visual_artifacts(
        report_df,
        screenshots_dir,
        crops_dir,
        annotated_dir,
        args.max_crops,
        args.annotate_low_risk,
    )
    report_df = report_df.sort_values(["risk_score", "file_name", "block_index"], ascending=[False, True, True])

    overview_df = make_overview(report_df, summary_df, entries, language)
    coverage_df = to_coverage_display_df(build_translation_coverage(entries, details_df, language))
    issue_groups_df = build_issue_groups(report_df, language)
    manual_summary_df = build_manual_review_summary(report_df, language)
    translation_quality_df = build_translation_quality_review(Path(args.translations), report_df, language)
    high_df = to_display_df(report_df[report_df["risk_level"] == "High"], language)
    medium_df = to_display_df(report_df[report_df["risk_level"] == "Medium"], language)
    ellipsis_df = to_display_df(report_df[report_df["risk_types"].str.contains("contains_ellipsis", na=False)], language)
    prefix_df = to_display_df(report_df[report_df["risk_types"].str.contains("possible_prefix_truncation", na=False)], language)
    english_df = to_display_df(report_df[report_df["risk_types"].str.contains("possible_untranslated_english", na=False)], language)
    low_conf_df = to_display_df(report_df[report_df["risk_types"].str.contains("low_confidence", na=False)], language)
    real_truncation_df = to_display_df(report_df[report_df["review_category"] == "真实截断/遮挡"], language)
    real_untranslated_df = to_display_df(report_df[report_df["review_category"] == "真实未翻译"], language)
    translation_mismatch_df = to_display_df(
        report_df[(report_df["review_category"] == "翻译不一致") & report_df["risk_level"].isin(["High", "Medium"])]
        , language
    )
    low_value_reference_df = to_display_df(
        report_df[report_df["review_category"].isin(["动态内容/无需修改", "中文基准修正后风险降低"])]
        , language
    )
    key_misfire_df = to_display_df(report_df[report_df["review_category"] == language.key_misfire_category], language)
    baseline_unconfirmed_df = to_display_df(report_df[report_df["review_category"] == "中文基准无法确认，需要人工看图"], language)
    manual_pass_df = to_display_df(report_df[report_df.get("manual_pass_rule_applied", pd.Series([False] * len(report_df))).fillna(False).astype(bool)], language)
    all_blocks_df = to_display_df(report_df, language)

    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        overview_df.to_excel(writer, sheet_name="概览", index=False)
        issue_groups_df.to_excel(writer, sheet_name="问题聚合", index=False)
        manual_summary_df.to_excel(writer, sheet_name="人工判定汇总", index=False)
        translation_quality_df.to_excel(writer, sheet_name="翻译质量审校", index=False)
        high_df.to_excel(writer, sheet_name="高风险", index=False)
        medium_df.to_excel(writer, sheet_name="中风险", index=False)
        ellipsis_df.to_excel(writer, sheet_name="省略号", index=False)
        prefix_df.to_excel(writer, sheet_name="疑似截断", index=False)
        english_df.to_excel(writer, sheet_name="疑似英文未翻译", index=False)
        real_truncation_df.to_excel(writer, sheet_name="真实截断遮挡", index=False)
        real_untranslated_df.to_excel(writer, sheet_name="真实未翻译", index=False)
        translation_mismatch_df.to_excel(writer, sheet_name="翻译不一致", index=False)
        key_misfire_df.to_excel(writer, sheet_name=language.key_misfire_sheet, index=False)
        low_value_reference_df.to_excel(writer, sheet_name="无需修改参考", index=False)
        manual_pass_df.to_excel(writer, sheet_name="人工规则通过", index=False)
        baseline_unconfirmed_df.to_excel(writer, sheet_name="中文基准待确认", index=False)
        low_conf_df.to_excel(writer, sheet_name="低置信度", index=False)
        all_blocks_df.to_excel(writer, sheet_name="全部OCR文字块", index=False)
        coverage_df.to_excel(writer, sheet_name="翻译覆盖", index=False)
        if not baseline_df.empty:
            baseline_df.to_excel(writer, sheet_name="中文Key基准", index=False)

    format_workbook(output_path)

    print(f"QA workbook: {output_path}")
    print(f"High risk blocks: {len(high_df)}")
    print(f"Medium risk blocks: {len(medium_df)}")
    print(f"Issue groups: {len(issue_groups_df)}")
    print(f"Manual review rows loaded: {len(manual_reviews)}")
    print(f"Manual pass rules loaded: {len(manual_pass_rules)}")
    print(f"Manual pass rows applied: {len(manual_pass_df)}")
    print(f"Translation quality rows: {len(translation_quality_df)}")
    print(f"Baseline anchors: {sum(len(items) for items in baseline_anchors.values())}")
    print(f"{language.display_name} key misfires: {len(key_misfire_df)}")
    print(f"Baseline unconfirmed: {len(baseline_unconfirmed_df)}")
    print(f"Crops: {crops_dir}")
    print(f"Annotated screenshots: {annotated_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
