/**
 * Tests that the brand fonts are self-hosted: every face in the theme loads a
 * WOFF2 file from the console's own origin, beside its licence, and every font
 * stack still ends in system fonts.
 */

import { describe, expect, it } from 'vitest';

import theme from './theme.css?raw';

/** The files served from `/fonts/`, by path; only their names are read. */
const FONT_FILES = Object.keys(import.meta.glob('../../public/fonts/*', { query: '?url' })).map(
  (path) => path.replace('../../public', ''),
);

/** The body of every `@font-face` rule in the theme. */
const FACES = [...theme.matchAll(/@font-face\s*\{([^}]*)\}/g)].map((match) => match[1] ?? '');

/**
 * Lists the addresses a stylesheet loads from.
 *
 * @param css - The stylesheet source.
 * @returns Every `url()` in it, unquoted.
 */
function urls(css: string): string[] {
  return [...css.matchAll(/url\(\s*['"]?([^'")]+)['"]?\s*\)/g)].map((match) => match[1] ?? '');
}

describe('brand fonts', () => {
  it('declares both families', () => {
    const families = FACES.map((face) => /font-family:\s*'([^']+)'/.exec(face)?.[1]);

    expect(families).toEqual(['Archivo', 'IBM Plex Mono']);
  });

  it('loads every face from a WOFF2 file the console serves itself', () => {
    const sources = FACES.flatMap(urls);

    expect(sources).toHaveLength(FACES.length);
    expect(urls(theme)).toEqual(sources);
    for (const source of sources) {
      expect(source).toMatch(/^\/fonts\/[\w-]+\.woff2$/);
      expect(FONT_FILES).toContain(source);
      expect(FONT_FILES).toContain(source.replace('-latin.woff2', '-OFL.txt'));
    }
  });

  it('shows text in the fallback while a font loads', () => {
    for (const face of FACES) {
      expect(face).toMatch(/font-display:\s*swap;/);
    }
  });

  it('keeps system fonts behind both brand fonts', () => {
    expect(theme).toMatch(/--wp-font-sans:\s*Archivo, system-ui, sans-serif;/);
    expect(theme).toMatch(/--fv-font-mono:\s*'IBM Plex Mono', ui-monospace,[^;]*monospace;/);
  });
});
