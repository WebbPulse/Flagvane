/**
 * Tests for the SDK's version constant.
 */

import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

import { VERSION } from './index.js';

/**
 * Reads the version field of the package manifest.
 *
 * @returns The manifest's version string.
 * @throws Error when the manifest carries no string version.
 */
function manifestVersion(): string {
  const manifest: unknown = JSON.parse(
    readFileSync(new URL('../package.json', import.meta.url), 'utf8'),
  );
  if (
    typeof manifest === 'object' &&
    manifest !== null &&
    'version' in manifest &&
    typeof manifest.version === 'string'
  ) {
    return manifest.version;
  }
  throw new Error('package.json has no string version.');
}

describe('VERSION', () => {
  it('matches the version in package.json', () => {
    expect(VERSION).toBe(manifestVersion());
  });
});
