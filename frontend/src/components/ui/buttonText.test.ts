import { readFileSync, readdirSync } from "node:fs";
import { dirname, join, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import * as ts from "typescript";

const sourceRoot = resolve(dirname(fileURLToPath(import.meta.url)), "../..");

const filesWithTextButtons = new Set([
  // The "More" pagination button at the bottom of Hub search results (owner, 2026-12-12).
  "components/add/AddEntry.tsx",
  // Sortable column header buttons in the Library table (owner, 2026-12-12).
  "components/library/LibraryTable.tsx",
  // A Hub search result is one large clickable region, so its Button holds
  // repository text by nature rather than a hand-written action label.
  "components/add/HubSearchResults.tsx",
  // The file disclosure's whole heading row is its click target, so the
  // heading text belongs to the Button that toggles the list.
  "components/add/FilePicker.tsx",
  "components/library/ModelDetails.tsx",
  "components/library/EditFieldForm.tsx",
  // The words of a destructive confirmation (owner, 2026-12-09).
  "components/ui/ConfirmDialog.tsx",
  // The download hours modal (owner, 2026-12-19): Apply is the form's submit
  // and Close ends the editing; only Apply saves.
  "components/DownloadHoursDialog.tsx",
]);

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

function buttonTextOffenders(source: string): number[] {
  const parsed = ts.createSourceFile(
    "component.tsx",
    source,
    ts.ScriptTarget.Latest,
    true,
    ts.ScriptKind.JSX,
  );
  const lines: number[] = [];

  function visit(node: ts.Node): void {
    if (ts.isJsxElement(node)) {
      const name = node.openingElement.tagName.getText(parsed);
      if (name === "Button" || name === "IconButton") {
        const hasTextChild = node.children.some((child) => {
          if (ts.isJsxText(child)) {
            return child.getText(parsed).trim() !== "";
          }
          return ts.isJsxExpression(child) && child.expression !== undefined;
        });
        if (hasTextChild) {
          lines.push(parsed.getLineAndCharacterOfPosition(node.getStart(parsed)).line + 1);
        }
      }
    }
    node.forEachChild(visit);
  }

  visit(parsed);
  return lines;
}

describe("the button label guard", () => {
  it("keeps Button text to submits, retries, confirmations and disclosure headings", () => {
    const files = [join(sourceRoot, "App.tsx"), ...sourceFiles(join(sourceRoot, "components"))];
    const offenders = files
      .filter((file) => !filesWithTextButtons.has(relative(sourceRoot, file)))
      .flatMap((file) =>
        buttonTextOffenders(readFileSync(file, "utf-8")).map(
          (line) => `${relative(sourceRoot, file)}:${line}`,
        ),
      );

    expect(offenders).toEqual([]);
  });

  it("rejects text on an otherwise icon-shaped action", () => {
    expect(buttonTextOffenders('<IconButton icon={icon}>{"Pause"}</IconButton>')).toEqual([1]);
    expect(buttonTextOffenders("<Button>Retry</Button>")).toEqual([1]);
    expect(buttonTextOffenders("<Button icon={icon} />")).toEqual([]);
  });
});
