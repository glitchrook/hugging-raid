import reactHooks from "eslint-plugin-react-hooks";
import tseslint from "typescript-eslint";

export default tseslint.config(
  // src/api/schema.d.ts is generated: lint the sources that generate it, not it.
  { ignores: ["dist", "coverage", "node_modules", "src/api/schema.d.ts"] },
  ...tseslint.configs.recommended,
  reactHooks.configs.flat["recommended-latest"],
);
