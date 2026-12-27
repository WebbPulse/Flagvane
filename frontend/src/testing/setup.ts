/**
 * Vitest setup: gives jsdom the browser APIs the shared Radix-based
 * `@webbpulse/ui` controls measure themselves with, and loads every page's
 * chunk so navigating in a test renders the next page without suspending.
 */

import { beforeAll } from 'vitest';

import { preloadPage } from '../pages/console-page';
import { CONSOLE_PAGES } from '../pages/registry';

/**
 * A `ResizeObserver` that never reports, standing in for the browser's in
 * jsdom, which has none.
 */
class InertResizeObserver implements ResizeObserver {
  /** Starts watching an element; jsdom never resizes, so it never reports. */
  observe(): void {}

  /** Stops watching an element. */
  unobserve(): void {}

  /** Stops watching every element. */
  disconnect(): void {}
}

if (typeof globalThis.ResizeObserver === 'undefined') {
  globalThis.ResizeObserver = InertResizeObserver;
}

beforeAll(async () => {
  await Promise.all(CONSOLE_PAGES.map(preloadPage));
});
