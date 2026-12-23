"""Serve an unchanged Python web app (ASGI or WSGI) from inside the browser.

The page's Service Worker sends each request here (through the host page and a
Web Worker running Pyodide); ``handle`` dispatches it into the app and returns
status, headers and body. See README.md in this folder.
"""
from __future__ import annotations

import importlib
import io
import sys
from urllib.parse import unquote

import wasm_compat  # noqa: F401  (patches hashlib/anyio before the app is imported)

_app = None
_kind = None


def load(kind: str, target: str) -> None:
    """kind: "asgi" or "wsgi"; target: "package.module:attribute"."""
    global _app, _kind
    module, attr = target.split(":")
    _app = getattr(importlib.import_module(module), attr)
    _kind = kind


async def handle(method: str, path: str, query: str, headers: list, body: bytes) -> dict:
    headers = [(str(k).lower(), str(v)) for k, v in headers]
    body = bytes(body)
    if _kind == "wsgi":
        return _wsgi(method, path, query, headers, body)
    return await _asgi(method, path, query, headers, body)


async def _asgi(method, path, query, headers, body):
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method.upper(),
             "scheme": "https", "path": unquote(path), "raw_path": path.encode(), "query_string": query.encode(),
             "root_path": "", "headers": [(k.encode(), v.encode()) for k, v in headers],
             "client": ("127.0.0.1", 0), "server": (dict(headers).get("host", "browser"), 443)}
    sent = False

    async def receive():
        nonlocal sent
        if sent:
            return {"type": "http.disconnect"}
        sent = True
        return {"type": "http.request", "body": body, "more_body": False}

    out = {"status": 500, "headers": [], "body": b""}
    chunks: list[bytes] = []

    async def send(message):
        if message["type"] == "http.response.start":
            out["status"] = message["status"]
            out["headers"] = [(k.decode("latin-1"), v.decode("latin-1")) for k, v in message.get("headers", [])]
        elif message["type"] == "http.response.body":
            chunks.append(message.get("body", b""))

    await _app(scope, receive, send)
    out["body"] = b"".join(chunks)
    return out


def _wsgi(method, path, query, headers, body):
    hmap = dict(headers)
    host = hmap.get("host", "localhost")
    environ = {
        "REQUEST_METHOD": method.upper(), "SCRIPT_NAME": "", "PATH_INFO": unquote(path), "QUERY_STRING": query,
        "SERVER_NAME": host.split(":")[0], "SERVER_PORT": "443", "SERVER_PROTOCOL": "HTTP/1.1",
        "REMOTE_ADDR": "127.0.0.1", "CONTENT_TYPE": hmap.get("content-type", ""),
        "CONTENT_LENGTH": str(len(body)) if body else "", "wsgi.version": (1, 0), "wsgi.url_scheme": "https",
        "wsgi.input": io.BytesIO(body), "wsgi.errors": sys.stderr, "wsgi.multithread": False,
        "wsgi.multiprocess": False, "wsgi.run_once": False,
    }
    for k, v in headers:
        if k not in ("content-type", "content-length"):
            environ["HTTP_" + k.upper().replace("-", "_")] = v
    out = {"status": 500, "headers": []}

    def start_response(status, response_headers, exc_info=None):
        out["status"] = int(status.split()[0])
        out["headers"] = [(str(k), str(v)) for k, v in response_headers]
        return lambda data: None

    result = _app(environ, start_response)
    try:
        out["body"] = b"".join(result)
    finally:
        if hasattr(result, "close"):
            result.close()
    return out
