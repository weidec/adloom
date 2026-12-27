#!/usr/bin/env python3
"""Launch the local AdLoom server (Python 3.10+, standard library only)."""

from __future__ import annotations

import argparse
import os
import sys
import threading
import webbrowser
from pathlib import Path

# Make imports reliable when the script is launched from another directory.
ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from adloom.api import create_server  # noqa: E402
from adloom import __version__  # noqa: E402


def _default_port() -> int:
    raw = os.environ.get("ADLOOM_PORT", "8787").strip()
    try:
        value = int(raw)
        if 0 <= value <= 65535:
            return value
    except ValueError:
        pass
    return 8787


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="adloom",
        description="AdLoom — 付费投放预算与实验作战室（仅本机运行，数据不上传）",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=_default_port(),
        help="本地端口，默认 8787；也可用环境变量 ADLOOM_PORT 指定",
    )
    parser.add_argument(
        "--open",
        action="store_true",
        help="启动后在默认浏览器打开作战室",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="不打印每条 HTTP 请求日志",
    )
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error("端口必须在 0–65535 之间")
    try:
        server = create_server(args.port, quiet=args.quiet)
    except OSError as exc:
        print(f"无法在 127.0.0.1:{args.port} 启动 AdLoom：{exc}", file=sys.stderr)
        print("端口可能已被占用，请尝试：python server.py --port 8790", file=sys.stderr)
        return 1
    port = server.server_address[1]
    url = f"http://127.0.0.1:{port}/"
    print("")
    print("  ADLOOM  /  付费投放预算与实验作战室")
    print(f"  v{__version__}  ·  仅本机可访问  ·  数据不离开这台电脑")
    print(f"  打开浏览器访问: {url}")
    print("  按 Ctrl+C 停止服务")
    print("")
    sys.stdout.flush()
    if args.open:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever(poll_interval=0.3)
    except KeyboardInterrupt:
        print("\nAdLoom 已停止。")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
