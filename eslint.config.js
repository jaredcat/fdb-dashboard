import narwhal from "eslint-config-narwhal";

export default [
  {
    ignores: [
      "dist/**",
      ".venv/**",
      ".output/**",
      ".tanstack/**",
      "node_modules/**",
      "src/routeTree.gen.ts",
    ],
  },
  ...narwhal({
    typescript: true,
    typechecked: true,
    strict: true,
    stylistic: true,
    prettier: true,
  }),
  {
    languageOptions: {
      parserOptions: {
        projectService: {
          allowDefaultProject: ["*.js"],
        },
        tsconfigRootDir: import.meta.dirname,
      },
    },
  },
  {
    // TanStack Router uses these file names to define URL routes.
    files: ["src/routes/**"],
    rules: {
      "unicorn/filename-case": "off",
    },
  },
  {
    // The JSON API and React both use null to represent missing values.
    files: ["src/**/*.{ts,tsx}"],
    rules: {
      "unicorn/no-null": "off",
      "@typescript-eslint/prefer-nullish-coalescing": [
        "error",
        { ignorePrimitives: { string: true } },
      ],
    },
  },
];
