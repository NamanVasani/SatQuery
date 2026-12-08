// Test helper (with: node --import ./scripts/cloudflare_stub.mjs). Serves the built frontend over a Unix socket: static files from dist/client, the rest via the Worker's fetch().
import http from "node:http"; import fs from "node:fs"; import path from "node:path";
const [root, sock] = process.argv.slice(2);
const worker = (await import(path.join(root, "dist/server/index.js"))).default;
const client = path.join(root, "dist/client");
const types = { ".js": "text/javascript", ".css": "text/css", ".json": "application/json", ".geojson": "application/json", ".png": "image/png", ".svg": "image/svg+xml", ".woff2": "font/woff2", ".jpg": "image/jpeg", ".ico": "image/x-icon", ".webp": "image/webp" };
const env = { ASSETS: { fetch: async (req) => { const u = new URL(req.url); const f = path.join(client, decodeURIComponent(u.pathname)); return fs.existsSync(f) && fs.statSync(f).isFile() ? new Response(fs.readFileSync(f), { headers: { "content-type": types[path.extname(f)] ?? "application/octet-stream" } }) : new Response("not found", { status: 404 }); } } };
try { fs.unlinkSync(sock); } catch {}
http.createServer(async (req, res) => {
  try {
    const url = new URL(req.url, "http://127.0.0.1:3000");
    const file = path.join(client, decodeURIComponent(url.pathname));
    if (url.pathname !== "/" && fs.existsSync(file) && fs.statSync(file).isFile()) {
      res.writeHead(200, { "content-type": types[path.extname(file)] ?? "application/octet-stream" }); res.end(fs.readFileSync(file)); return;
    }
    const chunks = []; for await (const c of req) chunks.push(c);
    const request = new Request(url, { method: req.method, headers: req.headers, body: ["GET", "HEAD"].includes(req.method) ? undefined : Buffer.concat(chunks) });
    const response = await worker.fetch(request, env, { waitUntil() {}, passThroughOnException() {} });
    const headers = {}; response.headers.forEach((v, k) => { headers[k] = v; });
    res.writeHead(response.status, headers); res.end(Buffer.from(await response.arrayBuffer()));
  } catch (e) { res.writeHead(500); res.end(String(e?.stack ?? e)); }
}).listen(sock, () => console.log("ready", sock));
