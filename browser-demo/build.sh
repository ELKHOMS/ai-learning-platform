#!/usr/bin/env bash
# Build the static "runs in your browser" demo of LearnPath into browser-demo/dist.
# The unchanged FastAPI app runs in Pyodide inside a Web Worker; a Service Worker
# routes the page's requests to it. Static files are served as plain files.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
repo="$(dirname "$here")"
out="$here/dist"
rm -rf "$out" && mkdir -p "$out/__host/wheels"
cp -r "$here/kit/." "$out/"
cp "$here/bridge.py" "$here/wasm_compat.py" "$here/demo_login.py" "$out/__host/"
cp -r "$repo/app/static" "$out/static"
(cd "$repo" && zip -qr "$out/__host/app.zip" app content -x '*__pycache__*')
pip download --quiet --no-deps --only-binary=:all: --python-version 3.14 --platform any \
  -r "$here/requirements-wheels.txt" -d "$out/__host/wheels"
python3 - "$out" <<'PY'
import json, os, sys
out = sys.argv[1]
wheels = sorted(f for f in os.listdir(os.path.join(out, "__host", "wheels")) if f.endswith(".whl"))
cfg = {
    "title": "LearnPath",
    "about": "An adaptive learning platform: adaptive quizzes, spaced repetition, a weekly planner and auto-graded SQL.",
    "banner": "LearnPath live demo: the real FastAPI app running in your browser, signed in as a synthetic demo learner.",
    "repo": "https://github.com/ELKHOMS/ai-learning-platform",
    "pyodide": "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/",
    "packages": ["fastapi", "sqlalchemy", "pydantic", "jinja2", "markupsafe", "pyyaml", "scikit-learn",
                 "cryptography", "pillow", "tzdata", "idna"],
    "wheels": wheels,
    "archives": [{"url": "/__host/app.zip", "to": "/home/pyodide/learnpath"}],
    "files": [{"url": "/__host/bridge.py", "to": "/home/pyodide/kit/bridge.py"},
              {"url": "/__host/wasm_compat.py", "to": "/home/pyodide/kit/wasm_compat.py"},
              {"url": "/__host/demo_login.py", "to": "/home/pyodide/kit/demo_login.py"}],
    "env": {"DATABASE_URL": "sqlite:////home/pyodide/learning.db", "CONTENT_DIR": "/home/pyodide/learnpath/content",
            "APP_DEBUG": "0", "SECURE_COOKIES": "0"},
    "cwd": "/home/pyodide/learnpath",
    "sys_path": ["/home/pyodide/kit", "/home/pyodide/learnpath"],
    # A fresh signing key per page load, and the synthetic demo learner created with today's dates.
    "prelude": "import secrets; os.environ['APP_SECRET_KEY'] = secrets.token_urlsafe(32)\nimport wasm_compat\nfrom app import seed_demo; seed_demo.build()\nimport demo_login",
    "kind": "asgi",
    "app": "app.main:app",
    "static": ["/static/"],
    "start": "/demo-login",
}
json.dump(cfg, open(os.path.join(out, "__host", "demo.json"), "w"), indent=1)
PY
du -sh "$out"
