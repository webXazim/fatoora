import assert from "node:assert/strict";
import { readFileSync, existsSync } from "node:fs";
import vm from "node:vm";

const read = (path) => readFileSync(new URL(`../${path}`, import.meta.url), "utf8");
const manifest = JSON.parse(read("public/manifest.webmanifest"));
assert.equal(manifest.name, "CS Fatoora");
assert.equal(manifest.display, "standalone");
assert.equal(manifest.scope, "/");
for (const size of [192, 512]) {
  assert.ok(manifest.icons.some((icon) => icon.sizes === `${size}x${size}` && icon.purpose === "any"));
}
for (const icon of manifest.icons) {
  const data = readFileSync(new URL(`../public${icon.src}`, import.meta.url));
  const [width, height] = icon.sizes.split("x").map(Number);
  assert.equal(data.readUInt32BE(16), width);
  assert.equal(data.readUInt32BE(20), height);
}
const handlers = new Map();
const cached = [];
const cache = { addAll: async (paths) => cached.push(...paths), match: async () => new Response("offline") };
vm.runInNewContext(read("public/fatoora-sw.js"), {
  self: { addEventListener: (type, handler) => handlers.set(type, handler), skipWaiting() {}, location: { origin: "https://docs.example" } },
  caches: { open: async () => cache },
  fetch: async () => { throw new Error("offline"); }, URL, Response,
});
let installation;
handlers.get("install")({ waitUntil: (promise) => { installation = promise; } });
await installation;
assert.deepEqual(cached, ["/offline.html"]);
let fallback;
handlers.get("fetch")({ request: { method: "GET", mode: "navigate", url: "https://docs.example/businesses" }, respondWith: (promise) => { fallback = promise; } });
assert.equal(await (await fallback).text(), "offline");
for (const [path, mode, method] of [["/api/v1/documents/", "navigate", "GET"], ["/media/private.pdf", "navigate", "GET"], ["/accounts/login/", "navigate", "GET"], ["/api/v1/", "cors", "GET"], ["/documents", "navigate", "POST"]]) {
  let intercepted = false;
  handlers.get("fetch")({ request: { method, mode, url: `https://docs.example${path}` }, respondWith: () => { intercepted = true; } });
  assert.equal(intercepted, false, `${path} must bypass the worker`);
}
if (process.argv.includes("--built")) {
  assert.match(read("dist/index.html"), /rel="manifest" href="\/manifest.webmanifest"/);
  for (const path of ["manifest.webmanifest", "fatoora-sw.js", "offline.html", ...manifest.icons.map((icon) => icon.src.slice(1))]) {
    assert.ok(existsSync(new URL(`../dist/${path}`, import.meta.url)), `Missing build file: ${path}`);
  }
}
console.log("CS Fatoora PWA manifest, icon dimensions, offline navigation and data isolation passed.");
