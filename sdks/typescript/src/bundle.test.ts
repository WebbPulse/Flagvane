/**
 * Guards the browser bundle: the main entry point, bundled and minified for browsers, stays under
 * FLAG-8's 10 kB gzipped budget and pulls in nothing from outside the package.
 */

import { fileURLToPath } from 'node:url';
import { gzipSync } from 'node:zlib';

import { build, type OutputChunk } from 'rolldown';
import { describe, expect, it } from 'vitest';

const MAIN_ENTRY = fileURLToPath(new URL('./index.ts', import.meta.url));
const GZIPPED_BUDGET_BYTES = 10_000;

/**
 * Bundles the main entry point for browsers, minified and tree-shaken, as an application would.
 *
 * @returns The single output chunk.
 * @throws Error When the bundle does not produce exactly one chunk.
 */
async function browserBundle(): Promise<OutputChunk> {
  const { output } = await build({
    input: MAIN_ENTRY,
    platform: 'browser',
    write: false,
    output: { format: 'esm', minify: true },
  });
  const chunks = output.filter((item): item is OutputChunk => item.type === 'chunk');
  const [chunk] = chunks;
  if (chunks.length !== 1 || chunk === undefined) {
    throw new Error(`expected one browser chunk, got ${chunks.length}`);
  }
  return chunk;
}

describe('browser bundle of the main entry point', () => {
  it(`stays under ${GZIPPED_BUDGET_BYTES} bytes gzipped`, async () => {
    const chunk = await browserBundle();
    const minified = Buffer.byteLength(chunk.code);
    const gzipped = gzipSync(chunk.code).byteLength;
    expect(
      gzipped,
      `minified ${minified} bytes, gzipped ${gzipped} bytes, budget ${GZIPPED_BUDGET_BYTES}`,
    ).toBeLessThan(GZIPPED_BUDGET_BYTES);
  });

  it('imports no other module', async () => {
    const chunk = await browserBundle();
    expect(chunk.imports).toEqual([]);
    expect(chunk.dynamicImports).toEqual([]);
  });
});
