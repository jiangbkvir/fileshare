#!/usr/bin/env python3
"""端到端冒烟测试：启动真实服务，覆盖页面、上传、移动、删除、文本与路径穿越。"""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = ""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


NO_REDIRECT = urllib.request.build_opener(NoRedirect)


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def request(method, path, data=None, headers=None, follow=True):
    req = urllib.request.Request(
        BASE + path, data=data, method=method, headers=headers or {}
    )
    opener = urllib.request.urlopen if follow else NO_REDIRECT.open
    try:
        with opener(req, timeout=10) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def check(cond, message):
    if not cond:
        raise AssertionError(message)


def json_request(method, path, payload=None):
    body = None
    headers = {}
    if payload is not None:
        body = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    status, raw = request(method, path, body, headers)
    return status, json.loads(raw.decode() or "{}")


def main():
    global BASE
    port = free_port()
    BASE = f"http://127.0.0.1:{port}"

    with tempfile.TemporaryDirectory(prefix="fileshare-smoke-") as tmp:
        data_dir = Path(tmp) / "data"
        log_path = Path(tmp) / "server.log"
        env = dict(os.environ, DATA_DIR=str(data_dir), PORT=str(port))
        log = log_path.open("wb")
        proc = subprocess.Popen(
            [sys.executable, str(ROOT / "app" / "server.py")],
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            for _ in range(50):
                try:
                    if request("GET", "/")[0] == 200:
                        break
                except OSError:
                    pass
                time.sleep(0.1)
            else:
                raise AssertionError("服务未能在 5 秒内启动")

            status, body = request("GET", "/")
            check(status == 200 and "文本传递".encode() in body, "首页内容异常")

            status, _ = request("GET", "/files/")
            check(status == 200, "/files/ 路由异常")
            status, _ = request("GET", "/files", follow=False)
            check(status == 301, "/files 应返回 301")

            status, state = json_request("GET", "/api/state")
            check(status == 200 and state.get("ok"), "状态接口异常")

            name = "smoke-测试 文件.txt"
            quoted = urllib.parse.quote(name, safe="")
            payload = b"hello fileshare"
            status, raw = request(
                "PUT", f"/api/upload?dir=&name={quoted}", payload,
                {"Content-Type": "application/octet-stream"},
            )
            check(status == 200 and json.loads(raw)["ok"], "上传失败")

            status, raw = request("GET", f"/f/{quoted}")
            check(status == 200 and raw == payload, "下载内容不一致")

            status, _ = json_request(
                "POST", "/api/mkdir", {"dir": "", "name": "smoke-dir"}
            )
            check(status == 200, "新建文件夹失败")

            status, moved = json_request(
                "POST", "/api/move", {"path": name, "dir": "smoke-dir"}
            )
            check(status == 200 and moved["path"] == "smoke-dir/" + name, "移动文件失败")

            status, raw = request(
                "GET", "/f/" + urllib.parse.quote("smoke-dir/" + name, safe="")
            )
            check(status == 200 and raw == payload, "移动后文件不可读")

            status, state = json_request("GET", "/api/state?dir=smoke-dir")
            check(status == 200 and len(state["files"]) == 1, "子目录列表异常")

            status, _ = request(
                "DELETE", "/api/dir?dir=" + urllib.parse.quote("smoke-dir", safe="")
            )
            check(status == 200, "删除文件夹失败")
            status, state = json_request("GET", "/api/state")
            check(not state["dirs"], "文件夹未删除")

            status, created = json_request(
                "POST", "/api/text", {"content": "冒烟测试文本", "name": "备注"}
            )
            check(status == 200 and created["ok"], "保存文本失败")
            text_id = created["id"]
            status, raw = request("GET", "/api/text/" + urllib.parse.quote(text_id, safe=""))
            check(status == 200 and raw.decode() == "冒烟测试文本", "读取文本失败")
            status, _ = request(
                "DELETE", "/api/text/" + urllib.parse.quote(text_id, safe="")
            )
            check(status == 200, "删除文本失败")

            status, _ = request("DELETE", "/f/..%2f..%2fetc%2fpasswd")
            check(status == 404, "路径穿越未被拦截")

            print("PASS 页面 / 路由 / 上传 / 下载 / 文件夹 / 移动 / 文本 / 路径穿越")
        except Exception:
            log.flush()
            print("---- server.log ----", file=sys.stderr)
            print(log_path.read_text(errors="replace")[-4000:], file=sys.stderr)
            raise
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
            log.close()


if __name__ == "__main__":
    main()
