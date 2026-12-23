# Browser demo (no server)

The live demo at <https://elkhoms-learnpath.pages.dev> is the **unchanged FastAPI app** running in the visitor's
browser. Nothing is rewritten for the demo: the same routes, templates, SQLAlchemy models and algorithms answer every
request.

How a page load works:

1. `kit/index.html` starts a Web Worker (`kit/__host/worker.js`) that loads [Pyodide](https://pyodide.org)
   (CPython compiled to WebAssembly), the app's packages and this repo's `app/` and `content/` folders.
2. A Service Worker (`kit/sw.js`) catches every request the app page makes (links, form posts, redirects) and hands
   it to the host page, which keeps the session cookie and passes the request to the worker.
3. `bridge.py` turns the request into an ASGI call to `app.main:app` and sends the response back. Files under
   `/static/` are served as plain files.

Demo-only pieces:

- `wasm_compat.py` supplies `hashlib.scrypt` / `pbkdf2_hmac` (missing from Pyodide's build) from the `cryptography`
  package, and runs anyio's thread offloading inline because WebAssembly has no threads. Both do nothing on CPython.
- `demo_login.py` adds `GET /demo-login`, which signs the session in as the synthetic demo learner so visitors land on
  the dashboard without typing a password. The real app never registers it.
- Each page load creates a fresh SQLite database with `app.seed_demo` (synthetic data) and a random signing key, so
  nothing is shared between visitors and everything resets on reload.

Build and test:

```bash
./browser-demo/build.sh                     # writes browser-demo/dist (static files)
pytest -q browser-demo/test_bridge.py       # bridge + demo sign-in on CPython
```

`dist/` is deployed as static files (Cloudflare Pages direct upload). It needs no build step on the host.
