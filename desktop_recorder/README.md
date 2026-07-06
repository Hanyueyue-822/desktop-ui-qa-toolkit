# Desktop Recorder

Desktop Recorder 是一个面向 Windows 桌面软件的操作录制、动作编辑、自动回放、截图采集和 UI 本地化 QA 辅助工具。它的核心价值不是简单“录屏”，而是把人工点击流程沉淀成可编辑、可复放、可继续用于 OCR 和 WPF UI 约束分析的结构化测试资产。

它适合用于：

- 录制一套稳定的软件操作流程，并导出 JSON 或 Python 回放脚本
- 批量回放同一流程，自动截取每一步后的目标窗口截图
- 驱动被测 WPF 软件导出 UI dump，并生成控件宽度、文本裁剪和翻译约束报告
- 调用同仓库的 `langtool/` 对截图做 OCR，再结合翻译表生成多语言 UI QA 报告
- 在中文、西语、英文、土耳其语等多语言版本之间复用同一套操作流程，降低重复人工检查成本

## 工具定位

Desktop Recorder 处在“人工操作”和“自动化 QA”之间：

```text
人工操作流程
  -> 录制为结构化动作 JSON
  -> 编辑、清洗、禁用或补充步骤
  -> 自动回放
  -> 截图 / WPF dump / OCR / QA 报告
  -> 人工复审与问题修复
  -> 重新回放验证
```

它捕获的是屏幕级输入事件，不依赖被测软件内部控件 API。因此它可以覆盖老旧 Win32、WPF、混合技术栈或缺少自动化接口的软件，但也意味着回放稳定性依赖窗口位置、分辨率、缩放比例和目标软件状态。

## 技术原理

### 1. 输入事件采集

录制阶段使用 `pynput` 监听全局鼠标和键盘事件：

- 鼠标：按下、抬起、移动、滚轮
- 键盘：按下、抬起、可打印字符、组合键
- 停止热键：`F8`

录制器会记录事件时间戳、坐标、按键、鼠标按钮等原始信息。停止录制后，原始事件不会直接作为最终动作使用，而是进入规范化流程。

### 2. 动作规范化

`recorder/normalizer.py` 会把低层事件转换成用户可编辑的动作：

```text
mouse_down + mouse_up            -> click / right_click
短时间、近距离两次左键点击       -> double_click
mouse_down + move + mouse_up     -> drag
scroll                           -> scroll
连续可打印字符                   -> type_text
修饰键 + 普通键                  -> hotkey
两步动作之间的时间间隔           -> wait
```

关键阈值：

- `WAIT_THRESHOLD_SECONDS = 0.3`：超过该间隔会插入 `wait`
- `DOUBLE_CLICK_SECONDS = 0.35`：双击最大间隔
- `DOUBLE_CLICK_DISTANCE = 5`：双击最大坐标偏移
- `DRAG_DISTANCE = 5`：超过该距离识别为拖拽

这样做的目的是让输出结果更像“操作步骤”，而不是一堆难以维护的底层事件。

### 3. 结构化动作模型

动作统一保存为 JSON。当前支持：

```text
click          左键/指定按钮点击
right_click    右键点击
double_click   双击
scroll         滚轮
drag           拖拽
type_text      文本输入
hotkey         快捷键
wait           等待
```

每个动作都有 `type` 和 `enabled` 字段。被禁用的动作仍保留在列表中，便于对流程做分支、跳过和回滚，但回放和导出脚本时会被跳过。

### 4. 回放执行

回放阶段使用 `pyautogui` 执行启用的动作：

- 坐标点击、右键、双击
- 滚轮和拖拽
- 文本输入
- 快捷键
- 等待

`pyautogui.FAILSAFE = True`，鼠标快速移到屏幕左上角可触发 pyautogui 的安全中断。工具自身也提供 `Stop / Cancel` 取消倒计时、停止录制或请求停止当前执行。

### 5. 截图采集

`Replay + Screenshot` 和一键流程会在启用动作执行后采集目标窗口截图。截图优先使用当前前台窗口边界，而不是整屏，以便后续 OCR 聚焦在被测软件界面。

截图文件按步骤编号保存：

```text
screenshot_runs/
└─ screenshots_YYYYMMDD_HHMMSS/
   └─ screenshots/
      ├─ step_001_click.png
      ├─ step_002_type_text.png
      └─ ...
```

### 6. WPF UI dump 与约束分析

`Replay + UI Constraints` 会在指定动作后触发 `Ctrl+Shift+F12`，等待被测 WPF 软件把 UI dump JSON 导出到：

```text
D:/data/ui_dump
```

工具随后复制 dump、保存截图，并生成：

- `manifest.json`：每一步动作、截图、dump、错误信息索引
- `constraints.json`：结构化约束结果
- `constraints.csv`：逐控件宽度风险明细
- `key_summary.csv`：按资源 Key 聚合的风险摘要
- `translation_constraints_review.csv`：可选，把约束结果合并到翻译表维度

约束分析主要判断：

- 当前文本宽度是否接近或超过可用宽度
- `DesiredWidth` 是否超过 `ActualWidth`
- 控件是否被裁剪
- 同一 Key 在不同页面或控件中的最严格风险
- 翻译表中的西语文本是否可能超出控件约束

### 7. LangTool OCR / QA 集成

Desktop Recorder 内置了对 LangTool 的调用封装。它会构造命令，启动：

```text
..\langtool\batch_ocr.py
..\langtool\qa_ocr_report.py
```

并自动设置 PaddleOCR 缓存相关环境变量：

```text
USERPROFILE=<repo>\langtool\.home
PADDLE_PDX_CACHE_HOME=<repo>\langtool\.paddlex-cache
PADDLE_PDX_MODEL_SOURCE=bos
PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True
PYTHONPATH=<repo>\langtool
```

`Replay + OCR + QA` 会把回放、截图、OCR、QA 报告串成一条自动流程。

## 逻辑组成

```text
desktop_recorder/
├─ app.py                         # Tkinter 主界面，组织录制、编辑、回放、OCR/QA 页签
├─ recorder/
│  ├─ recorder.py                 # 全局鼠标/键盘监听，生成原始事件
│  ├─ normalizer.py               # 原始事件 -> 可编辑动作
│  ├─ models.py                   # 动作类型、默认字段、启用/禁用规则
│  ├─ editor_state.py             # 动作复制、移动、字段更新、列表摘要
│  ├─ playback.py                 # pyautogui 动作回放
│  ├─ exporter.py                 # JSON 导出、Python 脚本生成
│  ├─ script_runner.py            # 启动已生成或外部 Python 脚本
│  ├─ ocr_integration.py          # 截图、LangTool OCR/QA 命令与环境变量
│  ├─ replay_ui_dump_capture.py   # 回放过程中采集 dump 和截图
│  └─ diagnostics.py              # 原始事件统计与录制问题提示
├─ ui_constraints/
│  └─ wpf_constraints.py          # WPF dump 采集、约束计算、CSV/JSON 输出
├─ tests/                         # 单元测试
├─ recordings/                    # 默认 JSON 录制文件目录
├─ generated/                     # 默认 Python 回放脚本目录
├─ screenshot_runs/               # 截图运行结果
├─ ui_constraint_runs/            # WPF 约束运行结果
└─ ocr_runs/                      # OCR/QA 一键流程输出
```

## 安装

建议使用虚拟环境：

```powershell
cd desktop_recorder

python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

依赖：

```text
pynput       全局输入监听
pyautogui    自动回放鼠标键盘
Pillow       截图
pytest       测试
```

## 启动

```powershell
cd desktop_recorder
.\.venv\Scripts\python.exe app.py
```

如果被测软件以管理员权限运行，Recorder 通常也需要以管理员权限运行，否则可能出现“鼠标移动有记录，但点击和键盘捕获不到”的情况。

## 基本使用流程

### 流程 A：录制并生成可编辑脚本

1. 启动 `app.py`。
2. 点击 `Start Recording`。
3. 窗口会在短暂延迟后最小化。
4. 在目标软件里执行操作。
5. 按 `F8` 停止录制。
6. 在左侧动作列表检查生成的步骤。
7. 选择某个步骤，在右侧编辑坐标、文本、等待时间或快捷键。
8. 用 `Add`、`Copy`、`Delete`、`Move Up`、`Move Down`、`Enable / Disable` 调整流程。
9. 点击 `Save JSON` 保存结构化动作。
10. 点击 `Generate Python` 生成可人工二次维护的回放脚本。

### 流程 B：加载已有录制并回放

1. 点击 `Load JSON`。
2. 选择 `recordings/` 中的录制文件。
3. 检查动作列表和启用状态。
4. 点击 `Replay Actions`。
5. 工具倒计时后最小化并开始回放。

### 流程 C：回放并采集截图

1. 录制或加载动作 JSON。
2. 点击 `Replay + Screenshot`。
3. 回放过程中对点击、右键、双击、滚轮、拖拽、输入、快捷键等动作采集截图。
4. 截图保存到 `screenshot_runs/`。
5. OCR / QA 页会自动带入截图目录，方便继续调用 LangTool。

### 流程 D：回放并采集 WPF UI 约束

前提：被测 WPF 软件需要支持 `Ctrl+Shift+F12` 导出 UI dump 到 `D:/data/ui_dump`。

1. 录制或加载动作 JSON。
2. 点击 `Replay + UI Constraints`。
3. 可选选择翻译表。
4. 工具在点击、右键、双击后触发 UI dump。
5. 输出约束报告到 `ui_constraint_runs/`。
6. 查看 `key_summary.csv` 或 `translation_constraints_review.csv` 定位高风险资源 Key。

### 流程 E：一键回放 + OCR + QA

1. 录制或加载动作 JSON。
2. 打开 `OCR / QA` 页签。
3. 设置 `LangTool 根目录`，默认是同仓库的 `langtool` 目录；如果你仍使用外部安装，也可以手动改成对应路径。
4. 选择 OCR 语言，例如 `es`、`ch`、`en`、`tr`。
5. 设置 OCR 输出目录、翻译表、可选中文基准 OCR、可选人工审核报告。
6. 点击 `Replay + OCR + QA`。
7. 工具会依次执行：

```text
回放动作
  -> 采集截图
  -> 调用 LangTool 批量 OCR
  -> 调用 LangTool 生成 QA Excel
  -> 在运行日志中输出进度和错误信息
```

## OCR / QA 页签说明

### OCR识别

用于直接调用 LangTool OCR：

- `截图目录`：待识别 `.png` 截图目录
- `OCR输出目录`：保存 `summary.csv`、`details.csv`、`ocr_results.xlsx`
- `识别语言`：`ch`、`es`、`en`、`tr`
- `CPU线程数`：一般 8 到 12
- `FastDet`：推荐开启，适合大量 UI 截图
- `Preprocess`：遇到低对比度、小字或复杂背景时尝试
- `Enable MKL-DNN`：可能加速，也可能触发兼容问题；默认关闭更稳

### QA报告

用于直接调用 LangTool QA：

- `目标语言OCR目录`：LangTool OCR 输出目录
- `目标语言截图目录`：对应截图目录，用于裁剪图和标注图
- `翻译表Excel`：完整软件翻译表
- `中文基准OCR目录`：可选，用中文截图 OCR 辅助确认 Key
- `上次人工审核报告`：可选，导入人工结论和人工指定 Key
- `人工通过规则报告`：可选，自动放行历史确认误报
- `QA输出Excel`：最终报告路径
- `最多裁剪图数量`：控制辅助图片生成数量

## 输出目录

```text
recordings/          JSON 录制文件
generated/           Python 回放脚本
screenshot_runs/     回放截图
ui_constraint_runs/  WPF dump、截图、约束报告
ocr_runs/            一键 OCR/QA 输出
```

## JSON 格式示例

```json
{
  "version": 1,
  "created_at": "2026-07-01T10:00:00+08:00",
  "screen": {
    "width": 1920,
    "height": 1080
  },
  "actions": [
    {
      "type": "click",
      "enabled": true,
      "x": 600,
      "y": 420,
      "button": "left"
    },
    {
      "type": "wait",
      "enabled": true,
      "seconds": 0.8
    },
    {
      "type": "type_text",
      "enabled": true,
      "text": "demo"
    }
  ]
}
```

## 与 LangTool 的协同关系

Desktop Recorder 负责“复现界面状态并取证”，LangTool 负责“识别截图文字并生成 QA 报告”。

推荐组合方式：

```text
Desktop Recorder 录制流程
  -> Desktop Recorder 回放并保存截图
  -> LangTool OCR 识别截图文字
  -> LangTool QA 结合翻译表生成问题报告
  -> 人工审核报告
  -> 修复软件资源、翻译或布局
  -> Desktop Recorder 复跑验证
```

如果同一套流程能分别在中文和目标语言版本中回放，建议：

1. 先在中文版回放截图并跑中文 OCR。
2. 再在目标语言版本回放截图并跑目标语言 OCR。
3. 生成 QA 报告时传入中文基准 OCR 目录。

这样 LangTool 可以用“同一步骤 + 近似坐标 + 中文文本”辅助确认资源 Key，减少短词和动态值造成的误匹配。

## WPF UI dump 对接约定

被测 WPF 软件需要在收到 `Ctrl+Shift+F12` 后导出 JSON 文件到：

```text
D:/data/ui_dump/ui_dump_*.json
```

推荐 dump 字段：

```text
created_at
process
window_title
view_name
controls[]
  id
  parent_id
  control_type
  name / automation_name / text / content
  resource_key_hint / binding_path / automation_id
  bounds.screen_x
  bounds.screen_y
  bounds.width
  bounds.height
  actual_width
  desired_width
  render_width
  text_render_width
  max_available_width
  is_clipped
  desired_exceeds_actual
  spanish_text_width
  x_char_width
```

字段越完整，约束报告越可靠。仅靠 OCR 能发现明显截断和未翻译，但 WPF dump 更适合判断“控件真实宽度是否足够”“DesiredWidth 是否超过 ActualWidth”“文本是否被 Clip”这类几何问题。

## 注意事项

- 这是屏幕坐标级工具，不是 Selenium 或 UIAutomation 控件级工具。
- 回放前请确保目标窗口位置、分辨率、缩放比例、语言版本和初始页面状态一致。
- 录制时尽量避免多余鼠标移动和不稳定等待；录制后用 `wait` 动作显式表达加载等待。
- 对老旧或高度定制的软件，录制后通常需要手动清洗动作列表。
- `F8` 是停止录制保留热键，不会写入输出 JSON。
- 被禁用步骤会保存，但回放和脚本导出会跳过。
- 生成的 Python 脚本适合作为自动化起点，仍建议人工检查和微调。

## 录制问题排查

### raw 数量完全不增加

通常是权限不一致。请用和目标软件相同的权限启动 Recorder。目标软件如果是管理员权限，Recorder 也需要管理员权限。

### 只有 mouse move 增加

说明监听器能看到鼠标移动，但看不到有效点击或键盘输入。请检查：

- 是否以管理员权限运行目标软件
- 是否在远程桌面或安全桌面中操作
- 是否有安全软件拦截全局钩子

### raw 输入有记录，但动作列表为空

先在记事本里做一次简单点击和输入测试。如果记事本正常、目标软件异常，多半是目标软件权限、输入隔离或特殊控件导致。

### 回放点击错位置

检查：

- Windows 缩放比例是否变化
- 显示器排列是否变化
- 目标窗口是否移动
- 软件是否进入了不同页面状态
- 上一步是否需要增加 `wait`

### OCR 或 QA 失败

在 `OCR / QA` 页查看运行日志。常见原因：

- `langtool\.venv\Scripts\python.exe` 不存在
- LangTool 依赖未安装
- PaddleOCR 首次下载模型失败
- 开启 `Enable MKL-DNN` 后触发 oneDNN 兼容问题
- 翻译表路径、截图目录或 OCR 输出目录选择错误

## 运行测试

```powershell
cd desktop_recorder
.\.venv\Scripts\python.exe -m pytest -q
```

测试覆盖方向包括：

- 原始事件规范化
- 动作模型和编辑逻辑
- JSON 导出和 Python 脚本生成
- 回放行为
- LangTool 命令构造
- WPF UI 约束分析

## 推荐实践

- 先录短流程，确认回放稳定，再扩展成长流程。
- 操作完成后留出明确等待，避免 UI 未加载完成就截图或点击下一步。
- 用 JSON 作为主资产保存，Python 脚本作为可读可改的执行副本。
- 多语言 QA 时尽量保证中文和目标语言使用同一套动作，减少截图步骤差异。
- 对已经确认的误报，在 LangTool QA 报告中填写人工结论，后续用人工通过规则自动过滤。
- 对稳定产品流程，可以长期维护一套 JSON，用它做回归截图和多语言 UI 检查。
