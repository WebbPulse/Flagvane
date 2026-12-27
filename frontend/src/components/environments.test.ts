/**
 * Tests for the environment rules.
 */

import { describe, expect, it } from 'vitest';

import { isProductionEnvironment } from './environments';

describe('isProductionEnvironment', () => {
  it.each([
    ['production', 'Production'],
    ['prod', 'Prod'],
    ['PROD', 'Main'],
    ['eu-1', 'EU production'],
    ['live', 'Live'],
  ])('treats %s (%s) as production', (key, name) => {
    expect(isProductionEnvironment({ key, name })).toBe(true);
  });

  it.each([
    ['staging', 'Staging'],
    ['dev', 'Development'],
    ['qa', 'QA'],
    ['preproduction', 'Preproduction'],
    ['pre-prod', 'Pre-production'],
  ])('does not treat %s (%s) as production', (key, name) => {
    expect(isProductionEnvironment({ key, name })).toBe(false);
  });
});
