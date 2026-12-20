import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const desktopRoot = path.resolve(__dirname, "..");
const srcRoot = path.join(desktopRoot, "src");
const formatCheckOnly = process.argv.includes("--format-check");

const FORBIDDEN_PATTERNS = [
  { name: "eval()", regex: /\beval\s*\(/ },
  { name: "new Function()", regex: /\bnew\s+Function\s*\(/ },
  { name: "dangerouslySetInnerHTML", regex: /\bdangerouslySetInnerHTML\b/ },
  { name: "console.log()", regex: /\bconsole\.log\s*\(/ },
  { name: "debugger statement", regex: /^\s*debugger\s*;?\s*$/m },
];

function walkFiles(dir) {
  const out = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      out.push(...walkFiles(full));
    } else if (/\.(ts|tsx|css)$/.test(entry.name)) {
      out.push(full);
    }
  }
  return out;
}

const files = walkFiles(srcRoot);
const errors = [];

for (const filePath of files) {
  const rel = path.relative(desktopRoot, filePath);
  const raw = fs.readFileSync(filePath);
  const text = raw.toString("utf-8");

  if (formatCheckOnly) {
    if (/\.(ts|tsx)$/.test(filePath)) {
      const lines = text.split(/\r?\n/);
      for (let i = 0; i < lines.length; i += 1) {
        if (/^\t/.test(lines[i])) {
          errors.push(`${rel}:${i + 1}: tab indentation found (use spaces)`);
        }
        if (/[ \t]+$/.test(lines[i])) {
          errors.push(`${rel}:${i + 1}: trailing whitespace`);
        }
      }
    }
    if (text.includes("\uFFFD")) {
      errors.push(`${rel}: invalid UTF-8 replacement character detected`);
    }
  } else {
    if (rel.includes("generated_schemas.ts")) continue;
    for (const rule of FORBIDDEN_PATTERNS) {
      if (rule.regex.test(text)) {
        errors.push(`${rel}: forbidden pattern ${rule.name}`);
      }
    }
  }
}

if (errors.length > 0) {
  for (const err of errors) {
    console.error(`[desktop-lint] ${err}`);
  }
  process.exit(1);
}

console.log(
  `[desktop-${formatCheckOnly ? "format" : "lint"}-ok] Checked ${files.length} source files.`,
);
