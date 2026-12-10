/**
 * ESLint configuration for the Flagvane TypeScript SDK: the shared WebbPulse
 * base preset.
 */

import { baseConfig } from '@webbpulse/eslint-config';
import globals from 'globals';
import tseslint from 'typescript-eslint';

export default [
  ...baseConfig({
    project: ['./tsconfig.json'],
    tsconfigRootDir: import.meta.dirname,
  }),
  {
    languageOptions: {
      globals: globals.node,
    },
    linterOptions: {
      reportUnusedDisableDirectives: 'error',
    },
  },
  {
    files: ['**/*.js'],
    ...tseslint.configs.disableTypeChecked,
  },
];
