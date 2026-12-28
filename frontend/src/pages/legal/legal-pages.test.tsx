/**
 * Tests for the privacy policy, the terms of service, and the links to them
 * from registration and the footer.
 */

import { clearPolledQueryCache } from '@webbpulse/api-client/react';
import { cleanup, fireEvent, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { FAKE_ORG_ID, FakeFlagvaneApi, fakeOrg } from '../../testing/fake-api';
import { FakeIdentity } from '../../testing/fake-auth';
import { renderConsole } from '../../testing/render';
import { LEGAL_CONTACT_EMAIL, LEGAL_EFFECTIVE_DATE, LEGAL_PARTY } from './facts';

afterEach(() => {
  cleanup();
  clearPolledQueryCache();
});

/** Each legal page's path and heading. */
const LEGAL_PAGES = [
  ['/privacy', 'Privacy Policy'],
  ['/terms', 'Terms of Service'],
] as const;

/**
 * Waits for a legal page to load.
 *
 * @param title - The page's heading.
 * @returns The page's article.
 */
async function findLegalPage(title: string): Promise<HTMLElement> {
  await screen.findByRole('heading', { name: title });
  return screen.getByRole('article');
}

/**
 * Finds the footer.
 *
 * @returns The footer element.
 */
function footer(): HTMLElement {
  return screen.getByRole('contentinfo');
}

describe.each(LEGAL_PAGES)('%s', (path, title) => {
  it.each([
    ['without a session', false],
    ['with a session', true],
  ])('opens %s', async (_case, signedIn) => {
    renderConsole(new FakeFlagvaneApi(), path, new FakeIdentity(signedIn));

    const article = await findLegalPage(title);
    expect(article.textContent).toContain(LEGAL_PARTY);
    expect(article.textContent).toContain(LEGAL_EFFECTIVE_DATE);
    const [contact] = within(article).getAllByRole('link', { name: LEGAL_CONTACT_EMAIL });
    expect(contact?.getAttribute('href')).toBe(`mailto:${LEGAL_CONTACT_EMAIL}`);
  });

  it('names WebbPulse and no individual, in the page and the footer', async () => {
    renderConsole(new FakeFlagvaneApi(), path, new FakeIdentity(false));

    const article = await findLegalPage(title);
    expect(article.textContent).toContain('run by WebbPulse.');
    expect(footer().textContent).toContain('Flagvane is run by WebbPulse.');
    for (const region of [article, footer()]) {
      expect(region.innerHTML).toContain('mailto:support@webbpulse.com');
      expect(region.innerHTML).not.toMatch(/tyler|doing business as/i);
    }
  });

  it('names itself in the document title only while it is open', async () => {
    document.title = 'Flagvane';
    const { unmount } = renderConsole(new FakeFlagvaneApi(), path, new FakeIdentity(false));

    await findLegalPage(title);
    expect(document.title).toBe(`${title} | Flagvane`);

    unmount();
    expect(document.title).toBe('Flagvane');
  });

  it('is linked from the registration form', async () => {
    renderConsole(new FakeFlagvaneApi(), '/register', new FakeIdentity(false));

    await screen.findByRole('heading', { name: 'Create an account' });
    fireEvent.click(within(screen.getByRole('main')).getByRole('link', { name: title }));

    expect(await findLegalPage(title)).toBeTruthy();
  });

  it('is linked from the footer of a signed-out page', async () => {
    renderConsole(new FakeFlagvaneApi(), '/login', new FakeIdentity(false));

    await screen.findByRole('heading', { name: 'Sign in' });
    fireEvent.click(within(footer()).getByRole('link', { name: title }));

    expect(await findLegalPage(title)).toBeTruthy();
  });
});

describe('the privacy policy', () => {
  it('discloses every browser store and each kind of sign-in attempt', async () => {
    renderConsole(new FakeFlagvaneApi(), '/privacy', new FakeIdentity(false));

    const article = await findLegalPage('Privacy Policy');
    expect(article.textContent).toContain('One cookie');
    expect(article.textContent).toContain('Session storage');
    expect(article.textContent).toContain('Local storage');
    expect(article.textContent).toContain(
      'Sign-in attempts (successful, failed and locked): 30 days',
    );
  });
});

describe('the terms of service', () => {
  it('are governed by California law', async () => {
    renderConsole(new FakeFlagvaneApi(), '/terms', new FakeIdentity(false));

    const article = await findLegalPage('Terms of Service');
    expect(article.textContent).toContain('the laws of the State of California');
  });
});

describe('the footer', () => {
  it('publishes the contact address and legal links inside an org', async () => {
    renderConsole(
      new FakeFlagvaneApi().seedOrgs(fakeOrg(FAKE_ORG_ID, 'Acme')),
      `/orgs/${FAKE_ORG_ID}`,
    );

    await screen.findByRole('navigation', { name: 'Console' });
    const contact = within(footer()).getByRole('link', { name: LEGAL_CONTACT_EMAIL });
    expect(contact.getAttribute('href')).toBe(`mailto:${LEGAL_CONTACT_EMAIL}`);
    expect(within(footer()).getByRole('link', { name: 'Terms of Service' })).toBeTruthy();
    expect(within(footer()).getByRole('link', { name: 'Privacy Policy' })).toBeTruthy();
  });
});
