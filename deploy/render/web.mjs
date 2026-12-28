// Page server for the small Render machine: renders the built website with plain Node (about 90 MB)
// instead of wrangler (several hundred MB). nginx serves the built files; this answers the pages.
// Start: node --import ./cloudflare_stub.mjs web.mjs <app folder> <port>
import http from "node:http";
import fs from "node:fs/promises";
import path from "node:path";
import { Readable } from "node:stream";
import { pipeline } from "node:stream/promises";

const [root, port] = process.argv.slice(2);
const worker = (await import(path.join(root, "dist/server/index.js"))).default;
const client = path.join(root, "dist/client");
const types = { ".js": "text/javascript", ".css": "text/css", ".json": "application/json", ".geojson": "application/json", ".png": "image/png", ".svg": "image/svg+xml", ".woff2": "font/woff2", ".jpg": "image/jpeg", ".ico": "image/x-icon", ".webp": "image/webp" };
const env = {
  ASSETS: {
    async fetch(req) {
      const file = path.join(client, path.normalize(decodeURIComponent(new URL(req.url).pathname)));
      if (!file.startsWith(client + path.sep)) return new Response("not found", { status: 404 });
      try {
        return new Response(await fs.readFile(file), { headers: { "content-type": types[path.extname(file)] ?? "application/octet-stream" } });
      } catch {
        return new Response("not found", { status: 404 });
      }
    },
  },
};
const ctx = { waitUntil() {}, passThroughOnException() {} };

http.createServer(async (req, res) => {
  try {
    if (req.method !== "GET" && req.method !== "HEAD") { res.writeHead(405).end(); return; }
    const request = new Request(new URL(req.url, "http://" + (req.headers.host ?? "localhost")), { method: req.method, headers: req.headers });
    const response = await worker.fetch(request, env, ctx);
    res.writeHead(response.status, Object.fromEntries(response.headers));
    if (response.body && req.method === "GET") await pipeline(Readable.fromWeb(response.body), res);
    else res.end();
  } catch (error) {
    if (error?.code === "ERR_STREAM_PREMATURE_CLOSE") return; // the visitor left
    console.error("page error", req.url, error);
    if (!res.headersSent) res.writeHead(500, { "content-type": "text/plain" });
    res.end("This page could not be opened. Please try again.");
  }
}).listen(Number(port), "127.0.0.1", () => console.log("website ready"));
