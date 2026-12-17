/**
 * An alert listing what went wrong with a request or a form.
 */

/** Props of {@link ErrorList}. */
export interface ErrorListProps {
  /** The messages; nothing renders when empty. */
  messages: readonly string[];
}

/**
 * Renders the messages as an alert.
 *
 * @param props - The messages.
 * @returns The alert, or nothing.
 */
export function ErrorList({ messages }: ErrorListProps) {
  if (messages.length === 0) {
    return null;
  }
  return (
    <div role="alert">
      <ul>
        {messages.map((message) => (
          <li key={message}>{message}</li>
        ))}
      </ul>
    </div>
  );
}
