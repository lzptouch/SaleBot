#!/usr/bin/env node
/** 前端架构边界门禁：跨 feature 导入禁令、网络原语收敛与共享包方向守护。 */
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative, resolve, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const FRONTEND = resolve(dirname(fileURLToPath(import.meta.url)), "..");

function walk(dir) {
  const out = [];
  for (const entry of readdirSync(dir)) {
    if (entry === "node_modules" || entry === "dist" || entry === "test-results") continue;
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) out.push(...walk(full));
    else if (/\.(ts|tsx)$/.test(entry) && !entry.endsWith(".test.ts") && !entry.endsWith(".d.ts")) out.push(full);
  }
  return out;
}

const violations = [];
const files = [...walk(join(FRONTEND, "apps")), ...walk(join(FRONTEND, "packages"))];

for (const file of files) {
  const rel = relative(FRONTEND, file);
  const src = readFileSync(file, "utf8");

  if (rel.startsWith("apps/")) {
    // 移动端无法使用浏览器版 api-client/ws-client；只允许受控传输适配目录直接使用原生网络原语。
    const mobileTransport = rel.startsWith("apps/user-mobile/src/shared/api/")
      || rel.startsWith("apps/user-mobile/src/shared/realtime/");
    if (!mobileTransport) {
      if (/\bfetch\s*\(/.test(src)) violations.push(`${rel}: 禁止裸 fetch，请使用共享网络适配层`);
      if (/\bnew\s+WebSocket\s*\(/.test(src)) violations.push(`${rel}: 禁止裸 new WebSocket，请使用共享实时适配层`);
    }
  }
  if (rel.startsWith("packages/ui/") && /@salebot\/(user|agent|reviewer|admin)-web/.test(src)) {
    violations.push(`${rel}: 共享 UI 包禁止依赖业务应用`);
  }

  const featMatch = rel.match(/^apps\/([^/]+)\/src\/features\/([^/]+)\//);
  const importRe = /(?:import|export)\s+(?:[^"']*?\s+from\s+)?["'](\.[^"']+)["']/g;
  for (const match of src.matchAll(importRe)) {
    const spec = match[1];
    if (featMatch) {
      const target = resolve(dirname(file), spec).replace(/\\/g, "/");
      // 只检查落在 features/<name>/ 下的目标；shared/ 是公共目录，不算 feature 私连
      const cross = target.match(new RegExp(`^apps/${featMatch[1]}/src/features/([^/]+)/`));
      if (cross && cross[1] !== featMatch[2]) {
        violations.push(`${rel}: 跨 feature 私连 ${featMatch[2]} -> ${cross[1]}（请下沉到 shared/ 或由 app/ 组合）`);
      }
    }
  }
}

if (violations.length) {
  console.error(`check_boundaries: 违规 ${violations.length} 处`);
  for (const v of violations) console.error("  VIOLATION:", v);
  process.exit(1);
}
console.log(`check_boundaries: 检查 ${files.length} 个文件，违规 0 处`);
