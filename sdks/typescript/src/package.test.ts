/**
 * Guards the SDK's supply chain: no runtime dependencies, and nothing outside the package is
 * imported by the main entry point.
 */

import { readdirSync, readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

const ROOT = new URL('../', import.meta.url);
const SOURCES = new URL('./', import.meta.url);
const OPENFEATURE_PEERS = ['@openfeature/core', '@openfeature/server-sdk', '@openfeature/web-sdk'];

/**
 * Reads the package manifest.
 *
 * @returns The decoded manifest.
 * @throws Error When the manifest is not a JSON object.
 */
function manifest(): Record<string, unknown> {
  const decoded: unknown = JSON.parse(readFileSync(new URL('package.json', ROOT), 'utf8'));
  if (typeof decoded !== 'object' || decoded === null || Array.isArray(decoded)) {
    throw new Error('package.json is not a JSON object.');
  }
  return Object.fromEntries(Object.entries(decoded));
}

/**
 * Lists the module specifiers a source file imports or re-exports.
 *
 * @param source - The file's text.
 * @returns The specifiers.
 */
function specifiers(source: string): string[] {
  return [...source.matchAll(/\b(?:from|import)\s*\(?\s*'([^']+)'/g)].flatMap((match) =>
    match[1] === undefined ? [] : [match[1]],
  );
}

/**
 * Lists the shipped source files reachable from the main entry, recursively.
 *
 * @param directory - The directory to list.
 * @returns The files' URLs.
 */
function shippedSources(directory: URL): URL[] {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    if (entry.isDirectory()) {
      return shippedSources(new URL(`${entry.name}/`, directory));
    }
    const isShipped =
      entry.name.endsWith('.ts') &&
      !entry.name.endsWith('.test.ts') &&
      entry.name !== 'openfeature.ts';
    return isShipped ? [new URL(entry.name, directory)] : [];
  });
}

describe('package.json', () => {
  it('declares no runtime dependencies', () => {
    expect(manifest()['dependencies'] ?? {}).toEqual({});
    expect(manifest()['optionalDependencies'] ?? {}).toEqual({});
    expect(manifest()['bundledDependencies'] ?? []).toEqual([]);
  });

  it('declares the OpenFeature packages only as optional peers', () => {
    const peers = manifest()['peerDependencies'];
    const meta = manifest()['peerDependenciesMeta'];
    expect(Object.keys(typeof peers === 'object' && peers !== null ? peers : {}).sort()).toEqual(
      OPENFEATURE_PEERS,
    );
    expect(meta).toEqual(
      Object.fromEntries(OPENFEATURE_PEERS.map((name) => [name, { optional: true }])),
    );
  });

  it('exposes the OpenFeature providers through their own entry point', () => {
    expect(manifest()['exports']).toEqual({
      '.': { types: './dist/index.d.ts', import: './dist/index.js' },
      './openfeature': { types: './dist/openfeature.d.ts', import: './dist/openfeature.js' },
    });
  });
});

describe('main entry point', () => {
  it('imports only its own modules', () => {
    const external = shippedSources(SOURCES).flatMap((file) =>
      specifiers(readFileSync(file, 'utf8'))
        .filter((specifier) => !specifier.startsWith('./') && !specifier.startsWith('../'))
        .map((specifier) => `${file.pathname}: ${specifier}`),
    );
    expect(external).toEqual([]);
  });
});
