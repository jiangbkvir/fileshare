#!/usr/bin/env python3
"""局域网共享：一个页面同时提供文本传递和文件上传下载，无需登录。

只依赖 Python 标准库，容器内以 python3 server.py 运行。
"""

import json
import mimetypes
import os
import re
import shutil
import socket
import sys
import urllib.parse
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.realpath(os.environ.get("DATA_DIR", "/data"))
FILES_DIR = os.path.join(DATA_DIR, "files")
TEXTS_DIR = os.path.join(DATA_DIR, "texts")
INDEX_FILE = os.path.join(APP_DIR, "index.html")

PORT = int(os.environ.get("PORT", "8000"))
MAX_UPLOAD = int(os.environ.get("MAX_UPLOAD", str(8 * 1024 ** 3)))
MAX_TEXT = 1024 * 1024
BUF = 1024 * 1024

INLINE_EXT = {
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg", ".avif",
    ".txt", ".md", ".log", ".json", ".csv", ".pdf", ".mp4", ".webm", ".mp3",
}

for _d in (FILES_DIR, TEXTS_DIR):
    os.makedirs(_d, exist_ok=True)


def url_part(part):
    """解码 URL 路径片段。

    http.server 用 latin-1 解码请求行，浏览器发来的是百分号编码，
    而 curl 之类可能直接塞 UTF-8 原始字节，这里两种情况都兼容。
    """
    try:
        raw = part.encode("latin-1")
    except UnicodeEncodeError:
        return part
    return urllib.parse.unquote_to_bytes(raw).decode("utf-8", "replace")


def safe_rel(rel):
    """把相对路径解析到 files 目录内，越界或非法时返回 None。"""
    rel = rel or ""
    rel = rel.replace("\\", "/").strip("/")
    if "\x00" in rel:
        return None
    if not rel:
        return FILES_DIR
    path = os.path.realpath(os.path.join(FILES_DIR, rel))
    if path != FILES_DIR and not path.startswith(FILES_DIR + os.sep):
        return None
    return path


def safe_name(name):
    """去掉路径分隔符和控制字符，得到安全的文件名。"""
    name = (name or "").replace("\\", "/").split("/")[-1]
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip().strip(".")
    return name[:180]


def unique_path(directory, name):
    base, ext = os.path.splitext(name)
    candidate = os.path.join(directory, name)
    i = 2
    while os.path.exists(candidate):
        candidate = os.path.join(directory, "%s (%d)%s" % (base, i, ext))
        i += 1
    return candidate


def human_size(n):
    if n < 1024:
        return "%d B" % n
    for unit in ("KB", "MB", "GB", "TB"):
        n /= 1024.0
        if n < 1024 or unit == "TB":
            return "%.1f %s" % (n, unit)


def text_entries():
    out = []
    try:
        names = os.listdir(TEXTS_DIR)
    except OSError:
        return out
    for name in names:
        if not name.endswith(".txt"):
            continue
        path = os.path.join(TEXTS_DIR, name)
        try:
            st = os.stat(path)
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                preview = fh.read(300).strip()
        except OSError:
            continue
        out.append({
            "id": name,
            "name": name[:-4],
            "size": st.st_size,
            "mtime": int(st.st_mtime),
            "preview": preview[:220],
        })
    out.sort(key=lambda x: x["mtime"], reverse=True)
    return out[:80]


def dir_entries(rel):
    base = safe_rel(rel)
    if base is None or not os.path.isdir(base):
        return None
    dirs, files = [], []
    try:
        names = os.listdir(base)
    except OSError:
        return None
    for name in names:
        if name.startswith("."):
            continue
        path = os.path.join(base, name)
        try:
            st = os.stat(path)
        except OSError:
            continue
        if os.path.isdir(path):
            dirs.append({"name": name})
        elif os.path.isfile(path):
            files.append({
                "name": name,
                "path": os.path.relpath(path, FILES_DIR).replace(os.sep, "/"),
                "size": st.st_size,
                "size_text": human_size(st.st_size),
                "mtime": int(st.st_mtime),
                "inline": os.path.splitext(name)[1].lower() in INLINE_EXT,
                "image": os.path.splitext(name)[1].lower() in {
                    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg", ".avif",
                },
            })
    dirs.sort(key=lambda x: x["name"].lower())
    files.sort(key=lambda x: x["mtime"], reverse=True)
    return dirs, files


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "fileshare/1.0"

    def log_message(self, fmt, *args):
        sys.stderr.write("[%s] %s %s\n" % (
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            self.address_string(),
            fmt % args,
        ))

    # ---------- 基础响应 ----------
    def _send(self, code, body=b"", ctype="text/plain; charset=utf-8", headers=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD" and body:
            self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False),
                   "application/json; charset=utf-8")

    def _error(self, code, message):
        self._json({"ok": False, "error": message}, code)

    # ---------- 请求体 ----------
    def _content_length(self):
        try:
            return int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return 0

    def _is_chunked(self):
        return "chunked" in (self.headers.get("Transfer-Encoding") or "").lower()

    def _read_body(self, limit):
        if self._is_chunked():
            parts, total = [], 0
            while True:
                line = self.rfile.readline(1024)
                if not line:
                    break
                size = int(line.strip().split(b";")[0] or b"0", 16)
                if size == 0:
                    self.rfile.readline(1024)
                    break
                total += size
                if total > limit:
                    raise ValueError("内容过大")
                parts.append(self.rfile.read(size))
                self.rfile.read(2)
            return b"".join(parts)
        length = self._content_length()
        if length > limit:
            raise ValueError("内容过大")
        return self.rfile.read(length) if length > 0 else b""

    def _stream_to(self, fh, limit):
        if self._is_chunked():
            total = 0
            while True:
                line = self.rfile.readline(1024)
                if not line:
                    break
                size = int(line.strip().split(b";")[0] or b"0", 16)
                if size == 0:
                    self.rfile.readline(1024)
                    break
                total += size
                if total > limit:
                    raise ValueError("文件过大")
                left = size
                while left > 0:
                    chunk = self.rfile.read(min(BUF, left))
                    if not chunk:
                        raise ValueError("上传中断")
                    fh.write(chunk)
                    left -= len(chunk)
                self.rfile.read(2)
            return total
        left = self._content_length()
        if left <= 0:
            raise ValueError("没有收到文件内容")
        if left > limit:
            raise ValueError("文件过大")
        while left > 0:
            chunk = self.rfile.read(min(BUF, left))
            if not chunk:
                raise ValueError("上传中断")
            fh.write(chunk)
            left -= len(chunk)
        return self._content_length()

    # ---------- GET ----------
    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        path = url.path
        query = urllib.parse.parse_qs(url.query)

        if path == "/files":
            return self._send(
                301, b"",
                headers={"Location": "/files/" + (("?" + url.query) if url.query else "")},
            )

        if path in ("/", "/index.html", "/files/", "/files/index.html"):
            try:
                with open(INDEX_FILE, "rb") as fh:
                    body = fh.read()
            except OSError:
                return self._send(500, "缺少 index.html")
            return self._send(200, body, "text/html; charset=utf-8")

        if path == "/favicon.ico":
            return self._send(204)

        if path == "/api/state":
            rel = (query.get("dir") or [""])[0]
            entries = dir_entries(rel)
            if entries is None:
                return self._error(404, "目录不存在")
            dirs, files = entries
            return self._json({
                "ok": True,
                "dir": rel.strip("/"),
                "dirs": dirs,
                "files": files,
                "texts": text_entries(),
            })

        if path.startswith("/api/text/"):
            name = safe_name(url_part(path[len("/api/text/"):]))
            target = os.path.join(TEXTS_DIR, name)
            if not name.endswith(".txt") or not os.path.isfile(target):
                return self._error(404, "文本不存在")
            with open(target, "rb") as fh:
                body = fh.read()
            if "download" in query:
                ascii_name = name.encode("ascii", "ignore").decode() or "download"
                quoted = urllib.parse.quote(name)
                return self._send(
                    200, body, "text/plain; charset=utf-8",
                    headers={
                        "Content-Disposition": 'attachment; filename="%s"; filename*=UTF-8\'\'%s'
                        % (ascii_name, quoted),
                    },
                )
            return self._send(200, body, "text/plain; charset=utf-8")

        if path.startswith("/f/"):
            target = safe_rel(url_part(path[len("/f/"):]))
            if target is None or not os.path.isfile(target):
                return self._send(404, "文件不存在")
            ext = os.path.splitext(target)[1].lower()
            inline = ext in INLINE_EXT and "download" not in query
            ctype = mimetypes.guess_type(target)[0] or "application/octet-stream"
            if ext == ".txt":
                ctype = "text/plain; charset=utf-8"
            name = os.path.basename(target)
            ascii_name = name.encode("ascii", "ignore").decode() or "download"
            quoted = urllib.parse.quote(name)
            disp = "inline" if inline else "attachment"
            size = os.path.getsize(target)

            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(size))
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Disposition",
                '%s; filename="%s"; filename*=UTF-8\'\'%s' % (disp, ascii_name, quoted),
            )
            self.end_headers()
            with open(target, "rb") as fh:
                while True:
                    chunk = fh.read(BUF)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
            return

        return self._send(404, "页面不存在")

    # ---------- POST ----------
    def do_POST(self):
        url = urllib.parse.urlsplit(self.path)
        if url.path == "/api/text":
            return self._post_text()
        if url.path == "/api/mkdir":
            return self._post_mkdir()
        if url.path == "/api/move":
            return self._post_move()
        return self._error(404, "接口不存在")

    def _read_json(self, limit=64 * 1024):
        raw = self._read_body(limit)
        data = json.loads(raw.decode("utf-8") or "{}")
        if not isinstance(data, dict):
            raise ValueError("请求格式错误")
        return data

    def _post_text(self):
        try:
            raw = self._read_body(MAX_TEXT + 8192)
            data = json.loads(raw.decode("utf-8") or "{}")
            content = data.get("content")
            note = safe_name(str(data.get("name") or ""))[:60]
            if not isinstance(content, str) or not content.strip():
                return self._error(400, "内容为空")
            if len(content.encode("utf-8")) > MAX_TEXT:
                return self._error(400, "文本超过 1MB")
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            filename = stamp + (("-" + note) if note else "") + ".txt"
            target = unique_path(TEXTS_DIR, filename)
            with open(target, "w", encoding="utf-8") as fh:
                fh.write(content)
            return self._json({"ok": True, "id": os.path.basename(target)})
        except ValueError as exc:
            return self._error(400, str(exc))
        except Exception as exc:  # noqa: BLE001
            return self._error(500, "保存失败: %s" % exc)

    def _post_mkdir(self):
        try:
            data = self._read_json()
            rel = str(data.get("dir") or "").replace("\\", "/").strip("/")
            name = safe_name(str(data.get("name") or ""))
            base = safe_rel(rel)
            if base is None or not os.path.isdir(base):
                return self._error(400, "目录不存在")
            if not name:
                return self._error(400, "文件夹名称为空或无效")
            target = os.path.join(base, name)
            if os.path.exists(target):
                return self._error(400, "已存在同名文件或文件夹")
            os.mkdir(target)
            return self._json({"ok": True})
        except ValueError as exc:
            return self._error(400, str(exc))
        except Exception as exc:  # noqa: BLE001
            return self._error(500, "创建失败: %s" % exc)

    def _post_move(self):
        try:
            data = self._read_json()
            src_rel = str(data.get("path") or "").replace("\\", "/").strip("/")
            dst_rel = str(data.get("dir") or "").replace("\\", "/").strip("/")
            src = safe_rel(src_rel)
            dst = safe_rel(dst_rel)
            if src is None or not os.path.isfile(src):
                return self._error(400, "源文件不存在")
            if dst is None or not os.path.isdir(dst):
                return self._error(400, "目标文件夹不存在")
            if os.path.dirname(src) == dst:
                return self._error(400, "文件已在该文件夹")
            target = unique_path(dst, os.path.basename(src))
            os.replace(src, target)
            return self._json({
                "ok": True,
                "path": os.path.relpath(target, FILES_DIR).replace(os.sep, "/"),
            })
        except ValueError as exc:
            return self._error(400, str(exc))
        except Exception as exc:  # noqa: BLE001
            return self._error(500, "移动失败: %s" % exc)

    # ---------- PUT（上传） ----------
    def do_PUT(self):
        url = urllib.parse.urlsplit(self.path)
        if url.path != "/api/upload":
            return self._error(404, "接口不存在")
        query = urllib.parse.parse_qs(url.query)
        rel = (query.get("dir") or [""])[0]
        name = safe_name((query.get("name") or [""])[0])
        if not name:
            return self._error(400, "文件名为空")
        directory = safe_rel(rel)
        if directory is None or not os.path.isdir(directory):
            return self._error(400, "目录不存在")
        target = unique_path(directory, name)
        tmp = target + ".part"
        try:
            with open(tmp, "wb") as fh:
                self._stream_to(fh, MAX_UPLOAD)
            os.replace(tmp, target)
        except Exception as exc:  # noqa: BLE001
            try:
                os.unlink(tmp)
            except OSError:
                pass
            self.close_connection = True
            return self._error(400, "上传失败: %s" % exc)
        st = os.stat(target)
        return self._json({
            "ok": True,
            "name": os.path.basename(target),
            "path": os.path.relpath(target, FILES_DIR).replace(os.sep, "/"),
            "size": st.st_size,
        })

    # ---------- DELETE ----------
    def do_DELETE(self):
        url = urllib.parse.urlsplit(self.path)
        if url.path == "/api/dir":
            query = urllib.parse.parse_qs(url.query)
            rel = str((query.get("dir") or [""])[0]).replace("\\", "/").strip("/")
            target = safe_rel(rel)
            if target is None or target == FILES_DIR or not os.path.isdir(target):
                return self._error(404, "文件夹不存在")
            try:
                shutil.rmtree(target)
            except OSError as exc:
                return self._error(500, "删除失败: %s" % exc)
            return self._json({"ok": True})
        if url.path.startswith("/api/text/"):
            name = safe_name(url_part(url.path[len("/api/text/"):]))
            target = os.path.join(TEXTS_DIR, name)
            if not name.endswith(".txt") or not os.path.isfile(target):
                return self._error(404, "文本不存在")
            os.unlink(target)
            return self._json({"ok": True})
        if url.path.startswith("/f/"):
            target = safe_rel(url_part(url.path[len("/f/"):]))
            if target is None or target == FILES_DIR or not os.path.exists(target):
                return self._error(404, "文件不存在")
            if os.path.isdir(target):
                try:
                    shutil.rmtree(target)
                except OSError as exc:
                    return self._error(500, "删除失败: %s" % exc)
                return self._json({"ok": True})
            if not os.path.isfile(target):
                return self._error(404, "文件不存在")
            try:
                os.unlink(target)
            except OSError as exc:
                return self._error(500, "删除失败: %s" % exc)
            return self._json({"ok": True})
        return self._error(403, "为保护共享文件，不支持删除文件")


def lan_address():
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.connect(("8.8.8.8", 80))
        addr = sock.getsockname()[0]
        sock.close()
        return addr
    except OSError:
        return "127.0.0.1"


def main():
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    server.daemon_threads = True
    print("局域网共享已启动：http://%s:%d/" % (lan_address(), PORT), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
