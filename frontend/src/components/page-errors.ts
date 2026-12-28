/**
 * How the console records an error that took a page down.
 */

/** An error a page's boundary caught. */
export interface PageError {
  /** The value that was thrown. */
  error: unknown;
  /**
   * The route pattern of the page that threw, such as `/orgs/:org/billing`.
   * The pattern stands in for the URL, which can carry ids and tokens.
   */
  pattern: string;
  /** React's stack of the components that were rendering, when it gave one. */
  componentStack: string | undefined;
}

/** Records an error a page's boundary caught. */
export type RecordPageError = (failure: PageError) => void;

/**
 * Records a page error in the browser's console.
 *
 * @param failure - The error and the page it came from.
 */
export function logPageError({ error, pattern, componentStack }: PageError): void {
  console.error('A console page failed.', { pattern, componentStack }, error);
}
