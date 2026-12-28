/**
 * Holds a page with unsaved changes open until the user agrees to leave it.
 *
 * The console runs on `BrowserRouter`, where React Router's own `useBlocker`
 * is unavailable, so the guard holds the router's navigator and the browser's
 * history events itself.
 */

import { useContext, useEffect, useState, type ContextType } from 'react';
import { UNSAFE_NavigationContext } from 'react-router-dom';

/** The history object links and `navigate()` push to. */
type Navigator = ContextType<typeof UNSAFE_NavigationContext>['navigator'];

/** A held attempt to leave, and the answers to it. */
export interface UnsavedGuard {
  /** Whether leaving is waiting for an answer. */
  asking: boolean;
  /** Carries on to where the user was going. */
  leave: () => void;
  /** Stays on the page. */
  stay: () => void;
}

/**
 * Reads the position React Router stores with each history entry.
 *
 * @param state - The entry's state.
 * @returns The position, or `null` for an entry the router did not write.
 */
function historyIndex(state: unknown): number | null {
  return typeof state === 'object' &&
    state !== null &&
    'idx' in state &&
    typeof state.idx === 'number'
    ? state.idx
    : null;
}

/**
 * Holds every way off the page: links and `navigate()`, back and forward, and
 * closing or reloading the tab, which the browser asks about itself.
 * Redirects, which replace the entry, pass.
 *
 * @param navigator - The router's navigator.
 * @param ask - Receives what carries on with the held navigation.
 * @returns Releases the page.
 */
function holdPage(navigator: Navigator, ask: (proceed: () => void) => void): () => void {
  const push = navigator.push.bind(navigator);
  const index = historyIndex(window.history.state);
  let restoring = false;

  /**
   * Has the browser ask before the tab closes or reloads.
   *
   * @param event - The unload.
   */
  const onUnload = (event: BeforeUnloadEvent) => {
    event.preventDefault();
  };

  /**
   * Undoes a back or forward step before the router sees it, then asks.
   *
   * @param event - The step.
   */
  const onPop = (event: PopStateEvent) => {
    if (restoring) {
      restoring = false;
      event.stopImmediatePropagation();
      return;
    }
    const target = historyIndex(event.state);
    if (index === null || target === null || target === index) {
      return;
    }
    const delta = target - index;
    event.stopImmediatePropagation();
    restoring = true;
    window.history.go(-delta);
    ask(() => {
      release();
      window.history.go(delta);
    });
  };

  /** Lets every navigation through again. */
  const release = () => {
    navigator.push = push;
    window.removeEventListener('beforeunload', onUnload);
    window.removeEventListener('popstate', onPop, { capture: true });
  };

  navigator.push = (...args) => {
    ask(() => {
      release();
      push(...args);
    });
  };
  window.addEventListener('beforeunload', onUnload);
  window.addEventListener('popstate', onPop, { capture: true });
  return release;
}

/**
 * Asks before the user leaves a page with unsaved changes.
 *
 * @param unsaved - Whether there are changes to lose.
 * @returns The held attempt to leave and its answers.
 */
export function useUnsavedGuard(unsaved: boolean): UnsavedGuard {
  const { navigator } = useContext(UNSAFE_NavigationContext);
  const [proceed, setProceed] = useState<(() => void) | null>(null);

  useEffect(
    () =>
      unsaved
        ? holdPage(navigator, (next) => {
            setProceed(() => next);
          })
        : undefined,
    [navigator, unsaved],
  );

  return {
    asking: proceed !== null,
    leave: () => {
      setProceed(null);
      proceed?.();
    },
    stay: () => {
      setProceed(null);
    },
  };
}
