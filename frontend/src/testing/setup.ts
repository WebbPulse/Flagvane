/**
 * Vitest setup: gives jsdom the browser APIs the shared Radix-based
 * `@webbpulse/ui` controls measure themselves with.
 */

/**
 * A `ResizeObserver` that never reports, standing in for the browser's in
 * jsdom, which has none.
 */
class InertResizeObserver implements ResizeObserver {
  /** Starts watching an element; jsdom never resizes, so it never reports. */
  observe(): void {
    return undefined;
  }

  /** Stops watching an element. */
  unobserve(): void {
    return undefined;
  }

  /** Stops watching every element. */
  disconnect(): void {
    return undefined;
  }
}

if (typeof globalThis.ResizeObserver === 'undefined') {
  globalThis.ResizeObserver = InertResizeObserver;
}
