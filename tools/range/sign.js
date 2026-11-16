#!/usr/bin/env node
/**
 * 8899 RangeServer 请求签名(JWT HS256) —— Node.js 等价实现.
 * 算法: base64url(HMAC-SHA256(secret, `${b64u(header)}.${b64u(payload)}`))
 * secret: "range-demo-secret-do-not-reuse"
 *
 * 用法: node sign.js [sub] [role] [tenant]
 *       默认 root admin t0
 */
const crypto = require('crypto');

const SECRET = 'range-demo-secret-do-not-reuse';
const HEADER = { alg: 'HS256', typ: 'JWT' };

const b64u = (buf) =>
  Buffer.from(buf).toString('base64').replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');

function sign(payload) {
  const h = b64u(JSON.stringify(HEADER));
  const p = b64u(JSON.stringify(payload));
  const sig = crypto.createHmac('sha256', SECRET).update(`${h}.${p}`).digest();
  return `${h}.${p}.${b64u(sig)}`;
}

const [sub = 'root', role = 'admin', tenant = 't0'] = process.argv.slice(2);
console.log(sign({ sub, role, tenant }));
