/**
 * Tests for the console's query keys.
 */

import { describe, expect, it } from 'vitest';

import { queryKeys } from './query-keys';

describe('queryKeys.sdkKeys', () => {
  it('keys an environment SDK key list by org, project and environment only', () => {
    expect(queryKeys.sdkKeys('org-1', 'web', 'prod')).toEqual(['sdk-keys', 'org-1', 'web', 'prod']);
  });

  it('keeps different environments apart', () => {
    expect(queryKeys.sdkKeys('org-1', 'web', 'prod')).not.toEqual(
      queryKeys.sdkKeys('org-1', 'web', 'staging'),
    );
  });
});
