import js from "@eslint/js";
import nextPlugin from "@next/eslint-plugin-next";
import prettier from "eslint-config-prettier";
import reactHooks from "eslint-plugin-react-hooks";
import tseslint from "typescript-eslint";

// The Next and React-hooks rules apply to the two frontend packages only.
const frontend = ["apps/web/**/*.{js,jsx,mjs,ts,tsx}", "packages/ui/**/*.{js,jsx,mjs,ts,tsx}"];

// Components: where user-facing text must come from the message catalogues (ADR-012).
const components = ["apps/web/src/**/*.{jsx,tsx}", "packages/ui/src/**/*.{jsx,tsx}"];
const tests = ["**/*.test.{js,jsx,ts,tsx}"];

// Attributes a user reads or hears.
const TEXT_ATTRIBUTES =
  "alt|title|placeholder|label|aria-label|aria-description|aria-placeholder|aria-roledescription|aria-valuetext";
const HAS_LETTER = String.raw`/\p{L}/u`;

// Core `no-restricted-syntax` instead of eslint-plugin-react's `jsx-no-literals`: that plugin does
// not support ESLint 10 yet. A string held in a variable and rendered as `{text}` is not caught.
const hardCodedText = [
  {
    selector: `JSXText[value=${HAS_LETTER}]`,
    message:
      "Hard-coded text in JSX. Use t(...) from next-intl and add the key to both message files.",
  },
  {
    selector: `JSXElement > JSXExpressionContainer > Literal[value=${HAS_LETTER}], JSXFragment > JSXExpressionContainer > Literal[value=${HAS_LETTER}]`,
    message:
      "Hard-coded text in JSX. Use t(...) from next-intl and add the key to both message files.",
  },
  {
    selector: `JSXElement > JSXExpressionContainer > TemplateLiteral > TemplateElement[value.cooked=${HAS_LETTER}]`,
    message:
      "Hard-coded text in JSX. Use t(...) from next-intl and add the key to both message files.",
  },
  {
    selector: `JSXAttribute[name.name=/^(${TEXT_ATTRIBUTES})$/] > Literal[value=${HAS_LETTER}]`,
    message: "Hard-coded user-facing attribute. Use t(...) from next-intl.",
  },
  {
    selector: `JSXAttribute[name.name=/^(${TEXT_ATTRIBUTES})$/] > JSXExpressionContainer > Literal[value=${HAS_LETTER}]`,
    message: "Hard-coded user-facing attribute. Use t(...) from next-intl.",
  },
  {
    selector: `JSXAttribute[name.name=/^(${TEXT_ATTRIBUTES})$/] > JSXExpressionContainer > TemplateLiteral > TemplateElement[value.cooked=${HAS_LETTER}]`,
    message: "Hard-coded user-facing attribute. Use t(...) from next-intl.",
  },
];

export default tseslint.config(
  {
    ignores: [
      "**/node_modules/**",
      "**/.next/**",
      "**/next-env.d.ts",
      "**/dist/**",
      "**/coverage/**",
      ".venv/**",
    ],
  },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  // ESLint only lints file types some config names; `.jsx` needs one, with JSX parsing on.
  { files: ["**/*.jsx"], languageOptions: { parserOptions: { ecmaFeatures: { jsx: true } } } },
  { ...reactHooks.configs.flat.recommended, files: frontend },
  { ...nextPlugin.configs["core-web-vitals"], files: frontend },
  // This rule only knows the Pages Router (a `pages/` folder). It prints a warning when there is none.
  { files: frontend, rules: { "@next/next/no-html-link-for-pages": "off" } },
  {
    files: components,
    ignores: tests,
    rules: { "no-restricted-syntax": ["error", ...hardCodedText] },
  },
  prettier,
);
