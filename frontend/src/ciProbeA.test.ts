/**
 * Deliberately failing tests for a CI probe, file a.
 */

import { describe, expect, it } from 'vitest';

describe('CI probe a', () => {
  it('fails on purpose', () => {
    expect('probe-a').toBe('fixed');
  });

  it('still runs after the failure', () => {
    expect('probe-a').toContain('a');
  });
});
