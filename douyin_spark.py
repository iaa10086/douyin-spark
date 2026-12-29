import argparse
import datetime as dt
import json
import os
import random
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

from playwright.sync_api import BrowserContext, Locator, Page, TimeoutError as PlaywrightTimeoutError, sync_playwright

IS_FROZEN = getattr(sys, "frozen", False)
APP_DIR = Path(sys.executable).resolve().parent if IS_FROZEN else Path(__file__).resolve().parent
RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR)) if IS_FROZEN else Path(__file__).resolve().parent

CONFIG_PATH = APP_DIR / "config.json"
STATE_PATH = APP_DIR / "state.json"
DEBUG_DIR = APP_DIR / "debug"
LOG_DIR = APP_DIR / "logs"

TASK_NAME = "DouyinAutoSpark"
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

CAPTCHA_KEYWORDS = [
    "验证码",
    "安全验证",
    "请完成下列验证",
    "拖动滑块",
    "拼图验证",
    "身份验证",
    "人机验证",
]

TODAY_TIME_RE = re.compile(r"^(?:今天\s*)?\d{1,2}:\d{2}$")
TODAY_REL_RE = re.compile(r"(刚刚|\d+\s*分钟前|\d+\s*小时前|今天)")

DEFAULT_CONFIG: dict[str, Any] = {
    "browser_channel": "chrome",
    "profile_dir": "browser_profile",
    "home_url": "https://www.douyin.com/",
    "chat_url": "https://www.douyin.com/chat",
    "headless": False,
    "skip_if_chatted_today": True,
    "min_delay_sec": 3,
    "max_delay_sec": 8,
    "typing_delay_ms": 90,
    "default_send_type": "emoji",
    "default_emoji_name": "续火花",
    "notify_on_failure": True,
    "notify_on_success": True,
    "webhook_url": "",
    "friends": [],
}

_LOG_LOCK = threading.Lock()
_LOG_LISTENERS: list[Callable[[str], None]] = []


def add_log_listener(listener: Callable[[str], None]) -> None:
    with _LOG_LOCK:
        if listener not in _LOG_LISTENERS:
            _LOG_LISTENERS.append(listener)


def remove_log_listener(listener: Callable[[str], None]) -> None:
    with _LOG_LOCK:
        if listener in _LOG_LISTENERS:
            _LOG_LISTENERS.remove(listener)


def log(msg: str) -> None:
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{now}] {msg}"
    if sys.stdout is not None:
        try:
            print(line, flush=True)
        except Exception:
            pass
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        log_file = LOG_DIR / f"{dt.date.today().isoformat()}.log"
        with log_file.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    with _LOG_LOCK:
        listeners = list(_LOG_LISTENERS)
    for fn in listeners:
        try:
            fn(line)
        except Exception:
            pass


def load_config(path: Path = CONFIG_PATH) -> dict[str, Any]:
    if not path.exists():
        cfg = json.loads(json.dumps(DEFAULT_CONFIG))
        save_config(cfg, path)
        return cfg
    raw = json.loads(path.read_text(encoding="utf-8"))
    merged = json.loads(json.dumps(DEFAULT_CONFIG))
    merged.update(raw)
    if not isinstance(merged.get("friends"), list):
        merged["friends"] = []
    return merged


def save_config(cfg: dict[str, Any], path: Path = CONFIG_PATH) -> dict[str, Any]:
    cleaned = json.loads(json.dumps(DEFAULT_CONFIG))
    cleaned.update(cfg)
    cleaned_friends: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    for item in cleaned.get("friends", []):
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).strip()
        if not name or name in seen_names:
            continue
        seen_names.add(name)
        send_type = item.get("send_type") or cleaned.get("default_send_type", "emoji")
        if send_type not in ("emoji", "text"):
            send_type = "emoji"
        entry: dict[str, Any] = {
            "name": name,
            "enabled": bool(item.get("enabled", True)),
            "send_type": send_type,
            "emoji_name": str(item.get("emoji_name") or cleaned.get("default_emoji_name", "续火花")).strip() or "续火花",
        }
        msgs = item.get("messages")
        if isinstance(msgs, list):
            clean_msgs = [str(m).strip() for m in msgs if str(m).strip()]
            if clean_msgs:
                entry["messages"] = clean_msgs
        if send_type == "text" and "messages" not in entry:
            entry["messages"] = ["来续个火花 🔥"]
        cleaned_friends.append(entry)
    cleaned["friends"] = cleaned_friends
    path.write_text(json.dumps(cleaned, ensure_ascii=False, indent=2), encoding="utf-8")
    return cleaned


def load_state() -> dict[str, Any]:
    if not STATE_PATH.exists():
        return {}
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_state(state: dict[str, Any]) -> None:
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def check_profile_logged_in(cfg: dict[str, Any]) -> bool:
    profile_dir = APP_DIR / cfg.get("profile_dir", "browser_profile")
    candidates = [
        profile_dir / "Default" / "Network" / "Cookies",
        profile_dir / "Default" / "Cookies",
    ]
    return any(p.exists() and p.stat().st_size > 0 for p in candidates)


def send_windows_notification(title: str, message: str) -> None:
    """Show a non-blocking Windows balloon notification via PowerShell (no console flash)."""
    ps_script = r"""
param([string]$Title, [string]$Body)
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$notify = New-Object System.Windows.Forms.NotifyIcon
$notify.Icon = [System.Drawing.SystemIcons]::Information
$notify.BalloonTipIcon = [System.Windows.Forms.ToolTipIcon]::Info
$notify.BalloonTipTitle = $Title
$notify.BalloonTipText = $Body
$notify.Visible = $true
$notify.ShowBalloonTip(8000)
Start-Sleep -Seconds 3
$notify.Dispose()
"""
    try:
        subprocess.Popen(
            [
                "powershell",
                "-NoProfile",
                "-WindowStyle",
                "Hidden",
                "-Command",
                ps_script,
                title,
                message,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=CREATE_NO_WINDOW,
        )
    except Exception as exc:
        log(f"发送 Windows 通知失败: {exc}")


def send_webhook(webhook_url: str, title: str, message: str) -> None:
    if not webhook_url:
        return
    import urllib.request

    payload = json.dumps(
        {
            "msg_type": "text",
            "content": {"text": f"{title}\n{message}"},
            "text": f"{title}\n{message}",
        },
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(
        webhook_url,
        data=payload,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            log(f"Webhook 推送完成: HTTP {resp.status}")
    except Exception as exc:
        log(f"Webhook 推送失败: {exc}")


def notify(cfg: dict[str, Any], title: str, message: str, is_error: bool = False) -> None:
    should_notify = cfg.get("notify_on_failure", True) if is_error else cfg.get("notify_on_success", False)
    if not should_notify:
        return
    send_windows_notification(title, message)
    send_webhook(cfg.get("webhook_url", ""), title, message)


def _run_ps_json(ps_body: str) -> dict[str, Any]:
    wrapped = "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8\n" + ps_body
    res = subprocess.run(
        ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", wrapped],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=CREATE_NO_WINDOW,
        timeout=20,
    )
    if res.returncode != 0:
        err = (res.stderr or res.stdout or "").strip()
        raise RuntimeError(err or f"PowerShell 退出码 {res.returncode}")
    out = (res.stdout or "").strip()
    if not out:
        return {}
    return json.loads(out)


def get_scheduled_task_info() -> dict[str, Any]:
    """Query Windows Scheduled Task DouyinAutoSpark without flashing a console window."""
    ps_body = f"""
$t = Get-ScheduledTask -TaskName '{TASK_NAME}' -ErrorAction SilentlyContinue
if (-not $t) {{
    @{{ exists = $false }} | ConvertTo-Json -Compress
    exit 0
}}
$info = Get-ScheduledTaskInfo -TaskName '{TASK_NAME}' -ErrorAction SilentlyContinue
$trig = $t.Triggers | Select-Object -First 1
$act = $t.Actions | Select-Object -First 1
$startBoundary = if ($trig -and $trig.StartBoundary) {{ [string]$trig.StartBoundary }} else {{ '' }}
$nextRun = if ($info -and $info.NextRunTime -and $info.NextRunTime.Year -gt 2000) {{ $info.NextRunTime.ToString('yyyy-MM-dd HH:mm:ss') }} else {{ '' }}
$lastRun = if ($info -and $info.LastRunTime -and $info.LastRunTime.Year -gt 2000) {{ $info.LastRunTime.ToString('yyyy-MM-dd HH:mm:ss') }} else {{ '' }}
@{{
    exists = $true
    state = [string]$t.State
    startBoundary = $startBoundary
    nextRun = $nextRun
    lastRun = $lastRun
    execute = if ($act) {{ [string]$act.Execute }} else {{ '' }}
    arguments = if ($act) {{ [string]$act.Arguments }} else {{ '' }}
}} | ConvertTo-Json -Compress
"""
    default_info: dict[str, Any] = {
        "exists": False,
        "enabled": False,
        "state": "NotRegistered",
        "time": "22:00",
        "jitter_minutes": 5,
        "earliest_time": "21:55",
        "next_run": "",
        "last_run": "",
        "execute": "",
        "arguments": "",
    }
    try:
        data = _run_ps_json(ps_body)
    except Exception as exc:
        default_info["error"] = str(exc)
        return default_info

    if not data.get("exists"):
        return default_info

    start_b = str(data.get("startBoundary", ""))
    m_time = re.search(r"T(\d{2}:\d{2})", start_b)
    args_str = str(data.get("arguments", ""))
    m_jitter = re.search(r"--jitter-minutes\s+(\d+)", args_str)
    m_earliest = re.search(r"--earliest-time\s+(\d{1,2}:\d{2})", args_str)

    state = str(data.get("state", ""))
    return {
        "exists": True,
        "enabled": state.lower() != "disabled",
        "state": state,
        "time": m_time.group(1) if m_time else "22:00",
        "jitter_minutes": int(m_jitter.group(1)) if m_jitter else 5,
        "earliest_time": m_earliest.group(1) if m_earliest else "21:55",
        "next_run": str(data.get("nextRun", "")),
        "last_run": str(data.get("lastRun", "")),
        "execute": str(data.get("execute", "")),
        "arguments": args_str,
    }


def apply_scheduled_task(
    enabled: bool,
    time_str: str = "22:00",
    jitter_minutes: int = 5,
    earliest_time: str = "21:55",
) -> dict[str, Any]:
    """Enable/update or remove the Windows daily Scheduled Task."""
    if not enabled:
        ps_remove = f"""
if (Get-ScheduledTask -TaskName '{TASK_NAME}' -ErrorAction SilentlyContinue) {{
    Unregister-ScheduledTask -TaskName '{TASK_NAME}' -Confirm:$false
}}
@{{ ok = $true }} | ConvertTo-Json -Compress
"""
        _run_ps_json(ps_remove)
        log(f"已关闭并移除 Windows 定时任务: {TASK_NAME}")
        return get_scheduled_task_info()

    if not re.match(r"^\d{1,2}:\d{2}$", time_str.strip()):
        raise ValueError(f"时间格式无效: {time_str}（应为 HH:MM，例如 22:00）")
    if earliest_time and not re.match(r"^\d{1,2}:\d{2}$", earliest_time.strip()):
        raise ValueError(f"最早补跑时间格式无效: {earliest_time}（应为 HH:MM，例如 21:55）")
    jitter_val = max(0, min(120, int(jitter_minutes)))

    if IS_FROZEN:
        exec_path = str(Path(sys.executable).resolve())
        arg_str = f"run --jitter-minutes {jitter_val}"
    else:
        pyw = APP_DIR / ".venv" / "Scripts" / "pythonw.exe"
        exec_path = str(pyw if pyw.exists() else Path(sys.executable).resolve())
        script_path = str(APP_DIR / "douyin_spark.py")
        arg_str = f'"{script_path}" run --jitter-minutes {jitter_val}'

    if earliest_time:
        arg_str += f" --earliest-time {earliest_time.strip()}"

    exec_esc = exec_path.replace("'", "''")
    arg_esc = arg_str.replace("'", "''")
    dir_esc = str(APP_DIR).replace("'", "''")
    time_esc = time_str.strip().replace("'", "''")

    ps_reg = f"""
$Action = New-ScheduledTaskAction -Execute '{exec_esc}' -Argument '{arg_esc}' -WorkingDirectory '{dir_esc}'
$Trigger = New-ScheduledTaskTrigger -Daily -At '{time_esc}'
$Settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 45)
Register-ScheduledTask `
    -TaskName '{TASK_NAME}' `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Description '每天晚上定时检查并自动给抖音好友续火花（已点亮或今天聊过则跳过）' `
    -Force | Out-Null
@{{ ok = $true }} | ConvertTo-Json -Compress
"""
    _run_ps_json(ps_reg)
    log(f"已更新 Windows 定时任务: 每天 {time_str}（随机延迟 0~{jitter_val} 分钟，最早补跑 {earliest_time or '不限'}）")
    return get_scheduled_task_info()


def open_browser(p: Any, cfg: dict[str, Any], headless_override: bool | None = None) -> BrowserContext:
    profile_dir = APP_DIR / cfg.get("profile_dir", "browser_profile")
    profile_dir.mkdir(parents=True, exist_ok=True)
    headless = cfg.get("headless", False) if headless_override is None else headless_override
    channel = cfg.get("browser_channel", "chrome")

    launch_kwargs: dict[str, Any] = {
        "user_data_dir": str(profile_dir),
        "headless": headless,
        "viewport": {"width": 1366, "height": 860},
        "locale": "zh-CN",
    }
    if channel:
        launch_kwargs["channel"] = channel

    try:
        return p.chromium.launch_persistent_context(**launch_kwargs)
    except Exception as exc:
        if channel == "chrome":
            log(f"使用 Chrome 启动失败 ({exc})，尝试改用 Edge (msedge)...")
            launch_kwargs["channel"] = "msedge"
            return p.chromium.launch_persistent_context(**launch_kwargs)
        raise


def detect_verification_or_login(page: Page) -> str | None:
    """Detect if Douyin requires human verification or login. Never attempts to bypass."""
    try:
        body_text = page.locator("body").inner_text(timeout=3000)
    except Exception:
        body_text = ""

    for kw in CAPTCHA_KEYWORDS:
        if kw in body_text:
            return f"检测到安全验证/验证码提示（关键词：{kw}），需人工处理"

    captcha_locators = [
        "iframe[src*='verify']",
        "iframe[src*='captcha']",
        "[class*='captcha_verify']",
        "#captcha_container",
    ]
    for sel in captcha_locators:
        try:
            if page.locator(sel).first.is_visible(timeout=400):
                return f"检测到验证弹窗（{sel}），需人工处理"
        except Exception:
            pass

    try:
        if page.locator("text=登录后即可").first.is_visible(timeout=400):
            return "当前未登录（检测到登录弹窗），请先点击「扫码登录」完成登录"
    except Exception:
        pass

    return None


def save_debug_screenshot(page: Page, prefix: str) -> Path | None:
    DEBUG_DIR.mkdir(parents=True, exist_ok=True)
    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    path = DEBUG_DIR / f"{prefix}_{ts}.png"
    try:
        page.screenshot(path=str(path), full_page=False)
        log(f"已保存截图: {path}")
        return path
    except Exception as exc:
        log(f"保存截图失败: {exc}")
        return None


def open_dm_drawer(page: Page, cfg: dict[str, Any]) -> None:
    """Navigate to Douyin home and open the right-side DM drawer ([data-e2e='im-dialog'])."""
    home_url = cfg.get("home_url", "https://www.douyin.com/")
    log(f"打开页面: {home_url}")
    page.goto(home_url, wait_until="domcontentloaded", timeout=30000)
    page.wait_for_timeout(4000)

    issue = detect_verification_or_login(page)
    if issue:
        save_debug_screenshot(page, "blocked")
        raise RuntimeError(issue)

    entry = page.locator("[data-e2e='im-entry']").first
    try:
        entry.wait_for(state="visible", timeout=12000)
    except PlaywrightTimeoutError as exc:
        save_debug_screenshot(page, "no_im_entry")
        raise RuntimeError("未找到右上角「消息」入口，可能登录已过期或页面改版，请重新扫码登录") from exc

    entry.click(timeout=5000)
    dialog = page.locator("[data-e2e='im-dialog']").first
    try:
        dialog.wait_for(state="visible", timeout=10000)
        page.locator("[data-e2e='conversation-item']").first.wait_for(state="visible", timeout=10000)
    except PlaywrightTimeoutError as exc:
        issue = detect_verification_or_login(page)
        save_debug_screenshot(page, "dm_open_failed")
        raise RuntimeError(issue or "消息面板打开后未加载出会话列表，请检查登录状态") from exc

    page.wait_for_timeout(1200)


def read_visible_conversations(page: Page) -> list[dict[str, Any]]:
    """Read metadata of visible conversation items without clicking them (preserves unread state)."""
    return page.evaluate(
        r"""
        () => {
          const items = Array.from(document.querySelectorAll("[data-e2e='conversation-item']"));
          return items.map((el, idx) => {
            const titleEl = el.querySelector(".conversationConversationItemtitle");
            const name = titleEl ? titleEl.innerText.trim() : "";

            const streakBox = el.querySelector(".commonStreakstreakContainer");
            const streakImg = streakBox ? streakBox.querySelector("img.commonStreakicon") : null;
            const streakTextEl = streakBox ? streakBox.querySelector(".commonStreaknormalText") : null;

            let streakDays = null;
            let streakStatus = "none";
            let streakIconSrc = "";
            if (streakBox) {
              const rawDays = streakTextEl ? streakTextEl.innerText.trim() : "";
              const m = rawDays.match(/\d+/);
              streakDays = m ? parseInt(m[0], 10) : null;
              streakIconSrc = streakImg ? (streakImg.getAttribute("src") || "") : "";
              if (/gray/i.test(streakIconSrc)) {
                streakStatus = "gray";
              } else if (streakIconSrc) {
                streakStatus = "lit";
              }
            }

            const timeEl = el.querySelector(".ConversationItemTagNextToTitletimeStr");
            const timeStr = timeEl ? timeEl.innerText.trim() : "";

            const unreadEl = el.querySelector(".ConversationItemUnReadCountdigitsNumberPop, .semi-badge-count");
            const unreadText = unreadEl ? unreadEl.innerText.trim() : "";

            return {
              index: idx,
              name,
              streakDays,
              streakStatus,
              streakIconSrc,
              timeStr,
              unread: unreadText,
            };
          });
        }
        """
    )


def return_to_conversation_list(page: Page) -> None:
    back_btn = page.locator("svg.StackLayoutStackTitleBarbackBtn").first
    try:
        if back_btn.is_visible(timeout=800):
            back_btn.click(timeout=3000)
            page.wait_for_timeout(1200)
    except Exception:
        pass


def clear_dm_search(page: Page) -> None:
    search_input = page.locator("[data-e2e='im-dialog'] input[placeholder='搜索']").first
    try:
        if search_input.is_visible(timeout=800):
            val = search_input.input_value()
            if val:
                search_input.click()
                page.keyboard.press("Control+A")
                page.keyboard.press("Backspace")
                page.wait_for_timeout(1000)
    except Exception:
        pass


def is_today_timestamp(text: str) -> bool | None:
    t = (text or "").strip()
    if not t:
        return None
    if any(k in t for k in ("昨天", "前天", "周", "月", "年", "/", "-")):
        return False
    if TODAY_TIME_RE.match(t) or TODAY_REL_RE.search(t):
        return True
    return None


def find_and_open_friend_chat(page: Page, target_name: str) -> tuple[bool, dict[str, Any] | None]:
    return_to_conversation_list(page)
    clear_dm_search(page)

    convs = read_visible_conversations(page)
    matched = next((c for c in convs if c["name"] == target_name), None)
    if matched is not None:
        item = page.locator("[data-e2e='conversation-item']").nth(matched["index"])
        item.scroll_into_view_if_needed(timeout=5000)
        item.click(timeout=5000)
        page.wait_for_timeout(2000)
        return True, matched

    search_input = page.locator("[data-e2e='im-dialog'] input[placeholder='搜索']").first
    try:
        search_input.wait_for(state="visible", timeout=5000)
        search_input.click()
        search_input.fill(target_name)
        page.wait_for_timeout(1800)
    except Exception as exc:
        log(f"使用私信搜索框失败: {exc}")
        return False, None

    result_items = page.locator(
        "[data-e2e='im-dialog'] [data-e2e='conversation-item'], "
        "[data-e2e='im-dialog'] [class*='Search'] [class*='item'], "
        "[data-e2e='im-dialog'] [class*='search'] [class*='Item']"
    )
    count = result_items.count()
    for idx in range(min(count, 15)):
        el = result_items.nth(idx)
        try:
            if not el.is_visible():
                continue
            txt = (el.inner_text(timeout=1000) or "").strip()
            lines = [line.strip() for line in txt.splitlines() if line.strip()]
            if target_name in lines:
                el.click(timeout=5000)
                page.wait_for_timeout(2000)
                return True, {"name": target_name, "streakStatus": "unknown", "streakDays": None, "timeStr": ""}
        except Exception:
            continue

    clear_dm_search(page)
    return False, None


def verify_open_chat_header(page: Page, target_name: str) -> bool:
    header = page.locator(".StackLayoutStackChatHeaderinfoContainer").first
    try:
        header.wait_for(state="visible", timeout=5000)
        header_text = (header.inner_text(timeout=2000) or "").strip()
        lines = [line.strip() for line in header_text.splitlines() if line.strip()]
        if target_name in lines or target_name in header_text:
            return True
        log(f"安全校验未通过！期望好友={target_name!r}，当前聊天窗标题={lines!r}")
        return False
    except Exception as exc:
        log(f"读取聊天窗标题失败: {exc}")
        return False


def check_chat_header_spark_status(page: Page) -> str:
    try:
        return page.evaluate(
            r"""
            () => {
              const header = document.querySelector(".StackLayoutStackChatHeaderinfoContainer");
              if (!header) return "unknown";
              const img = header.querySelector("img.commonStreakicon, img[src*='flame'], img[src*='chat_days']");
              if (!img) return "unknown";
              const src = img.getAttribute("src") || "";
              if (/gray/i.test(src)) return "gray";
              return src ? "lit" : "unknown";
            }
            """
        )
    except Exception:
        return "unknown"


def check_did_i_send_today(page: Page, conv_time_str: str = "") -> tuple[bool, str]:
    msgs = page.evaluate(
        r"""
        () => {
          const boxes = Array.from(document.querySelectorAll("[data-message-server-id]"));
          const mapped = boxes.map(box => {
            const r = box.getBoundingClientRect();
            const timeEl = box.querySelector(".MessageBoxTimetimeLayout");
            const timeText = timeEl ? timeEl.innerText.trim() : "";
            const isFromMe = Boolean(box.querySelector(".messageMessageBoxisFromMe, .MessageBoxContentisFromMe"));
            return {
              id: box.getAttribute("data-message-server-id") || "",
              top: Math.round(r.top),
              timeText,
              isFromMe,
            };
          });
          mapped.sort((a, b) => a.top - b.top);
          return mapped;
        }
        """
    )

    if not msgs:
        return False, "当前聊天窗未检测到已加载消息"

    current_is_today: bool | None = None
    saw_any_timestamp = False
    for m in msgs:
        ts_flag = is_today_timestamp(m["timeText"])
        if ts_flag is not None:
            saw_any_timestamp = True
            current_is_today = ts_flag
        if current_is_today is True and m["isFromMe"]:
            return True, f"聊天记录中检测到今日我方已发消息（最近时间标记={m['timeText'] or '今日分段内'}）"

    if not saw_any_timestamp and is_today_timestamp(conv_time_str) is True and msgs[-1]["isFromMe"]:
        return True, f"会话列表时间为今日 ({conv_time_str}) 且最新一条消息为我方发出"

    return False, "聊天记录中未发现今日我方发出的消息"


def get_my_message_ids(page: Page) -> set[str]:
    """Collect server IDs of rendered messages sent by me (immune to virtualized list windowing)."""
    ids = page.evaluate(
        r"""
        () => {
          return Array.from(document.querySelectorAll("[data-message-server-id]"))
            .filter(box => box.querySelector(".messageMessageBoxisFromMe, .MessageBoxContentisFromMe"))
            .map(box => box.getAttribute("data-message-server-id") || "")
            .filter(Boolean);
        }
        """
    )
    return set(ids)


def send_emoji_in_open_chat(page: Page, emoji_name: str = "续火花") -> bool:
    """Open the emoji/sticker panel in the current chat and click the specified emoji/sticker."""
    emoji_btn = page.locator("[data-e2e='msg-input'] svg.messageMsgInputiconAction").first
    emoji_btn.wait_for(state="visible", timeout=8000)

    before_my_ids = get_my_message_ids(page)

    emoji_btn.click(timeout=5000)
    panel = page.locator(".componentsemojiemojiPanel").first
    panel.wait_for(state="visible", timeout=8000)
    page.wait_for_timeout(random.randint(400, 800))

    def click_sticker_in_panel() -> bool:
        return bool(
            page.evaluate(
                r"""
                (targetName) => {
                  const panel = document.querySelector(".componentsemojitabPanel") || document.querySelector(".componentsemojiemojiPanel");
                  if (!panel) return false;
                  const all = Array.from(panel.querySelectorAll("*"));
                  for (const el of all) {
                    const txt = (el.innerText || "").trim();
                    if (txt !== targetName) continue;
                    let tile = el;
                    for (let depth = 0; depth < 4 && tile && tile !== panel; depth++) {
                      const img = tile.querySelector("img");
                      if (img) {
                        const r = img.getBoundingClientRect();
                        if (r.width > 0 && r.height > 0) {
                          img.click();
                          return true;
                        }
                      }
                      tile = tile.parentElement;
                    }
                    el.click();
                    return true;
                  }
                  return false;
                }
                """,
                emoji_name,
            )
        )

    clicked = click_sticker_in_panel()
    if not clicked:
        tabs = panel.locator(".emojiEmojisModalTabsubTab:not(.emojiEmojisModalTabdisabled)")
        tab_count = tabs.count()
        for t_idx in range(min(tab_count, 6)):
            try:
                tabs.nth(t_idx).click(timeout=3000)
                page.wait_for_timeout(800)
                if click_sticker_in_panel():
                    clicked = True
                    break
            except Exception:
                continue

    if not clicked:
        log(f"表情面板中未找到名为 {emoji_name!r} 的表情/贴纸。")
        return False

    page.wait_for_timeout(2200)

    issue = detect_verification_or_login(page)
    if issue:
        raise RuntimeError(issue)

    after_my_ids = get_my_message_ids(page)
    if after_my_ids - before_my_ids:
        return True

    editor = page.locator("[data-e2e='msg-input'] div[data-slate-editor='true'][contenteditable='true']").first
    try:
        ed_text = (editor.inner_text(timeout=1500) or "").replace("\u200b", "").strip()
    except Exception:
        ed_text = ""

    if ed_text:
        send_btn = page.locator("[data-e2e='msg-input'] .e2e-send-msg-btn").first
        if send_btn.is_visible(timeout=2000):
            send_btn.click(timeout=5000)
        else:
            page.keyboard.press("Enter")
        page.wait_for_timeout(2000)
        after_my_ids = get_my_message_ids(page)
        if after_my_ids - before_my_ids:
            return True

    log(f"点击表情 {emoji_name!r} 后未检测到我方新增消息 ID。")
    return False


def send_message_in_open_chat(page: Page, message_text: str, typing_delay_ms: int = 90) -> bool:
    """Type message into Douyin's Slate rich-text editor and click the send button."""
    editor: Locator = page.locator("[data-e2e='msg-input'] div[data-slate-editor='true'][contenteditable='true']").first
    editor.wait_for(state="visible", timeout=8000)

    before_my_ids = get_my_message_ids(page)

    editor.click()
    page.wait_for_timeout(random.randint(250, 500))
    page.keyboard.type(message_text, delay=typing_delay_ms)
    page.wait_for_timeout(random.randint(350, 750))

    typed_content = (editor.inner_text(timeout=3000) or "").strip()
    if not typed_content:
        log("输入校验失败：输入框中未出现文本内容，放弃发送。")
        return False

    send_btn = page.locator("[data-e2e='msg-input'] .e2e-send-msg-btn").first
    if send_btn.is_visible(timeout=2000):
        send_btn.click(timeout=5000)
    else:
        page.keyboard.press("Enter")

    page.wait_for_timeout(2000)

    issue = detect_verification_or_login(page)
    if issue:
        raise RuntimeError(issue)

    after_my_ids = get_my_message_ids(page)
    remaining_text = (editor.inner_text(timeout=2000) or "").replace("\u200b", "").strip()
    if (after_my_ids - before_my_ids) or not remaining_text:
        return True

    log(f"发送后状态异常：输入框仍有残留内容={remaining_text!r}")
    return False


def run_login_flow(cfg: dict[str, Any], max_wait_sec: int = 0) -> dict[str, Any]:
    log("=== 登录模式 ===")
    log("正在启动专用浏览器窗口...")

    with sync_playwright() as p:
        context = open_browser(p, cfg, headless_override=False)
        page = context.pages[0] if context.pages else context.new_page()
        try:
            page.goto(cfg.get("home_url", "https://www.douyin.com/"), wait_until="domcontentloaded", timeout=30000)
        except PlaywrightTimeoutError:
            log("页面加载较慢，已继续保持浏览器打开，请直接在浏览器内操作。")
        log("浏览器窗口已打开！请手动扫码登录抖音（如有验证请手动完成），确认能打开「消息」后关闭浏览器窗口即可保存登录态。")

        timeout_ms = max_wait_sec * 1000 if max_wait_sec > 0 else 0
        try:
            page.wait_for_event("close", timeout=timeout_ms)
        except PlaywrightTimeoutError:
            log(f"已达到等待上限 ({max_wait_sec}s)，正在保存登录态并关闭浏览器。")
        except Exception:
            pass

        try:
            context.close()
        except Exception:
            pass

    log("登录态已保存到 browser_profile 目录。")
    return {"ok": True, "logged_in": check_profile_logged_in(cfg)}


def fetch_conversations(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    log("=== 读取会话与火花状态（只读，不消除未读） ===")
    with sync_playwright() as p:
        context = open_browser(p, cfg, headless_override=None)
        page = context.pages[0] if context.pages else context.new_page()
        try:
            open_dm_drawer(page, cfg)
            convs = read_visible_conversations(page)
            log(f"共读取到 {len(convs)} 条可见会话。")
            return convs
        finally:
            try:
                context.close()
            except Exception:
                pass


def execute_spark(
    cfg: dict[str, Any],
    dry_run: bool,
    only_friend: str | None = None,
    force: bool = False,
    ignore_spark_lit: bool = False,
    jitter_minutes: int = 0,
    earliest_time: str | None = None,
    headless_override: bool | None = None,
) -> dict[str, Any]:
    mode_label = "安全演练 (DRY-RUN)" if dry_run else "正式续火花 (RUN)"
    log(f"=== {mode_label} ===")

    if earliest_time and not dry_run and not force:
        try:
            eh, em = (int(x) for x in earliest_time.split(":", 1))
            now_hm = (dt.datetime.now().hour, dt.datetime.now().minute)
            if now_hm < (eh, em):
                note = f"当前时间 {now_hm[0]:02d}:{now_hm[1]:02d} 早于设定的最早兜底时间 {earliest_time}，跳过隔日补跑，等待今晚定时触发。"
                log(note)
                return {"ok": True, "exit_code": 0, "results": [], "summary": note, "conversations": []}
        except Exception as exc:
            log(f"解析 earliest-time ({earliest_time}) 失败，将忽略该限制: {exc}")

    friends = cfg.get("friends", [])
    if only_friend:
        targets = [f for f in friends if f.get("name") == only_friend]
        if not targets:
            targets = [
                {
                    "name": only_friend,
                    "enabled": True,
                    "send_type": cfg.get("default_send_type", "emoji"),
                    "emoji_name": cfg.get("default_emoji_name", "续火花"),
                    "messages": ["来续个火花 🔥"],
                }
            ]
    else:
        targets = [f for f in friends if f.get("enabled", False)]

    if not targets:
        note = "没有启用的目标好友！请先在名单中添加并启用至少一位好友。"
        log(note)
        return {"ok": False, "exit_code": 1, "results": [], "summary": note, "conversations": []}

    today_str = dt.date.today().isoformat()
    state = load_state()
    today_state = state.setdefault(today_str, {})

    if not force and not dry_run:
        pending = [
            f
            for f in targets
            if today_state.get(f["name"], {}).get("status") not in ("sent", "skipped_lit", "skipped_chatted")
        ]
        if not pending:
            note = f"今日 ({today_str}) 所有目标好友均已处理完毕，无需重复启动浏览器。"
            log(note)
            return {"ok": True, "exit_code": 0, "results": [], "summary": note, "conversations": []}

    if jitter_minutes > 0 and not dry_run:
        wait_sec = random.randint(0, jitter_minutes * 60)
        log(f"随机抖动等待 {wait_sec} 秒后再启动（上限 {jitter_minutes} 分钟）...")
        time.sleep(wait_sec)

    min_delay = float(cfg.get("min_delay_sec", 3))
    max_delay = float(cfg.get("max_delay_sec", 8))
    typing_delay = int(cfg.get("typing_delay_ms", 90))
    skip_if_chatted = bool(cfg.get("skip_if_chatted_today", True))

    summary_lines: list[str] = []
    results: list[dict[str, Any]] = []
    latest_convs: list[dict[str, Any]] = []
    has_error = False

    with sync_playwright() as p:
        context = open_browser(p, cfg, headless_override=headless_override)
        page = context.pages[0] if context.pages else context.new_page()
        try:
            open_dm_drawer(page, cfg)
            latest_convs = read_visible_conversations(page)
            visible_convs = {c["name"]: c for c in latest_convs}

            for idx, friend in enumerate(targets):
                name = friend["name"]
                send_type = friend.get("send_type") or cfg.get("default_send_type", "emoji")
                emoji_name = friend.get("emoji_name") or cfg.get("default_emoji_name", "续火花")
                messages = friend.get("messages") or ["来续个火花 🔥"]
                chosen_msg = f"[表情:{emoji_name}]" if send_type == "emoji" else random.choice(messages)

                if not force and not dry_run:
                    prev = today_state.get(name, {})
                    if prev.get("status") in ("sent", "skipped_lit", "skipped_chatted"):
                        msg = f"[{name}] 本地记录今日已处理 ({prev.get('status')})，跳过"
                        log(msg)
                        summary_lines.append(msg)
                        results.append({"name": name, "status": "skipped_local", "detail": msg})
                        continue

                conv_meta = visible_convs.get(name)
                if conv_meta and conv_meta.get("streakStatus") == "lit" and not ignore_spark_lit:
                    days = conv_meta.get("streakDays")
                    msg = f"[{name}] 会话列表显示火花已点亮（{days}天），直接跳过"
                    log(msg)
                    summary_lines.append(msg)
                    results.append({"name": name, "status": "skipped_lit", "detail": msg})
                    if not dry_run:
                        today_state[name] = {
                            "status": "skipped_lit",
                            "time": dt.datetime.now().isoformat(timespec="seconds"),
                            "note": f"火花已点亮({days}天)",
                        }
                        save_state(state)
                    continue

                log(f"[{name}] 准备打开聊天窗口进行核验...")
                opened, meta = find_and_open_friend_chat(page, name)
                if not opened:
                    has_error = True
                    msg = f"[{name}] 未能在私信列表或搜索中找到该好友"
                    log(msg)
                    summary_lines.append(msg)
                    results.append({"name": name, "status": "failed", "detail": msg})
                    if not dry_run:
                        today_state[name] = {
                            "status": "failed",
                            "time": dt.datetime.now().isoformat(timespec="seconds"),
                            "note": "未找到好友",
                        }
                        save_state(state)
                    continue

                issue = detect_verification_or_login(page)
                if issue:
                    raise RuntimeError(issue)

                if not verify_open_chat_header(page, name):
                    has_error = True
                    msg = f"[{name}] 聊天窗标题核验失败，为防误发已中止该好友"
                    log(msg)
                    summary_lines.append(msg)
                    results.append({"name": name, "status": "failed", "detail": msg})
                    return_to_conversation_list(page)
                    continue

                if not ignore_spark_lit and check_chat_header_spark_status(page) == "lit":
                    msg = f"[{name}] 聊天窗顶部显示火花已点亮，跳过"
                    log(msg)
                    summary_lines.append(msg)
                    results.append({"name": name, "status": "skipped_lit", "detail": msg})
                    if not dry_run:
                        today_state[name] = {
                            "status": "skipped_lit",
                            "time": dt.datetime.now().isoformat(timespec="seconds"),
                            "note": "聊天窗显示火花已点亮",
                        }
                        save_state(state)
                    return_to_conversation_list(page)
                    continue

                if skip_if_chatted and not force:
                    sent_today, reason = check_did_i_send_today(page, (meta or {}).get("timeStr", ""))
                    if sent_today:
                        msg = f"[{name}] {reason}，跳过避免重复打扰"
                        log(msg)
                        summary_lines.append(msg)
                        results.append({"name": name, "status": "skipped_chatted", "detail": msg})
                        if not dry_run:
                            today_state[name] = {
                                "status": "skipped_chatted",
                                "time": dt.datetime.now().isoformat(timespec="seconds"),
                                "note": reason,
                            }
                            save_state(state)
                        return_to_conversation_list(page)
                        continue

                if dry_run:
                    msg = f"[{name}] [演练] 火花未点亮且今日未发过消息 -> 预计发送: {chosen_msg}"
                    log(msg)
                    summary_lines.append(msg)
                    results.append({"name": name, "status": "would_send", "detail": msg})
                else:
                    log(f"[{name}] 正在发送续火花内容: {chosen_msg}")
                    if send_type == "emoji":
                        ok = send_emoji_in_open_chat(page, emoji_name=emoji_name)
                    else:
                        ok = send_message_in_open_chat(page, chosen_msg, typing_delay_ms=typing_delay)
                    if ok:
                        msg = f"[{name}] 发送成功: {chosen_msg}"
                        log(msg)
                        summary_lines.append(msg)
                        results.append({"name": name, "status": "sent", "detail": msg})
                        today_state[name] = {
                            "status": "sent",
                            "time": dt.datetime.now().isoformat(timespec="seconds"),
                            "message": chosen_msg,
                        }
                        save_state(state)
                    else:
                        has_error = True
                        save_debug_screenshot(page, f"send_fail_{idx}")
                        msg = f"[{name}] 发送失败，已保存截图请人工确认"
                        log(msg)
                        summary_lines.append(msg)
                        results.append({"name": name, "status": "failed", "detail": msg})
                        today_state[name] = {
                            "status": "failed",
                            "time": dt.datetime.now().isoformat(timespec="seconds"),
                            "note": "发送校验未通过",
                        }
                        save_state(state)

                return_to_conversation_list(page)
                if idx < len(targets) - 1:
                    delay = random.uniform(min_delay, max_delay)
                    log(f"等待 {delay:.1f} 秒后处理下一位好友...")
                    time.sleep(delay)

            # Re-read conversation list after execution so GUI shows fresh spark badges
            try:
                return_to_conversation_list(page)
                clear_dm_search(page)
                page.wait_for_timeout(800)
                latest_convs = read_visible_conversations(page)
            except Exception:
                pass

        except Exception as exc:
            has_error = True
            err_msg = f"执行异常中断: {exc}"
            log(err_msg)
            save_debug_screenshot(page, "error")
            summary_lines.append(err_msg)
            if not dry_run:
                notify(cfg, "抖音续火花异常 ⚠️", err_msg, is_error=True)
            return {
                "ok": False,
                "exit_code": 2,
                "results": results,
                "summary": "\n".join(summary_lines),
                "conversations": latest_convs,
            }
        finally:
            try:
                context.close()
            except Exception:
                pass

    summary = "\n".join(summary_lines) if summary_lines else "无执行项"
    if not dry_run:
        if has_error:
            notify(cfg, "抖音续火花部分失败 ⚠️", summary, is_error=True)
        else:
            notify(cfg, "抖音续火花完成 🔥", summary, is_error=False)

    return {
        "ok": not has_error,
        "exit_code": 1 if has_error else 0,
        "results": results,
        "summary": summary,
        "conversations": latest_convs,
    }


def run_cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="抖音网页版自动续火花工具")
    subparsers = parser.add_subparsers(dest="command", required=True)

    p_login = subparsers.add_parser("login", help="打开浏览器手动登录并保存持久化登录态")
    p_login.add_argument("--wait-seconds", type=int, default=300, help="最长等待秒数，0 表示一直等到关闭窗口")

    subparsers.add_parser("list", help="只读列出当前消息面板中的好友与火花点亮状态")

    for cmd_name, help_text in (
        ("dry-run", "安全演练：走完整判断流程但不发送任何真实消息"),
        ("run", "正式运行：为今天尚未点亮且未发过消息的好友发送续火花消息"),
    ):
        p_cmd = subparsers.add_parser(cmd_name, help=help_text)
        p_cmd.add_argument("--friend", type=str, default=None, help="仅针对指定好友昵称/备注执行")
        p_cmd.add_argument("--force", action="store_true", help="忽略本地 state.json 与今日已聊过检查")
        p_cmd.add_argument("--ignore-spark-lit", action="store_true", help="即使火花已点亮也继续进入判断")
        p_cmd.add_argument("--jitter-minutes", type=int, default=0, help="正式运行前随机延迟 0~N 分钟")
        p_cmd.add_argument("--earliest-time", type=str, default=None, help="最早允许执行时间（如 21:55）")
        p_cmd.add_argument("--headless", action="store_true", help="无头模式运行（不显示浏览器窗口）")

    args = parser.parse_args(argv)
    cfg = load_config()

    if args.command == "login":
        run_login_flow(cfg, max_wait_sec=args.wait_seconds)
        return 0

    if args.command == "list":
        convs = fetch_conversations(cfg)
        if not convs:
            log("未读取到任何可见会话。")
            return 1
        if sys.stdout is not None:
            print("\n序号 | 好友/会话名 | 火花天数 | 今日火花状态 | 最近时间 | 未读")
            print("-" * 74)
            status_map = {
                "lit": "🔥 已点亮",
                "gray": "🩶 未点亮(灰)",
                "none": "— 无火花",
            }
            for c in convs:
                days = str(c["streakDays"]) if c["streakDays"] is not None else "-"
                st = status_map.get(c["streakStatus"], c["streakStatus"])
                unread = c["unread"] or "-"
                print(f"{c['index']:>2}   | {c['name']} | {days} | {st} | {c['timeStr']} | {unread}")
            print()
        return 0

    if args.command in ("dry-run", "run"):
        res = execute_spark(
            cfg,
            dry_run=(args.command == "dry-run"),
            only_friend=args.friend,
            force=args.force,
            ignore_spark_lit=args.ignore_spark_lit,
            jitter_minutes=args.jitter_minutes,
            earliest_time=args.earliest_time,
            headless_override=True if args.headless else None,
        )
        return int(res["exit_code"])

    return 1


if __name__ == "__main__":
    sys.exit(run_cli())
