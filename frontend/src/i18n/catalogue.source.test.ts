import { readFileSync, readdirSync } from "node:fs";
import { dirname, join, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import * as ts from "typescript";

const sourceRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");

function sourceFiles(directory: string): string[] {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    const path = join(directory, entry.name);
    if (entry.isDirectory()) {
      return sourceFiles(path);
    }
    if (entry.isFile() && entry.name.endsWith(".tsx") && !entry.name.includes(".test.")) {
      return [path];
    }
    return [];
  });
}

function offenders(file: string): string[] {
  const source = readFileSync(file, "utf-8");
  const parsed = ts.createSourceFile(file, source, ts.ScriptTarget.Latest, true, ts.ScriptKind.JSX);
  const found: string[] = [];

  function visit(node: ts.Node): void {
    if (ts.isJsxText(node) && node.getText(parsed).trim() !== "") {
      const position = parsed.getLineAndCharacterOfPosition(node.getStart(parsed));
      found.push(`${relative(sourceRoot, file)}:${position.line + 1} JSX text`);
    }
    if (ts.isJsxAttribute(node)) {
      const name = node.name.getText(parsed);
      if (
        (name === "title" || name === "aria-label" || name === "placeholder") &&
        node.initializer !== undefined &&
        ts.isStringLiteral(node.initializer)
      ) {
        const position = parsed.getLineAndCharacterOfPosition(node.getStart(parsed));
        found.push(`${relative(sourceRoot, file)}:${position.line + 1} ${name} literal`);
      }
    }
    node.forEachChild(visit);
  }

  visit(parsed);
  return found;
}

describe("the catalogue guard", () => {
  it("keeps JSX text and literal accessible names out of App.tsx and the components", () => {
    const files = [join(sourceRoot, "App.tsx"), ...sourceFiles(join(sourceRoot, "components"))];
    const found = files.flatMap(offenders);

    expect(found).toEqual([]);
  });
});
