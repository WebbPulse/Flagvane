/**
 * Tests for requesting a new verification link from the verify-email and
 * register pages.
 */

import { clearPolledQueryCache } from '@webbpulse/api-client/react';
import { cleanup, fireEvent, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { FakeFlagvaneApi } from '../testing/fake-api';
import {
  FAKE_EMAIL,
  FAKE_PASSWORD,
  FAKE_VERIFICATION_TOKEN,
  FakeIdentity,
  type FakeVerificationRequest,
} from '../testing/fake-auth';
import { renderConsole } from '../testing/render';
import {
  RESEND_FAILED,
  RESEND_RATE_LIMITED,
  RESEND_UNAVAILABLE,
  VERIFICATION_LINK_REQUESTED,
} from './ResendVerificationForm';

afterEach(() => {
  cleanup();
  clearPolledQueryCache();
});

/** An address the fake has no account for. */
const UNKNOWN_EMAIL = 'grace@example.com';

/**
 * Opens a spent verification link, whose refusal offers a new one.
 *
 * @param answer - How the fake answers a request for a new link.
 * @returns The identity service.
 */
function openSpentLink(answer: FakeVerificationRequest = 'sent'): FakeIdentity {
  const identity = new FakeIdentity(false);
  identity.verificationSpent = true;
  identity.verificationRequest = answer;
  renderConsole(
    new FakeFlagvaneApi(),
    `/verify-email?${new URLSearchParams({ token: FAKE_VERIFICATION_TOKEN }).toString()}`,
    identity,
  );
  return identity;
}

/**
 * Enters an address and asks for a new link.
 *
 * @param email - The address to enter.
 */
async function requestLink(email: string): Promise<void> {
  fireEvent.change(await screen.findByLabelText('Email'), { target: { value: email } });
  fireEvent.click(screen.getByRole('button', { name: 'Send a new link' }));
}

/**
 * The resend button.
 *
 * @returns The button element.
 */
function sendButton(): HTMLButtonElement {
  const button = screen.getByRole('button', { name: 'Send a new link' });
  if (!(button instanceof HTMLButtonElement)) {
    throw new TypeError('The send control is not a button.');
  }
  return button;
}

describe('ResendVerificationForm on a refused link', () => {
  it('requests a new link and holds the button through the cooldown', async () => {
    const identity = openSpentLink();
    await requestLink(` ${FAKE_EMAIL} `);

    expect((await screen.findByRole('status')).textContent).toBe(VERIFICATION_LINK_REQUESTED);
    expect(identity.verificationRequests).toEqual([FAKE_EMAIL]);
    expect(sendButton().disabled).toBe(true);
    expect(screen.getByText(/You can request another link in \d+ seconds\./)).toBeTruthy();
  });

  it('answers an unknown address exactly as it answers a known one', async () => {
    openSpentLink();
    await requestLink(FAKE_EMAIL);
    const known = (await screen.findByRole('status')).textContent;
    cleanup();

    const identity = openSpentLink();
    await requestLink(UNKNOWN_EMAIL);
    const unknown = (await screen.findByRole('status')).textContent;

    expect(unknown).toBe(known);
    expect(identity.verificationRequests).toEqual([UNKNOWN_EMAIL]);
  });

  it.each<[FakeVerificationRequest, string]>([
    ['rate-limited', RESEND_RATE_LIMITED],
    ['unavailable', RESEND_UNAVAILABLE],
    ['broken', RESEND_FAILED],
    ['unreachable', RESEND_FAILED],
  ])('says why a %s request sent nothing and allows another try', async (answer, message) => {
    openSpentLink(answer);
    await requestLink(FAKE_EMAIL);

    expect(await screen.findByText(message)).toBeTruthy();
    expect(screen.queryByRole('status')).toBeNull();
    expect(sendButton().disabled).toBe(false);
  });
});

describe('ResendVerificationForm after registering', () => {
  it('offers a new link for the address just registered', async () => {
    const identity = new FakeIdentity(false);
    renderConsole(new FakeFlagvaneApi(), '/register', identity);
    fireEvent.change(await screen.findByLabelText('Email'), {
      target: { value: UNKNOWN_EMAIL },
    });
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: FAKE_PASSWORD } });
    fireEvent.click(screen.getByRole('button', { name: 'Create account' }));

    expect(await screen.findByRole('heading', { name: 'Check your email' })).toBeTruthy();
    const field = screen.getByLabelText('Email');
    expect(field instanceof HTMLInputElement ? field.value : null).toBe(UNKNOWN_EMAIL);

    fireEvent.click(sendButton());

    expect((await screen.findByRole('status')).textContent).toBe(VERIFICATION_LINK_REQUESTED);
    expect(identity.verificationRequests).toEqual([UNKNOWN_EMAIL]);
  });
});
