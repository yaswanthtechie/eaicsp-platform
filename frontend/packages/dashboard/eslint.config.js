import js from '@eslint/js'
import globals from 'globals'
import reactHooks from 'eslint-plugin-react-hooks'
import reactRefresh from 'eslint-plugin-react-refresh'
import i18next from 'eslint-plugin-i18next'
import tseslint from 'typescript-eslint'
import { defineConfig, globalIgnores } from 'eslint/config'

export default defineConfig([
  globalIgnores(['dist', 'coverage']),
  {
    files: ['**/*.{ts,tsx}'],
    extends: [
      js.configs.recommended,
      tseslint.configs.recommended,
      reactHooks.configs.flat.recommended,
      reactRefresh.configs.vite,
    ],
    languageOptions: {
      globals: globals.browser,
    },
  },

  {
    files: [
      'src/components/**/*.tsx',
      'src/pages/**/*.tsx',
    ],
    plugins: {
      i18next,
    },
    rules: {
      'i18next/no-literal-string': [
        'error',
        {
          framework: 'react',
          mode: 'jsx-only',
          words: {
            exclude: [
              '^[0-9]+$',
              '^[0-9.,:%-]+$',
            ],
          },
          'jsx-attributes': {
            exclude: [
              '^(className|id|key|role|type|name|value|href|to|target|rel|htmlFor|data-testid|data-slot|aria-hidden|variant|size|strokeDasharray|dataKey|stackId|stroke|fill|autoComplete)$',
            ],
          },
          callees: {
            exclude: [
              '^t$',
              '^i18n\\.t$',
              '^cn$',
              '^translateApiError$',
            ],
          },
          'object-properties': {
            exclude: [
              '^(fontSize|position|width|overflowY|outline|padding|cursor|display|textDecoration)$',
            ],
          },
        },
      ],
    },
  },
])
