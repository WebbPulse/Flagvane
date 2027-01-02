/**
 * Deliberately failing tests for a CI probe, file b.
 */

import { describe, expect, it } from 'vitest';

describe('CI probe b', () => {
  it('fails on purpose', () => {
    expect('probe-b').toBe('fixed');
  });

  it('still runs after the failure', () => {
    expect('probe-b').toContain('b');
  });
});
