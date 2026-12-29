import datetime as dt
import json
import mimetypes
import os
import subprocess
import sys
import threading
import traceback
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import douyin_spark as ds

CLI_SUBCOMMANDS = {"login", "list", "dry-run", "run", "-h", "--help"}


class AppController:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.busy = False
        self.current_action = ""
        self.logs: list[dict[str, Any]] = []
        self._log_seq = 0
        self.last_conversations: list[dict[str, Any]] = []
        self.last_conversations_at = ""
        self.last_result: dict[str, Any] | None = None
        self._result_seq = 0

        self._load_today_logs()
        ds.add_log_listener(self.append_log)

    def _load_today_logs(self) -> None:
        today_log = ds.LOG_DIR / f"{dt.date.today().isoformat()}.log"
        if not today_log.exists():
            return
        try:
            lines = today_log.read_text(encoding="utf-8", errors="replace").splitlines()[-80:]
            for line in lines:
                self._log_seq += 1
                self.logs.append({"id": self._log_seq, "line": line})
        except Exception:
            pass

    def append_log(self, line: str) -> None:
        with self._lock:
            self._log_seq += 1
            self.logs.append({"id": self._log_seq, "line": line})
            if len(self.logs) > 600:
                self.logs = self.logs[-600:]

    def clear_logs(self) -> None:
        with self._lock:
            self.logs = []

    def get_status(self, since_log_id: int = 0) -> dict[str, Any]:
        cfg = ds.load_config()
        with self._lock:
            new_logs = [item for item in self.logs if item["id"] > since_log_id]
            return {
                "busy": self.busy,
                "current_action": self.current_action,
                "logs": new_logs,
                "last_log_id": self._log_seq,
                "last_conversations": list(self.last_conversations),
                "last_conversations_at": self.last_conversations_at,
                "last_result": self.last_result,
                "state": ds.load_state(),
                "profile_logged_in": ds.check_profile_logged_in(cfg),
            }

    def get_bootstrap(self) -> dict[str, Any]:
        cfg = ds.load_config()
        status = self.get_status(since_log_id=0)
        return {
            "config": cfg,
            "task_info": ds.get_scheduled_task_info(),
            "app_dir": str(ds.APP_DIR),
            "is_frozen": ds.IS_FROZEN,
            "today": dt.date.today().isoformat(),
            **status,
        }

    def start_background_job(self, action_label: str, worker_fn: Any) -> tuple[bool, str]:
        with self._lock:
            if self.busy:
                return False, f"当前正在执行「{self.current_action}」，请稍候完成后再操作。"
            self.busy = True
            self.current_action = action_label

        def _runner() -> None:
            result_payload: dict[str, Any]
            try:
                out = worker_fn()
                result_payload = {"ok": True, "action": action_label, **(out if isinstance(out, dict) else {})}
            except Exception as exc:
                ds.log(f"[{action_label}] 执行出错: {exc}")
                result_payload = {
                    "ok": False,
                    "action": action_label,
                    "error": str(exc),
                    "traceback": traceback.format_exc(limit=4),
                }
            finally:
                with self._lock:
                    self._result_seq += 1
                    result_payload["seq"] = self._result_seq
                    result_payload["finished_at"] = dt.datetime.now().strftime("%H:%M:%S")
                    self.last_result = result_payload
                    self.busy = False
                    self.current_action = ""

        threading.Thread(target=_runner, daemon=True).start()
        return True, f"已开始：{action_label}"

    def action_refresh(self) -> tuple[bool, str]:
        def _work() -> dict[str, Any]:
            cfg = ds.load_config()
            convs = ds.fetch_conversations(cfg)
            with self._lock:
                self.last_conversations = convs
                self.last_conversations_at = dt.datetime.now().strftime("%H:%M:%S")
            spark_convs = [c for c in convs if c.get("streakStatus") in ("lit", "gray")]
            gray_count = sum(1 for c in spark_convs if c.get("streakStatus") == "gray")
            return {
                "count": len(convs),
                "summary": f"已刷新 {len(convs)} 条会话（{len(spark_convs)} 个火花，其中 {gray_count} 个未点亮）",
            }

        return self.start_background_job("刷新火花状态", _work)

    def action_login(self) -> tuple[bool, str]:
        def _work() -> dict[str, Any]:
            cfg = ds.load_config()
            res = ds.run_login_flow(cfg, max_wait_sec=0)
            return {"summary": "登录窗口已关闭，登录态已保存。", **res}

        return self.start_background_job("扫码登录抖音", _work)

    def action_execute(
        self,
        dry_run: bool,
        only_friend: str | None = None,
        force: bool = False,
        ignore_spark_lit: bool = False,
    ) -> tuple[bool, str]:
        if dry_run:
            label = f"安全演练 ({only_friend})" if only_friend else "安全演练"
        else:
            label = f"续火花 ({only_friend})" if only_friend else "批量续火花"

        def _work() -> dict[str, Any]:
            cfg = ds.load_config()
            res = ds.execute_spark(
                cfg,
                dry_run=dry_run,
                only_friend=only_friend,
                force=force,
                ignore_spark_lit=ignore_spark_lit,
            )
            convs = res.get("conversations") or []
            if convs:
                with self._lock:
                    self.last_conversations = convs
                    self.last_conversations_at = dt.datetime.now().strftime("%H:%M:%S")
            return res

        return self.start_background_job(label, _work)


def make_handler(controller: AppController) -> type[BaseHTTPRequestHandler]:
    web_dir = ds.RESOURCE_DIR / "web"
    assets_dir = ds.RESOURCE_DIR / "assets"

    class ApiHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            # Suppress noisy default stderr HTTP access logs
            return

        def _send_json(self, data: Any, status: int = HTTPStatus.OK) -> None:
            raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _send_file(self, file_path: Path) -> None:
            if not file_path.exists() or not file_path.is_file():
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            mime, _ = mimetypes.guess_type(str(file_path))
            data = file_path.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", f"{mime or 'application/octet-stream'}; charset=utf-8" if (mime or "").startswith("text/") else (mime or "application/octet-stream"))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _read_json_body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length <= 0:
                return {}
            raw = self.rfile.read(length)
            return json.loads(raw.decode("utf-8"))

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            if path in ("/", "/index.html"):
                return self._send_file(web_dir / "index.html")
            if path == "/favicon.ico":
                return self._send_file(assets_dir / "app.ico")
            if path == "/app.png":
                return self._send_file(assets_dir / "app.png")

            if path == "/api/bootstrap":
                return self._send_json(controller.get_bootstrap())

            if path == "/api/status":
                since = int((qs.get("since") or ["0"])[0] or "0")
                return self._send_json(controller.get_status(since_log_id=since))

            if path == "/api/schedule":
                return self._send_json(ds.get_scheduled_task_info())

            self.send_error(HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            try:
                body = self._read_json_body()
            except Exception as exc:
                return self._send_json({"ok": False, "error": f"JSON 解析失败: {exc}"}, HTTPStatus.BAD_REQUEST)

            try:
                if path == "/api/config":
                    saved = ds.save_config(body)
                    ds.log("已保存配置文件 config.json。")
                    return self._send_json({"ok": True, "config": saved})

                if path == "/api/action/refresh":
                    ok, msg = controller.action_refresh()
                    return self._send_json({"ok": ok, "message": msg}, HTTPStatus.OK if ok else HTTPStatus.CONFLICT)

                if path == "/api/action/login":
                    ok, msg = controller.action_login()
                    return self._send_json({"ok": ok, "message": msg}, HTTPStatus.OK if ok else HTTPStatus.CONFLICT)

                if path == "/api/action/dry-run":
                    ok, msg = controller.action_execute(
                        dry_run=True,
                        only_friend=body.get("friend") or None,
                        force=bool(body.get("force", False)),
                        ignore_spark_lit=bool(body.get("ignore_spark_lit", False)),
                    )
                    return self._send_json({"ok": ok, "message": msg}, HTTPStatus.OK if ok else HTTPStatus.CONFLICT)

                if path == "/api/action/run":
                    ok, msg = controller.action_execute(
                        dry_run=False,
                        only_friend=body.get("friend") or None,
                        force=bool(body.get("force", False)),
                        ignore_spark_lit=bool(body.get("ignore_spark_lit", False)),
                    )
                    return self._send_json({"ok": ok, "message": msg}, HTTPStatus.OK if ok else HTTPStatus.CONFLICT)

                if path == "/api/schedule":
                    info = ds.apply_scheduled_task(
                        enabled=bool(body.get("enabled", True)),
                        time_str=str(body.get("time", "22:00")),
                        jitter_minutes=int(body.get("jitter_minutes", 5)),
                        earliest_time=str(body.get("earliest_time", "21:55")),
                    )
                    return self._send_json({"ok": True, "task_info": info})

                if path == "/api/logs/clear":
                    controller.clear_logs()
                    return self._send_json({"ok": True})

                if path == "/api/open-folder":
                    target = body.get("target", "app")
                    folder = ds.LOG_DIR if target == "logs" else ds.APP_DIR
                    folder.mkdir(parents=True, exist_ok=True)
                    os.startfile(str(folder))
                    return self._send_json({"ok": True})

                self.send_error(HTTPStatus.NOT_FOUND)
            except Exception as exc:
                ds.log(f"API 错误 ({path}): {exc}")
                return self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)

    return ApiHandler


def _fallback_open_edge_app(url: str) -> None:
    """Fallback launcher using system Edge/Chrome in clean --app desktop window mode."""
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    ]
    ui_profile = ds.APP_DIR / ".ui_window_profile"
    ui_profile.mkdir(parents=True, exist_ok=True)
    for exe in candidates:
        if Path(exe).exists():
            proc = subprocess.Popen(
                [
                    exe,
                    f"--app={url}",
                    "--window-size=1140,780",
                    f"--user-data-dir={ui_profile}",
                ]
            )
            proc.wait()
            return
    import webbrowser

    webbrowser.open(url)


def launch_gui() -> int:
    # Ensure default config exists before opening UI
    ds.load_config()
    controller = AppController()
    handler_cls = make_handler(controller)

    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    port = server.server_address[1]
    url = f"http://127.0.0.1:{port}/"
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()

    try:
        import webview

        ico_path = ds.RESOURCE_DIR / "assets" / "app.ico"
        webview.create_window(
            title="抖音续火花助手",
            url=url,
            width=1140,
            height=780,
            min_size=(940, 640),
            background_color="#0F111A",
        )
        start_kwargs: dict[str, Any] = {"gui": "edgechromium"}
        if ico_path.exists():
            start_kwargs["icon"] = str(ico_path)
        try:
            webview.start(**start_kwargs)
        except TypeError:
            # Older/alternate pywebview signature without icon kwarg
            start_kwargs.pop("icon", None)
            webview.start(**start_kwargs)
    except Exception as exc:
        ds.log(f"WebView2 窗口启动失败 ({exc})，自动切换为浏览器应用窗口模式...")
        _fallback_open_edge_app(url)
    finally:
        try:
            server.shutdown()
            server.server_close()
        except Exception:
            pass

    return 0


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] in CLI_SUBCOMMANDS:
        return ds.run_cli(sys.argv[1:])
    return launch_gui()


if __name__ == "__main__":
    sys.exit(main())
