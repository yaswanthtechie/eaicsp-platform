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
          markupOnly: true,
          ignoreAttribute: [
            'className',
            'id',
            'key',
            'role',
            'type',
            'name',
            'value',
            'href',
            'to',
            'target',
            'rel',
            'htmlFor',
            'data-testid',
            'aria-hidden',
          ],
          ignore: [
            '^[0-9]+$',
            '^[0-9.,:%-]+$',
          ],
        },
      ],
    },
  },
])
