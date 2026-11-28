# KeyLens 键镜

一款 Windows 桌面端键鼠操作录制 / 回放工具，核心能力对标按键精灵，并增加两项差异化能力：

- **录制时自动识别点击处的 UI 元素及周围控件**：保存候选控件截图，微调界面可选择具体点击哪个图标；不选择则按原始坐标执行。目标无法识别时，可自行框选屏幕区域添加“截图目标”，回放时用 OpenCV 模板匹配定位。
- **截图识字快捷键 F7**：平时按 F7 打开独立 OCR 工具；录制中按 F7 会框选区域、识别文字、写入剪贴板，并**自动插入 OCR 步骤**，无需单独插入。

![KeyLens 主界面](docs/ui-main.png)

## 1. 技术方案简述

采用 **Python 3.11+ / PySide6**。用 `ctypes` 直接封装 Win32 低级键鼠钩子与 `SendInput`，零第三方输入依赖；`comtypes` 调用原生 `IUIAutomation::ElementFromPoint` 并向上/同级遍历候选控件；OCR 通过 **Windows.Media.Ocr 的 PowerShell 桥**实现完全离线、零下载识别，另可选 RapidOCR；截图目标用 **OpenCV 模板匹配**；Pillow 截图、Win32 剪贴板写入。代码按 `models / recorder / uia / player / ocr / ui` 分层，OCR 核心不依赖 Qt。

选择 Python + PySide6 而不是 C# + WPF 的原因：UIA、全局钩子、截图、剪贴板、脚本化测试均可在 Python 中直接完成；PySide6 的 Qt 控件足以实现时间线表格、遮罩框选和托盘级桌面 UI；后续接入 RapidOCR/PaddleOCR 也更直接。

## 2. 项目结构

```text
keylens/
├─ main.py                     # 源码启动入口，也可 python -m keylens
├─ run.bat                     # 自动创建 .venv、安装依赖并启动
├─ requirements.txt
├─ requirements-rapidocr.txt   # 可选 RapidOCR 后端
├─ requirements-dev.txt
├─ assets/
│  └─ keylens.svg              # 应用/窗口图标
├─ tools/
│  └─ windows_ocr.ps1          # Windows.Media.Ocr 桥（PowerShell 5.1）
├─ keylens/
│  ├─ app.py                   # QApplication、DPI、日志、主题
│  ├─ __main__.py              # python -m keylens
│  ├─ models.py                # Macro / MacroStep / UIA 快照 / OCR 参数
│  ├─ config.py                # 用户配置与 %APPDATA% 路径
│  ├─ storage.py               # 宏 JSON 原子读写
│  ├─ win32.py                 # DPI、SendInput、鼠标键盘、截图辅助、剪贴板
│  ├─ recorder.py              # WH_KEYBOARD_LL / WH_MOUSE_LL 录制 + 异步 UIA
│  ├─ uia.py                   # IUIAutomation 封装、FromPoint、候选/重查找
│  ├─ candidates.py            # 点击附近截图裁剪、候选目标编码
│  ├─ image_match.py           # OpenCV 截图目标匹配
│  ├─ player.py                # 回放、循环、暂停、中止、元素/截图点击、OCR
│  ├─ hotkeys.py               # RegisterHotKey + 冲突时的轮询兜底
│  ├─ timing.py                # 1ms 定时器 + 最后一小段自旋
│  ├─ ocr/                     # ★ 独立 OCR 核心，不依赖 Qt
│  │  ├─ capture.py            # 全屏/显示器/固定矩形/剪贴板取图、预处理
│  │  ├─ engine.py             # Windows OCR / RapidOCR 适配器
│  │  ├─ service.py            # 统一 OcrService、语言、历史、剪贴板
│  │  └─ types.py              # OCRResult / OCRLine / OCRWord
│  └─ ui/
│     ├─ main_window.py        # 主窗口与状态机
│     ├─ macro_table.py        # 步骤表格模型、委托
│     ├─ detail_panel.py       # 右侧步骤详情 / 定位方式 / OCR 参数
│     ├─ candidate_strip.py    # 步骤表格下方的点击目标候选缩略图栏
│     ├─ ocr_dialog.py         # 独立“截图识字”窗口
│     ├─ ocr_step_dialog.py    # 插入/编辑 OCR 步骤
│     ├─ ocr_task.py           # 录制中的后台 OCR 任务
│     ├─ region_selector.py    # 多显示器、高 DPI 框选遮罩
│     ├─ key_capture.py        # 键盘步骤改键
│     ├─ settings_dialog.py    # 热键、录制/回放、OCR、匹配阈值设置
│     ├─ status_pill.py        # 录制/回放悬浮状态（不进入截图）
│     ├─ theme.py              # 深色 QSS
│     └─ utils.py              # 图标、PIL/Qt 图像转换等
├─ tests/
│  ├─ test_models.py
│  ├─ test_player.py
│  ├─ test_image_match.py
│  ├─ test_recorder.py
│  ├─ test_ocr.py
│  ├─ test_hotkeys.py
│  ├─ test_uia_reliability.py
│  ├─ target_window.py         # 手动候选/UIA 测试目标窗口
│  └─ fixtures/sample_ocr.png
├─ scripts/
│  └─ e2e_uia_click.py          # 真实桌面录制→UIA→回放冒烟
└─ docs/
   ├─ ui-main.png
   └─ ui-ocr.png
```

### 模块解耦关系

```text
              ┌─────────────────────┐
              │  ui / main_window   │
              └───────┬─────────────┘
                      │ 只负责调用和展示
     ┌────────────────┼──────────────────┐
     ▼                ▼                  ▼
 Recorder          Player             OcrService
 (纯 Python)      (纯 Python)        (纯 Python，无 Qt)
     │                │                  │
     ▼                ▼                  ▼
 Win32 钩子       SendInput/UIA       PIL 截图 + OCR 引擎
                                          │
                              ┌───────────┴───────────┐
                              ▼                       ▼
                     Windows.Media.Ocr          RapidOCR(可选)
```

- `keylens.ocr` 不导入任何 `PySide6` 模块，因此可以在命令行、测试或其他应用中直接 `OcrService(...).recognize_image(...)`。
- `RegionSelector` 是 Qt 交互层，但它只负责把屏幕框选结果转换为**物理像素 Rect**，随后交给 OCR 核心截图。
- 独立使用“截图识字”窗口不会进入录制；但在**录制中按 F7**（可改键）会被显式记录为一个 OCR 步骤，因为这是用户的宏操作。手动插入按钮仍保留，用于补充或调整。

## 3. 核心代码位置与关键实现

> 下面是核心文件与关键代码片段。完整可运行实现均已在仓库中。

### 3.1 录制模块：[recorder.py](keylens/keylens/recorder.py#L100)

- 独立线程安装 `WH_KEYBOARD_LL` / `WH_MOUSE_LL`，跑 `GetMessage` 消息循环。
- **鼠标按键只在按下时记录一次**，回放时合成 down/up；键盘保留按下和抬起，保证 `Ctrl+C` 等组合键顺序正确。
- 每个事件带 `timestamp_ms`（相对录制开始）与 `delay_ms`（相对上一步，首步为 0）。
- 默认忽略注入事件（避免把回放录进去）、忽略本程序窗口、忽略全局热键按键、忽略按住产生的键盘 auto-repeat。
- UIA 调用在**独立线程**执行：低级钩子回调不能阻塞，否则 Windows 可能静默移除钩子。

```python
# keylens/recorder.py（节选）
self._kb_hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, kb_proc, module, 0)
self._mouse_hook = user32.SetWindowsHookExW(WH_MOUSE_LL, mouse_proc, module, 0)

# 点击只记录一次；先抓点击附近截图，再异步做 UIA/裁剪
step = self._make_step(StepType.CLICK)
step.x, step.y = x, y
step.button = button
self._append(step)
snapshot = capture_click_snapshot(x, y)
self._enrich_queue.put((step, x, y, snapshot))
```

录制点击时默认保持 `target_mode=COORDINATE`。UIA 候选只用于展示，**用户不选就按坐标执行**，避免自动元素定位误点。

### 3.2 UI 元素与候选截图：[uia.py](keylens/keylens/uia.py#L249)、[candidates.py](keylens/keylens/candidates.py)

- 使用 `comtypes.client.GetModule("UIAutomationCore.dll")` 加载原生 UIA 类型库。
- `ElementFromPoint(POINT)` 得到最深层元素后，**向上遍历最多 10 层**，优先选择 Button/Edit/ComboBox 等可操作控件。
- 候选识别还会向上查看最多 4 层父级，枚举同级控件（如工具栏上的多个按钮），按离点击点距离排序，返回最多 8 个候选。
- 每个候选保存：UIA 快照、缩略图 PNG（base64）、矩形、来源（`uia` / `manual`）。
- 回放查找：先按 `AutomationId + ControlType` 找，找不到再按 `Name + ControlType`；多个匹配按“离录制矩形中心最近”排序。
- 对 Pane/Document/Window 等大容器，不默认切换为元素点击，避免把点击发到窗口中心。

```python
# keylens/uia.py（节选）
chain = automation.ancestry(element, limit=10)
chosen = self._choose_element(automation, chain)
info = automation.describe(chosen)
info.window_title = automation.window_title_for(chain)

# 同级候选（工具栏/图标组）
for parent in chain[1:5]:
    children = parent.FindAll(TreeScope_Children, true_condition)
    # 过滤掉大容器、离点击点太远的控件，裁剪图标缩略图
```

用户也可以在步骤下方的候选栏点“截图添加目标”，自行框选任意区域；该截图会成为回放时的模板。


### 3.3 回放模块：[player.py](keylens/keylens/player.py#L106)

- 三种循环：指定次数、无限循环、持续时长。
- 支持暂停/继续/中止；中止在等待过程中最多约 10ms 响应。
- **按“上一步实际执行时间 + 本步 delay_ms”排程**，而不是维护一个会漂移的累计时间轴。这样某一步慢了几十毫秒，下一步仍保持录制的间隔。
- 使用 `timeBeginPeriod(1)`，等待时每 10ms 醒一次检查暂停/中止，最后约 2ms 自旋，保证毫秒级精度。
- 元素点击步骤在计时开始前/当前步骤等待前解析，尽量把 UIA 查找耗时隐藏在间隔中。
- 元素定位失败且该候选有截图时，会再尝试一次模板匹配；仍失败才按“回退坐标/跳过/中止”策略。
- OCR 步骤调用同一个 `OcrService`，识别后按配置写剪贴板并写日志。

```python
# keylens/player.py（节选）
target_ns = previous_action_ns + max(0, step.delay_ms) * 1_000_000
if not self._wait_until(target_ns):
    report.stopped_reason = "手动中止"
    return
action_started = time.perf_counter_ns()
...
previous_action_ns = action_started
```

元素找不到时支持“回退坐标 / 跳过步骤 / 中止回放”三种策略。

### 3.4 截图目标匹配：[image_match.py](keylens/keylens/image_match.py)

- 用户在候选栏选择“截图目标”后，回放时对当前全屏截图做 OpenCV `matchTemplate`。
- 先按 1.0 倍匹配，未达阈值再尝试 0.9/1.1 倍，兼容轻微 DPI/缩放变化。
- 使用 `TM_CCOEFF_NORMED`；纯色小图标改用 `TM_SQDIFF_NORMED`，避免归一化相关对平坦模板不稳定。
- 匹配成功点击矩形中心 + 用户设定的元素偏移；失败按“回退坐标/跳过/中止”处理。
- 阈值可在设置中调整（默认 0.82）：越高越严格，误点越少但越容易找不到。

```python
# keylens/player.py（节选）
match = locate_on_screen(
    base64.b64decode(candidate.image_png),
    threshold=self._options.image_match_threshold,
)
if match is not None:
    return match.center[0] + step.offset_x, match.center[1] + step.offset_y
```


### 3.5 独立 OCR 模块与 F7 录制：[ocr/service.py](keylens/keylens/ocr/service.py#L105)

- 核心 `OcrService` 不依赖 Qt，可单独调用。
- 默认使用 **Windows.Media.Ocr**：完全离线、无需下载模型；本机已安装中文 OCR 语言包即可。
- 可选 `RapidOCR`：安装 `rapidocr_onnxruntime` 后，自动模式优先使用。
- 取图：`capture_fullscreen / capture_monitor / capture_region / grab_clipboard_image`（Pillow）。
- 识别结果自动清理 Windows OCR 在汉字之间插入的空格，例如 `你 好 ， 世 界` → `你好，世界`。
- 结果写入剪贴板使用 Win32 `CF_UNICODETEXT`，不依赖 Qt 剪贴板，因此回放线程也能安全调用。
- 历史记录保存在 `%APPDATA%\KeyLens\ocr_history.json`，最多 100 条，可在工具内关闭或清空。

**F7 热键行为**：

- 空闲时按 F7：打开独立“截图识字”窗口。
- 录制中按 F7：临时隐藏主窗口和状态浮层 → 框选区域 → 截图 → 在录制时间轴中自动插入 OCR 步骤 → 后台识别 → 写入剪贴板/日志。框选耗时不会计入宏间隔（录制时钟会暂停再恢复）。
- OCR 步骤保存的是区域、语言、剪贴板/日志开关；回放到该步骤时重新截图识别，而不是复用录制时的旧文字。
- 可在设置中把 F7 改成其他单键；建议保持单键，这样录制时不会额外把 Ctrl/Alt 等修饰键录进宏。

```python
# keylens/ocr/engine.py（节选）
command = [
    "powershell.exe", "-NoProfile", "-NonInteractive",
    "-ExecutionPolicy", "Bypass", "-File", str(bridge_path),
    "-ImagePath", str(image_path), "-Language", language,
    "-OutputPath", str(output_path),
]
subprocess.run(command, capture_output=True, timeout=40,
               creationflags=subprocess.CREATE_NO_WINDOW)
```

`tools/windows_ocr.ps1` 通过 Windows Runtime 的 `OcrEngine` + `BitmapDecoder` 完成识别，以 JSON 返回文本、行/词和边界框；文件使用 UTF-8 写入，避免控制台 GBK 乱码。

### 3.6 框选截图与高 DPI：[region_selector.py](keylens/keylens/ui/region_selector.py#L165)

- 每个 `QScreen` 创建一个半透明遮罩窗口，使用 `QScreen.grabWindow(0)` 作为背景。
- 屏幕坐标统一使用 **物理像素**：进程启动时调用 `SetProcessDpiAwarenessContext(PER_MONITOR_AWARE_V2)`；框选时把 Qt 逻辑坐标乘以该屏幕的 `devicePixelRatio`，再加上 Win32 显示器物理原点。
- 结果 `Rect` 可直接传给 Pillow `ImageGrab.grab(bbox=...)`，避免“截到缩放后的错误区域”。

```python
physical = Rect(
    monitor.x + round(selection.x() * dpr),
    monitor.y + round(selection.y() * dpr),
    round(selection.width() * dpr),
    round(selection.height() * dpr),
)
```

### 3.7 全局热键：[hotkeys.py](keylens/keylens/hotkeys.py)

- 默认：`F8` 录制/停止、`F9` 开始/暂停、`F10` 暂停/继续、`F7` 截图识字、`F12` 中止，均可在设置中修改。
- 优先 `RegisterHotKey`；若组合键被其他程序占用，会自动启动 `GetAsyncKeyState` **轮询兜底**（8ms 周期），保证紧急中止仍然可用。
- 录制器会把配置的热键从录制事件中排除，避免把 F12 本身录进宏。

## 4. 微调界面

### 布局

```text
┌ 标题栏：KeyLens 键镜 · 截图识字 · 设置 · 使用说明 ─────────────────────┐
├ 文件栏：新建 打开 保存 另存为 │ 宏名称 │ 文件状态 │ F8/F9/F10/F7/F12 ───┤
├ 操作栏：● 录制  ▶ 回放  ⏸ 暂停  ■ 中止 │ 循环模式/次数/时长 │ 状态 ────┤
├──────────────────────────────────────────────┬─────────────────────────┤
│ 操作步骤表格                                 │ 步骤详情                 │
│ # │启用│操作│间隔ms│X│Y│定位│详情│UI元素     │ 通用：启用/间隔/备注      │
│ 1 │ ☑ │点击│ 0    │…│…│截图目标│左键│缩略图   │ 鼠标：坐标/按键/定位/偏移 │
│ 2 │ ☑ │按下│120   │—│—│—│Ctrl              │ 键盘：按键/捕获按键       │
│ 6 │ ☑ │OCR │300   │—│—│OCR│全部屏幕…        │ OCR：区域/语言/输出       │
│                                              │ UIA：名称/类型/AutoId/…  │
│ 点击目标候选  [缩略图] [缩略图] [缩略图]      │ [重新识别 UI 元素]       │
│ [使用坐标] [重新识别] [＋ 截图添加目标]       │                         │
│ [删除] [复制] [↑] [↓]                        │                         │
├──────────────────────────────────────────────┴─────────────────────────┤
│ 运行日志：UIA 识别结果 / OCR 文本 / 回放延迟 / 错误                    │
└────────────────────────────────────────────────────────────────────────┘
```

### 可编辑字段

| 字段 | 控件 | 说明 |
|---|---|---|
| 启用 | 表格复选框 | 关闭的步骤不参与回放 |
| 操作类型 | 下拉 | 点击 / 滚轮 / 移动 / 键盘按下/抬起 / 截图识字 |
| 间隔 ms | 数字框 | 与上一步的等待时间，首步也生效 |
| X / Y | 数字框 | 物理屏幕坐标；鼠标类步骤可编辑 |
| 定位 | 下拉 | 仅点击步骤；可选择“坐标 / UI 元素 / 截图目标” |
| 偏移 | 数字框 | UI 元素或截图匹配中心之外的偏移 |
| 目标候选 | 缩略图栏 | 录制时自动生成；点击某一项即选用，不选则坐标；可截图手动添加 |
| UI 元素 | 只读 | 显示选中目标的名称/类型/AutoId；行内也显示缩略图 |
| OCR 参数 | 对话框 | 区域、语言、写剪贴板、写日志、文本整理、预处理 |

### 核心交互逻辑（伪代码）

```python
# 选择候选目标：不选则坐标
def on_candidate_selected(step, candidate):
    if candidate is None:
        step.selected_candidate_id = ""
        step.target_mode = "coordinate"
    elif candidate.info and candidate.info.identified:
        step.selected_candidate_id = candidate.id
        step.target_mode = "element"   # 回放时按 AutomationId/Name 重查找
    else:
        step.selected_candidate_id = candidate.id
        step.target_mode = "image"     # 回放时 OpenCV 模板匹配

# 手动添加目标截图
def on_add_target_screenshot(step):
    rect = RegionSelector().select()
    img = capture_region(rect)
    candidate = manual_candidate(img, rect)
    step.candidates.append(candidate)
    select(candidate)

# 录制中按 F7：自动插入 OCR 步骤
def on_ocr_hotkey():
    trigger = perf_counter_ns()
    recorder.suspend_clock()           # 框选时间不算宏间隔
    rect = RegionSelector().select()
    image = capture_region(rect)
    cfg = OCRStepConfig(region_kind="rect", rect=rect, copy_to_clipboard=True)
    step = recorder.add_ocr_step(cfg, trigger)
    recorder.resume_clock()
    run_ocr_async(image, step)         # 识别后写剪贴板 + 日志

# 回放截图目标 / UI 元素
def on_click(step):
    if step.target_mode == "image":
        match = locate_on_screen(template, threshold=config.image_match_threshold)
        if match:
            click(match.center + offset)
            return
    if step.target_mode == "element":
        match = uia.find_element(selected.info)
        if match:
            click(center(match.rect) + offset)
            return
    apply_miss_policy(step)            # fallback / skip / abort
```

### 设计选择：独立 OCR 与录制 OCR

- **空闲时**使用“截图识字”窗口：属于工具行为，不写入宏。
- **录制中按 F7**：这是用户明确发出的宏动作，自动插入 OCR 步骤；否则用户还要手动补插入，违背“所见即所得录制”的直觉。
- 手动“插入截图 OCR 步骤”仍保留，用于补步骤或修改区域/语言。


## 5. 使用方式

### 运行

```bat
run.bat
```

首次运行会自动创建 `.venv` 并安装依赖。也可以手动：

```powershell
py -3 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
# 或
python -m keylens
```

要求：

- Windows 10/11 x64
- Python 3.11+（本机验证版本：3.15.0）
- Windows PowerShell 5.1（Windows 自带）
- Windows OCR 语言包（中文系统通常已安装）
- `opencv-python-headless`（截图目标匹配，`requirements.txt` 已包含）

检查 OCR 语言：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File tools\windows_ocr.ps1 -ListLanguages
```

### 典型流程

启动时会自动恢复最近一次编辑/保存的宏；如果文件已被移动，会以空白新宏开始。

1. 按 `F8` 或点击“开始录制”。
2. 切到目标程序，正常键鼠操作；`F12` 结束录制。已有步骤时点击“开始录制”会询问替换/追加；用 `F8` 启动时默认追加，避免误删现有宏。
3. 点击某个点击步骤，在表格下方“点击目标候选”里选择具体图标；不选就按坐标执行。识别不到时可以“截图添加目标”。
4. 需要 OCR 时，录制中直接按 `F7` 框选区域，KeyLens 会自动插入 OCR 步骤并写剪贴板；也可用“插入截图 OCR 步骤”手动补。
5. 按 `F9` 回放，`F10` 暂停/继续，`F12` 中止。
6. 用 `保存` 保存为 `.klmacro`。

### 测试

```powershell
pip install -r requirements-dev.txt
python -m pytest -q
```

本次实现验证结果：`40 passed`。

真实桌面端到端（会移动鼠标、注入一次点击，只点击测试自身窗口的按钮）：

```powershell
python scripts\e2e_uia_click.py
# recorded 1 step(s)
#   click delay=0ms point=... no UIA coordinate candidates=0
# E2E PASS: 完成 · 1 轮 · 1 步 · 用时 0.02s · 最大延迟 0.0ms
```

脚本会从录制结果中过滤出本次注入的点击，避免测试桌面上真实滚轮/鼠标事件干扰。同一进程内的 Qt 窗口偶尔无法被后台 UIA 线程识别；这时脚本自动走坐标路径，候选图标的跨进程验证见 `tests/target_window.py`。

### 数据位置

- 配置：`%APPDATA%\KeyLens\config.json`
- OCR 历史：`%APPDATA%\KeyLens\ocr_history.json`
- 日志：`%APPDATA%\KeyLens\logs\keylens.log`
- 宏：用户选择的 `*.klmacro` 文件（JSON）

## 6. 验收对照

| 验收项 | 实现 / 证据 |
|---|---|
| 完整录制键盘 + 鼠标点击，微调界面显示毫秒间隔 | `Recorder` + 主窗口集成测试；表格显示每条及 delay_ms |
| 点击时得到周围 UI 元素截图，可选择具体图标 | 外部 Qt 目标测试：一次点击得到 `Button「保存」` 等候选及 PNG 缩略图；候选栏可选择，未选择保持坐标 |
| 自行添加截图目标并按图像回放 | 手动框选 PNG 作为模板；OpenCV 全屏匹配相似度 1.000，点击目标按钮成功 |
| 标准控件展示 UIA 信息并可切换元素执行 | Qt 按钮探针测试：识别出 `Button「Click Target」/ AutomationId`；元素点击成功触发按钮 |
| 回放间隔误差 ≤ 20ms | 测试 `test_intervals_and_loop_count`：实际间隔 140.01/50.00/80.00/140.01/50.00ms，误差 < 0.1ms；最大 lateness 0.0ms |
| F7 独立调用 OCR | 空闲按 F7 打开“截图识字”；剪贴板图片识别并自动复制 |
| 录制中 F7 自动插入 OCR 步骤 | 录制时钟暂停/恢复测试；实际插入 OCR 步骤并把识别文本写入剪贴板、日志 |
| 独立 OCR 框选/剪贴板，自动复制 | `tests/test_ocr.py`；实际剪贴板读回一致 |
| OCR 步骤回放写剪贴板 | 实际回放测试：截取固定矩形，识别并写入剪贴板，内容读回一致 |
| 无限循环按中止热键立即停止 | 强制 F24 注册冲突后的轮询兜底测试：无限回放 26ms 内停止（含按键保持时间） |

## 7. 已知限制与注意事项

### UI Automation

- 游戏画面、自绘控件、部分 Qt/Electron 自定义渲染、远程桌面、浏览器沙箱页面可能：
  - `ElementFromPoint` 返回 `Pane/Document/Custom` 等大容器；
  - 返回空指针或超时。
- 对容器元素，KeyLens 不把它作为默认目标；录制点击默认仍是坐标，只有用户选择候选后才启用元素/截图定位。这样不会出现“点击窗口中心”的误操作。
- 名称会随系统 UI 语言/应用版本变化；AutomationId 更稳定。窗口标题变化或元素被虚拟化时可能找不到。
- 目标程序以管理员权限运行、而 KeyLens 不是管理员时，UIPI 会阻止 UIA 和 SendInput；需要相同权限级别（不建议无条件全程管理员运行）。
- UIA 查询可能耗时数百毫秒；录制时异步回填，录制结束最多等待约 4 秒，极端情况下个别点击可能没有候选截图。

### 时间精度

- 正常桌面负载下间隔误差可控制在 ±20ms 内；系统繁忙、目标程序卡顿、UIA/OCR 步骤自身耗时会增大延迟。
- 采用“上一步实际执行时间 + 间隔”的排程，因此会保证**间隔**，但不保证整段宏的绝对开始时间不后移。
- OCR 步骤通常需要 0.5–1.5 秒，回放会等待 OCR 完成，后续步骤相应顺延。
- 暂停/继续会整体平移后续时间轴；报告中的最大延迟排除了暂停时长。

### 全局钩子 / 热键 / 权限

- `WH_KEYBOARD_LL` / `WH_MOUSE_LL` 是系统级钩子，需要与目标程序兼容的完整性级别；UAC 安全桌面、锁屏界面无法捕获。
- 某些反作弊系统会阻止全局钩子或模拟输入；请勿在竞技游戏/受控环境中使用。
- 默认 F12 可能被浏览器 DevTools、OBS 等程序占用（本机实测发生过）。KeyLens 会：
  - 优先注册系统热键；
  - 注册失败时启动 8ms 轮询兜底，保证中止仍有效；
  - 轮询兜底不会拦截原程序，F12 可能同时触发原程序行为。
- 键盘步骤记录的是 VK/扫描码，不是文本；中文输入法、Unicode 字符、IME 候选框行为不会被完整复现。回放时输入法状态、窗口焦点需与录制时一致。
- 若用户按住某键时停止录制，可能没有对应的抬起事件；回放前请在表格中检查。

### 多显示器 / 高 DPI

- 进程按 **Per-Monitor V2** 启动，录制、UIA、SendInput 使用物理像素。
- 框选按每个显示器分别覆盖，支持不同 DPI；一次框选限制在单个显示器内，跨屏拖拽不保证。
- 修改分辨率、缩放比例、显示器排列后，旧的坐标会失效；优先使用 UI 元素定位可提高适应性。
- 部分应用自身不是 DPI-aware，UIA 矩形与截图坐标可能不完全一致，属于目标应用兼容性问题。

### 截图目标匹配

- 截图目标依赖 OpenCV。若未安装，回放会提示并退回坐标/跳过策略；重新运行 `run.bat` 会自动补装。
- 目标明显缩放、旋转、半透明覆盖、动画帧变化时匹配分数会下降；可调整设置中的阈值，或重新框选更稳定的图标。
- 模板越小越容易误匹配；建议框选图标本身而不是大片空白。
- 全屏匹配每次约几十到一两百毫秒；步骤会提前约 100ms 开始匹配，仍可能比普通坐标点击慢。UIA 元素定位通常更快、更稳，优先选用。
- 在全屏查找时，如果目标图标在多个位置出现（例如多个相同按钮），默认取相似度最高者；可用元素定位或缩小窗口来避免歧义。
- 候选截图以 PNG base64 保存在宏 JSON 中；一个点击通常增加几 KB 到几十 KB，宏文件会比纯坐标宏大。

### 录制候选与 OCR 热键

- 录制每个点击会在钩子线程抓一次点击周边截图（约几百毫秒内），用于覆盖菜单等瞬时 UI；如果目标程序对输入延迟极敏感，可在源码 `Recorder.configure(capture_candidates=False)` 关闭。
- 录制中按 F7 会暂时隐藏主窗口和状态浮层，框选时间不计入宏间隔；如果取消框选，主窗口保持隐藏，按 F12 结束录制后会恢复。
- 使用带修饰键的 OCR 热键（如 Ctrl+Alt+O）时，Ctrl/Alt 可能同时被记入键盘事件；建议保留默认单键 F7。

### OCR

- Windows OCR 依赖系统语言包。本机只有 `zh-Hans-CN`，因此“英文”选项可能回退到中文识别器；英文通常仍可识别，但精度不保证。
- OCR 精度受字号、对比度、背景、抗锯齿、倾斜影响；可勾选“增强对比度”，或框选更紧的区域。
- Windows OCR 首次启动 PowerShell 有额外开销；识别一张全屏图通常约 0.5–1.5 秒。
- OCR 结果自动整理中文空格，但不会校正错字；预览窗口可手动编辑后再复制。
- 剪贴板必须包含位图或图片文件路径；从某些远程桌面复制的内容可能不是标准位图。
- RapidOCR 在 Python 3.15 上可能因 ONNX Runtime 无对应 wheel 而不可用；Windows OCR 始终是默认兜底。安装可选后端：
  ```powershell
  pip install -r requirements-rapidocr.txt
  ```

### 安全

- 回放会真实移动鼠标、点击、按键，可能造成数据修改、删除、发送消息等后果，**没有沙箱**。
- 首次运行建议用记事本等无风险程序测试；保持 `F12` 可随时中止；不要在无人看管时运行来源不明的宏。
- 不要在不信任的宏中启用“无限循环”。

## 8. 故障排查

| 现象 | 处理 |
|---|---|
| 点击“开始录制”提示钩子失败 | 尝试以管理员运行；关闭会拦截钩子的安全软件；确认不是安全桌面 |
| F12 无反应 / 日志提示被占用 | 设置中改用 `Ctrl+F12` 等；轮询兜底已启用时仍可用，但原程序也会收到 F12 |
| F7 没反应 | 检查设置中的“截图识字”热键；若被占用，日志会显示轮询兜底；录制中按 F7 应看到框选遮罩 |
| UIA 一直“未识别到 UI 元素” | 目标可能是自绘/游戏；确认权限级别一致；改用坐标点击或“截图添加目标” |
| 候选缩略图是桌面/任务栏图标 | 目标窗口没有真正位于点击点上方；切到目标窗口再录，或手动截图添加目标 |
| 截图目标找不到 | 调低匹配阈值、重新框选目标、确认缩放/分辨率未变化；也可以在设置中改用坐标回退 |
| OCR 报没有可用引擎 | 安装系统 OCR 语言包；运行 `windows_ocr.ps1 -ListLanguages` 检查；或安装 RapidOCR |
| OCR 结果为空 | 缩小区域、提高对比度、确认不是纯图标/艺术字；换语言 |
| 回放点击位置偏移 | 检查显示器缩放是否改变；重新录制或改用 UI 元素/截图目标；确认目标窗口未移动 |
| 键盘组合键不正确 | 检查是否同时录制了按下/抬起；确认回放时输入法与焦点一致 |

## 9. 许可

本项目为示例实现，可自由修改用于个人或商业项目；第三方依赖遵循其各自许可证。
