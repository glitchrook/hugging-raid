import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const sourceRoot = dirname(fileURLToPath(import.meta.url));
const stylesheet = readFileSync(join(sourceRoot, "styles.css"), "utf-8");

/** The rules of the small-screen mode (800px and below), alone. */
function narrowBlock(): string {
  const block = stylesheet.match(/@media \(max-width: 799px\) \{([\s\S]*?)\n\}/)?.[1];
  if (block === undefined) {
    throw new Error("No small-screen block (max-width: 799px) in styles.css");
  }
  return block;
}

const namedColours = [
  "aliceblue",
  "antiquewhite",
  "aqua",
  "aquamarine",
  "azure",
  "beige",
  "bisque",
  "black",
  "blanchedalmond",
  "blue",
  "blueviolet",
  "brown",
  "burlywood",
  "cadetblue",
  "chartreuse",
  "chocolate",
  "coral",
  "cornflowerblue",
  "cornsilk",
  "crimson",
  "cyan",
  "darkblue",
  "darkcyan",
  "darkgoldenrod",
  "darkgray",
  "darkgreen",
  "darkgrey",
  "darkkhaki",
  "darkmagenta",
  "darkolivegreen",
  "darkorange",
  "darkorchid",
  "darkred",
  "darksalmon",
  "darkseagreen",
  "darkslateblue",
  "darkslategray",
  "darkslategrey",
  "darkturquoise",
  "darkviolet",
  "deeppink",
  "deepskyblue",
  "dimgray",
  "dimgrey",
  "dodgerblue",
  "firebrick",
  "floralwhite",
  "forestgreen",
  "fuchsia",
  "gainsboro",
  "ghostwhite",
  "gold",
  "goldenrod",
  "gray",
  "green",
  "greenyellow",
  "grey",
  "honeydew",
  "hotpink",
  "indianred",
  "indigo",
  "ivory",
  "khaki",
  "lavender",
  "lavenderblush",
  "lawngreen",
  "lemonchiffon",
  "lightblue",
  "lightcoral",
  "lightcyan",
  "lightgoldenrodyellow",
  "lightgray",
  "lightgreen",
  "lightgrey",
  "lightpink",
  "lightsalmon",
  "lightseagreen",
  "lightskyblue",
  "lightslategray",
  "lightslategrey",
  "lightsteelblue",
  "lightyellow",
  "lime",
  "limegreen",
  "linen",
  "magenta",
  "maroon",
  "mediumaquamarine",
  "mediumblue",
  "mediumorchid",
  "mediumpurple",
  "mediumseagreen",
  "mediumslateblue",
  "mediumspringgreen",
  "mediumturquoise",
  "mediumvioletred",
  "midnightblue",
  "mintcream",
  "mistyrose",
  "moccasin",
  "navajowhite",
  "navy",
  "oldlace",
  "olive",
  "olivedrab",
  "orange",
  "orangered",
  "orchid",
  "palegoldenrod",
  "palegreen",
  "paleturquoise",
  "palevioletred",
  "papayawhip",
  "peachpuff",
  "peru",
  "pink",
  "plum",
  "powderblue",
  "purple",
  "rebeccapurple",
  "red",
  "rosybrown",
  "royalblue",
  "saddlebrown",
  "salmon",
  "sandybrown",
  "seagreen",
  "seashell",
  "sienna",
  "silver",
  "skyblue",
  "slateblue",
  "slategray",
  "slategrey",
  "snow",
  "springgreen",
  "steelblue",
  "tan",
  "teal",
  "thistle",
  "tomato",
  "turquoise",
  "violet",
  "wheat",
  "white",
  "whitesmoke",
  "yellow",
  "yellowgreen",
];

const colourLiteral = new RegExp(
  `#[0-9a-f]{3,8}\\b|rgba?\\(|hsla?\\(|\\b(?:${namedColours.join("|")})(?![\\w-])`,
  "gi",
);

function outsidePalettes(css: string): string {
  return css.replace(/html\[data-theme="(?:light|dark)"\]\s*\{[^}]*\}/g, "");
}

function withoutComments(css: string): string {
  return css.replace(/\/\*[\s\S]*?\*\//g, "");
}

function declarationMatches(css: string): Array<{ property: string; value: string }> {
  return [...css.matchAll(/([a-zA-Z-]+)\s*:\s*([^;{}]+);/g)].map((match) => ({
    property: match[1].toLowerCase(),
    value: match[2].trim(),
  }));
}

function ruleMatches(css: string): Array<{ selector: string; body: string }> {
  return [...css.matchAll(/([^{}]+)\{([^{}]*)\}/g)].map((match) => ({
    selector: match[1].trim(),
    body: match[2],
  }));
}

const pillSelectors = [
  /^progress$/u,
  /^progress::-webkit-progress-(?:bar|value)$/u,
  /^progress::-moz-progress-bar$/u,
  // Hub search tags label content; they are not controls or state badges.
  /^\.hub-tag$/u,
  // The storage bar is a progress bar's track: the archive against the disk.
  /^\.storage-track$/u,
];

function radiusPillViolations(css: string): string[] {
  return ruleMatches(css)
    .filter(
      (rule) =>
        rule.body.includes("var(--radius-pill)") &&
        !pillSelectors.some((pattern) => pattern.test(rule.selector)),
    )
    .map((rule) => `border-radius uses --radius-pill outside the allowed rules: ${rule.selector}`);
}

function isSpacingProperty(property: string): boolean {
  return (
    property === "gap" ||
    property === "row-gap" ||
    property === "column-gap" ||
    property === "padding" ||
    property.startsWith("padding-") ||
    property === "margin" ||
    property.startsWith("margin-")
  );
}

function spacingViolation(property: string, value: string): string | null {
  for (const token of value.split(/[\s,]+/)) {
    if (token === "" || token === "auto" || token.startsWith("var(")) {
      continue;
    }
    if (/^[+-]?(?:\d+\.?\d*|\.\d+)(?:rem|px|em|%)?$/.test(token)) {
      if (token !== "0") {
        return `${property}: ${value} uses "${token}" instead of 0 or var(--space-*)`;
      }
    }
  }
  return null;
}

function findTokenViolations(css: string): string[] {
  const checked = withoutComments(outsidePalettes(css));
  const violations: string[] = [];
  violations.push(...radiusPillViolations(checked));

  for (const match of checked.matchAll(colourLiteral)) {
    violations.push(`colour literal outside the palettes: ${match[0]}`);
  }

  for (const { property, value } of declarationMatches(checked)) {
    if (isSpacingProperty(property)) {
      const violation = spacingViolation(property, value);
      if (violation !== null) {
        violations.push(violation);
      }
    }

    if (property === "font-size" && !/^var\(--text-(?:2xs|xs|sm|md|lg|xl)\)$/.test(value)) {
      violations.push(`font-size: ${value} is not a var(--text-*) token`);
    }

    if (property === "border-radius" && !/^(?:0|50%|var\(--radius-[a-z]+\))$/.test(value)) {
      violations.push(`border-radius: ${value} is not 0, 50% or a var(--radius-*) token`);
    }
  }

  return violations;
}

describe("the stylesheet token guard", () => {
  it("accepts the real stylesheet, including its breakpoints", () => {
    expect(findTokenViolations(stylesheet)).toEqual([]);
  });

  it("keeps the library and model detail page full width with separated header controls", () => {
    const narrow = stylesheet.match(/@media \(max-width: 899px\) \{([\s\S]*?)\n\}/)?.[1] ?? "";

    expect(stylesheet).toMatch(/\.pane\s*\{[^}]*min-height:\s*0;[^}]*overflow:\s*auto;/s);
    expect(stylesheet).toMatch(/\.workbench\s*\{[^}]*grid-template-columns:\s*minmax\(0, 1fr\);/s);
    expect(stylesheet).toMatch(/\.model-detail-header\s*\{[^}]*justify-content:\s*space-between;/s);
    expect(stylesheet).toMatch(/\.model-detail-nav\s*\{/);
    expect(stylesheet).toMatch(/\.model-detail-actions\s*\{[^}]*margin-left:\s*auto;/s);
    expect(stylesheet).toMatch(
      /\.library-heading-tools\s*\{[^}]*display:\s*flex;[^}]*gap:\s*var\(--space-2\);/s,
    );
    expect(stylesheet).toMatch(/\.details-toggle\[aria-expanded="true"\] \.button-icon\s*\{/s);
    expect(stylesheet).toMatch(
      /\.file-list-meta\s*\{[^}]*font-size:\s*var\(--text-xs\);[^}]*color:\s*var\(--muted\);/s,
    );
    expect(stylesheet).not.toContain(".pane-detail");
    expect(stylesheet).not.toContain(".workbench--detail");
    expect(narrow).not.toContain(".workbench--detail");
  });

  it("keeps the removed Settings screen out of the stylesheet", () => {
    expect(stylesheet).not.toContain(".token-settings");
    expect(stylesheet).not.toContain(".token-source-details");
  });

  it("keeps full-area screens at the main area's width and the toast above the workbench", () => {
    expect(stylesheet).toContain("--z-toast: 25;");
    expect(stylesheet).not.toContain("--screen-measure");
    expect(stylesheet).toMatch(/\.pane-full\s*\{[^}]*width:\s*100%;/s);
    expect(stylesheet).toMatch(
      /\.toast\s*\{[^}]*position:\s*fixed;[^}]*z-index:\s*var\(--z-toast\);[^}]*width:\s*min\(var\(--toast-width\), calc\(100% - var\(--space-8\)\)\);/s,
    );
  });

  it("scrolls the panes instead of the page", () => {
    expect(stylesheet).toMatch(/\.app\s*\{[^}]*height:\s*100dvh;[^}]*overflow:\s*hidden;/s);
    expect(stylesheet).toMatch(/\.pane\s*\{[^}]*min-height:\s*0;[^}]*overflow:\s*auto;/s);
  });

  it("fills the Add screen with its search form", () => {
    // The bar fills the screen with no card around it (owner, 2026-12-05).
    expect(stylesheet).toMatch(/\.search-form\s*\{[^}]*width:\s*100%;[^}]*\}/s);
    expect(stylesheet).not.toMatch(/\.search-form\s*\{[^}]*border:/s);
    // Room above the bar without extra dead space before the sort toolbar.
    expect(stylesheet).toMatch(/\.search-form\s*\{[^}]*margin:\s*var\(--space-4\) 0 0;/s);
    expect(stylesheet).toMatch(/\.add-search-status\s*\{[^}]*margin:\s*0;/s);
    expect(stylesheet).not.toMatch(/\.add-form/);
    expect(stylesheet).toMatch(/\.add-entry \.search-field\s*\{[^}]*max-width:\s*none;/s);
    expect(stylesheet).toMatch(
      /\.add-entry \.search-field\s*\{[^}]*display:\s*grid;[^}]*grid-template-columns:\s*minmax\(0, 1fr\) auto;[^}]*column-gap:\s*var\(--space-2\);[^}]*\}/s,
    );
    expect(stylesheet).toMatch(
      /\.add-entry \.search-field \.text-input\s*\{[^}]*grid-area:\s*1 \/ 1;[^}]*padding-left:\s*var\(--space-3\);/s,
    );
    expect(stylesheet).toMatch(
      /\.add-entry \.add-search-actions\s*\{[^}]*grid-area:\s*1 \/ 2;[^}]*display:\s*flex;/s,
    );
    expect(stylesheet).toMatch(/\.search-results \.button\s*\{[^}]*width:\s*100%;/s);
  });

  it("lays Hub results as two lines with the task left and counts right", () => {
    expect(stylesheet).toMatch(/\.search-result-id\s*\{/);
    expect(stylesheet).toMatch(/\.search-result-facts\s*\{[^}]*display:\s*flex;/s);
    expect(stylesheet).toMatch(
      /\.search-result-metrics\s*\{[^}]*display:\s*flex;[^}]*margin-left:\s*auto;/s,
    );
    expect(stylesheet).toMatch(
      /\.hub-tag--task\s*\{[^}]*color:\s*var\(--tag-task\);[^}]*background:\s*var\(--tag-task-surface\);/s,
    );
    expect(stylesheet).toMatch(
      /\.hub-tag--library\s*\{[^}]*color:\s*var\(--tag-library\);[^}]*background:\s*var\(--tag-library-surface\);/s,
    );
    // The label, the short sha and its copy button stay together and may shrink.
    expect(stylesheet).toMatch(
      /\.hub-revision-row \.hub-revision-text\s*\{[^}]*display:\s*flex;[^}]*min-width:\s*0;/s,
    );
    expect(stylesheet).toMatch(/\.hub-revision-row \.mono\s*\{[^}]*min-width:\s*0;/s);
    expect(stylesheet).toMatch(/\.hub-revision-row \.mono\s*\{[^}]*overflow-wrap:\s*anywhere;/s);
    expect(stylesheet).toMatch(/\.hub-revision-row \.copy-button\s*\{[^}]*flex:\s*none;/s);
    expect(stylesheet).toMatch(
      /\.file-disclosure \.file-disclosure-toggle\s*\{[^}]*font-size:\s*var\(--text-md\);[^}]*font-weight:\s*650;/s,
    );
    expect(stylesheet).toMatch(
      /\.file-disclosure \.file-disclosure-toggle\[aria-expanded="true"\] \.button-icon\s*\{[^}]*transform:\s*rotate\(90deg\);/s,
    );
  });

  it("spreads the library table across the screen", () => {
    // A block table shrinks to its content and clumps at the left (owner, 2026-12-09).
    const table = stylesheet.match(/\.library-table\s*\{[^}]*\}/s)?.[0] ?? "";

    expect(table).toContain("width: 100%");
    expect(table).not.toContain("display: block");
    expect(stylesheet).toMatch(
      /\.library-table > thead > tr > th:first-child,\s*\.library-table \.model-name \{[^}]*width: 34%;/s,
    );
    expect(stylesheet).toMatch(
      /\.library-table > thead > tr > th:last-child \{[^}]*text-align: right;/s,
    );
    expect(stylesheet).toMatch(
      /\.detail-grid \{[^}]*grid-template-columns: repeat\(4, minmax\(0, 1fr\)\);/s,
    );
  });

  it("shows a job on its model's detail page, with no dock", () => {
    // The owner found the dock redundant (2026-12-09).
    expect(stylesheet).not.toMatch(/\.dock[\s.{,:]/);
    expect(stylesheet).not.toContain("--z-dock");
    expect(stylesheet).toMatch(/\.job-block\s*\{[^}]*display: grid;/s);
    expect(stylesheet).not.toContain("grid-template-rows: auto 1fr auto");
    // An action in flight turns instead of only going dim.
    expect(stylesheet).toMatch(/\.icon-button\.is-waiting \.button-icon\s*\{[^}]*animation:/s);
    expect(stylesheet).toMatch(/\.sr-only\s*\{[^}]*clip-path: inset\(50%\);/s);
    expect(stylesheet).not.toMatch(/\.state-icon-cell/);
    // A file being downloaded is marked and has its own bar (owner, 2026-12-09).
    expect(stylesheet).toMatch(
      /\.file-statuses li\[data-in-flight="true"\]\s*\{[^}]*color: var\(--accent\);/s,
    );
    expect(stylesheet).toMatch(/\.file-statuses \.file-progress\s*\{[^}]*grid-column: 1 \/ -1;/s);
    // A sentence written out is folded by line clamp, never by a fixed height.
    expect(stylesheet).toMatch(
      /\.overflow-text\.is-folded\s*\{[^}]*-webkit-line-clamp|\.overflow-text\.is-folded\s*\{[^}]*overflow: hidden;/s,
    );
    // A delete is confirmed in the browser's own modal dialog.
    expect(stylesheet).toMatch(/\.confirm-dialog::backdrop\s*\{/);
  });

  it("stacks the library below 800px with token paddings and full-width header tools", () => {
    const narrow = stylesheet.match(/@media \(max-width: 799px\) \{([\s\S]*?)\n\}/)?.[1] ?? "";

    expect(narrow).not.toBe("");
    // The old cutoffs are gone, not merely added to.
    expect(stylesheet).not.toContain("@media (max-width: 739px)");
    expect(stylesheet).not.toContain("@media (max-width: 599px)");
    expect(narrow).toContain(".library-table");
    expect(narrow).toContain("display: none");
    expect(narrow).toContain(".model-cards");
    expect(narrow).toContain("display: grid");
    expect(narrow).toContain(".app");
    expect(narrow).toContain("padding: var(--space-3)");
    expect(narrow).toContain(".screen");
    expect(narrow).toContain(".stacked-model");
    expect(narrow).toMatch(/\.header-tools\s*\{[^}]*width:\s*100%;[^}]*flex-wrap:\s*nowrap;/s);
    expect(narrow).toMatch(
      /\.header-tools \.search-field,\s*\.header-tools \.library-search\s*\{[^}]*flex:\s*1 1 0;[^}]*max-width:\s*none;/s,
    );
    expect(narrow).toMatch(/\.stacked-model h3\s*\{[^}]*font-size:\s*var\(--text-sm\);/s);
    expect(narrow).toMatch(/\.stacked-model h3 > a\s*\{[^}]*color:\s*var\(--text\);/s);
    expect(narrow).toMatch(
      /\.library-toolbar\s*\{[^}]*display:\s*grid;[^}]*grid-template-columns:\s*max-content minmax\(0, 1fr\);/s,
    );
    expect(narrow).toMatch(/\.library-toolbar \.control\s*\{[^}]*display:\s*contents;/s);
    expect(narrow).toMatch(/\.library-toolbar \.select\s*\{[^}]*width:\s*100%;/s);
  });

  it("keeps the stylesheet's small-screen cutoff and the hooks' in step", () => {
    // Three places name the cutoff; one that drifts would show the table
    // where the stylesheet hides it, or the reverse.
    for (const file of ["components/Library.tsx", "components/library/FileTable.tsx"]) {
      expect(readFileSync(join(sourceRoot, file), "utf-8")).toContain("(max-width: 799px)");
    }
  });

  it("groups the storage bar and its two buttons in one block under the title, below 800px", () => {
    const narrow = narrowBlock();

    expect(narrow).toMatch(
      /\.library-heading-tools\s*\{[^}]*flex:\s*1 0 100%;[^}]*background:\s*var\(--surface-2\);/s,
    );
    // The bar stops being a box of its own: the block around it is the one box.
    expect(narrow).toMatch(
      /\.library-heading-tools \.storage-bar\s*\{[^}]*flex:\s*1 1 auto;[^}]*padding:\s*0;[^}]*background:\s*transparent;/s,
    );
    // And its track takes whatever width the block has left.
    expect(narrow).toMatch(
      /\.library-heading-tools \.storage-track\s*\{[^}]*flex:\s*1 1 auto;[^}]*max-width:\s*none;/s,
    );
  });

  it("gives icon buttons a touch target below 800px, the same in cards and on Add", () => {
    const narrow = narrowBlock();

    expect(narrow).toMatch(
      /\.stacked-model \.model-actions \.icon-button,\s*\.add-entry \.add-search-actions \.icon-button\s*\{[^}]*min-width:\s*var\(--control-touch\);[^}]*min-height:\s*var\(--control-touch\);/s,
    );
    expect(narrow).toMatch(
      /\.stacked-model \.model-actions \.button-icon svg,\s*\.add-entry \.add-search-actions \.button-icon svg\s*\{[^}]*var\(--icon-size-touch\);/s,
    );
    // No smaller than the 44px a thumb needs.
    const touch = stylesheet.match(/--control-touch:\s*([\d.]+)rem/);
    expect(touch).not.toBeNull();
    expect(Number.parseFloat(touch?.[1] ?? "0") * 16).toBeGreaterThanOrEqual(44);
  });

  it("puts Add's Search and Clear on their own row, at the right, under a full-width bar, below 800px", () => {
    const narrow = narrowBlock();

    expect(narrow).toMatch(
      /\.add-entry \.search-field\s*\{[^}]*grid-template-columns:\s*minmax\(0, 1fr\);/s,
    );
    expect(narrow).toMatch(
      /\.add-entry \.add-search-actions\s*\{[^}]*grid-area:\s*2 \/ 1;[^}]*justify-content:\s*flex-end;/s,
    );
  });

  it("shows no task in a result below 800px, colours it in the Task filter, and writes the date out", () => {
    const narrow = narrowBlock();

    // The list shows no task below 800px (owner, 2026-12-13: no dot either).
    expect(narrow).toMatch(/\.search-result-facts \.hub-tag\s*\{[^}]*display:\s*none;/s);
    expect(stylesheet).not.toContain(".task-dot");
    expect(stylesheet).not.toContain(".search-result-task");
    // The Task filter still names each task in a colour of its own.
    expect(narrow).toMatch(
      /\.library-toolbar \.task-option\s*\{[^}]*color:\s*oklch\(var\(--task-lightness\) var\(--task-chroma\) var\(--task-hue, 0\)\);/s,
    );
    // That colour is built from the tokens and nothing else: no hue, no
    // number. This is about declarations, so comments are left out: they may
    // name the function in prose.
    const declarations = withoutComments(stylesheet);
    expect((declarations.match(/oklch\(/g) ?? []).length).toBeGreaterThan(0);
    expect(declarations).not.toMatch(
      /oklch\((?!var\(--task-lightness\) var\(--task-chroma\) var\(--task-hue, 0\)\))/,
    );
    // Each oklch() declaration is preceded by one an older browser keeps, so
    // a task is never left without a colour.
    expect(stylesheet).toMatch(/color: var\(--tag-task\);\s*color: oklch\(/s);

    expect(narrow).toMatch(/\.search-result-since\s*\{[^}]*display:\s*none;/s);
    expect(narrow).toMatch(/\.search-result-date\s*\{[^}]*display:\s*inline;/s);
    expect(narrow).toMatch(/\.search-result-metric\s*\{[^}]*font-size:\s*var\(--text-xs\);/s);
    // From 800px up: the pill and the relative date, as before.
    expect(stylesheet).toMatch(/\.search-result-date\s*\{[^}]*display:\s*none;/s);
    // The rule that hides the pill exists in the small-screen block only.
    expect(stylesheet.match(/\.search-result-facts \.hub-tag \{/g)).toHaveLength(1);
  });

  it("keeps a card's three fields in three columns and its actions at the right, below 800px", () => {
    const narrow = narrowBlock();

    expect(narrow).toMatch(
      /\.stacked-model-fields\s*\{[^}]*grid-template-columns:\s*repeat\(3, minmax\(0, 1fr\)\);/s,
    );
    expect(narrow).toMatch(
      /\.stacked-model \.model-actions\s*\{[^}]*width:\s*100%;[^}]*justify-content:\s*flex-end;/s,
    );
  });

  it("lets the heading's one column fill the grid below 480px, so the storage bar keeps the width", () => {
    const block = stylesheet.match(/@media \(max-width: 480px\) \{([\s\S]*?)\n\}/)?.[1] ?? "";

    expect(block).not.toBe("");
    expect(block).toMatch(
      /\.screen-heading\s*\{[^}]*display:\s*grid;[^}]*grid-template-columns:\s*minmax\(0, 1fr\);[^}]*justify-content:\s*stretch;/s,
    );
    // Nothing there narrows the bar again.
    expect(block).not.toContain(".storage-track");
  });

  it("lays a Hub file out as a cut name over its size and hash below 800px, and as now above", () => {
    const narrow = narrowBlock();

    expect(narrow).toMatch(
      /\.file-picker-name\s*\{[^}]*overflow:\s*hidden;[^}]*text-overflow:\s*ellipsis;[^}]*white-space:\s*nowrap;[^}]*font-size:\s*var\(--text-xs\);/s,
    );
    expect(narrow).toMatch(
      /\.file-picker-meta\s*\{[^}]*grid-row:\s*2;[^}]*font-size:\s*var\(--text-2xs\);/s,
    );
    expect(narrow).toMatch(/\.file-picker-hash\s*\{[^}]*display:\s*inline;/s);
    // From 800px up the hash is not shown.
    expect(stylesheet).toMatch(/\.file-picker-hash\s*\{[^}]*display:\s*none;/s);
  });

  it("uses a smaller type for a card's laboratory, size and status below 800px", () => {
    expect(narrowBlock()).toMatch(
      /\.stacked-model-fields dd\s*\{[^}]*font-size:\s*var\(--text-xs\);/s,
    );
  });

  it("keeps focus visible on every native control", () => {
    for (const selector of [
      "a",
      "button",
      "input",
      "select",
      "summary",
      "progress",
      "[tabindex]",
    ]) {
      expect(stylesheet).toContain(`${selector}:focus-visible`);
    }
    expect(stylesheet).toMatch(/outline:\s*3px solid var\(--focus\);/);
  });

  it("rejects a deliberately bad stylesheet", () => {
    const bad = [
      ":root { color: #fff; border-color: red; }",
      ".bad { padding: 4px; margin: 0.5rem 1px; gap: 8px; }",
      ".bad { font-size: 12px; border-radius: 6px; }",
      ".badge { border-radius: var(--radius-pill); }",
      "@media (max-width: 480px) { .bad { background: rgb(255 255 255); } }",
    ].join("\n");

    const violations = findTokenViolations(bad);
    expect(violations).toContain("colour literal outside the palettes: #fff");
    expect(violations).toContain("colour literal outside the palettes: red");
    expect(violations).toContain("colour literal outside the palettes: rgb(");
    expect(violations).toContain('padding: 4px uses "4px" instead of 0 or var(--space-*)');
    expect(violations).toContain('margin: 0.5rem 1px uses "0.5rem" instead of 0 or var(--space-*)');
    expect(violations).toContain('gap: 8px uses "8px" instead of 0 or var(--space-*)');
    expect(violations).toContain("font-size: 12px is not a var(--text-*) token");
    expect(violations).toContain("border-radius: 6px is not 0, 50% or a var(--radius-*) token");
    expect(violations).toContain(
      "border-radius uses --radius-pill outside the allowed rules: .badge",
    );
  });

  it("allows the pill radius in progress and on Hub tags", () => {
    const good = [
      "progress { border-radius: var(--radius-pill); }",
      "progress::-webkit-progress-value { border-radius: var(--radius-pill); }",
      ".hub-tag { border-radius: var(--radius-pill); }",
    ].join("\n");

    expect(radiusPillViolations(withoutComments(good))).toEqual([]);
  });

  it("allows zero lengths and token lengths in a breakpoint", () => {
    const good = [
      "@media (max-width: 480px) {",
      "  .good { margin: 0 auto; gap: var(--space-2); padding: 0 var(--space-3); }",
      "}",
    ].join("\n");

    expect(findTokenViolations(good)).toEqual([]);
  });
});

describe("partial is not a warning", () => {
  it("gives the partial state the complete colour, with a dashed badge", () => {
    const rule = (selector: string): string => {
      const start = stylesheet.indexOf(`${selector} {`);
      expect(start).toBeGreaterThanOrEqual(0);
      return stylesheet.slice(start, stylesheet.indexOf("}", start));
    };
    expect(rule(".badge--partial")).toMatch(/color: var\(--success\)/);
    expect(rule(".badge--partial")).toMatch(/border-style: dashed/);
    expect(rule(".badge--partial")).not.toMatch(/--warning/);
  });

  it("keeps a disabled action's reason out of the row, for assistive technology", () => {
    const start = stylesheet.indexOf(".model-action-reason {");
    const rule = stylesheet.slice(start, stylesheet.indexOf("}", start));
    expect(rule).toMatch(/clip-path: inset\(50%\)/);
    expect(rule).toMatch(/white-space: nowrap/);
  });
});
