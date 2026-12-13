import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const stylesheet = readFileSync(
  join(dirname(fileURLToPath(import.meta.url)), "styles.css"),
  "utf8",
);

type ColourTokens = Record<string, string>;

function themeTokens(theme: "light" | "dark"): ColourTokens {
  const block = stylesheet.match(
    new RegExp(`html\\[data-theme="${theme}"\\] \\{([\\s\\S]*?)\\n\\}`),
  )?.[1];
  if (block === undefined) {
    throw new Error(`No ${theme} palette in styles.css`);
  }
  const tokens: ColourTokens = {};
  for (const declaration of block.matchAll(/--([a-z0-9-]+): ([^;]+);/g)) {
    tokens[declaration[1]] = declaration[2].trim();
  }
  return tokens;
}

function channel(value: number): number {
  const scaled = value / 255;
  return scaled <= 0.03928 ? scaled / 12.92 : ((scaled + 0.055) / 1.055) ** 2.4;
}

function relativeLuminance(hex: string): number {
  const value = Number.parseInt(hex.slice(1), 16);
  const red = channel((value >> 16) & 255);
  const green = channel((value >> 8) & 255);
  const blue = channel(value & 255);
  return 0.2126 * red + 0.7152 * green + 0.0722 * blue;
}

function contrastRatio(foreground: string, background: string): number {
  const first = relativeLuminance(foreground);
  const second = relativeLuminance(background);
  const lighter = Math.max(first, second);
  const darker = Math.min(first, second);
  return (lighter + 0.05) / (darker + 0.05);
}

const textPairs: Array<[foreground: string, background: string]> = [
  ["text", "background"],
  ["text", "surface"],
  ["text", "surface-2"],
  ["muted", "background"],
  ["muted", "surface"],
  ["muted", "surface-2"],
  ["accent", "background"],
  ["accent", "surface"],
  ["accent", "surface-2"],
  ["accent-contrast", "accent"],
  ["success", "surface"],
  ["success", "success-surface"],
  ["text", "success-surface"],
  ["warning", "surface"],
  ["warning", "warning-surface"],
  ["text", "warning-surface"],
  ["danger", "surface"],
  ["danger", "danger-surface"],
  ["text", "danger-surface"],
  ["tag-task", "tag-task-surface"],
  ["tag-library", "tag-library-surface"],
  ["tag-neutral", "tag-neutral-surface"],
];

describe("text contrast from the theme tokens", () => {
  it("keeps every text pair at 4.5:1 or better in both themes", () => {
    for (const theme of ["light", "dark"] as const) {
      const tokens = themeTokens(theme);
      for (const [foreground, background] of textPairs) {
        const ratio = contrastRatio(tokens[foreground], tokens[background]);
        expect(ratio, `${theme}: ${foreground} on ${background}`).toBeGreaterThanOrEqual(4.5);
      }
    }
  });

  it("keeps the update marker's accent fill readable in both themes", () => {
    for (const theme of ["light", "dark"] as const) {
      const tokens = themeTokens(theme);
      const ratio = contrastRatio(tokens["accent-contrast"], tokens.accent);
      expect(ratio, `${theme}: the update badge`).toBeGreaterThanOrEqual(4.5);
    }
  });
});

type Linear = [number, number, number];

/** OKLCH to linear-light sRGB (Björn Ottosson's reference matrices). */
function oklchToLinear(lightness: number, chroma: number, hue: number): Linear {
  const radians = (hue * Math.PI) / 180;
  const a = chroma * Math.cos(radians);
  const b = chroma * Math.sin(radians);
  const innerL = (lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3;
  const innerM = (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3;
  const innerS = (lightness - 0.0894841775 * a - 1.291485548 * b) ** 3;
  // A colour the display cannot show is clipped per channel, as browsers do.
  const clip = (value: number): number => Math.min(1, Math.max(0, value));
  return [
    clip(+4.0767416621 * innerL - 3.3077115913 * innerM + 0.2309699292 * innerS),
    clip(-1.2684380046 * innerL + 2.6097574011 * innerM - 0.3413193965 * innerS),
    clip(-0.0041960863 * innerL - 0.7034186147 * innerM + 1.707614701 * innerS),
  ];
}

/** sRGB's transfer function, applied to linear light. */
const toGamma = (value: number): number =>
  value <= 0.0031308 ? 12.92 * value : 1.055 * value ** (1 / 2.4) - 0.055;

function contrastAgainstHex(linear: Linear, background: string): number {
  // `channel` takes an 8-bit value; the transfer function returns 0 to 1.
  const luminance =
    0.2126 * channel(toGamma(linear[0]) * 255) +
    0.7152 * channel(toGamma(linear[1]) * 255) +
    0.0722 * channel(toGamma(linear[2]) * 255);
  const behind = relativeLuminance(background);
  return (Math.max(luminance, behind) + 0.05) / (Math.min(luminance, behind) + 0.05);
}

describe("task colours from the theme tokens", () => {
  // A task's hue comes from its name, so every hue has to hold; its
  // lightness and chroma are the two tokens each theme sets.
  it("trusts the conversion: known greys and red on green come out right", () => {
    expect(contrastRatio("#ff0000", "#00ff00")).toBeCloseTo(2.91, 2);
    expect(contrastAgainstHex(oklchToLinear(0.45, 0, 0), "#ffffff")).toBeCloseTo(7.44, 2);
  });

  it("keeps all 360 hues at 4.5:1 or better on both surfaces, in both themes", () => {
    for (const theme of ["light", "dark"] as const) {
      const tokens = themeTokens(theme);
      const lightness = Number.parseFloat(tokens["task-lightness"]);
      const chroma = Number.parseFloat(tokens["task-chroma"]);
      expect(Number.isNaN(lightness) || Number.isNaN(chroma)).toBe(false);

      for (let hue = 0; hue < 360; hue += 1) {
        const linear = oklchToLinear(lightness, chroma, hue);
        for (const surface of ["surface", "surface-2"]) {
          const ratio = contrastAgainstHex(linear, tokens[surface]);
          expect(ratio, `${theme}: hue ${hue} on ${surface}`).toBeGreaterThanOrEqual(4.5);
        }
      }
    }
  });
});
