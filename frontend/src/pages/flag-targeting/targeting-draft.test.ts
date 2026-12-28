/** Tests for the rules a targeting draft is checked against before it is saved. */

import { describe, expect, it } from 'vitest';

import type { Targeting } from '../../api/schemas';
import { DEFAULT_TARGETING } from '../../testing/fake-api';
import { targetingProblems, variationLabel } from './targeting-draft';

/**
 * Builds targeting with some individual targets.
 *
 * @param targets - The targets.
 * @returns The targeting.
 */
function withTargets(targets: Targeting['targets']): Targeting {
  return { ...DEFAULT_TARGETING, targets };
}

describe('targetingProblems', () => {
  it('accepts one key in two targets of different context kinds', () => {
    const targeting = withTargets([
      { values: ['a'], variation: 0, context_kind: null },
      { values: ['a'], variation: 1, context_kind: 'device' },
    ]);

    expect(targetingProblems(targeting, 2)).toEqual({});
  });

  it('treats no context kind as the user kind', () => {
    const targeting = withTargets([
      { values: ['a'], variation: 0, context_kind: null },
      { values: ['a'], variation: 1, context_kind: 'user' },
    ]);

    expect(targetingProblems(targeting, 2)).toEqual({
      'targeting.targets.1.values': 'a is already in target 1.',
    });
  });

  it('names a key repeated within one target', () => {
    const targeting = withTargets([{ values: ['a', 'a'], variation: 0, context_kind: null }]);

    expect(targetingProblems(targeting, 2)).toEqual({
      'targeting.targets.0.values': 'a is listed more than once.',
    });
  });

  it('refuses variations the flag does not have', () => {
    const targeting: Targeting = {
      ...withTargets([{ values: ['a'], variation: 2, context_kind: null }]),
      off_variation: 5,
      fallthrough: { variation: 3, rollout: null },
    };

    expect(Object.keys(targetingProblems(targeting, 2)).sort()).toEqual([
      'targeting.fallthrough.variation',
      'targeting.off_variation',
      'targeting.targets.0.variation',
    ]);
  });
});

describe('variationLabel', () => {
  it('shows the value, with the name when there is one', () => {
    expect(variationLabel({ name: 'On', value: true, description: '' })).toBe('On (true)');
    expect(variationLabel({ name: '', value: 'blue', description: '' })).toBe('"blue"');
  });
});
