/**
 * Tests for reading and wording a flag's state in an environment.
 */

import { describe, expect, it } from 'vitest';

import type { Targeting } from '../api/schemas';
import { DEFAULT_TARGETING, fakeFlag } from '../testing/fake-api';
import { flagState, formatFlagState } from './flag-state';

const FLAG = fakeFlag('web', 'new-checkout', 'New checkout');

/**
 * Builds targeting that turns a boolean flag on for a share of traffic.
 *
 * @param weight - The share, in thousandths of a percent.
 * @returns The targeting.
 */
function rolledOutTo(weight: number): Targeting {
  return {
    ...DEFAULT_TARGETING,
    fallthrough: {
      variation: null,
      rollout: {
        variations: [
          { variation: 0, weight },
          { variation: 1, weight: 100_000 - weight },
        ],
        bucket_by: null,
        context_kind: null,
      },
    },
  };
}

/**
 * Builds targeting that serves one variation to everyone.
 *
 * @param variation - The variation's index.
 * @returns The targeting.
 */
function serving(variation: number): Targeting {
  return { ...DEFAULT_TARGETING, fallthrough: { variation, rollout: null } };
}

describe('flagState', () => {
  it.each([
    { name: 'off', on: false, targeting: rolledOutTo(25_000), rollout: 0, label: 'Off' },
    { name: 'on', on: true, targeting: DEFAULT_TARGETING, rollout: 100, label: 'On' },
    { name: 'a quarter', on: true, targeting: rolledOutTo(25_000), rollout: 25, label: '25%' },
    { name: 'a sliver', on: true, targeting: rolledOutTo(100), rollout: 0.1, label: '<1%' },
    { name: 'nearly all', on: true, targeting: rolledOutTo(99_900), rollout: 99.9, label: '>99%' },
    {
      name: 'a full rollout',
      on: true,
      targeting: rolledOutTo(100_000),
      rollout: 100,
      label: 'On',
    },
    { name: 'serving false', on: true, targeting: serving(1), rollout: 0, label: '0%' },
  ])('reads $name as $label', ({ on, targeting, rollout, label }) => {
    const state = flagState(FLAG, { on, targeting });

    expect(state).toEqual({ on, rollout });
    expect(formatFlagState(state)).toBe(label);
  });

  it('counts a split between values of another kind as fully on', () => {
    const copy = { ...FLAG, kind: 'string' as const };

    expect(flagState(copy, { on: true, targeting: rolledOutTo(25_000) }).rollout).toBe(100);
  });
});
