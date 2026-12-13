import { describe, expect, it } from "vitest";
import { fileName, hubRepoUrl, hubTreeUrl } from "./format";
import { t } from "./i18n";

describe("formatting", () => {
  it("shortens a pinned revision for a card", () => {
    expect(t.states.shortRevision("1234567890abcdef")).toBe("1234567890ab…");
  });

  it("encodes every untrusted Hub URL part", () => {
    expect(hubRepoUrl("org/model?name")).toBe("https://huggingface.com/org/model%3Fname");
    expect(hubTreeUrl("org/model?name", "rev/ision")).toBe(
      "https://huggingface.com/org/model%3Fname/tree/rev%2Fision",
    );
  });

  it("shows a file's name while its path stays copyable", () => {
    expect(fileName("config/model.gguf")).toBe("model.gguf");
    expect(fileName("model.gguf")).toBe("model.gguf");
    expect(fileName("")).toBe("");
  });
});
