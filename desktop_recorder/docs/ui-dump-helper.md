# UI Dump 辅助代码接入说明

本文档说明如何在目标 WPF 应用中加入一段 UI Dump 辅助代码，让 Desktop Recorder 在回放过程中能够采集界面结构、截图，并生成 UI 约束报告。

## 用途

Desktop Recorder 会回放已录制的鼠标和键盘动作。回放过程中，它可以发送 `Ctrl+Shift+F12`，随后截图、等待目标 WPF 应用导出 UI dump JSON 文件，再基于这些数据生成 UI 约束报告。

Recorder 本身不会直接读取目标应用内部的 WPF 可视树。目标应用需要提供一段调试辅助代码，用来完成以下事情：

1. 监听 `Ctrl+Shift+F12`。
2. 遍历当前 WPF 可视树。
3. 序列化可见控件、文本、绑定、布局尺寸和屏幕坐标。
4. 将 JSON 文件写入 `D:/data/ui_dump`。

## 输出约定

辅助代码应将 dump 文件写入：

```text
D:/data/ui_dump
```

文件名必须匹配：

```text
ui_dump_*.json
```

推荐命名示例：

```text
D:/data/ui_dump/ui_dump_20260702_103000_123.json
```

Desktop Recorder 在发送 `Ctrl+Shift+F12` 后，会监听该目录中新建或更新的 `ui_dump_*.json` 文件。

## JSON 大致格式

推荐导出的 JSON 结构如下：

```json
{
  "schema_version": "1.0",
  "created_at": "2026-07-02T10:30:00+08:00",
  "process": "MainFrame.exe",
  "window_title": "Settings",
  "view_name": "SettingFrame.SettingFrameView",
  "dpi": 1.25,
  "controls": [
    {
      "id": 1,
      "parent_id": null,
      "control_type": "Button",
      "name": "SaveButton",
      "automation_id": "SaveButton",
      "automation_name": "Save",
      "text": "Save",
      "content": "Save",
      "resource_key_hint": "Common.Save",
      "key_source": "DynamicResource",
      "binding_path": "SaveText",
      "binding_status": "Active",
      "bounds": {
        "screen_x": 520,
        "screen_y": 240,
        "width": 96,
        "height": 32
      },
      "actual_width": 96,
      "actual_height": 32,
      "desired_width": 110,
      "desired_height": 32,
      "render_width": 96,
      "render_height": 32,
      "text_render_width": 42.5,
      "text_render_height": 18,
      "actual_text_available_width": 96,
      "current_text_width": 42.5,
      "spanish_text": "Guardar",
      "spanish_text_width": 58.2,
      "x_char_width": 8.5,
      "constraint_x_count": 11,
      "current_text_x_count": 5,
      "spanish_x_count": 7,
      "remaining_x_count": 4,
      "font_family": "Microsoft YaHei UI",
      "font_size": 12,
      "is_visible": true,
      "visibility": "Visible",
      "is_enabled": true,
      "is_clipped": false,
      "has_clip": false,
      "parent_clip_to_bounds": false,
      "desired_exceeds_actual": true
    }
  ]
}
```

## 关键字段说明

Recorder 可以容忍部分字段缺失，但以下字段对约束分析最有用：

| 字段 | 说明 |
| --- | --- |
| `schema_version` | dump 格式版本，建议使用 `1.0`。 |
| `created_at` | dump 创建时间，建议使用 ISO-8601 格式。 |
| `process` | 目标进程名。 |
| `window_title` | 当前顶层窗口标题。 |
| `view_name` | 当前视图、页面或根内容类型。 |
| `dpi` | DPI 缩放比例，通常来自 `VisualTreeHelper.GetDpi(window).DpiScaleX`。 |
| `controls` | 控件扁平列表。 |
| `id` | 当前 dump 文件内唯一的控件编号。 |
| `parent_id` | 父控件编号，根节点可以为 `null`。 |
| `control_type` | WPF 控件类型名，例如 `Button`、`TextBlock`、`TextBox`。 |
| `text` | 文本控件的用户可见文本。 |
| `content` | 内容控件的用户可见内容。 |
| `resource_key_hint` | 本地化资源 key，如果能拿到，优先导出。 |
| `key_source` | key 来源，例如 `DynamicResource`、`Name`、`Uid`、`Binding`、`resource_key_hint`。 |
| `binding_path` | 文本或内容的绑定路径。 |
| `binding_status` | 绑定状态，正常情况下通常是 `Active`。 |
| `bounds` | 屏幕坐标和控件实际布局尺寸。 |
| `actual_width`, `actual_height` | `FrameworkElement` 的实际宽高。 |
| `desired_width`, `desired_height` | `FrameworkElement` 的期望宽高。 |
| `text_render_width`, `text_render_height` | 当前文本渲染后的宽高。 |
| `actual_text_available_width` | 文本实际可用宽度；如果有 padding、图标、边框，需要扣除这些占用空间。 |
| `max_available_width` | 约束分析使用的最大可用宽度。未提供时，Recorder 会依次尝试 `text_available_width`、`actual_text_available_width`、`layout_constraint_width`、`bounds.width`、`actual_width`、`render_width`、`desired_width`。 |
| `current_text_width` | 当前显示文本宽度。未提供时，Recorder 会使用 `text_render_width` 或 `render_width`。 |
| `spanish_text` | 根据资源 key 解析到的西语文本，便于人工核对。 |
| `spanish_text_width` | 西语文本渲染宽度，用于判断翻译后是否会溢出。 |
| `x_char_width` | 一个标准 `X` 字符的渲染宽度，用于把像素宽度折算成 X 数。 |
| `constraint_x_count` | 控件可容纳的约束 X 数。可以由 WPF 端直接导出，也可以由 Recorder 通过 `max_available_width / x_char_width` 向下取整计算。 |
| `current_text_x_count` | 当前文本折算 X 数。可以由 WPF 端直接导出，也可以由 Recorder 通过 `current_text_width / x_char_width` 向上取整计算。 |
| `spanish_x_count` | 西语文本折算 X 数。可以由 WPF 端直接导出，也可以由 Recorder 通过 `spanish_text_width / x_char_width` 向上取整计算。 |
| `remaining_x_count` | 翻译后剩余可用 X 数。可以由 WPF 端直接导出，也可以由 Recorder 通过 `(max_available_width - spanish_text_width) / x_char_width` 计算。 |
| `font_family`, `font_size` | 字体和字号。用于解释文本测量差异，建议导出。 |
| `is_visible` | 控件是否可见。 |
| `is_clipped` | 控件是否被裁剪。 |
| `desired_exceeds_actual` | 期望尺寸是否超过实际尺寸。 |
| `parent_name` | 父控件名称，便于定位问题控件。 |

## X 数字段说明

`current_text_x_count`、`constraint_x_count`、`remaining_x_count` 这类字段是为了让翻译长度评估更直观。它们把像素宽度换算成“约等于多少个 X 字符”的数量。

这些字段可以由 WPF 端直接导出，也可以让 Desktop Recorder 后处理计算。当前代码逻辑是：如果 dump 中已经有这些字段，则优先使用 dump 中的值；如果没有，则根据宽度字段和 `x_char_width` 自动计算。

推荐计算关系如下：

| 字段 | 推荐计算方式 | 取整策略 |
| --- | --- | --- |
| `constraint_x_count` | `max_available_width / x_char_width` | 向下取整，表示最多可容纳多少个 X。 |
| `current_text_x_count` | `current_text_width / x_char_width` | 向上取整，避免低估当前文本占用。 |
| `spanish_x_count` | `spanish_text_width / x_char_width` | 向上取整，避免低估翻译文本占用。 |
| `remaining_x_count` | `(max_available_width - spanish_text_width) / x_char_width` | 正数向下取整，负数向 0 取整，小于约 `0.05` 视为 0。 |

如果 WPF 端无法直接拿到 `max_available_width`，可以先导出更底层的宽度字段。Recorder 会按下面优先级选取最大可用宽度：

```text
max_available_width
text_available_width
actual_text_available_width
layout_constraint_width
bounds.width
actual_width
render_width
desired_width
```

其中 `actual_text_available_width` 比 `bounds.width` 更准确，因为它可以扣除按钮图标、左右 padding、边框、额外装饰元素等非文本区域。

## 最小可用控件格式

如果一开始不想实现完整字段，可以先导出下面这种最小可用结构：

```json
{
  "id": 1,
  "parent_id": null,
  "control_type": "TextBlock",
  "text": "Export",
  "resource_key_hint": "Export",
  "binding_path": "ExportText",
  "bounds": {
    "screen_x": 100,
    "screen_y": 200,
    "width": 120,
    "height": 24
  },
  "actual_width": 120,
  "actual_height": 24,
  "desired_width": 140,
  "desired_height": 24,
  "actual_text_available_width": 120,
  "text_render_width": 132,
  "text_render_height": 18,
  "spanish_text_width": 150,
  "x_char_width": 10,
  "is_visible": true,
  "is_clipped": false,
  "desired_exceeds_actual": true
}
```

有这些数据后，Desktop Recorder 已经可以做文本溢出和本地化宽度风险分析。

## WPF 辅助代码骨架

下面代码展示的是辅助代码的大致形态。实际项目中需要根据目标应用的框架、本地化系统和自定义控件库做适配。

```csharp
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Text.Json;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Data;
using System.Windows.Input;
using System.Windows.Media;

public static class UiDumpHelper
{
    private static int _nextId;

    public static void Attach(Window window)
    {
        window.InputBindings.Add(new KeyBinding(
            new DumpUiCommand(window),
            new KeyGesture(Key.F12, ModifierKeys.Control | ModifierKeys.Shift)));
    }

    public static void Dump(Window window)
    {
        _nextId = 1;

        var dump = new
        {
            schema_version = "1.0",
            created_at = DateTimeOffset.Now.ToString("o"),
            process = Process.GetCurrentProcess().ProcessName + ".exe",
            window_title = window.Title,
            view_name = window.Content?.GetType().FullName,
            dpi = VisualTreeHelper.GetDpi(window).DpiScaleX,
            controls = Walk(window, null)
        };

        Directory.CreateDirectory(@"D:\data\ui_dump");

        var path = Path.Combine(
            @"D:\data\ui_dump",
            $"ui_dump_{DateTime.Now:yyyyMMdd_HHmmss_fff}.json");

        var json = JsonSerializer.Serialize(dump, new JsonSerializerOptions
        {
            WriteIndented = true
        });

        File.WriteAllText(path, json);
    }

    private static List<object> Walk(DependencyObject root, int? parentId)
    {
        var result = new List<object>();
        var currentParentId = parentId;

        if (root is FrameworkElement fe)
        {
            var id = _nextId++;
            result.Add(ToRecord(fe, id, parentId));
            currentParentId = id;
        }

        var count = VisualTreeHelper.GetChildrenCount(root);
        for (var i = 0; i < count; i++)
        {
            result.AddRange(Walk(VisualTreeHelper.GetChild(root, i), currentParentId));
        }

        return result;
    }

    private static object ToRecord(FrameworkElement fe, int id, int? parentId)
    {
        var text = GetText(fe);
        var binding = GetBindingInfo(fe);

        return new
        {
            id,
            parent_id = parentId,
            control_type = fe.GetType().Name,
            name = fe.Name,
            automation_id = AutomationProperties.GetAutomationId(fe),
            automation_name = AutomationProperties.GetName(fe),
            text,
            content = GetContent(fe),
            resource_key_hint = GetResourceKeyHint(fe),
            binding_path = binding.path,
            binding_status = binding.status,
            bounds = GetScreenBounds(fe),
            actual_width = fe.ActualWidth,
            actual_height = fe.ActualHeight,
            desired_width = fe.DesiredSize.Width,
            desired_height = fe.DesiredSize.Height,
            render_width = fe.RenderSize.Width,
            render_height = fe.RenderSize.Height,
            text_render_width = MeasureTextWidth(fe, text),
            text_render_height = MeasureTextHeight(fe, text),
            is_visible = fe.IsVisible,
            visibility = fe.Visibility.ToString(),
            is_enabled = fe.IsEnabled,
            is_clipped = false,
            has_clip = fe.Clip != null,
            parent_clip_to_bounds = false,
            desired_exceeds_actual =
                fe.DesiredSize.Width > fe.ActualWidth ||
                fe.DesiredSize.Height > fe.ActualHeight
        };
    }

    private static object GetScreenBounds(FrameworkElement fe)
    {
        var topLeft = fe.PointToScreen(new Point(0, 0));

        return new
        {
            screen_x = topLeft.X,
            screen_y = topLeft.Y,
            width = fe.ActualWidth,
            height = fe.ActualHeight
        };
    }

    private static string? GetText(FrameworkElement fe)
    {
        return fe switch
        {
            TextBlock tb => tb.Text,
            TextBox tb => tb.Text,
            ContentControl cc => cc.Content?.ToString(),
            _ => null
        };
    }

    private static string? GetContent(FrameworkElement fe)
    {
        return fe is ContentControl cc ? cc.Content?.ToString() : null;
    }

    private static string? GetResourceKeyHint(FrameworkElement fe)
    {
        return fe.Tag as string;
    }

    private static (string? path, string? status) GetBindingInfo(FrameworkElement fe)
    {
        DependencyProperty? property = fe switch
        {
            TextBlock => TextBlock.TextProperty,
            TextBox => TextBox.TextProperty,
            ContentControl => ContentControl.ContentProperty,
            _ => null
        };

        if (property == null)
        {
            return (null, null);
        }

        var expression = BindingOperations.GetBindingExpression(fe, property);
        return (
            expression?.ParentBinding?.Path?.Path,
            expression?.Status.ToString()
        );
    }

    private static double? MeasureTextWidth(FrameworkElement fe, string? text)
    {
        if (string.IsNullOrEmpty(text))
        {
            return null;
        }

        var formatted = CreateFormattedText(fe, text);
        return formatted.WidthIncludingTrailingWhitespace;
    }

    private static double? MeasureTextHeight(FrameworkElement fe, string? text)
    {
        if (string.IsNullOrEmpty(text))
        {
            return null;
        }

        var formatted = CreateFormattedText(fe, text);
        return formatted.Height;
    }

    private static FormattedText CreateFormattedText(FrameworkElement fe, string text)
    {
        return new FormattedText(
            text,
            CultureInfo.CurrentUICulture,
            FlowDirection.LeftToRight,
            new Typeface(fe.FontFamily, fe.FontStyle, fe.FontWeight, fe.FontStretch),
            fe.FontSize,
            Brushes.Black,
            VisualTreeHelper.GetDpi(fe).PixelsPerDip);
    }

    private sealed class DumpUiCommand : ICommand
    {
        private readonly Window _window;

        public DumpUiCommand(Window window)
        {
            _window = window;
        }

        public bool CanExecute(object? parameter) => true;

        public void Execute(object? parameter)
        {
            Dump(_window);
        }

        public event EventHandler? CanExecuteChanged;
    }
}
```

在主窗口初始化时接入：

```csharp
public MainWindow()
{
    InitializeComponent();
    UiDumpHelper.Attach(this);
}
```

## 资源 Key 获取策略

`resource_key_hint` 对本地化约束报告非常重要。推荐按下面优先级获取：

1. 如果应用已有本地化附加属性，优先导出该属性。
2. 如果应用把资源 key 存在 `Tag` 中，可以导出 `Tag`。
3. 如果没有显式资源 key，则回退到 `binding_path`。
4. 如果资源 key 和 binding 都没有，再把可见文本作为诊断信息导出。

Desktop Recorder 会优先使用 `resource_key_hint`，其次使用 `binding_path`。

## 验证步骤

接入辅助代码后，可以按下面步骤验证：

1. 启动目标 WPF 应用。
2. 聚焦目标窗口。
3. 按 `Ctrl+Shift+F12`。
4. 确认 `D:/data/ui_dump` 下出现 JSON 文件。
5. 确认文件名以 `ui_dump_` 开头，并以 `.json` 结尾。
6. 打开 JSON，确认 `controls` 不为空。
7. 确认若干可见控件包含 `bounds.width`、`bounds.height`，以及 `text`、`content`、`resource_key_hint` 或 `binding_path`。
8. 在 Desktop Recorder 中运行 `Replay + Dump + Screenshot` 或 `Replay + UI Constraints`。

## 常见问题

### 没有生成 dump 文件

检查目标应用窗口是否处于焦点状态，热键是否注册在当前活动窗口上。同时确认进程有权限创建 `D:/data/ui_dump`。

### 已生成 dump，但 Desktop Recorder 超时

确认文件名是否匹配 `ui_dump_*.json`。Desktop Recorder 只监听这个命名模式的文件。

### 约束报告记录很少或为空

确认控件里有本地化 key 或绑定路径。面向本地化的报告通常依赖 `resource_key_hint` 或 `binding_path` 来合并数据。

### 文本溢出没有被检测出来

确认带文本的控件至少包含：

- `bounds.width`
- `bounds.height`
- `text_render_width`
- `text_render_height`
- `is_clipped`
- `desired_exceeds_actual`

### 屏幕坐标不正确

建议使用 `PointToScreen(new Point(0, 0))` 获取屏幕坐标。不要把相对父容器的坐标直接写入 `screen_x`、`screen_y`。

## 注意事项

- 如果 dump 可能包含敏感文本，建议只在内部版本或调试开关开启时启用该功能。
- 导出的 JSON 可能包含界面上的患者、客户、项目等用户可见数据。
- 编码建议使用 UTF-8。Desktop Recorder 也支持 UTF-8 with BOM。
- 对于较大的 dump，建议先写临时文件，写完后再移动为最终的 `ui_dump_*.json` 文件名，避免 Recorder 读取到尚未写完的文件。
