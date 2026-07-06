from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd


PASS_KEYWORDS = [
    "无需修改",
    "无需处理",
    "误报",
    "OCR误报",
    "Key误判",
    "key误判",
    "Key错误",
    "key错误",
    "识别Key错误",
    "非文字",
    "图标",
    "符号",
    "正常",
    "语义正确",
    "可以接受",
    "通过",
    "忽略",
]

BLOCK_KEYWORDS = [
    "真实问题",
    "需要修改",
    "需要处理",
    "拉大控件",
    "资源未翻译",
    "未翻译",
    "翻译错误",
    "翻译需优化",
    "截断",
]


@dataclass(frozen=True)
class ManualPassRule:
    ocr_text: str
    matched_key: str
    corrected_key: str
    standard_target: str
    chinese: str
    english: str
    issue_type: str
    review_category: str
    reason: str
    source_sheet: str


def _to_string(value: Any) -> str:
    if pd.isna(value):
        return ""
    return str(value).strip()


def _normalize(value: Any) -> str:
    text = _to_string(value)
    text = unicodedata.normalize("NFKC", text).lower()
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _compact(value: Any) -> str:
    return re.sub(r"\s+", "", _normalize(value))


def _get(row: pd.Series, *names: str) -> str:
    for name in names:
        if name in row.index:
            value = _to_string(row.get(name))
            if value:
                return value
    return ""


def is_manual_pass_text(text: str) -> bool:
    normalized = _normalize(text)
    if not normalized:
        return False
    if any(keyword.lower() in normalized for keyword in BLOCK_KEYWORDS):
        return False
    return any(keyword.lower() in normalized for keyword in PASS_KEYWORDS)


def _manual_text_from_row(row: pd.Series) -> str:
    parts = [
        _get(row, "人工结论汇总", "人工结论"),
        _get(row, "复审状态汇总", "复审状态"),
        _get(row, "人工建议", "人工备注"),
    ]
    return "；".join(part for part in parts if part)


def _rule_from_row(row: pd.Series, source_sheet: str) -> ManualPassRule | None:
    reason = _manual_text_from_row(row)
    if not is_manual_pass_text(reason):
        return None

    rule = ManualPassRule(
        ocr_text=_get(row, "OCR识别文本", "示例OCR识别文本"),
        matched_key=_get(row, "匹配Key", "示例匹配Key"),
        corrected_key=_get(row, "人工指定Key汇总", "人工指定Key", "示例人工指定Key"),
        standard_target=_get(
            row,
            "标准译文",
            "示例标准译文",
            "标准土耳其语",
            "示例标准土耳其语",
            "标准西语",
            "示例标准西语",
        ),
        chinese=_get(row, "中文"),
        english=_get(row, "英文"),
        issue_type=_get(row, "问题类型"),
        review_category=_get(row, "质检分类"),
        reason=reason,
        source_sheet=source_sheet,
    )
    if not any([rule.ocr_text, rule.matched_key, rule.corrected_key, rule.standard_target]):
        return None
    return rule


def load_manual_pass_rules(review_workbook_path: Path | str | None) -> list[ManualPassRule]:
    if not review_workbook_path:
        return []
    path = Path(review_workbook_path)
    if not path.exists():
        raise RuntimeError(f"Manual pass rules workbook not found: {path}")

    workbook = pd.ExcelFile(path)
    preferred_sheets = ["问题聚合", "人工判定汇总", "全部OCR文字块"]
    sheets = [sheet for sheet in preferred_sheets if sheet in workbook.sheet_names]
    if not sheets:
        sheets = workbook.sheet_names

    rules: list[ManualPassRule] = []
    seen: set[tuple[str, str, str, str, str]] = set()
    for sheet_name in sheets:
        table = pd.read_excel(path, sheet_name=sheet_name)
        if table.empty:
            continue
        for _, row in table.iterrows():
            rule = _rule_from_row(row, sheet_name)
            if rule is None:
                continue
            key = (
                _compact(rule.ocr_text),
                _compact(rule.matched_key),
                _compact(rule.corrected_key),
                _compact(rule.issue_type),
                _compact(rule.review_category),
            )
            if key in seen:
                continue
            seen.add(key)
            rules.append(rule)
    return rules


def _row_value(row: pd.Series, name: str) -> str:
    return _to_string(row.get(name)) if name in row.index else ""


def _rule_matches_row(rule: ManualPassRule, row: pd.Series) -> bool:
    row_text = _compact(_row_value(row, "text"))
    row_key = _compact(_row_value(row, "matched_key"))
    row_baseline_key = _compact(_row_value(row, "baseline_key"))
    row_issue_type = _compact(_row_value(row, "risk_types_label"))
    row_category = _compact(_row_value(row, "review_category"))
    row_target = _compact(_row_value(row, "matched_target") or _row_value(row, "matched_spanish"))
    row_chinese = _compact(_row_value(row, "matched_chinese"))

    rule_text = _compact(rule.ocr_text)
    rule_key = _compact(rule.corrected_key or rule.matched_key)
    rule_original_key = _compact(rule.matched_key)
    rule_issue_type = _compact(rule.issue_type)
    rule_category = _compact(rule.review_category)
    rule_target = _compact(rule.standard_target)
    rule_chinese = _compact(rule.chinese)

    key_matches = bool(rule_key and rule_key in {row_key, row_baseline_key})
    original_key_matches = bool(rule_original_key and rule_original_key in {row_key, row_baseline_key})
    text_matches = bool(rule_text and rule_text == row_text)
    issue_matches = bool(rule_issue_type and rule_issue_type == row_issue_type)
    category_matches = bool(rule_category and rule_category == row_category)
    target_matches = bool(rule_target and rule_target == row_target)
    chinese_matches = bool(rule_chinese and rule_chinese == row_chinese)

    if text_matches and (key_matches or original_key_matches or issue_matches or category_matches):
        return True
    if key_matches and (issue_matches or category_matches or target_matches or chinese_matches):
        return True
    if original_key_matches and rule.corrected_key and (issue_matches or category_matches):
        return True
    if rule_text and len(rule_text) <= 3 and text_matches and (rule.issue_type or rule.review_category):
        return issue_matches or category_matches
    return False


def apply_manual_pass_rules(report_df: pd.DataFrame, rules: list[ManualPassRule]) -> pd.DataFrame:
    report_df = report_df.copy()
    if "manual_pass_rule_applied" not in report_df.columns:
        report_df["manual_pass_rule_applied"] = False
    if "manual_pass_rule_reason" not in report_df.columns:
        report_df["manual_pass_rule_reason"] = ""
    if "manual_pass_rule_source" not in report_df.columns:
        report_df["manual_pass_rule_source"] = ""

    if not rules or report_df.empty:
        return report_df

    for index, row in report_df.iterrows():
        for rule in rules:
            if not _rule_matches_row(rule, row):
                continue
            report_df.at[index, "risk_level"] = "Pass"
            report_df.at[index, "risk_level_label"] = "通过"
            report_df.at[index, "risk_score"] = 0
            report_df.at[index, "risk_types"] = "manual_pass_rule"
            report_df.at[index, "risk_types_label"] = "人工规则通过"
            report_df.at[index, "review_category"] = "人工审核通过/无需修改"
            report_df.at[index, "likely_cause"] = "命中历史人工审核通过规则。"
            report_df.at[index, "suggested_action"] = "无需处理，命中历史人工审核通过规则。"
            report_df.at[index, "priority_action"] = "无需处理"
            report_df.at[index, "manual_pass_rule_applied"] = True
            report_df.at[index, "manual_pass_rule_reason"] = rule.reason
            report_df.at[index, "manual_pass_rule_source"] = rule.source_sheet
            if rule.corrected_key:
                report_df.at[index, "manual_corrected_key"] = rule.corrected_key
            break

    return report_df
