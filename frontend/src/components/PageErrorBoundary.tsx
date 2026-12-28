/**
 * The boundary around each routed page: a page that fails to load or render
 * is replaced by an error with a retry, and the shell around it stays usable.
 */

import {
  LeanRouteErrorBoundary,
  type RouteErrorFallbackProps,
} from '@webbpulse/app-shell/react-router/lean';
import { LoadError } from '@webbpulse/ui';
import type { ReactNode } from 'react';

import type { RecordPageError } from './page-errors';

/** Shown when a page threw while loading or rendering. */
export const PAGE_FAILED = 'Something went wrong on this page.';

/** The button that renders a failed page again. */
export const PAGE_RETRY = 'Try again';

/** Shown when a page's code could not be downloaded. */
export const PAGE_CHUNK_FAILED =
  'This page could not be downloaded. Check your connection, then reload.';

/** The button that reloads the console after a page's code failed to download. */
export const PAGE_RELOAD = 'Reload';

/** Props of {@link PageErrorBoundary}. */
export interface PageErrorBoundaryProps {
  /** The page to guard. */
  children: ReactNode;
  /** The page's full route pattern, recorded with its errors. */
  pattern: string;
  /** Records every error the boundary catches. */
  recordError: RecordPageError;
  /** Shown while the browser reloads to pick up a newer build. */
  reloadingFallback: ReactNode;
}

/**
 * Draws the error in place of a failed page. The thrown message stays out of
 * it, since it can carry internal detail.
 *
 * @param props - What went wrong and how to recover.
 * @returns The error with its retry button.
 */
function renderPageError({ kind, retry }: RouteErrorFallbackProps): ReactNode {
  return kind === 'chunk' ? (
    <LoadError message={PAGE_CHUNK_FAILED} retryLabel={PAGE_RELOAD} onRetry={retry} />
  ) : (
    <LoadError message={PAGE_FAILED} retryLabel={PAGE_RETRY} onRetry={retry} />
  );
}

/**
 * Guards one page. Retrying renders the page again, or reloads the console
 * when its code failed to download; moving to another URL clears the error.
 *
 * @param props - The page, its pattern, the recorder and the reload screen.
 * @returns The page, or the error after it threw.
 */
export function PageErrorBoundary({
  children,
  pattern,
  recordError,
  reloadingFallback,
}: PageErrorBoundaryProps) {
  return (
    <LeanRouteErrorBoundary
      fallback={renderPageError}
      reloadingFallback={reloadingFallback}
      onError={(error, { componentStack }) => {
        recordError({ error, pattern, componentStack: componentStack ?? undefined });
      }}
    >
      {children}
    </LeanRouteErrorBoundary>
  );
}
