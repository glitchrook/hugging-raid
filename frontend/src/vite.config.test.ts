import { describe, expect, it } from "vitest";
import config from "../vite.config";

describe("the development API proxy", () => {
  it("preserves the browser's Host header for same-origin mutations", () => {
    const proxy = config.server?.proxy;
    expect(proxy).toBeDefined();

    const apiProxy = proxy?.["/api"];
    expect(apiProxy).toEqual({
      target: "http://127.0.0.1:8000",
      changeOrigin: false,
    });
  });
});
