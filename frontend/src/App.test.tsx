/**
 * Tests for the console shell: the header, sign-in, the session guard, the org
 * picker and the project picker.
 */

import { clearPolledQueryCache } from '@webbpulse/api-client/react';
import { act, cleanup, fireEvent, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { DEVICE_APPROVAL_PATH } from './App';
import { SIGN_IN_FAILED } from './components/SignInPage';
import { NOT_FOUND_HOME_LINK, NOT_FOUND_TITLE } from './pages/not-found/NotFoundPage';
import { FAKE_ORG_ID, FakeFlagvaneApi, fakeOrg, fakeProject } from './testing/fake-api';
import { FAKE_API_BASE_URL, FAKE_EMAIL, FAKE_PASSWORD, FakeIdentity } from './testing/fake-auth';
import { renderConsole } from './testing/render';

afterEach(() => {
  cleanup();
  clearPolledQueryCache();
});

/**
 * Fills in and submits the sign-in form.
 *
 * @param password - The password to enter.
 */
async function signIn(password: string): Promise<void> {
  fireEvent.change(await screen.findByLabelText('Email'), { target: { value: FAKE_EMAIL } });
  fireEvent.change(screen.getByLabelText('Password'), { target: { value: password } });
  fireEvent.click(screen.getByRole('button', { name: 'Sign in' }));
}

/** The device approval page on the fake identity origin, for one pending code. */
const APPROVAL_URL = `${FAKE_API_BASE_URL}${DEVICE_APPROVAL_PATH}?user_code=WDJB-MJHT`;

/**
 * The sign-in path the device approval page sends a browser to.
 *
 * @param returnTo - The page to return to.
 * @param fresh - Whether to ask for a fresh sign-in with `prompt=login`.
 * @returns The path with its query.
 */
function deviceSignInPath(returnTo: string, fresh: boolean): string {
  const params = new URLSearchParams({ returnTo });
  if (fresh) {
    params.set('prompt', 'login');
  }
  return `/login?${params.toString()}`;
}

describe('App device approval hand-off', () => {
  it('hands a signed-in visitor straight back to the approval page', async () => {
    const redirect = vi.fn<(url: string) => void>();
    renderConsole(
      new FakeFlagvaneApi(),
      deviceSignInPath(APPROVAL_URL, false),
      undefined,
      redirect,
    );

    await vi.waitFor(() => {
      expect(redirect).toHaveBeenCalledWith(APPROVAL_URL);
    });
    expect(redirect).toHaveBeenCalledTimes(1);
  });

  it('hands a visitor back to the approval page after signing in', async () => {
    const redirect = vi.fn<(url: string) => void>();
    renderConsole(
      new FakeFlagvaneApi(),
      deviceSignInPath(APPROVAL_URL, false),
      new FakeIdentity(false),
      redirect,
    );

    await signIn(FAKE_PASSWORD);

    await vi.waitFor(() => {
      expect(redirect).toHaveBeenCalledWith(APPROVAL_URL);
    });
  });

  it('keeps the form up for a signed-in visitor when prompt=login asks for a fresh sign-in', async () => {
    const redirect = vi.fn<(url: string) => void>();
    renderConsole(new FakeFlagvaneApi(), deviceSignInPath(APPROVAL_URL, true), undefined, redirect);

    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeTruthy();
    expect(redirect).not.toHaveBeenCalled();
  });

  it('hands back to the approval page once the fresh sign-in succeeds', async () => {
    const redirect = vi.fn<(url: string) => void>();
    renderConsole(new FakeFlagvaneApi(), deviceSignInPath(APPROVAL_URL, true), undefined, redirect);

    await signIn(FAKE_PASSWORD);

    await vi.waitFor(() => {
      expect(redirect).toHaveBeenCalledWith(APPROVAL_URL);
    });
    expect(redirect).toHaveBeenCalledTimes(1);
  });

  it('stays on the form and hands nothing back when the fresh sign-in fails', async () => {
    const redirect = vi.fn<(url: string) => void>();
    renderConsole(new FakeFlagvaneApi(), deviceSignInPath(APPROVAL_URL, true), undefined, redirect);

    await signIn('wrong password');

    expect(await screen.findByText(SIGN_IN_FAILED)).toBeTruthy();
    expect(redirect).not.toHaveBeenCalled();
  });

  it.each([
    ['another site', `https://evil.test${DEVICE_APPROVAL_PATH}?user_code=WDJB-MJHT`],
    ['another identity path', `${FAKE_API_BASE_URL}/api/auth/authorize`],
  ])('never hands a signed-in visitor to %s and goes home instead', async (_label, returnTo) => {
    const redirect = vi.fn<(url: string) => void>();
    renderConsole(new FakeFlagvaneApi(), deviceSignInPath(returnTo, false), undefined, redirect);

    expect(await screen.findByRole('heading', { name: 'Choose an organization' })).toBeTruthy();
    expect(redirect).not.toHaveBeenCalled();
  });

  it('never hands to another site after a fresh sign-in', async () => {
    const redirect = vi.fn<(url: string) => void>();
    const returnTo = `https://evil.test${DEVICE_APPROVAL_PATH}`;
    renderConsole(
      new FakeFlagvaneApi(),
      deviceSignInPath(returnTo, true),
      new FakeIdentity(false),
      redirect,
    );

    await signIn(FAKE_PASSWORD);

    expect(await screen.findByRole('heading', { name: 'Choose an organization' })).toBeTruthy();
    expect(redirect).not.toHaveBeenCalled();
  });
});

describe('App', () => {
  it('renders the product name as the page heading', () => {
    renderConsole(new FakeFlagvaneApi(), '/');

    expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Flagvane');
  });

  it('sends a visitor without a session to sign-in', async () => {
    renderConsole(new FakeFlagvaneApi(), '/', new FakeIdentity(false));

    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeTruthy();
  });

  it('signs in and returns to the page the visitor asked for', async () => {
    const api = new FakeFlagvaneApi().seed(fakeProject('web', 'Web app'), [], []);
    renderConsole(api, `/orgs/${FAKE_ORG_ID}`, new FakeIdentity(false));

    await signIn(FAKE_PASSWORD);

    expect(await screen.findByRole('link', { name: 'Web app' })).toBeTruthy();
  });

  it('says sign-in failed for a wrong password and stays on the form', async () => {
    renderConsole(new FakeFlagvaneApi(), '/', new FakeIdentity(false));

    await signIn('wrong password');

    expect(await screen.findByText(SIGN_IN_FAILED)).toBeTruthy();
    expect(screen.getByRole('heading', { name: 'Sign in' })).toBeTruthy();
  });

  it('returns to sign-in when the session ends', async () => {
    const identity = new FakeIdentity(true);
    renderConsole(new FakeFlagvaneApi(), '/', identity);
    expect(await screen.findByRole('heading', { name: 'Choose an organization' })).toBeTruthy();

    identity.hasSession = false;
    await act(() => identity.client.refresh());

    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeTruthy();
  });

  it('signs out from the header', async () => {
    renderConsole(new FakeFlagvaneApi(), '/');

    fireEvent.click(await screen.findByRole('button', { name: 'Sign out' }));

    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeTruthy();
  });

  it('lists the signed-in user’s orgs and opens one', async () => {
    const api = new FakeFlagvaneApi()
      .seedOrgs(fakeOrg(FAKE_ORG_ID, 'Acme'))
      .seed(fakeProject('web', 'Web app'), [], []);
    renderConsole(api, '/');

    fireEvent.click(await screen.findByRole('link', { name: 'Acme' }));

    const link = await screen.findByRole('link', { name: 'Web app' });
    expect(link.getAttribute('href')).toBe(`/orgs/${FAKE_ORG_ID}/projects/web`);
  });

  it('says when the user belongs to no org', async () => {
    renderConsole(new FakeFlagvaneApi(), '/');

    expect(
      await screen.findByText(
        'You are not a member of any organization yet. Create one to get started.',
      ),
    ).toBeTruthy();
  });

  it('says an org is not found when its id is malformed', async () => {
    renderConsole(new FakeFlagvaneApi(), '/orgs/org-1');

    expect(await screen.findByText('Organization not found.')).toBeTruthy();
  });

  it('says when an org has no projects', async () => {
    renderConsole(new FakeFlagvaneApi(), `/orgs/${FAKE_ORG_ID}`);

    expect(await screen.findByText('This organization has no projects yet.')).toBeTruthy();
  });

  it('renders the not-found page with a way home for an unknown path', async () => {
    renderConsole(new FakeFlagvaneApi(), '/nowhere');

    expect(await screen.findByRole('heading', { name: NOT_FOUND_TITLE })).toBeTruthy();
    fireEvent.click(screen.getByRole('link', { name: NOT_FOUND_HOME_LINK }));
    expect(await screen.findByRole('heading', { name: 'Choose an organization' })).toBeTruthy();
  });
});
