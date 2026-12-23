import js from '@eslint/js';
import tseslint from 'typescript-eslint';

export default tseslint.config(
  {
    ignores: [
      '.claude/worktrees/**',
      '**/dist/**',
      '**/node_modules/**',
      '**/coverage/**',
      '**/*.d.ts',
    ],
  },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  {
    rules: {
      '@typescript-eslint/no-explicit-any': 'error',
      '@typescript-eslint/consistent-type-imports': 'error',
      '@typescript-eslint/no-unused-vars': ['error', { argsIgnorePattern: '^_' }],
      'no-restricted-globals': 'off',
    },
  },
  {
    // Scripts Node de los hooks de Claude Code: no corren en navegador ni en core.
    files: ['.claude/hooks/**/*.mjs'],
    languageOptions: { globals: { process: 'readonly', console: 'readonly' } },
  },
  {
    // Scripts Node de captura del pipeline de rig (Playwright).
    files: ['tools/rig/**/*.mjs'],
    languageOptions: {
      globals: { process: 'readonly', console: 'readonly', URLSearchParams: 'readonly' },
    },
  },
  {
    // Regla de oro nº1: packages/core es PURO.
    files: ['packages/core/src/**/*.ts'],
    ignores: ['packages/core/src/**/*.test.ts'],
    rules: {
      'no-restricted-properties': [
        'error',
        {
          object: 'Math',
          property: 'random',
          message: 'core es puro: usa el RNG inyectado (rng.ts).',
        },
        {
          object: 'Date',
          property: 'now',
          message: 'core es puro: el tiempo entra por acciones TIMER_FIRED / tick.',
        },
      ],
      'no-restricted-syntax': [
        'error',
        { selector: "NewExpression[callee.name='Date']", message: 'core es puro: prohibido Date.' },
      ],
    },
  },
);
