/**
 * The page every URL the console does not route renders.
 */

import { EmptyState } from '@webbpulse/ui';
import { Link } from 'react-router-dom';

import { SignalFlag } from '../../components/Brand';

/** The not-found page's heading. */
export const NOT_FOUND_TITLE = 'Page not found';

/** The not-found page's link back to the org picker. */
export const NOT_FOUND_HOME_LINK = 'Back to your organizations';

/**
 * Says the URL matches no page and links back to the org picker.
 *
 * @returns The not-found page.
 */
export function NotFoundPage() {
  return (
    <section aria-labelledby="not-found-title">
      <h2 id="not-found-title">{NOT_FOUND_TITLE}</h2>
      <EmptyState
        icon={<SignalFlag rollout={0} />}
        message="There is nothing at this address. It may have moved, or the link may be mistyped."
        action={<Link to="/">{NOT_FOUND_HOME_LINK}</Link>}
      />
    </section>
  );
}
