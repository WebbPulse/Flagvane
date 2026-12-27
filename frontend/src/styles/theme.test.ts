/**
 * Checks that Flagvane's theme sets every token in the `@webbpulse/ui` theme
 * contract, for the light and the dark selectors alike.
 */

import contract from '@webbpulse/ui/tokens.css?raw';
import { describe, expect, it } from 'vitest';

import theme from './theme.css?raw';

const DARK_SELECTOR = "[data-theme='dark']";

/**
 * Splits a token stylesheet into its light and dark rule bodies.
 *
 * @param css - The stylesheet source, with the light rule before the dark one.
 * @returns The source before the dark selector, and the source from it on.
 * @throws Error when the stylesheet has no dark selector.
 */
function splitByScheme(css: string): { light: string; dark: string } {
  const index = css.indexOf(DARK_SELECTOR);
  if (index === -1) {
    throw new Error(`The stylesheet has no ${DARK_SELECTOR} rule.`);
  }
  return { light: css.slice(0, index), dark: css.slice(index) };
}

/**
 * Lists the `--wp-*` custom properties a block of CSS declares.
 *
 * @param css - The CSS to scan.
 * @returns The declared property names, sorted and without duplicates.
 */
function declaredTokens(css: string): string[] {
  const names = [...css.matchAll(/(--wp-[\w-]+)\s*:/g)].map((match) => match[1] ?? '');
  return [...new Set(names)].sort();
}

describe('Flagvane theme', () => {
  const contractBlocks = splitByScheme(contract);
  const themeBlocks = splitByScheme(theme);

  it('reads a non-empty token contract from @webbpulse/ui', () => {
    expect(declaredTokens(contractBlocks.light).length).toBeGreaterThan(50);
    expect(declaredTokens(contractBlocks.dark).length).toBeGreaterThan(10);
  });

  it('sets every light token the contract defines', () => {
    expect(declaredTokens(themeBlocks.light)).toEqual(
      expect.arrayContaining(declaredTokens(contractBlocks.light)),
    );
  });

  it('sets every dark token the contract defines', () => {
    expect(declaredTokens(themeBlocks.dark)).toEqual(
      expect.arrayContaining(declaredTokens(contractBlocks.dark)),
    );
  });

  it('keeps the Flagvane blue primary rather than the grayscale fallback', () => {
    expect(themeBlocks.light).toContain('--wp-color-primary: hsl(217 91% 50%);');
    expect(themeBlocks.dark).toContain('--wp-color-primary: hsl(217 91% 60%);');
  });
});
