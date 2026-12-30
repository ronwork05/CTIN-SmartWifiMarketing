#!/usr/bin/env node
/**
 * Static check enforcing INV-5 (Zero Vendor Branching) on admin-ui/src/.
 *
 * Mirrors infra/scripts/check_zero_vendor_branching.py for TS/TSX/JS/JSX/MJS/CJS.
 * - Uses TypeScript AST mode when `typescript` is installed in node_modules.
 * - Falls back to comment-stripped lexical mode when running without node_modules
 *   (e.g., CI security-and-invariants job).
 */

import { readdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";
import process from "node:process";

const VENDOR_IDENTIFIERS = new Set([
  "vendor",
  "vendor_code",
  "vendorcode",
  "vendor_name",
  "vendorname",
  "ap_vendor",
  "apvendor",
  "hardware_vendor",
  "hardwarevendor",
]);

const CONCRETE_VENDOR_LITERALS = new Set([
  "hpe_instant_on",
  "aruba_instant_on",
  "cisco_meraki",
  "unifi",
  "mikrotik",
  "ruijie",
]);

const SCAN_EXTENSIONS = new Set([".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"]);
const SKIP_DIRS = new Set(["node_modules", ".next", "out", ".git"]);

function parseArgs(argv) {
  let outputFormat = "text";
  const targets = [];

  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === "--format") {
      const next = argv[i + 1];
      if (next !== "text" && next !== "json") {
        throw new Error(`Invalid --format value: ${next ?? "(missing)"}`);
      }
      outputFormat = next;
      i += 1;
    } else if (arg?.startsWith("--format=")) {
      const val = arg.slice("--format=".length);
      if (val !== "text" && val !== "json") {
        throw new Error(`Invalid --format value: ${val}`);
      }
      outputFormat = val;
    } else if (arg?.startsWith("-")) {
      throw new Error(`Unknown option: ${arg}`);
    } else if (arg) {
      targets.push(arg);
    }
  }

  return {
    outputFormat,
    targets: targets.length > 0 ? targets : ["src"],
  };
}

function collectFiles(targets) {
  const files = [];

  function walk(currentPath) {
    const stat = statSync(currentPath);
    if (stat.isFile()) {
      if (SCAN_EXTENSIONS.has(path.extname(currentPath))) {
        files.push(currentPath);
      }
      return;
    }
    if (!stat.isDirectory()) {
      return;
    }
    const entries = readdirSync(currentPath, { withFileTypes: true }).sort((a, b) =>
      a.name.localeCompare(b.name),
    );
    for (const entry of entries) {
      if (SKIP_DIRS.has(entry.name)) {
        continue;
      }
      walk(path.join(currentPath, entry.name));
    }
  }

  for (const target of targets) {
    walk(path.resolve(target));
  }
  return files;
}

function toDisplayPath(filePath) {
  const rel = path.relative(process.cwd(), filePath);
  return (rel && !rel.startsWith("..") ? rel : filePath).replaceAll(path.sep, "/");
}

function pushUnique(findings, seen, finding) {
  const key = `${finding.rule_id}:${finding.path}:${finding.line}:${finding.col}`;
  if (!seen.has(key)) {
    seen.add(key);
    findings.push(finding);
  }
}

async function loadTypeScript() {
  try {
    const mod = await import("typescript");
    return mod.default ?? mod;
  } catch {
    return null;
  }
}

function scanFileAst(ts, filePath, displayPath) {
  const sourceText = readFileSync(filePath, "utf8");
  const ext = path.extname(filePath);
  let scriptKind = ts.ScriptKind.TS;
  if (ext === ".tsx") scriptKind = ts.ScriptKind.TSX;
  else if (ext === ".jsx") scriptKind = ts.ScriptKind.JSX;
  else if (ext === ".js" || ext === ".mjs" || ext === ".cjs") scriptKind = ts.ScriptKind.JS;

  const sourceFile = ts.createSourceFile(
    displayPath,
    sourceText,
    ts.ScriptTarget.ES2022,
    true,
    scriptKind,
  );
  const findings = [];
  const seen = new Set();

  function lineCol(node) {
    const pos = sourceFile.getLineAndCharacterOfPosition(node.getStart(sourceFile));
    return { line: pos.line + 1, col: pos.character + 1 };
  }

  function isVendorExpr(node) {
    let current = node;
    while (ts.isParenthesizedExpression(current) || ts.isAsExpression(current) || ts.isNonNullExpression(current)) {
      current = current.expression;
    }
    if (ts.isIdentifier(current)) {
      return VENDOR_IDENTIFIERS.has(current.text.toLowerCase());
    }
    if (ts.isPropertyAccessExpression(current)) {
      return VENDOR_IDENTIFIERS.has(current.name.text.toLowerCase());
    }
    return false;
  }

  function isNonEmptyStringLiteral(node) {
    if (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node)) {
      return node.text.length > 0;
    }
    return false;
  }

  function isStringLiteralArray(node) {
    if (!ts.isArrayLiteralExpression(node) || node.elements.length === 0) {
      return false;
    }
    return node.elements.some((el) => isNonEmptyStringLiteral(el));
  }

  function containsVendorExpr(node) {
    let found = false;
    function inner(n) {
      if (found) return;
      if (isVendorExpr(n)) {
        found = true;
        return;
      }
      ts.forEachChild(n, inner);
    }
    inner(node);
    return found;
  }

  function visit(node) {
    // 1. Concrete vendor literals anywhere in UI source (no adapters/ directory in admin-ui/src/).
    if (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node)) {
      const lowered = node.text.trim().toLowerCase();
      if (CONCRETE_VENDOR_LITERALS.has(lowered)) {
        const { line, col } = lineCol(node);
        pushUnique(findings, seen, {
          rule_id: "VENDOR_LITERAL_BRANCH",
          path: displayPath,
          line,
          col,
          message: `Concrete vendor literal '${lowered}' is forbidden in admin-ui/src/.`,
        });
      }
    }

    // 2. Binary comparisons against vendor identifier with non-empty string literal.
    if (ts.isBinaryExpression(node)) {
      const op = node.operatorToken.kind;
      const isCompare =
        op === ts.SyntaxKind.EqualsEqualsEqualsToken ||
        op === ts.SyntaxKind.ExclamationEqualsEqualsToken ||
        op === ts.SyntaxKind.EqualsEqualsToken ||
        op === ts.SyntaxKind.ExclamationEqualsToken;
      if (isCompare) {
        const leftVendor = isVendorExpr(node.left);
        const rightVendor = isVendorExpr(node.right);
        const leftStr = isNonEmptyStringLiteral(node.left);
        const rightStr = isNonEmptyStringLiteral(node.right);
        if ((leftVendor && rightStr) || (rightVendor && leftStr)) {
          const { line, col } = lineCol(node);
          pushUnique(findings, seen, {
            rule_id: "VENDOR_COMPARE",
            path: displayPath,
            line,
            col,
            message: "Comparison against vendor identifier with string literal.",
          });
        }
      }
    }

    // 3. Membership checks via .includes(...) or .has(...) combining vendor identifier and string literal(s).
    if (ts.isCallExpression(node) && ts.isPropertyAccessExpression(node.expression)) {
      const methodName = node.expression.name.text;
      if ((methodName === "includes" || methodName === "has") && node.arguments.length >= 1) {
        const receiver = node.expression.expression;
        const firstArg = node.arguments[0];
        if (firstArg) {
          const vendorInReceiver = containsVendorExpr(receiver);
          const vendorInArg = isVendorExpr(firstArg);
          const strInArg = isNonEmptyStringLiteral(firstArg);
          const strInReceiver = isStringLiteralArray(receiver);
          if ((vendorInReceiver && strInArg) || (strInReceiver && vendorInArg)) {
            const { line, col } = lineCol(node);
            pushUnique(findings, seen, {
              rule_id: "VENDOR_COMPARE",
              path: displayPath,
              line,
              col,
              message: `Membership check '.${methodName}()' branching on vendor identifier.`,
            });
          }
        }
      }
    }

    // 4. switch (<vendor_expr>) { case "...": ... }
    if (ts.isSwitchStatement(node) && isVendorExpr(node.expression)) {
      for (const clause of node.caseBlock.clauses) {
        if (ts.isCaseClause(clause) && isNonEmptyStringLiteral(clause.expression)) {
          const { line, col } = lineCol(clause);
          pushUnique(findings, seen, {
            rule_id: "VENDOR_SWITCH",
            path: displayPath,
            line,
            col,
            message: "switch/case branching on vendor identifier.",
          });
        }
      }
    }

    ts.forEachChild(node, visit);
  }

  visit(sourceFile);
  return findings;
}

function stripCommentsPreserveLines(source) {
  let out = "";
  let i = 0;
  let state = "code"; // code | single | double | template | line_comment | block_comment

  while (i < source.length) {
    const ch = source[i];
    const next = source[i + 1];

    if (state === "code") {
      if (ch === "/" && next === "/") {
        state = "line_comment";
        out += "  ";
        i += 2;
      } else if (ch === "/" && next === "*") {
        state = "block_comment";
        out += "  ";
        i += 2;
      } else if (ch === "'") {
        state = "single";
        out += ch;
        i += 1;
      } else if (ch === '"') {
        state = "double";
        out += ch;
        i += 1;
      } else if (ch === "`") {
        state = "template";
        out += ch;
        i += 1;
      } else {
        out += ch;
        i += 1;
      }
    } else if (state === "line_comment") {
      if (ch === "\n") {
        state = "code";
        out += "\n";
      } else {
        out += " ";
      }
      i += 1;
    } else if (state === "block_comment") {
      if (ch === "*" && next === "/") {
        state = "code";
        out += "  ";
        i += 2;
      } else {
        out += ch === "\n" ? "\n" : " ";
        i += 1;
      }
    } else {
      out += ch;
      if (ch === "\\" && i + 1 < source.length) {
        out += next;
        i += 2;
        continue;
      }
      if (
        (state === "single" && ch === "'") ||
        (state === "double" && ch === '"') ||
        (state === "template" && ch === "`")
      ) {
        state = "code";
      }
      i += 1;
    }
  }

  return out;
}

function scanFileLexical(filePath, displayPath) {
  const raw = readFileSync(filePath, "utf8");
  const cleaned = stripCommentsPreserveLines(raw);
  const lines = cleaned.split(/\r?\n/);
  const findings = [];
  const seen = new Set();

  const vendorIdGroup = Array.from(VENDOR_IDENTIFIERS).join("|");
  const literalGroup = Array.from(CONCRETE_VENDOR_LITERALS).join("|");

  const literalRe = new RegExp(`["'\`](?:${literalGroup})["'\`]`, "gi");
  const compareLeftRe = new RegExp(
    `\\b(?:${vendorIdGroup})\\b\\s*(?:===|!==|==|!=)\\s*["'\`](?!["'\`])[^"'\`]+["'\`]`,
    "gi",
  );
  const compareRightRe = new RegExp(
    `["'\`](?!["'\`])[^"'\`]+["'\`]\\s*(?:===|!==|==|!=)\\s*\\b(?:${vendorIdGroup})\\b`,
    "gi",
  );
  const switchRe = new RegExp(`\\bswitch\\s*\\([^)]*\\b(?:${vendorIdGroup})\\b[^)]*\\)`, "gi");
  const includesRe = new RegExp(
    `\\b(?:${vendorIdGroup})\\b\\s*\\.\\s*(?:includes|has)\\s*\\(\\s*["'\`](?!["'\`])[^"'\`]+["'\`]`,
    "gi",
  );

  lines.forEach((lineText, idx) => {
    const lineNo = idx + 1;
    for (const [ruleId, regex, message] of [
      ["VENDOR_LITERAL_BRANCH", literalRe, "Concrete vendor literal is forbidden in admin-ui/src/."],
      ["VENDOR_COMPARE", compareLeftRe, "Comparison against vendor identifier with string literal."],
      ["VENDOR_COMPARE", compareRightRe, "Comparison against vendor identifier with string literal."],
      ["VENDOR_COMPARE", includesRe, "Membership check branching on vendor identifier."],
      ["VENDOR_SWITCH", switchRe, "switch statement branching on vendor identifier."],
    ]) {
      regex.lastIndex = 0;
      let match;
      while ((match = regex.exec(lineText)) !== null) {
        pushUnique(findings, seen, {
          rule_id: ruleId,
          path: displayPath,
          line: lineNo,
          col: match.index + 1,
          message,
        });
      }
    }
  });

  return findings;
}

async function main() {
  let parsed;
  try {
    parsed = parseArgs(process.argv.slice(2));
  } catch (err) {
    console.error(`ERROR: ${err instanceof Error ? err.message : String(err)}`);
    process.exit(1);
  }

  let files;
  try {
    files = collectFiles(parsed.targets);
  } catch (err) {
    if (parsed.outputFormat === "json") {
      console.log(JSON.stringify({ status: "FAIL", error: String(err), findings: [] }));
    } else {
      console.error(`ERROR: ${err instanceof Error ? err.message : String(err)}`);
    }
    process.exit(1);
  }

  if (files.length === 0) {
    const message = "No source files found to scan (fail-closed).";
    if (parsed.outputFormat === "json") {
      console.log(JSON.stringify({ status: "FAIL", error: message, files_scanned: 0, findings: [] }));
    } else {
      console.error(`ERROR: ${message}`);
    }
    process.exit(1);
  }

  const ts = await loadTypeScript();
  const mode = ts ? "ast" : "lexical";
  const allFindings = [];

  for (const filePath of files) {
    const displayPath = toDisplayPath(filePath);
    const fileFindings = ts
      ? scanFileAst(ts, filePath, displayPath)
      : scanFileLexical(filePath, displayPath);
    allFindings.push(...fileFindings);
  }

  const status = allFindings.length === 0 ? "PASS" : "FAIL";
  if (parsed.outputFormat === "json") {
    console.log(
      JSON.stringify(
        {
          status,
          mode,
          files_scanned: files.length,
          finding_count: allFindings.length,
          findings: allFindings,
        },
        null,
        2,
      ),
    );
  } else {
    console.log(`STATUS: ${status}`);
    console.log(`MODE: ${mode}`);
    console.log(`FILES_SCANNED: ${files.length}`);
    console.log(`FINDINGS: ${allFindings.length}`);
    for (const f of allFindings) {
      console.log(`  - [${f.rule_id}] ${f.path}:${f.line}:${f.col}: ${f.message}`);
    }
  }

  process.exit(allFindings.length === 0 ? 0 : 1);
}

await main();
