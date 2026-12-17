/**
 * Tests for registering an account.
 */

import { clearPolledQueryCache } from '@webbpulse/api-client/react';
import { cleanup, fireEvent, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { FakeFlagvaneApi } from '../testing/fake-api';
import {
  FAKE_EMAIL,
  FAKE_PASSWORD,
  FAKE_PASSWORD_REJECTED_MESSAGE,
  FAKE_REGISTRATION_CLOSED_MESSAGE,
  FakeIdentity,
  type FakeRegistration,
} from '../testing/fake-auth';
import { renderConsole } from '../testing/render';
import { CHECK_YOUR_EMAIL, REGISTRATION_FAILED } from './RegisterPage';

afterEach(() => {
  cleanup();
  clearPolledQueryCache();
});

/** A new address the fake has no account for. */
const NEW_EMAIL = 'grace@example.com';

/**
 * Builds a signed-out identity service answering registrations one way.
 *
 * @param registration - How a new address is answered.
 * @returns The identity service.
 */
function signedOut(registration: FakeRegistration = 'verify'): FakeIdentity {
  const identity = new FakeIdentity(false);
  identity.registration = registration;
  return identity;
}

/**
 * Fills in and submits the registration form.
 *
 * @param email - The email address to enter.
 */
async function register(email: string): Promise<void> {
  fireEvent.change(await screen.findByLabelText('Email'), { target: { value: email } });
  fireEvent.change(screen.getByLabelText('Password'), { target: { value: FAKE_PASSWORD } });
  fireEvent.click(screen.getByRole('button', { name: 'Create account' }));
}

describe('RegisterPage', () => {
  it('is linked from sign-in and links back to it', async () => {
    renderConsole(new FakeFlagvaneApi(), '/login', signedOut());

    fireEvent.click(await screen.findByRole('link', { name: 'Create an account' }));
    expect(await screen.findByRole('heading', { name: 'Create an account' })).toBeTruthy();

    fireEvent.click(screen.getByRole('link', { name: 'Sign in' }));
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeTruthy();
  });

  it('says to check the inbox when the new address must be verified', async () => {
    renderConsole(new FakeFlagvaneApi(), '/register', signedOut('verify'));

    await register(NEW_EMAIL);

    expect(await screen.findByText(CHECK_YOUR_EMAIL)).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Go to sign in' }).getAttribute('href')).toBe('/login');
  });

  it('gives a taken address the same answer as a new one', async () => {
    renderConsole(new FakeFlagvaneApi(), '/register', signedOut('verify'));

    await register(FAKE_EMAIL);

    expect(await screen.findByText(CHECK_YOUR_EMAIL)).toBeTruthy();
  });

  it('opens the console when registration signs the user in', async () => {
    const identity = signedOut('sign-in');
    renderConsole(new FakeFlagvaneApi(), '/register', identity);

    await register(NEW_EMAIL);

    expect(await screen.findByRole('heading', { name: 'Choose an organization' })).toBeTruthy();
    expect(identity.hasSession).toBe(true);
  });

  it('shows the password policy refusal and stays on the form', async () => {
    renderConsole(new FakeFlagvaneApi(), '/register', signedOut('reject-password'));

    await register(NEW_EMAIL);

    expect(await screen.findByText(FAKE_PASSWORD_REJECTED_MESSAGE)).toBeTruthy();
    expect(screen.getByRole('heading', { name: 'Create an account' })).toBeTruthy();
  });

  it('says when registration is closed', async () => {
    renderConsole(new FakeFlagvaneApi(), '/register', signedOut('closed'));

    await register(NEW_EMAIL);

    expect(await screen.findByText(FAKE_REGISTRATION_CLOSED_MESSAGE)).toBeTruthy();
  });

  it('says registration failed when the request never arrives', async () => {
    renderConsole(new FakeFlagvaneApi(), '/register', signedOut('unreachable'));

    await register(NEW_EMAIL);

    expect(await screen.findByText(REGISTRATION_FAILED)).toBeTruthy();
  });

  it('sends a signed-in visitor home', async () => {
    renderConsole(new FakeFlagvaneApi(), '/register');

    expect(await screen.findByRole('heading', { name: 'Choose an organization' })).toBeTruthy();
  });
});
