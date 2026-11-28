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

// Attributes a user reads or hears, on any element or component.
const TEXT_ATTRIBUTES = [
  "alt",
  "title",
  "placeholder",
  "label",
  "aria-label",
  "aria-description",
  "aria-placeholder",
  "aria-roledescription",
  "aria-valuetext",
  // text props that our own components are likely to take
  "heading",
  "subtitle",
  "description",
  "message",
  "text",
  "caption",
  "tooltip",
  "hint",
  "helperText",
  "emptyText",
  "errorMessage",
  "legend",
].join("|");
const HAS_LETTER = String.raw`/\p{L}/u`;
// String branches of an expression that ends up on screen: `a ? "x" : "y"`, `a && "x"`, `"x" + y`,
// and one level of nested ternary. A call such as `t(a ? "k1" : "k2")` is not matched.
const branching = (container) =>
  [
    `${container} > ConditionalExpression > Literal[value=${HAS_LETTER}]`,
    `${container} > LogicalExpression > Literal[value=${HAS_LETTER}]`,
    `${container} > BinaryExpression > Literal[value=${HAS_LETTER}]`,
    `${container} > ConditionalExpression > ConditionalExpression > Literal[value=${HAS_LETTER}]`,
  ].join(", ");

const TEXT_MESSAGE =
  "Hard-coded text in JSX. Use t(...) from next-intl and add the key to both message files.";
const ATTRIBUTE_MESSAGE = "Hard-coded user-facing attribute. Use t(...) from next-intl.";
const METADATA_MESSAGE = "Hard-coded page metadata. Use getTranslations(...) from next-intl.";
const textAttribute = `JSXAttribute[name.name=/^(${TEXT_ATTRIBUTES})$/]`;

// Core `no-restricted-syntax` instead of eslint-plugin-react's `jsx-no-literals`: that plugin does
// not support ESLint 10 yet. Not caught: a string held in a variable and rendered as `{text}`,
// text props with a name that is not listed above, strings in `.ts` files, and non-letter text.
const hardCodedText = [
  // <p>Hello</p>
  { selector: `JSXText[value=${HAS_LETTER}]`, message: TEXT_MESSAGE },
  // <p>{"Hello"}</p>  <p>{`Hello`}</p>
  {
    selector: `:matches(JSXElement, JSXFragment) > JSXExpressionContainer > Literal[value=${HAS_LETTER}]`,
    message: TEXT_MESSAGE,
  },
  {
    selector: `:matches(JSXElement, JSXFragment) > JSXExpressionContainer > TemplateLiteral > TemplateElement[value.cooked=${HAS_LETTER}]`,
    message: TEXT_MESSAGE,
  },
  // <p>{on ? "Open" : "Closed"}</p>  <p>{on && "Visible"}</p>  <p>{"a" + b}</p>
  {
    selector: branching(":matches(JSXElement, JSXFragment) > JSXExpressionContainer"),
    message: TEXT_MESSAGE,
  },
  // alt="x"  placeholder={"x"}  title={`x`}  aria-label={on ? "x" : "y"}  heading="x"
  { selector: `${textAttribute} > Literal[value=${HAS_LETTER}]`, message: ATTRIBUTE_MESSAGE },
  {
    selector: `${textAttribute} > JSXExpressionContainer > Literal[value=${HAS_LETTER}]`,
    message: ATTRIBUTE_MESSAGE,
  },
  {
    selector: `${textAttribute} > JSXExpressionContainer > TemplateLiteral > TemplateElement[value.cooked=${HAS_LETTER}]`,
    message: ATTRIBUTE_MESSAGE,
  },
  {
    selector: branching(`${textAttribute} > JSXExpressionContainer`),
    message: ATTRIBUTE_MESSAGE,
  },
  // <input type="submit" value="Send" />  <button value="Send">
  {
    selector: `JSXOpeningElement[name.name=/^(input|button)$/] > JSXAttribute[name.name="value"] > Literal[value=${HAS_LETTER}]`,
    message: ATTRIBUTE_MESSAGE,
  },
  // export const metadata = { title: "x" }  and  generateMetadata() { return { title: "x" } }
  {
    selector: `VariableDeclarator[id.name="metadata"] > ObjectExpression > Property[key.name=/^(title|description)$/] > Literal[value=${HAS_LETTER}]`,
    message: METADATA_MESSAGE,
  },
  {
    selector: `FunctionDeclaration[id.name="generateMetadata"] ReturnStatement > ObjectExpression > Property[key.name=/^(title|description)$/] > Literal[value=${HAS_LETTER}]`,
    message: METADATA_MESSAGE,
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
