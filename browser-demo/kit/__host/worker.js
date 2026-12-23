// Runs the Python web app in Pyodide and answers the host page's requests.
let handle = null;
let pyodide = null;

async function boot() {
  const cfg = await (await fetch("/__host/demo.json")).json();
  const status = (text) => self.postMessage({ type: "status", text });
  status("Loading Python (WebAssembly)…");
  const { loadPyodide } = await import(cfg.pyodide + "pyodide.mjs");
  pyodide = await loadPyodide({ indexURL: cfg.pyodide, env: { HOME: "/home/pyodide", ...cfg.env } });
  status("Loading packages…");
  const errors = [];
  await pyodide.loadPackage(cfg.packages, { messageCallback: () => {}, errorCallback: (m) => errors.push(m) });
  if (errors.length) throw new Error(errors.join("; "));
  const get = async (path) => {
    const r = await fetch(path);
    if (!r.ok) throw new Error(`${path}: HTTP ${r.status}`);
    return new Uint8Array(await r.arrayBuffer());
  };
  const sitePackages = pyodide.runPython("import site; site.getsitepackages()[0]");
  for (const w of cfg.wheels) pyodide.unpackArchive(await get(`/__host/wheels/${w}`), "wheel", { extractDir: sitePackages });
  status("Loading the app and its demo database…");
  for (const a of cfg.archives) pyodide.unpackArchive(await get(a.url), "zip", { extractDir: a.to });
  for (const f of cfg.files) {
    pyodide.FS.mkdirTree(f.to.split("/").slice(0, -1).join("/"));
    pyodide.FS.writeFile(f.to, await get(f.url));
  }
  status("Starting the app…");
  await pyodide.runPythonAsync(`
import importlib, os, sys
importlib.invalidate_caches()
os.chdir(${JSON.stringify(cfg.cwd)})
sys.path[:0] = ${JSON.stringify(cfg.sys_path)}
${cfg.prelude || ""}
import bridge
bridge.load(${JSON.stringify(cfg.kind)}, ${JSON.stringify(cfg.app)})
`);
  handle = pyodide.globals.get("bridge").handle;
}

const ready = boot().then(
  () => self.postMessage({ type: "ready" }),
  (err) => self.postMessage({ type: "failed", text: String((err && err.message) || err).slice(-600) }),
);

self.onmessage = async (e) => {
  const r = e.data;
  await ready;
  let out;
  try {
    const res = await handle(r.method, r.path, r.query, pyodide.toPy(r.headers), pyodide.toPy(new Uint8Array(r.body)));
    const js = res.toJs({ dict_converter: Object.fromEntries });
    res.destroy();
    const body = new Uint8Array(js.body).buffer;
    out = { type: "response", id: r.id, status: js.status, headers: js.headers, body };
  } catch (err) {
    const body = new TextEncoder().encode("Demo error: " + String((err && err.message) || err).slice(-2000)).buffer;
    out = { type: "response", id: r.id, status: 500, headers: [["content-type", "text/plain; charset=utf-8"]], body };
  }
  self.postMessage(out, [out.body]);
};
