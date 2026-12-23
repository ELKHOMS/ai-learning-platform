// Host page: starts the Python app in a Web Worker, registers the Service Worker
// that routes the iframe's requests to it, and keeps the app's cookies.
(async function () {
  const $ = (id) => document.getElementById(id);
  const cfg = await (await fetch("/__host/demo.json")).json();
  document.title = cfg.title + " · live demo";
  $("name").textContent = cfg.title;
  $("about").textContent = cfg.about || "";
  $("links").innerHTML = `Code: <a href="${cfg.repo}">${cfg.repo.replace("https://", "")}</a>`;
  $("banner-text").textContent = cfg.banner || "Live demo running in your browser (synthetic data).";
  $("banner-code").href = cfg.repo;
  $("banner-hide").onclick = (e) => { e.preventDefault(); $("banner").hidden = true; };
  const steps = ["Loading Python (WebAssembly)…", "Loading packages…", "Loading the app and its demo database…", "Starting the app…"];
  const status = (text, error) => {
    $("status").innerHTML = error ? `<span class="error">${text}</span>` : `<strong>${text}</strong>`;
    const i = steps.indexOf(text);
    if (i >= 0) $("progress").style.width = `${15 + i * 25}%`;
  };

  if (!("serviceWorker" in navigator)) { status("This browser cannot run the demo (no Service Workers). Try a recent Chrome, Edge or Firefox.", true); return; }

  // ---- cookie jar (a Service Worker cannot set cookies, so the host keeps them)
  const jar = new Map();
  function storeCookies(headers) {
    for (const [k, v] of headers) {
      if (k.toLowerCase() !== "set-cookie") continue;
      const [pair, ...attrs] = v.split(";");
      const eq = pair.indexOf("=");
      const name = pair.slice(0, eq).trim(), value = pair.slice(eq + 1).trim();
      const a = Object.fromEntries(attrs.map((s) => { const i = s.indexOf("="); return i < 0 ? [s.trim().toLowerCase(), ""] : [s.slice(0, i).trim().toLowerCase(), s.slice(i + 1).trim()]; }));
      const expired = a["max-age"] !== undefined ? Number(a["max-age"]) <= 0 : a.expires ? Date.parse(a.expires) < Date.now() : false;
      if (expired) jar.delete(name); else jar.set(name, value);
    }
  }

  // ---- the Python app in a Web Worker
  const worker = new Worker("/__host/worker.js", { type: "module" });
  const pending = new Map();
  let nextId = 1;
  const ready = new Promise((resolve, reject) => {
    worker.onmessage = (e) => {
      const m = e.data;
      if (m.type === "status") status(m.text);
      else if (m.type === "ready") resolve();
      else if (m.type === "failed") reject(new Error(m.text));
      else if (m.type === "response") { pending.get(m.id)?.(m); pending.delete(m.id); }
    };
    worker.onerror = (e) => reject(new Error(e.message || "worker error"));
  });

  navigator.serviceWorker.addEventListener("message", async (e) => {
    const m = e.data;
    if (!m || m.type !== "demo-request") return;
    const port = e.ports[0];
    try {
      await ready;
      const url = new URL(m.url);
      const headers = m.headers.filter(([k]) => k.toLowerCase() !== "cookie");
      if (jar.size) headers.push(["cookie", [...jar].map(([k, v]) => `${k}=${v}`).join("; ")]);
      const id = nextId++;
      const res = await new Promise((resolve) => {
        pending.set(id, resolve);
        worker.postMessage({ id, method: m.method, path: url.pathname, query: url.search.slice(1), headers, body: m.body }, [m.body]);
      });
      storeCookies(res.headers);
      port.postMessage({ status: res.status, headers: res.headers, body: res.body }, [res.body]);
    } catch (err) {
      port.postMessage({ status: 500, headers: [["content-type", "text/plain"]], body: new TextEncoder().encode(String(err)).buffer });
    }
  });

  try {
    await navigator.serviceWorker.register("/sw.js", { scope: "/" });
    await navigator.serviceWorker.ready;
    await ready;
  } catch (err) {
    status("The demo could not start: " + err.message, true);
    return;
  }

  const frame = $("app");
  const start = location.pathname + location.search;
  frame.addEventListener("load", () => {
    try {
      const l = frame.contentWindow.location;
      history.replaceState(null, "", l.pathname + l.search + l.hash);
      if (frame.contentDocument.title) document.title = frame.contentDocument.title;
    } catch { /* cross-origin page: leave the address bar alone */ }
  });
  frame.src = start === "/" || start === "/index.html" ? (cfg.start || "/") : start;
  frame.hidden = false;
  $("boot").hidden = true;
  $("banner").hidden = false;
})();
