/**
 * Statistical and robustness properties of the evaluation engine.
 */

import { describe, expect, it } from 'vitest';

import { BUCKET_COUNT, evaluate, type FlagConfig } from './index.js';

const CONTEXT_COUNT = 100_000;
const TOLERANCE = 0.01;

/**
 * Builds a flag whose fallthrough splits across one variation per weight.
 *
 * @param salt - The flag's salt.
 * @param weights - Weights in thousandths of a percent, summing to 100000.
 * @returns The flag config.
 */
function splitFlag(salt: string, weights: readonly number[]): FlagConfig {
  return {
    key: 'checkout-redesign',
    on: true,
    salt,
    variations: weights.map((_, index) => index),
    fallthrough: {
      rollout: { variations: weights.map((weight, variation) => ({ variation, weight })) },
    },
  };
}

describe('rollouts', () => {
  it.each([
    ['a1b2c3', [10_000, 30_000, 60_000]],
    ['pepper', [1_000, 99_000]],
  ])('land within one point of each weight over 100k contexts (salt %s)', (salt, weights) => {
    const flag = splitFlag(salt, weights);
    const served = new Map<number | null, number>();
    for (let index = 0; index < CONTEXT_COUNT; index += 1) {
      const { variation_index: variation } = evaluate(
        flag,
        { targetingKey: `user-${index}` },
        {},
        {},
      );
      served.set(variation, (served.get(variation) ?? 0) + 1);
    }
    expect(served.has(null)).toBe(false);
    weights.forEach((weight, index) => {
      const share = (served.get(index) ?? 0) / CONTEXT_COUNT;
      expect(Math.abs(share - weight / BUCKET_COUNT)).toBeLessThanOrEqual(TOLERANCE);
    });
  });

  it('serve the same variation to the same context every time', () => {
    const flag = splitFlag('stable', [50_000, 50_000]);
    const first = evaluate(flag, { targetingKey: 'user-7' }, {}, {});
    for (let attempt = 0; attempt < 10; attempt += 1) {
      expect(evaluate(flag, { targetingKey: 'user-7' }, {}, {})).toStrictEqual(first);
    }
  });

  it('bucket an integer beyond the safe range by its exact decimal digits', () => {
    const flag: FlagConfig = {
      ...splitFlag('big', [50_000, 50_000]),
      fallthrough: {
        rollout: {
          bucket_by: 'id',
          variations: [
            { variation: 0, weight: 50_000 },
            { variation: 1, weight: 50_000 },
          ],
        },
      },
    };
    const byNumber = evaluate(flag, { targetingKey: 'u', attributes: { id: 1e21 } }, {}, {});
    const byText = evaluate(
      flag,
      { targetingKey: 'u', attributes: { id: '1000000000000000000000' } },
      {},
      {},
    );
    expect(byNumber).toStrictEqual(byText);
  });
});

describe('robustness', () => {
  it('reports a prerequisite chain too deep to evaluate as an error instead of throwing', () => {
    const depth = 100_000;
    const flags: Record<string, FlagConfig> = {};
    for (let index = 0; index < depth; index += 1) {
      flags[`flag-${index}`] = {
        key: `flag-${index}`,
        on: true,
        salt: '',
        variations: [false, true],
        fallthrough: { variation: 1 },
        prerequisites: [{ key: `flag-${index + 1}`, variation: 1 }],
      };
    }
    const result = evaluate(flags['flag-0'], { targetingKey: 'user-1' }, {}, flags);
    expect([result.reason, result.error_code]).toStrictEqual(['ERROR', 'GENERAL']);
  });

  it('never throws on inputs of the wrong type', () => {
    const inputs: unknown[] = [undefined, null, 0, 'flag', [], () => 1, Symbol('flag')];
    for (const input of inputs) {
      expect(evaluate(input, input, input, input).reason).toBe('ERROR');
    }
  });

  it('does not read inherited properties as attributes', () => {
    const flag: FlagConfig = {
      key: 'flag',
      on: true,
      salt: '',
      variations: ['off', 'on'],
      fallthrough: { variation: 0 },
      rules: [
        {
          id: 'proto',
          clauses: [{ attribute: 'constructor', op: 'in', values: [], negate: true }],
          variation: 1,
        },
      ],
    };
    expect(evaluate(flag, { targetingKey: 'u' }, {}, {}).variation_index).toBe(0);
  });

  it('treats a regular expression as an unanchored search with code point semantics', () => {
    const flag: FlagConfig = {
      key: 'flag',
      on: true,
      salt: '',
      variations: ['off', 'on'],
      fallthrough: { variation: 0 },
      rules: [
        {
          id: 'emoji',
          clauses: [{ attribute: 'name', op: 'matches', values: ['^.$'] }],
          variation: 1,
        },
      ],
    };
    expect(evaluate(flag, { attributes: { name: '🚀' } }, {}, {}).variation_index).toBe(1);
  });
});
