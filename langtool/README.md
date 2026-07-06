# LangTool OCR 与多语言 UI QA 工具

LangTool 是一个本地截图 OCR 与多语言 UI 质量检查工具集。它面向 Windows 桌面软件的本地化测试场景，尤其适合把 Desktop Recorder 采集到的界面截图批量识别成结构化文字块，再结合软件翻译表生成可复审、可迭代的 QA 报告。

它主要解决这些问题：

- 批量识别 UI 截图中的中文、西语、英文、土耳其语等文字
- 检查目标语言界面是否仍显示英文、是否疑似截断、是否出现省略号
- 结合翻译表检查空翻译、疑似未翻译、占位符不一致、译文过长、术语不一致
- 用中文版截图 OCR 建立稳定 Key 基准，减少目标语言短词和动态文本的 Key 误匹配
- 导入上一轮人工复审结论，保留人工指定 Key、人工建议和处理状态
- 把“无需修改 / 误报 / 正常”的历史结论沉淀为自动通过规则，减少重复审核
- 输出裁剪图、整图标注图和 Excel 报告，让人工复审集中看高价值问题

LangTool 的定位不是替代人工最终判断，而是把重复、机械、低价值的筛查自动化，让人工主要处理“新增问题”“高风险问题”和“仍需确认的问题”。

## 整体工作流

推荐和 Desktop Recorder 一起使用：

```text
Desktop Recorder 录制操作流程
  -> 回放并保存截图
  -> LangTool 批量 OCR
  -> LangTool QA 结合翻译表生成报告
  -> 人工复审问题聚合
  -> 修复翻译、资源绑定或 UI 布局
  -> 复跑截图、OCR、QA
  -> 对比风险数量是否下降
```

如果同一套流程可以分别在中文版本和目标语言版本中回放，建议先跑中文 OCR，再把中文 OCR 目录作为 QA 的 `--baseline-ocr-dir`。这样 QA 不只依赖目标语言 OCR 文本去全表模糊匹配 Key，而是能利用“同一步骤 + 近似坐标 + 中文文本”辅助确认资源 Key。

## 技术原理

### 1. OCR 层：截图到结构化文字块

`batch_ocr.py` 调用 `langtool_ocr/core.py` 完成批量 OCR：

```text
输入截图目录
  -> 扫描 .png 文件
  -> 创建 PaddleOCR 引擎
  -> 对每张图识别文本、置信度、文字框坐标
  -> 规范化 PaddleOCR 不同版本的返回结构
  -> 导出 summary.csv、details.csv、ocr_results.xlsx、failed_images.csv
```

OCR 输出分两层：

- `summary.csv`：每张截图一行，适合看整图识别状态、全文、平均置信度和错误信息
- `details.csv`：每个文字块一行，适合后续做 QA 分析、裁剪图和标注图

`polygon` 是 OCR 识别到的文字块坐标，QA 会用它计算裁剪区域、生成标注图，并和中文基准做坐标对齐。

### 2. 模型与运行环境

LangTool 使用 PaddleOCR，本项目不把完整模型提交进仓库。首次运行某种语言时，PaddleOCR 会下载模型到本地缓存。

工具会把缓存固定到项目内：

```text
HOME=<repo>\langtool\.home
USERPROFILE=<repo>\langtool\.home
PADDLE_PDX_CACHE_HOME=<repo>\langtool\.paddlex-cache
PADDLE_PDX_MODEL_SOURCE=bos
PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True
```

这样可以避免模型下载到系统用户目录，也减少权限和环境差异带来的问题。

常用模型策略：

```text
中文 ch：
  PP-OCRv5_server_rec

西语 es / 土耳其语 tr：
  latin_PP-OCRv5_mobile_rec

英文 en：
  en_PP-OCRv5_mobile_rec

FastDet：
  使用 PP-OCRv5_mobile_det 或语言特定检测模型提升速度
```

### 3. 单图隔离与失败兜底

部分语言或模型在长批次运行中可能出现单图卡住、进程异常或底层推理错误。`langtool_ocr/core.py` 对土耳其语默认启用单图隔离模式，也支持对单图 OCR 做子进程超时保护。

单图隔离的大致逻辑：

```text
每张图片单独启动 OCR 子进程
  -> 成功则读取临时 JSON 结果
  -> 失败则记录错误
  -> 超时则终止并继续下一张
  -> 批次结束后导出失败图片清单
```

如果开启 `FastDet` 后某张图失败，工具还会尝试不使用 FastDet 重试；如果未开启预处理，也会尝试预处理后重试。

### 4. QA 层：文字块到风险报告

`qa_ocr_report.py` 读取 OCR 输出、截图目录和翻译表，生成 QA Excel：

```text
details.csv
  -> 逐文字块清洗与标准化
  -> 和翻译表目标语言列做相似度匹配
  -> 和英文列做疑似未翻译匹配
  -> 可选与中文基准 OCR 对齐确认 Key
  -> 计算风险类型和风险等级
  -> 生成裁剪图、标注图
  -> 合并人工复审与人工通过规则
  -> 生成 Excel 多 sheet 报告
```

主要风险类型：

- 出现省略号
- 疑似尾部截断
- 疑似仍显示英文
- OCR 低置信度
- 与标准译文近似但不一致
- 重音或标点差异
- 未匹配到翻译表
- 目标语言 OCR 匹配 Key 误判
- 中文基准无法确认
- 人工规则通过

风险等级通常分为：

```text
High      高风险
Medium    中风险
Low       低风险
Pass      已通过 / 人工规则通过
```

### 5. 翻译表质量审校

QA 报告不只检查截图，还会直接检查翻译表本身：

- 目标语言为空
- 目标语言与英文相同，疑似未翻译
- 目标语言包含中文
- 占位符不一致
- 目标语言明显长于英文或中文
- 同一英文存在多种目标语言译法
- OCR 中实际出现过的 Key 是否关联高风险
- 人工复审中是否提到翻译或资源问题

这部分适合定位“截图未必覆盖完整，但翻译表本身已经可疑”的问题。

### 6. 中文基准对齐

中文基准不是简单把中文 OCR 文本贴到报告里，而是建立一组锚点：

```text
中文截图文件名
  + 文字块坐标
  + 中文 OCR 文本
  + 翻译表 Key 匹配结果
  -> BaselineAnchor
```

生成目标语言 QA 时，工具会在同一步骤截图和近似坐标区域内寻找中文锚点。如果目标语言 OCR 自己匹配到的 Key 与中文基准不一致，报告会标出 Key 误匹配或待确认状态。

这能显著减少这类误报：

- `ID`、`OK`、`No`、`On` 等短词匹配到错误 Key
- 动态数值、患者信息、版本号误匹配到翻译表
- 多个页面重复出现相同短文本时被全表模糊匹配带偏

### 7. 人工复审继承

如果上一版报告已经人工填写：

```text
人工结论
人工建议
人工备注
```

下一版可以通过 `--manual-review` 导入。工具会按截图文件和文字块序号继承人工信息，并尝试从备注中提取人工指定 Key，例如：

```text
KEY：SerialID 中文：序列号 英文：Tube ID 西语：ID del tubo 翻译错误
此处为KEY应该为StudyTime，正确西语翻译为...
此处key为：Lookup
```

人工指定 Key 会进入报告字段，并用于修正后续翻译质量审校和问题聚合。

### 8. 人工通过规则

`qa_manual_pass_rules.py` 会从已复审报告中提取“无需修改、误报、正常、语义正确、动态文本、非文字”等结论，形成自动放行规则。

下一轮 QA 使用 `--manual-pass-rules` 后，命中的行会被标记为：

```text
风险等级：通过
问题类型：人工规则通过
质检分类：人工审核通过/无需修改
建议处理：无需处理，命中历史人工审核通过规则
```

这些行会进入 `人工规则通过` sheet，不再干扰主审核用的 `问题聚合`。

## 逻辑组成

```text
<repo>\langtool
├─ batch_ocr.py              # OCR 命令行入口
├─ run_ocr.bat               # Windows OCR 启动脚本
├─ qa_ocr_report.py          # OCR QA 报告生成工具
├─ qa_manual_pass_rules.py   # 人工通过规则提取和应用
├─ langtool_app.py           # Tkinter 本地可视化工具
├─ start_langtool_ui.bat     # 启动可视化工具
├─ analyze_wpf_ui_dump.py    # WPF UI dump 几何问题分析辅助脚本
├─ langtool_ocr/
│  ├─ __init__.py
│  └─ core.py                # OCR 核心逻辑、模型选择、导出、单图隔离重试
├─ docs/                     # 设计和计划文档
├─ packages/                 # 本地 wheel 包
├─ picTest/                  # 示例图片
├─ output/                   # 推荐 OCR/QA 输出目录
├─ outputs/                  # 历史或其他输出目录
└─ tests/                    # 单元测试
```

## 安装

建议使用项目内虚拟环境：

```powershell
cd <repo>\langtool

python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

如需使用本地 wheel 包，可按实际版本安装：

```powershell
.\.venv\Scripts\python.exe -m pip install .\packages\paddlepaddle-3.3.1-cp312-cp312-win_amd64.whl
.\.venv\Scripts\python.exe -m pip install .\packages\paddleocr-3.5.0-py3-none-any.whl
```

依赖：

```text
pandas
openpyxl
paddleocr
opencv-python-headless
```

## OCR 使用方式

推荐使用 `run_ocr.bat`：

```powershell
cd <repo>\langtool

.\run_ocr.bat `
  -Input '<screenshots-folder>' `
  -Output '<repo>\langtool\output\your-ocr-output' `
  -Lang es `
  -FastDet `
  -CpuThreads 10
```

也可以直接调用 Python：

```powershell
.\.venv\Scripts\python.exe batch_ocr.py `
  -Input '<repo>\desktop_recorder\screenshot_runs\screenshots_20260701_145415\screenshots' `
  -Output '<repo>\langtool\output\ocr_20260701_145415-es' `
  -Lang es `
  -FastDet `
  -CpuThreads 10
```

参数说明：

```text
-Input          输入截图文件夹，只读取 .png
-Output         输出目录
-Lang           PaddleOCR 语言代码：es / ch / en / tr
-Preprocess     可选，先做灰度化和 Otsu 阈值处理
-FastDet        可选，使用更快的检测模型，推荐 UI 截图批量场景开启
-EnableMkldnn   可选，开启 CPU 推理加速；当前环境可能有兼容风险
-CpuThreads     CPU 推理线程数，默认 10
```

语言建议：

```text
西班牙语：es
中文：    ch
英文：    en
土耳其语：tr
```

注意：PaddleOCR 3.5.x 中文语言码建议使用 `ch`，不要使用旧文档里的 `zh`。

## OCR 输出

每次 OCR 会生成：

```text
ocr_results.xlsx
summary.csv
details.csv
failed_images.csv
failed_images/
```

`summary.csv` 字段：

```text
file_name
file_path
language
full_text
avg_confidence
line_count
status
error_message
```

`details.csv` 字段：

```text
file_name
file_path
language
block_index
text
confidence
polygon
```

`failed_images.csv` 会列出失败图片、错误信息和复制后的失败图片路径，便于单独复查。

## 生成 QA 报告

典型命令：

```powershell
.\.venv\Scripts\python.exe qa_ocr_report.py `
  --ocr-dir '<repo>\langtool\output\ocr_20260701_145415-es' `
  --translations '<translation-table-folder>\translation_table.xlsx' `
  --screenshots '<repo>\desktop_recorder\screenshot_runs\screenshots_20260701_145415\screenshots' `
  --target-lang es `
  --output '<repo>\langtool\output\ocr_20260701_145415-es\qa_report_es.xlsx' `
  --max-crops 3000
```

加入中文基准：

```powershell
.\.venv\Scripts\python.exe qa_ocr_report.py `
  --ocr-dir '<repo>\langtool\output\ocr_20260701_145415-es' `
  --translations '<translation-table-folder>\translation_table.xlsx' `
  --screenshots '<repo>\desktop_recorder\screenshot_runs\screenshots_20260701_145415\screenshots' `
  --baseline-ocr-dir '<repo>\langtool\output\ocr_20260701_145415-ch' `
  --target-lang es `
  --output '<repo>\langtool\output\ocr_20260701_145415-es\qa_report_es_baseline.xlsx' `
  --max-crops 3000
```

导入上一版人工复审：

```powershell
.\.venv\Scripts\python.exe qa_ocr_report.py `
  --ocr-dir '<repo>\langtool\output\ocr_20260701_145415-es' `
  --translations '<translation-table-folder>\translation_table.xlsx' `
  --screenshots '<repo>\desktop_recorder\screenshot_runs\screenshots_20260701_145415\screenshots' `
  --manual-review '<repo>\langtool\output\ocr_20260701_145415-es\qa_report_es_reviewed.xlsx' `
  --output '<repo>\langtool\output\ocr_20260701_145415-es\qa_report_es_next.xlsx'
```

使用人工通过规则：

```powershell
.\.venv\Scripts\python.exe qa_ocr_report.py `
  --ocr-dir '<repo>\langtool\output\ocr_20260701_145415-es' `
  --translations '<translation-table-folder>\translation_table.xlsx' `
  --screenshots '<repo>\desktop_recorder\screenshot_runs\screenshots_20260701_145415\screenshots' `
  --manual-pass-rules '<repo>\langtool\output\ocr_20260701_145415-es\qa_report_es_reviewed.xlsx' `
  --output '<repo>\langtool\output\ocr_20260701_145415-es\qa_report_es_filtered.xlsx' `
  --max-crops 3000
```

QA 参数说明：

```text
--ocr-dir              OCR 输出目录，必须包含 summary.csv 和 details.csv
--translations         翻译表 xlsx
--target-lang          目标语言代码，默认 es，可用 tr / en
--target-column        可选，手动指定翻译表目标语言列名
--screenshots          可选，截图目录；为空时使用 details.csv 的 file_path
--output               QA Excel 输出路径
--manual-review        可选，上一版人工复审报告
--manual-pass-rules    可选，已复审报告，用于提取自动通过规则
--baseline-ocr-dir     可选，中文 OCR 输出目录
--low-confidence       低置信度阈值，默认 0.70
--max-crops            最多生成多少张问题裁剪图
--annotate-low-risk    标注图中也画出低风险文字框
```

## 本地可视化工具

如果不想手写命令，可以启动 Tkinter 本地工具：

```powershell
cd <repo>\langtool
.\start_langtool_ui.bat
```

界面提供：

```text
OCR识别页：
  - 选择截图目录
  - 选择语言 ch / es / en / tr
  - 选择 OCR 输出目录
  - 设置 FastDet、Preprocess、CPU线程数
  - 查看实时运行日志

QA报告页：
  - 选择 OCR 目录
  - 选择截图目录
  - 选择翻译表 Excel
  - 可选选择中文基准 OCR 目录
  - 可选选择上次人工审核报告
  - 可选选择人工通过规则报告
  - 生成 QA 报告
```

当前界面文案仍偏“西语 QA”，但底层 CLI 已支持 `es`、`tr`、`en` 等目标语言。

## QA 报告内容

报告通常包含：

```text
概览
问题聚合
人工判定汇总
翻译质量审校
高风险
中风险
省略号
疑似截断
疑似英文未翻译
真实截断遮挡
真实未翻译
翻译不一致
目标语言Key误匹配 / 西语Key误匹配
无需修改参考
人工规则通过
中文基准待确认
低置信度
全部OCR文字块
翻译覆盖
中文Key基准
```

推荐优先看：

1. `问题聚合`
2. `人工判定汇总`
3. `翻译质量审校`
4. `高风险`
5. `省略号` / `疑似截断` / `疑似英文未翻译`
6. `中文基准待确认`

不要一开始就逐行看 `全部OCR文字块`，它通常有几千行。

### 问题聚合

这是人工复审最重要的 sheet。它会按 OCR 文本、匹配 Key、风险类型等维度合并重复问题，减少重复审查。

重点字段：

```text
聚合风险等级
出现次数
涉及截图数
问题类型
OCR识别文本
匹配Key
人工指定Key汇总
标准译文
人工结论汇总
建议处理
优先动作
示例裁剪图
示例标注图
```

### 翻译质量审校

这个 sheet 直接从翻译表角度检查问题，适合筛选：

```text
人工翻译/资源问题次数 > 0
OCR出现次数 > 0
OCR中高风险次数 > 0
```

这三类通常最值得优先处理。

## 建议人工复审流程

1. 打开 `问题聚合`。
2. 筛选高风险和中风险。
3. 优先处理出现次数多、涉及截图多的问题。
4. 打开 `示例裁剪图` 和 `示例标注图`。
5. 填写 `人工结论`、`人工建议`、`人工备注`。
6. 对真实问题分类，例如：

```text
真实问题-资源未翻译
真实问题-拉大控件
真实问题-缩短翻译
真实问题-翻译需优化
真实问题-允许简写
OCR误报，无需处理
动态文本/无需处理
待确认
```

7. 下一轮用 `--manual-review` 导入人工信息。
8. 如果结论是“无需修改 / 误报 / 正常”，下一轮用 `--manual-pass-rules` 自动放行。
9. 持续只看未处理、新增、高风险问题。

## WPF UI dump 辅助分析

`analyze_wpf_ui_dump.py` 可读取被测 WPF 软件导出的 UI dump，检查更偏几何层面的风险：

- 文本渲染宽度超过可用宽度
- 控件边界重叠
- 标签和输入框距离过近
- 控件被裁剪或 `DesiredWidth > ActualWidth`

纯 OCR 更擅长发现“看到了什么文字”，WPF dump 更擅长回答“哪个控件显示了什么、控件边界是否足够”。如果被测软件能导出控件树，建议结合 Desktop Recorder 的 UI Constraints 流程一起使用。

## 常见问题

### 1. OCR 全部失败，Successful images 是 0

先打开 `summary.csv` 看 `error_message`。

如果错误包含：

```text
onednn_instruction.cc
ConvertPirAttribute2RuntimeAttribute not support
```

优先去掉 `-EnableMkldnn` 后重跑。

### 2. 第一次运行很慢

通常是在下载模型。下载完成后会缓存到：

```text
<repo>\langtool\.paddlex-cache\official_models
```

后续会快很多。

### 3. QA 报告里 Key 匹配错

这是 OCR + 全表模糊匹配的常见现象，短词尤其容易误匹配。

建议：

- 使用 `--baseline-ocr-dir` 加中文基准
- 在人工备注中写明正确 Key
- 下一版用 `--manual-review` 导入人工指定 Key

### 4. 要不要审所有中风险

不建议逐行审。优先看：

```text
问题聚合
人工结论汇总为空
出现次数多
涉及截图数多
人工翻译/资源问题次数 > 0
OCR中高风险次数 > 0
```

### 5. OCR 能否发现轻微遮挡

不一定。轻微遮挡、控件距离过近、标签与输入值贴得太近时，OCR 可能仍能识别出正确文字。

更可靠的组合是：

```text
低置信度
裁剪图
标注图
中文基准差异
WPF UI dump 几何约束
人工复核
```

### 6. FastDet 是否一定要开

大量 UI 截图建议开启，速度通常更好。极小字体、复杂背景或细长文本场景下，如果发现漏检，可以关闭 `-FastDet` 对比一轮。

### 7. Preprocess 什么时候开

正常 UI 截图通常不用开。低对比度、小字、背景复杂、截图压缩严重时可以尝试。

## 运行测试

```powershell
cd <repo>\langtool
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

当前测试覆盖方向：

- CLI 参数解析
- OCR 结果导出
- 单张失败后继续处理
- OCR 核心结果规范化

## 推荐实践

- OCR 输出目录按语言和批次命名，例如 `ocr_20260701_145415-es`。
- 同一套截图、OCR 输出、QA 报告放在同一个批次目录下，方便追溯。
- 首轮 QA 尽量保留裁剪图和标注图，后续规则稳定后再减少 `--max-crops`。
- 人工结论尽量使用稳定分类词，便于下一轮自动识别。
- 对误报不要只删除行，应该填写人工结论，让规则库能继承。
- 多语言扩展时优先确认翻译表列名，再用 `--target-column` 显式指定目标语言列。

## 后续优化方向

可以继续增强：

- 更准确的 Key 匹配：结合页面、模块、控件上下文，而不是只做全表模糊匹配
- 术语规则：加入西语、土耳其语、医疗/牙科等术语表
- 报告对比：自动比较两轮 QA 中风险数量变化
- UI 审核界面：在本地工具里直接查看聚合问题、填写人工结论并更新规则
- OCR 版面几何检测：识别标签与输入值过近、相邻控件遮挡、控件间距不足
- WPF 控件树融合：把 OCR 的“看见文字”和控件树的“真实布局约束”合并判断

