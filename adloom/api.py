"""Standard-library HTTP API and static file server for AdLoom.

The server binds loopback only.  There is no account system, telemetry, remote
font, CDN, analytics script, or outbound network call in the application.
"""

from __future__ import annotations

import json
import mimetypes
import sys
import traceback
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from . import MODEL_VERSION, __version__
from .demo import demo_payload
from .engine import allocate_plan, compute_unit_economics
from .errors import ValidationError
from .experiments import analyze_experiment, plan_experiment
from .reports import generate_report

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_WEB_DIR = REPO_ROOT / "web"
MAX_BODY_BYTES = 1_048_576

API_ROUTES = {
    "/api/allocate": allocate_plan,
    "/api/unit-economics": compute_unit_economics,
    "/api/experiment/plan": plan_experiment,
    "/api/experiment/analyze": analyze_experiment,
}

_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; "
    "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)

_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".txt": "text/plain; charset=utf-8",
}


class _RequestProblem(Exception):
    def __init__(self, status: int, code: str, message: str, fields: dict[str, str] | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.fields = fields or {}


class AdLoomHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], web_dir: Path, quiet: bool = True):
        self.web_dir = Path(web_dir).resolve()
        self.quiet = quiet
        super().__init__(address, AdLoomHandler)


class AdLoomHandler(BaseHTTPRequestHandler):
    server_version = "AdLoom"
    sys_version = ""
    protocol_version = "HTTP/1.1"
    server: AdLoomHTTPServer

    # ------------------------------------------------------------------ logging
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - stdlib signature
        if getattr(self.server, "quiet", True):
            return
        stamp = datetime.now().strftime("%H:%M:%S")
        sys.stderr.write(f"[{stamp}] {self.address_string()} {format % args}\n")

    # ------------------------------------------------------------------ helpers
    def _common_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")

    def _send_bytes(
        self,
        status: int,
        body: bytes,
        content_type: str,
        *,
        cache_control: str = "no-store",
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache_control)
        self._common_headers()
        for key, value in (extra_headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

    def _send_json(self, status: int, payload: Any) -> None:
        body = json.dumps(
            payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        ).encode("utf-8")
        self._send_bytes(status, body, "application/json; charset=utf-8")

    def _send_error_json(self, status: int, code: str, message: str, fields: dict[str, str] | None = None) -> None:
        error: dict[str, Any] = {"code": code, "message": message}
        if fields:
            error["fields"] = fields
        self._send_json(status, {"error": error})

    def _read_json_body(self) -> Any:
        raw_length = self.headers.get("Content-Length")
        if raw_length is None:
            raise _RequestProblem(411, "LENGTH_REQUIRED", "请求缺少 Content-Length")
        try:
            length = int(raw_length)
        except ValueError as exc:
            raise _RequestProblem(400, "INVALID_LENGTH", "Content-Length 必须是整数") from exc
        if length < 0:
            raise _RequestProblem(400, "INVALID_LENGTH", "Content-Length 不能为负数")
        if length == 0:
            raise _RequestProblem(400, "INVALID_JSON", "请求体不能为空")
        if length > MAX_BODY_BYTES:
            self.close_connection = True
            raise _RequestProblem(413, "PAYLOAD_TOO_LARGE", "请求体过大（上限 1 MB）")
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise _RequestProblem(400, "INVALID_JSON", "请求体不是合法的 UTF-8 JSON") from exc

    # ------------------------------------------------------------------ static files
    def _serve_static(self, raw_path: str) -> None:
        path = unquote(raw_path)
        if "\x00" in path:
            self._send_not_found()
            return
        relative = path.lstrip("/") or "index.html"
        if relative == "favicon.ico":
            relative = "favicon.svg"
        web_root = self.server.web_dir
        try:
            candidate = (web_root / relative).resolve()
            candidate.relative_to(web_root)
        except (ValueError, OSError):
            self._send_not_found()
            return
        if not candidate.is_file():
            self._send_not_found()
            return
        try:
            body = candidate.read_bytes()
        except OSError:
            self._send_not_found()
            return
        content_type = _CONTENT_TYPES.get(candidate.suffix.lower())
        if content_type is None:
            content_type = mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
        extra = {"Content-Security-Policy": _CSP} if candidate.suffix.lower() == ".html" else None
        self._send_bytes(200, body, content_type, cache_control="no-cache", extra_headers=extra)

    def _send_not_found(self) -> None:
        body = (
            "<!doctype html><html lang=\"zh-CN\"><meta charset=\"utf-8\">"
            "<title>404 · AdLoom</title><body style=\"background:#0b0d10;color:#e8e6df;font-family:sans-serif;padding:48px\">"
            "<h1>404</h1><p>这里没有内容。返回 <a href=\"/\" style=\"color:#d7ff4f\">AdLoom 作战室</a>。</p></body></html>"
        ).encode("utf-8")
        self._send_bytes(404, body, "text/html; charset=utf-8")

    # ------------------------------------------------------------------ HTTP methods
    def do_GET(self) -> None:  # noqa: N802 - stdlib naming
        try:
            path = urlsplit(self.path).path
            if path.startswith("/api/"):
                if path == "/api/health":
                    self._send_json(
                        200,
                        {
                            "status": "ok",
                            "service": "adloom",
                            "version": __version__,
                            "model_version": MODEL_VERSION,
                            "bind": "loopback-only",
                        },
                    )
                elif path == "/api/demo":
                    self._send_json(200, demo_payload())
                else:
                    self._send_error_json(404, "NOT_FOUND", "未找到该 API 接口")
                return
            self._serve_static(path)
        except Exception:  # pragma: no cover - last-resort HTTP boundary
            if not getattr(self.server, "quiet", True):
                traceback.print_exc()
            try:
                self._send_error_json(500, "INTERNAL_ERROR", "服务器内部错误")
            except Exception:
                pass

    def do_HEAD(self) -> None:  # noqa: N802
        self.do_GET()

    def do_POST(self) -> None:  # noqa: N802
        try:
            path = urlsplit(self.path).path
            body = self._read_json_body()
            if path == "/api/export":
                if not isinstance(body, dict):
                    raise ValidationError("请求体必须是 JSON 对象", {"body": "必须是对象"})
                report_format = body.get("format")
                if isinstance(report_format, str):
                    report_format = report_format.strip().lower()
                if report_format not in ("csv", "markdown"):
                    raise ValidationError(
                        "format 必须是 csv 或 markdown",
                        {"format": "必须是 csv 或 markdown"},
                    )
                content = generate_report(body, report_format)
                suffix = "csv" if report_format == "csv" else "md"
                media = (
                    "text/csv; charset=utf-8"
                    if report_format == "csv"
                    else "text/markdown; charset=utf-8"
                )
                stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
                filename = f"adloom-plan-{stamp}.{suffix}"
                self._send_bytes(
                    200,
                    content.encode("utf-8"),
                    media,
                    cache_control="no-store",
                    extra_headers={"Content-Disposition": f'attachment; filename="{filename}"'},
                )
                return
            handler = API_ROUTES.get(path)
            if handler is None:
                self._send_error_json(404, "NOT_FOUND", "未找到该 API 接口")
                return
            result = handler(body)
            self._send_json(200, result)
        except _RequestProblem as exc:
            self._send_error_json(exc.status, exc.code, exc.message, exc.fields)
        except ValidationError as exc:
            self._send_json(400, exc.to_dict())
        except Exception:  # pragma: no cover - last-resort HTTP boundary
            if not getattr(self.server, "quiet", True):
                traceback.print_exc()
            try:
                self._send_error_json(500, "INTERNAL_ERROR", "服务器内部错误")
            except Exception:
                pass


def create_server(
    port: int = 8787,
    *,
    host: str = "127.0.0.1",
    web_dir: Path | str | None = None,
    quiet: bool = True,
) -> AdLoomHTTPServer:
    """Create a loopback-only server.  ``port=0`` asks the OS for a free port."""

    return AdLoomHTTPServer(
        (host, int(port)),
        Path(web_dir) if web_dir is not None else DEFAULT_WEB_DIR,
        quiet=quiet,
    )

