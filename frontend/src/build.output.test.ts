import { execSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { beforeAll, describe, expect, it } from "vitest";

const frontendRoot = dirname(fileURLToPath(import.meta.url));
const dist = join(frontendRoot, "..", "dist");

beforeAll(() => {
  if (!existsSync(join(dist, "index.html"))) {
    // The image builds the frontend inside Docker; on the host the test builds
    // it once when needed, so it checks the real production output.
    execSync("npm run build", { cwd: join(frontendRoot, ".."), stdio: "pipe" });
  }
});

describe("the built index.html", () => {
  it("declares the UI locale", () => {
    const html = readFileSync(join(dist, "index.html"), "utf-8");

    expect(html).toContain('<html lang="en-US">');
  });

  it("refers to its assets on the same origin only", () => {
    const html = readFileSync(join(dist, "index.html"), "utf-8");
    const references = [...html.matchAll(/(?:src|href)="([^"]+)"/g)].map((match) => match[1]);

    expect(references.length).toBeGreaterThan(0);
    for (const reference of references) {
      expect(reference.startsWith("/"), `${reference} must be a same-origin path`).toBe(true);
      expect(reference.startsWith("//"), `${reference} must not be scheme-relative`).toBe(false);
      expect(reference.includes("://"), `${reference} must be origin-relative`).toBe(false);
      expect(existsSync(join(dist, reference.slice(1))), `${reference} exists in the build`).toBe(
        true,
      );
    }
  });

  it("carries the PNG favicon and touch icon", () => {
    const html = readFileSync(join(dist, "index.html"), "utf-8");

    expect(html).toContain('rel="icon"');
    expect(html).toContain('sizes="16x16"');
    expect(html).toContain('sizes="32x32"');
    expect(html).toContain('rel="apple-touch-icon"');
    for (const asset of ["favicon-16.png", "favicon-32.png", "apple-touch-icon.png"]) {
      expect(existsSync(join(dist, asset))).toBe(true);
    }
  });

  it("decides the theme before the bundle runs", () => {
    const html = readFileSync(join(dist, "index.html"), "utf-8");
    const inline = html.indexOf("data-theme");
    const bundle = html.indexOf('type="module"');

    expect(inline).toBeGreaterThan(-1);
    expect(bundle).toBeGreaterThan(inline);
    expect(html).toContain("hugging-raid.theme");
  });
});

describe("the built stylesheet", () => {
  it("defines both colour schemes, one per theme attribute", () => {
    const html = readFileSync(join(dist, "index.html"), "utf-8");
    const stylesheet = [...html.matchAll(/href="(\/[^"]+\.css)"/g)].map((match) => match[1]);
    expect(stylesheet.length).toBeGreaterThan(0);

    const css = readFileSync(join(dist, stylesheet[0].slice(1)), "utf-8");
    expect(css).toMatch(/html\[data-theme="?light"?\]\s*\{[^}]*color-scheme:\s*light/);
    expect(css).toMatch(/html\[data-theme="?dark"?\]\s*\{[^}]*color-scheme:\s*dark/);
  });
});
