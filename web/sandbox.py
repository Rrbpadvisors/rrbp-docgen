"""Browser test copy ("sandbox"): this same app, running inside Pyodide in the viewer's browser.

sandbox/sandbox.js loads Python in the page, calls init() once, then dispatch() for every /api/ request the
screens make. The routes, sign-in, roles, service and engine code are exactly the server's (web/app.py and
docgen/); only the HTTP transport is replaced by a direct call. Data lives in the browser (IndexedDB).

Differences from the server, by design:
- PDFs are not made (no Word or LibreOffice in a browser); "Preview as PDF" shows the Word document instead.
- Two demo accounts exist from the start (see DEMO_USERS), so no setup code is needed.
"""
from __future__ import annotations

import inspect
import json
import mimetypes
import os
import shutil
import traceback
from io import BytesIO
from pathlib import Path
from urllib.parse import parse_qsl

os.environ.setdefault("RRBP_DOCGEN_HOME", "/data")
os.environ.setdefault("DOCGEN_ENV", "sandbox")
os.environ.setdefault("GIT_SHA", "browser")

from fastapi import HTTPException, params  # noqa: E402
from fastapi.routing import APIRoute  # noqa: E402
from starlette.datastructures import UploadFile  # noqa: E402
from starlette.requests import Request  # noqa: E402
from starlette.responses import FileResponse, Response  # noqa: E402

from docgen import ai_client, db as D, paths  # noqa: E402

from . import app as A, auth, service as S  # noqa: E402

DEMO_USERS = [("partner", "Test Partner", "Partner2026", "admin"), ("staff", "Test Staff", "Staff2026a", "staff")]
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
for _ext, _type in ((".docx", DOCX), (".pdf", "application/pdf"), (".zip", "application/zip"),
                    (".png", "image/png"), (".svg", "image/svg+xml")):
    mimetypes.add_type(_type, _ext)      # the browser's Python has a smaller list of file types


def init():
    """Open (or create) the test database and make sure the demo accounts exist."""
    A.startup(print_banner=False)
    db = A.db
    if auth.user_count(db) == 0:
        D.set_user("sandbox")
        for username, name, pw, role in DEMO_USERS:
            auth.create_user(db, username, name, pw, role)
        auth.clear_setup_code()
    db.set_setting("pdf_engine", "none")
    return {"version": A.APP_VERSION, "env": A.ENV}


def reset():
    """Delete every piece of test data (the page reloads afterwards and starts fresh)."""
    try:
        A.db.conn.close()
    except Exception:
        pass
    root = paths.data_dir()
    for child in root.iterdir():
        if child.is_dir():
            shutil.rmtree(child, ignore_errors=True)
        else:
            child.unlink(missing_ok=True)


# ------------------------------------------------------------------ helpers
def _bytes(x) -> bytes:
    if x is None:
        return b""
    if hasattr(x, "to_bytes"):          # a JsProxy of a Uint8Array
        return x.to_bytes()
    return bytes(x)


def _py(x):
    return x.to_py() if hasattr(x, "to_py") else x


def _request(method: str, path: str, query: str, token: str | None) -> Request:
    headers = [(b"host", b"browser-test-copy")]
    if token:
        headers.append((b"cookie", f"{A.COOKIE}={token}".encode()))
    scope = {"type": "http", "method": method, "path": path, "raw_path": path.encode(),
             "query_string": (query or "").encode(), "headers": headers, "client": ("browser-test-copy", 0),
             "server": ("browser-test-copy", 443), "scheme": "https", "root_path": "", "http_version": "1.1"}
    return Request(scope)


def _annotation_name(p: inspect.Parameter) -> str:
    a = p.annotation
    return a if isinstance(a, str) else getattr(a, "__name__", str(a))


def _convert(value: str, p: inspect.Parameter):
    ann = _annotation_name(p).replace(" ", "")
    if ann.startswith("int"):
        return int(value)
    if ann.startswith("float"):
        return float(value)
    return value


def _api_routes(routes):
    """Every APIRoute, also those added with include_router (newer FastAPI keeps them in a wrapper)."""
    for r in routes:
        if isinstance(r, APIRoute):
            yield r
        elif getattr(r, "original_router", None) is not None:
            yield from _api_routes(r.original_router.routes)
        elif getattr(r, "routes", None) and not hasattr(r, "app"):
            yield from _api_routes(r.routes)


def _match(method: str, path: str):
    for route in _api_routes(A.app.router.routes):
        if method in route.methods:
            m = route.path_regex.match(path)
            if m:
                return route, {k: route.param_convertors[k].convert(v) for k, v in m.groupdict().items()}
    return None, None


def _token_from(resp: Response):
    """Return the session token a route set (or '' if it cleared it), None if untouched."""
    for k, v in resp.raw_headers:
        if k.lower() == b"set-cookie":
            cookie = v.decode("latin-1")
            name, _, rest = cookie.partition("=")
            if name.strip() == A.COOKIE:
                value = rest.split(";", 1)[0].strip().strip('"')
                return "" if ("max-age=0" in cookie.lower() or not value) else value
    return None


def _result(status: int, body: bytes, content_type: str, extra_headers=None, token=None) -> dict:
    headers = {"content-type": content_type}
    headers.update(extra_headers or {})
    return {"status": status, "headers": headers, "body": body, "token": token}


def _json(status: int, data, token=None) -> dict:
    return _result(status, json.dumps(data, default=str).encode(), "application/json", token=token)


# ------------------------------------------------------------------ dispatch
async def dispatch(method, path, query, body, form, files, token):
    """One API call from the page -> the same route function the server runs.
    Returns {status, headers, body: bytes, token: str|None|''} (token '' = signed out)."""
    method, path, query = str(method).upper(), str(path), str(query or "")
    D.set_user(None)
    form = _py(form) or {}
    files = [_py(f) for f in (_py(files) or [])]
    try:
        if path == "/api/generate/preview-pdf":         # no PDF engine in a browser: preview the Word file
            await A.current(_request(method, path, query, token))
            payload = json.loads(body or "{}")
            if not payload.get("template_ids"):
                return _json(400, {"detail": "Choose a template first."})
            out = paths.sub("tmp") / "browser_preview.docx"
            S.preview_docx(A.db, payload, out)
            return _result(200, out.read_bytes(), DOCX, {"content-disposition": 'inline; filename="Preview.docx"'})

        route, path_params = _match(method, path)
        if route is None:
            return _json(404, {"detail": f"Not found: {method} {path}"})
        request = _request(method, path, query, token)
        response = Response()
        q = dict(parse_qsl(query, keep_blank_values=True))
        kwargs, user = {}, None
        for name, p in inspect.signature(route.endpoint).parameters.items():
            default = p.default
            ann = _annotation_name(p)
            if name in path_params:          # typed like the real server does (e.g. draft id -> int)
                v = path_params[name]
                kwargs[name] = _convert(v, p) if isinstance(v, str) else v
            elif ann == "Request":
                kwargs[name] = request
            elif ann == "Response":
                kwargs[name] = response
            elif isinstance(default, params.Depends):
                user = await A.current(request)
                if default.dependency is A.admin:
                    user = await A.admin(user)
                kwargs[name] = user
            elif isinstance(default, params.File) and ann.replace(" ", "").startswith("list"):
                kwargs[name] = [UploadFile(file=BytesIO(_bytes(f[2])), filename=str(f[1]))
                                for f in files if str(f[0]) == name]
            elif isinstance(default, params.File):
                match = next((f for f in files if str(f[0]) == name), None)
                if match is None:
                    if default.default is ...:
                        return _json(422, {"detail": f"Missing file: {name}"})
                    kwargs[name] = default.default
                else:
                    kwargs[name] = UploadFile(file=BytesIO(_bytes(match[2])), filename=str(match[1]))
            elif isinstance(default, params.Form):
                kwargs[name] = str(form[name]) if name in form else default.default
            elif name == "body":
                kwargs[name] = json.loads(body) if body else {}
            elif name in q:
                kwargs[name] = _convert(q[name], p)
            elif default is not inspect.Parameter.empty:
                kwargs[name] = default
        result = route.endpoint(**kwargs)
        if inspect.isawaitable(result):
            result = await result
        new_token = _token_from(response)
        if isinstance(result, FileResponse):
            data = Path(result.path).read_bytes()
            hdrs = {k.decode(): v.decode() for k, v in result.raw_headers if k.lower() == b"content-disposition"}
            return _result(200, data, result.media_type or "application/octet-stream", hdrs, new_token)
        if isinstance(result, Response):
            hdrs = {k.decode(): v.decode() for k, v in result.raw_headers if k.lower() == b"content-disposition"}
            return _result(result.status_code, bytes(result.body), result.media_type or "application/octet-stream",
                           hdrs, new_token)
        return _json(200, result, new_token)
    except HTTPException as e:
        return _json(e.status_code, {"detail": e.detail})
    except (ValueError, ai_client.AIError) as e:      # same as the server's handler: a plain message
        return _json(400, {"detail": str(e)})
    except Exception as e:  # show the real error in the page, like the server's log would
        traceback.print_exc()
        return _json(500, {"detail": f"{type(e).__name__}: {e}"})
