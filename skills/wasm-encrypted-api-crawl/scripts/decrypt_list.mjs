// wasm-encrypted-api-crawl / scripts/decrypt_list.mjs
// 用法：
//   node decrypt_list.mjs <origin> <glue.js> <bg.wasm> <apiPath> [outJson] [clientId]
// 例：
//   node decrypt_list.mjs https://www.example.com ./wasmglue.js ./wasm_bg.wasm \
//        "/guodong-api/guodong-studio/v1/skills?pageNum=1&pageSize=100" skills.json
//
// 前提：glue.js / _bg.wasm 已按 /wasm/version.json 的 filename 下载并校验为同一 build。

import { readFileSync, writeFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

process.env.NODE_TLS_REJECT_UNAUTHORIZED = "0"; // 沙箱把域名映射到 127.0.0.1 时仍需关闭校验

const [origin, gluePath, wasmPath, apiPath, outJson, clientId] = process.argv.slice(2);
if (!origin || !gluePath || !wasmPath || !apiPath) {
  console.error("usage: node decrypt_list.mjs <origin> <glue.js> <bg.wasm> <apiPath> [outJson] [clientId]");
  process.exit(2);
}

// glue 顶层会读浏览器全局，必须在 import 前 shim
globalThis.window = { location: new URL(origin.endsWith("/") ? origin : origin + "/") };
globalThis.self = globalThis;

const mod = await import(pathToFileURL(gluePath).href);
await mod.default({ module_or_path: readFileSync(wasmPath) });

const headers = {
  "User-Agent":
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
  Accept: "application/json, text/plain, */*",
};
if (clientId) headers.Clientid = clientId;

const url = apiPath.startsWith("http") ? apiPath : origin.replace(/\/$/, "") + apiPath;
const res = await fetch(url, { headers });
const text = await res.text();
const key = res.headers.get("encrypt-key");

let data;
try {
  // 错误路径（401/500）通常是明文 JSON，不需要解密
  data = JSON.parse(text);
} catch {
  if (!key) throw new Error(`响应不是 JSON 且缺少 encrypt-key 响应头，前 200 字：${text.slice(0, 200)}`);
  const plain = mod.decrypt_resp(text, key);
  data = typeof plain === "string" ? JSON.parse(plain) : plain;
}

const rows = Array.isArray(data?.rows) ? data.rows : Array.isArray(data?.data?.rows) ? data.data.rows : null;
console.log(
  JSON.stringify(
    {
      url,
      http: res.status,
      encrypted: !!(key && !String(text).startsWith("{")),
      code: data?.code ?? data?.data?.code ?? null,
      msg: data?.msg ?? data?.message ?? null,
      total: data?.total ?? data?.data?.total ?? null,
      rows: rows ? rows.length : null,
      fields: rows && rows[0] ? Object.keys(rows[0]) : null,
    },
    null,
    1
  )
);

if (outJson) {
  writeFileSync(outJson, JSON.stringify(data, null, 1), "utf8");
  console.log("written:", outJson);
}
