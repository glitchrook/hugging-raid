import { describe, expect, it } from "vitest";
import { searchedRepositoryId } from "./searchRepositoryId";

describe("the search term's direct repository id", () => {
  it("accepts an exact repository id, in the Hub's id alphabet", () => {
    expect(searchedRepositoryId("org/model")).toBe("org/model");
    expect(searchedRepositoryId("Org/Model.GGUF")).toBe("Org/Model.GGUF");
    expect(searchedRepositoryId("a.b-c_d/e")).toBe("a.b-c_d/e");
  });

  it("accepts a Hub URL and its file tree, and nothing more", () => {
    expect(searchedRepositoryId("https://huggingface.co/org/model")).toBe("org/model");
    expect(searchedRepositoryId("https://huggingface.co/org/model/tree/main")).toBe("org/model");
    expect(searchedRepositoryId("https://huggingface.co:443/org/model")).toBe("org/model");
  });

  it("accepts the Hub app's URL scheme", () => {
    expect(searchedRepositoryId("hf://org/model")).toBe("org/model");
  });

  it("rejects free text and malformed repository references", () => {
    const rejected = [
      "llama",
      "org/model/extra",
      "org/",
      "/model",
      "org //model",
      "org model",
      "org//model",
      "org/model/",
      "",
      "  ",
      "org /model",
    ];

    for (const value of rejected) {
      expect(searchedRepositoryId(value)).toBeNull();
    }
  });

  it("rejects a URL that carries more than a repository and an optional tree", () => {
    const rejected = [
      "https://huggingface.co/org/model?x=1",
      "https://huggingface.co/org/model#y",
      "https://huggingface.co/org/model/extra",
      "https://huggingface.co/org/model/resolve/main/file",
      "https://huggingface.co/o/m/tree/",
      "https://huggingface.co:8443/o/m",
      "hf://org/model?x=1",
      "hf://org/model#y",
      "hf://org/model/tree/main",
      "http://huggingface.co/org/model",
      "https://github.com/org/model",
      "https://user@huggingface.co/org/model",
    ];

    for (const value of rejected) {
      expect(searchedRepositoryId(value)).toBeNull();
    }
  });
});
