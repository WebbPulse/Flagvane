/**
 * A stand-in for the browser's IntersectionObserver, which jsdom lacks, so a
 * test decides when the end of a list comes into view.
 */

import { act } from '@testing-library/react';
import { waitForListEndTrigger } from '@webbpulse/api-client/testing';
import { vi } from 'vitest';

/** The observers watching an element right now. */
const live = new Set<FakeIntersectionObserver>();

/** An observer that reports only what a test tells it to. */
class FakeIntersectionObserver implements IntersectionObserver {
  readonly root = null;
  readonly rootMargin = '';
  readonly scrollMargin = '';
  readonly thresholds: readonly number[] = [];
  /** The elements being watched. */
  private readonly targets = new Set<Element>();

  /**
   * Creates an observer.
   *
   * @param callback - Told about every reported change.
   */
  constructor(private readonly callback: IntersectionObserverCallback) {}

  /**
   * Starts watching an element.
   *
   * @param target - The element.
   */
  observe(target: Element): void {
    this.targets.add(target);
    live.add(this);
  }

  /**
   * Stops watching an element.
   *
   * @param target - The element.
   */
  unobserve(target: Element): void {
    this.targets.delete(target);
  }

  /** Stops watching everything. */
  disconnect(): void {
    this.targets.clear();
    live.delete(this);
  }

  /**
   * Lists the changes not yet reported.
   *
   * @returns None; every change is reported as it happens.
   */
  takeRecords(): IntersectionObserverEntry[] {
    return [];
  }

  /**
   * Reports whether every watched element is in view.
   *
   * @param isIntersecting - Whether they are.
   */
  report(isIntersecting: boolean): void {
    const entries = [...this.targets].map((target): IntersectionObserverEntry => {
      const rect = target.getBoundingClientRect();
      return {
        target,
        isIntersecting,
        intersectionRatio: isIntersecting ? 1 : 0,
        boundingClientRect: rect,
        intersectionRect: rect,
        rootBounds: null,
        time: 0,
      };
    });
    this.callback(entries, this);
  }
}

/**
 * Puts the fake in place of the browser's observer, with every list's end out
 * of view. Undo it with `vi.unstubAllGlobals`.
 */
export function stubIntersectionObserver(): void {
  live.clear();
  vi.stubGlobal('IntersectionObserver', FakeIntersectionObserver);
}

/**
 * Scrolls the end of every list on the page into view and out again, which
 * reads one further page of each.
 */
export async function scrollToListEnd(): Promise<void> {
  await waitForListEndTrigger();
  for (const isIntersecting of [true, false]) {
    act(() => {
      for (const observer of [...live]) {
        observer.report(isIntersecting);
      }
    });
  }
}
