/**
 * Tests for the flag kind display names.
 */

import { describe, expect, it } from 'vitest';

import { formatFlagKind } from './flag-kind';

describe('formatFlagKind', () => {
  it.each([
    ['boolean', 'Boolean'],
    ['string', 'String'],
    ['number', 'Number'],
    ['json', 'JSON'],
  ] as const)('names %s as %s', (kind, label) => {
    expect(formatFlagKind(kind)).toBe(label);
  });
});
