/**
 * Checks that Flagvane's theme sets every token in the `@webbpulse/ui` theme
 * contract, for the light and the dark selectors alike, that its text colours
 * meet WCAG AA, and that no other file sets a colour, font or radius.
 */

import contract from '@webbpulse/ui/tokens.css?raw';
import { describe, expect, it } from 'vitest';

import page from '../../index.html?raw';
import theme from './theme.css?raw';

const DARK_SELECTOR = "[data-theme='dark']";

/** Every stylesheet and component but the theme and the tests, by path. */
const STYLED_SOURCES: Record<string, string> = import.meta.glob(
  ['../**/*.{css,ts,tsx}', '!./theme.css', '!../**/*.test.{ts,tsx}'],
  { query: '?raw', import: 'default', eager: true },
);

/** Style values that belong in the theme, by what they set. */
const HARD_CODED_STYLES: Record<string, RegExp> = {
  colour:
    /(?<![&\w])#(?:[\da-f]{3,4}|[\da-f]{6}|[\da-f]{8})\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color-mix)\(/gi,
  'named colour':
    /(?:\b(?:color|background(?:-color)?|fill|stroke)\s*[:=]\s*["'{]*)(?:black|white|red|yellow|green|blue|gray|grey|orange)\b/gi,
  font: /\bfont(?:-family|Family|-size|Size|-weight|Weight)?\s*:(?!\s*(?:var\(|inherit))/g,
  radius: /\b(?:border-(?:[\w-]+-)?radius|border\w*Radius)\s*:(?!\s*var\()/g,
};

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

/**
 * Reads the hex value of a token from a block of CSS.
 *
 * @param css - The CSS to read.
 * @param token - The custom property's name.
 * @returns The value, such as `#ffc400`.
 * @throws Error when the block does not set the token to a six-digit hex colour.
 */
function hexToken(css: string, token: string): string {
  const value = new RegExp(`${token}:\\s*(#[\\da-f]{6});`).exec(css)?.[1];
  if (value === undefined) {
    throw new Error(`${token} is not a six-digit hex colour.`);
  }
  return value;
}

/**
 * Computes a colour's WCAG relative luminance.
 *
 * @param hex - A six-digit hex colour.
 * @returns The luminance, from 0 to 1.
 */
function luminance(hex: string): number {
  const channel = (start: number) => {
    const value = parseInt(hex.slice(start, start + 2), 16) / 255;
    return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * channel(1) + 0.7152 * channel(3) + 0.0722 * channel(5);
}

/**
 * Computes the WCAG contrast ratio of two colours.
 *
 * @param first - A six-digit hex colour.
 * @param second - Another.
 * @returns The ratio, from 1 to 21.
 */
function contrast(first: string, second: string): number {
  const [low = 0, high = 0] = [luminance(first), luminance(second)].sort((a, b) => a - b);
  return (high + 0.05) / (low + 0.05);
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

  it('uses the signal yellow, ink and production red in both schemes', () => {
    for (const block of [themeBlocks.light, themeBlocks.dark]) {
      expect(hexToken(block, '--wp-color-primary')).toBe('#ffc400');
      expect(hexToken(block, '--wp-color-primary-foreground')).toBe('#0b0b0a');
    }
    expect(hexToken(themeBlocks.light, '--fv-color-flag-on')).toBe('#ffc400');
    expect(hexToken(themeBlocks.light, '--fv-color-production')).toBe('#c8281c');
    expect(themeBlocks.dark).not.toContain('--fv-color-production:');
  });

  it.each([
    ['--wp-color-foreground', '--wp-color-background'],
    ['--wp-color-foreground', '--wp-color-surface'],
    ['--wp-color-muted-foreground', '--wp-color-background'],
    ['--wp-color-muted-foreground', '--wp-color-surface'],
    ['--wp-color-muted-foreground', '--wp-color-muted'],
    ['--wp-color-primary-foreground', '--wp-color-primary'],
    ['--wp-color-primary', '--wp-color-primary-soft'],
    ['--wp-color-secondary-foreground', '--wp-color-secondary'],
    ['--wp-color-accent-foreground', '--wp-color-accent'],
    ['--wp-color-destructive', '--wp-color-background'],
    ['--wp-color-destructive', '--wp-color-surface'],
    ['--wp-color-destructive-foreground', '--wp-color-destructive'],
    ['--wp-color-warning', '--wp-color-surface'],
    ['--wp-color-info', '--wp-color-surface'],
    ['--fv-color-link', '--wp-color-background'],
    ['--fv-color-link', '--wp-color-surface'],
    ['--fv-color-link', '--wp-color-muted'],
  ])('keeps %s readable on %s in both schemes', (text, background) => {
    for (const block of [themeBlocks.light, themeBlocks.dark]) {
      expect(contrast(hexToken(block, text), hexToken(block, background))).toBeGreaterThanOrEqual(
        4.5,
      );
    }
  });

  it('keeps text on the flag and production colours readable', () => {
    for (const name of ['--fv-color-flag-on', '--fv-color-production']) {
      const fill = hexToken(themeBlocks.light, name);
      const text = hexToken(themeBlocks.light, `${name}-foreground`);
      expect(contrast(text, fill)).toBeGreaterThanOrEqual(4.5);
    }
  });

  it('is the only file that sets a colour, font or radius', () => {
    expect(Object.keys(STYLED_SOURCES)).toEqual(
      expect.arrayContaining(['./base.css', './console.css', '../components/Brand.tsx']),
    );
    const found = Object.entries(STYLED_SOURCES).flatMap(([path, source]) =>
      Object.entries(HARD_CODED_STYLES).flatMap(([kind, pattern]) =>
        [...source.matchAll(pattern)].map((match) => `${path}: ${kind} ${match[0]}`),
      ),
    );
    expect(found).toEqual([]);
  });

  it('gives the browser chrome the ink colour', () => {
    const ink = hexToken(themeBlocks.light, '--wp-color-foreground');
    expect(page).toContain(`<meta name="theme-color" content="${ink}" />`);
  });
});
