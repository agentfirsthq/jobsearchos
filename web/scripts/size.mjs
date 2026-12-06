import { readdirSync, readFileSync } from "node:fs";
import { gzipSync } from "node:zlib";

const budget = { js: 120 * 1024, css: 20 * 1024 };
const dir = new URL("../dist/assets/", import.meta.url);
const total = { js: 0, css: 0 };
for (const name of readdirSync(dir)) {
  const ext = name.split(".").pop();
  if (!(ext in total)) continue;
  const size = gzipSync(readFileSync(new URL(name, dir))).length;
  total[ext] += size;
  console.log(`${name} ${(size / 1024).toFixed(1)} kB gzip`);
}
let failed = false;
for (const ext of Object.keys(total)) {
  const over = total[ext] > budget[ext];
  failed ||= over;
  console.log(`${ext} total ${(total[ext] / 1024).toFixed(1)} / ${budget[ext] / 1024} kB${over ? " OVER BUDGET" : ""}`);
}
process.exit(failed ? 1 : 0);
