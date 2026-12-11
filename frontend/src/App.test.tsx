/**
 * Tests for the console shell: the header, sign-in, the session guard, the org
 * picker and the project picker.
 */

import { clearPolledQueryCache } from '@webbpulse/api-client/react';
import { act, cleanup, fireEvent, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { SIGN_IN_FAILED } from './components/SignInPage';
import { FAKE_ORG_ID, FakeFlagvaneApi, fakeOrg, fakeProject } from './testing/fake-api';
import { FAKE_EMAIL, FAKE_PASSWORD, FakeIdentity } from './testing/fake-auth';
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

  it('renders a not found page for an unknown path', () => {
    renderConsole(new FakeFlagvaneApi(), '/nowhere');

    expect(screen.getByText('Page not found.')).toBeTruthy();
  });
});
