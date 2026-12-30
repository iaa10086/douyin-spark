# DouyinSpark · 抖音网页版自动续火花助手

一个面向 Windows 的**抖音网页版自动续火花桌面工具**，基于 **Python + Playwright（系统 Chrome/Edge 持久化登录态）+ WebView2 桌面前端**，支持单文件 `DouyinSpark.exe` 开箱即用与 Windows 每日定时兜底。

---

## 核心特性

- **现代桌面前端界面**：双击即可可视化管理监控名单、刷新实时火花状态、一键测试/发送、查看实时日志与历史记录。
- **实时火花状态识别（只读不消未读）**：直接读取抖音网页版私信列表中的火花天数与点亮状态（🔥 已点亮 / 🩶 灰火花），并支持从会话列表一键加入监控名单。
- **双重防重复机制**：
  1. 会话列表显示火花已点亮 → 直接跳过，不点开未读消息。
  2. 火花仍为灰色但聊天记录显示今天自己已发过消息（对方未回复）→ 同样跳过，避免重复打扰。
  3. 发送前二次核对聊天窗顶部好友名，防止误发。
- **内置表情 & 随机文字双模式**：支持直接点击抖音表情面板发送**「续火花」**等内置表情，也支持为每位好友配置随机文本话术池。
- **Windows 每日定时兜底**：图形界面一键配置 Windows 任务计划程序（默认每天 `22:00` + 随机延迟 + 夜间补跑保护，隔天白天不误触发）。
- **安全与合规边界**：绝不逆向私有协议、绝不尝试绕过验证码或风控；遇到登录过期或安全验证弹窗时自动停止、保存本地截图并发送 Windows 通知 / 可选 Webhook 提醒人工处理。

---

## 方式一：直接下载成品 EXE（推荐，免装 Python）

1. 前往本仓库 [Releases 页面](https://github.com/iaa10086/douyin-spark/releases) 下载最新版 **`DouyinSpark-v0.1.0-win-x64.zip`**（含 `DouyinSpark.exe`、示例 `config.json` 与定时任务配套脚本）或单独下载 `DouyinSpark.exe`。
2. 解压到任意目录（需确保电脑已安装 **Google Chrome** 或 **Microsoft Edge**）。
3. 双击 **`DouyinSpark.exe`** 打开桌面管理界面：
   - 先点右上角 **「🔑 扫码登录」**，在弹出的专用浏览器中扫码登录抖音后关闭窗口（登录态自动保存在同目录 `browser_profile/`）。
   - 点 **「🔄 刷新火花状态」**，在下方会话发现区点击 **`+ 加入名单`** 添加想续火花的好友。
   - 点 **「🧪 安全演练」** 验证流程，确认无误后可点 **「🔥 立即续火花」**。
   - 切到左侧 **「⏰ 定时任务与设置」**，设置每天自动兜底时间（如 `22:00`）并点 **「保存并应用定时任务」**。

---

## 方式二：从源码运行 / 自行打包

### 环境要求
- Windows 10 / 11
- Python 3.11+
- 已安装 Google Chrome 或 Microsoft Edge（复用系统浏览器，无需下载额外的 Playwright Chromium）

### 安装与运行
```powershell
git clone https://github.com/iaa10086/douyin-spark.git
cd douyin-spark

python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 启动桌面图形界面（首次运行会自动生成 config.json）
.\.venv\Scripts\python.exe gui_app.py
```

也可以参考 [config.example.json](config.example.json) 复制为 `config.json` 后按需修改。

### 重新打包为单文件 EXE
```powershell
powershell -ExecutionPolicy Bypass -File .\build_exe.ps1
```

打包完成后会在项目根目录生成单文件 `DouyinSpark.exe`：
- **双击 `DouyinSpark.exe`**：打开桌面管理界面。
- **带子命令运行（供 Windows 定时任务静默调用）**：
  ```powershell
  .\DouyinSpark.exe list
  .\DouyinSpark.exe login
  .\DouyinSpark.exe dry-run
  .\DouyinSpark.exe run --jitter-minutes 5 --earliest-time 21:55
  ```

---

## 项目结构

```text
douyin-spark/
├── gui_app.py            # 桌面应用入口（本地 HTTP API + WebView2 窗口 + CLI 分发）
├── douyin_spark.py       # Playwright 抖音网页版自动化核心与 Windows 定时任务管理
├── web/index.html        # 单页桌面前端 UI
├── make_icon.py          # 生成多尺寸火焰应用图标（assets/app.ico & app.png）
├── assets/               # 应用图标资源
├── build_exe.ps1         # PyInstaller 单文件打包脚本
├── setup_task.ps1        # Windows 每日定时任务注册/卸载脚本
├── config.example.json   # 配置文件模板（真实 config.json 已加入 .gitignore）
└── requirements.txt      # Python 依赖清单
```

---

## 免责声明

本项目仅供个人学习研究与低频日常熟人防断火兜底使用，请勿用于高频群发或任何违反平台服务条款的行为。使用本项目产生的账号风险由使用者自行承担。
