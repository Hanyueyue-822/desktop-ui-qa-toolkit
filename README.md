# Desktop UI QA Toolkit

Desktop UI QA Toolkit is a Windows-focused toolkit for recording desktop workflows, replaying them, capturing UI evidence, running OCR, and producing multilingual UI QA reports.

It combines two local tools:

- `desktop_recorder/`: records mouse and keyboard workflows, edits them as structured JSON, replays them with screenshots, and can collect WPF UI dump constraints.
- `langtool/`: runs PaddleOCR on UI screenshots, matches OCR text against translation tables, and generates review-friendly QA reports.

## Why This Exists

Manual UI localization QA is repetitive: testers open the same screens, look for untranslated English, compare translations, inspect truncation, and write the same false-positive notes again and again.

This toolkit turns that loop into a repeatable pipeline:

```text
Record a workflow
  -> Replay it on a localized build
  -> Capture screenshots and optional WPF UI dumps
  -> OCR the screenshots
  -> Compare text against the translation table
  -> Generate an Excel QA report
  -> Import manual review decisions into the next run
```

The goal is not to replace human review. The goal is to make human review smaller, more focused, and repeatable.

## Repository Layout

```text
desktop-ui-qa-toolkit/
├─ desktop_recorder/          # Workflow recorder, replayer, screenshot and WPF dump capture
├─ langtool/                  # OCR and multilingual UI QA report generator
├─ examples/                  # Synthetic, de-identified demo assets
├─ .gitignore
└─ README.md
```

## Main Capabilities

- Record Windows desktop operations as editable JSON.
- Replay workflows with `pyautogui`.
- Capture screenshots after replayed actions.
- Trigger WPF UI dump export with `Ctrl+Shift+F12` and build layout constraint reports.
- Run OCR for Chinese, Spanish, English, and Turkish UI screenshots.
- Generate QA reports for untranslated text, likely truncation, ellipsis, low-confidence OCR, and translation-table issues.
- Align target-language OCR with a Chinese baseline to reduce Key mismatches.
- Reuse manual review results and auto-pass known false positives.

## Typical Workflow

1. Use `desktop_recorder/app.py` to record a workflow.
2. Save the workflow JSON.
3. Replay the workflow and capture screenshots.
4. Run LangTool OCR on the screenshot folder.
5. Generate a QA report from OCR output and a translation table.
6. Review the `问题聚合` sheet.
7. Feed reviewed reports back into the next run with manual review or manual pass rules.

## Quick Start

Set up Desktop Recorder:

```powershell
cd desktop_recorder
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Set up LangTool:

```powershell
cd langtool
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\start_langtool_ui.bat
```

For detailed usage, see:

- [Desktop Recorder README](desktop_recorder/README.md)
- [LangTool README](langtool/README.md)
- [Synthetic examples](examples/README.md)

## Example Assets

The `examples/` directory contains synthetic demo files only:

- `sample_recording.json`: a fake Desktop Recorder workflow.
- `sample_ui_screenshot.png`: a fabricated UI screenshot.
- `sample_ocr_summary.csv` and `sample_ocr_details.csv`: tiny OCR-style outputs.
- `sample_qa_report.xlsx`: a small de-identified QA workbook.

These files are intentionally not copied from real product runs.

## Data Safety Notes

This repository is prepared for public GitHub hosting. The `.gitignore` excludes:

- virtual environments
- PaddleOCR model caches
- generated screenshots
- OCR output folders
- real QA reports
- generated playback scripts
- translation tables
- temporary input folders

Before committing future data, make sure screenshots, Excel files, JSON dumps, and translation tables do not contain patient data, customer data, proprietary UI text, or internal project identifiers.

## License

No open-source license has been added yet. Add one before inviting external reuse or accepting contributions.
