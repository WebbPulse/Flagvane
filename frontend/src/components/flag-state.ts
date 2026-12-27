/**
 * How far a flag is on in one environment, for the signal flag and its label.
 */

import type { Flag, FlagEnvironment, Targeting } from '../api/schemas';

/** The thousandths of a percent a rollout weight counts in. */
const WEIGHT_PER_PERCENT = 1000;

/** A flag's state in one environment. */
export interface FlagState {
  /** Whether the flag's switch is on there. */
  on: boolean;
  /** The share of traffic it is on for by default, from 0 to 100; 0 while it is off. */
  rollout: number;
}

/**
 * Works out the share of traffic a flag that is on turns on by default. Only a
 * boolean flag can be partly on: its share is the weight serving anything but
 * `false`. A flag of another kind serves a value to everyone, so it is fully on.
 *
 * @param flag - The flag's kind and variations.
 * @param fallthrough - What the environment serves when no rule matches.
 * @returns The share, from 0 to 100.
 */
function defaultShare(
  flag: Pick<Flag, 'kind' | 'variations'>,
  fallthrough: Targeting['fallthrough'],
): number {
  if (flag.kind !== 'boolean') {
    return 100;
  }
  const turnsOn = (variation: number) => flag.variations[variation]?.value !== false;
  if (fallthrough.rollout === null) {
    return fallthrough.variation === null || turnsOn(fallthrough.variation) ? 100 : 0;
  }
  const weight = fallthrough.rollout.variations
    .filter(({ variation }) => turnsOn(variation))
    .reduce((total, served) => total + served.weight, 0);
  return weight / WEIGHT_PER_PERCENT;
}

/**
 * Reads a flag's state from its configuration in an environment.
 *
 * @param flag - The flag's kind and variations.
 * @param config - Its configuration there.
 * @returns The state.
 */
export function flagState(
  flag: Pick<Flag, 'kind' | 'variations'>,
  config: Pick<FlagEnvironment, 'on' | 'targeting'>,
): FlagState {
  return {
    on: config.on,
    rollout: config.on ? defaultShare(flag, config.targeting.fallthrough) : 0,
  };
}

/**
 * Words a flag's state: `On`, `Off`, or its share while partly rolled out. A
 * share that would round to 0% or 100% is worded as under 1% or over 99%.
 *
 * @param state - The state.
 * @returns The label.
 */
export function formatFlagState({ on, rollout }: FlagState): string {
  if (!on) {
    return 'Off';
  }
  if (rollout >= 100) {
    return 'On';
  }
  if (rollout > 0 && rollout < 1) {
    return '<1%';
  }
  return rollout > 99 ? '>99%' : `${String(Math.round(rollout))}%`;
}
