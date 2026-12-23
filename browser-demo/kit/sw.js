// Service Worker: hands the app's requests (inside the demo iframe) to the Python
// app running in the host page's Web Worker. Static files still come from the network.
const CONFIG = { passthrough: ["/__host/", "/sw.js"] };
let staticPrefixes = null;

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));

async function prefixes() {
  if (!staticPrefixes) {
    try { staticPrefixes = (await (await fetch("/__host/demo.json")).json()).static || []; } catch { staticPrefixes = []; }
  }
  return staticPrefixes;
}

async function findHost() {
  const all = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
  return all.find((c) => c.frameType === "top-level" && new URL(c.url).origin === self.location.origin);
}

const DROP = new Set(["x-frame-options", "content-security-policy", "set-cookie", "content-length", "content-encoding"]);

async function relay(request) {
  const body = ["GET", "HEAD"].includes(request.method) ? new ArrayBuffer(0) : await request.arrayBuffer();
  const headers = [...request.headers.entries()];
  if (request.referrer && request.referrer !== "about:client") headers.push(["referer", request.referrer]);
  if (!["GET", "HEAD"].includes(request.method)) headers.push(["origin", self.location.origin]);
  headers.push(["host", self.location.host]);
  const host = await findHost();
  if (!host) return new Response("The demo is not running in this tab. Open the site's home page.", { status: 503 });
  const res = await new Promise((resolve) => {
    const ch = new MessageChannel();
    ch.port1.onmessage = (ev) => resolve(ev.data);
    host.postMessage({ type: "demo-request", method: request.method, url: request.url, headers, body }, [ch.port2, ]);
  });
  const location = res.headers.find(([k]) => k.toLowerCase() === "location");
  if (res.status >= 300 && res.status < 400 && location) {
    const code = [301, 302, 303, 307, 308].includes(res.status) ? res.status : 302;
    return Response.redirect(new URL(location[1], request.url).href, code);
  }
  const out = new Headers();
  for (const [k, v] of res.headers) if (!DROP.has(k.toLowerCase())) out.append(k, v);
  const nullBody = [101, 204, 205, 304].includes(res.status) || request.method === "HEAD";
  return new Response(nullBody ? null : res.body, { status: res.status, headers: out });
}

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (url.origin !== self.location.origin) return;
  if (CONFIG.passthrough.some((p) => url.pathname.startsWith(p))) return;
  if (event.request.mode === "navigate" && event.request.destination === "document") return; // the host page itself
  event.respondWith((async () => {
    if ((await prefixes()).some((p) => url.pathname.startsWith(p))) return fetch(event.request);
    return relay(event.request);
  })());
});
