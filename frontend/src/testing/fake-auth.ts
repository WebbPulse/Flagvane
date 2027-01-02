/**
 * An in-memory identity service for component tests: a real `@webbpulse/auth`
 * client, built as the console builds it, over a fake `fetch` answering the `/api/auth` routes.
 */

import type { AuthClient } from '@webbpulse/auth';

import { createConsoleAuth } from '../session';

/** The API origin the fake answers on. */
export const FAKE_API_BASE_URL = 'https://api.test';

/** The account the fake accepts. */
export const FAKE_EMAIL = 'ada@example.com';

/** The password of {@link FAKE_EMAIL}. */
export const FAKE_PASSWORD = 'correct horse battery staple';

/** The user id of {@link FAKE_EMAIL}'s account, the subject of every token the fake issues. */
export const FAKE_USER_ID = 'user-1';

/** The verification token the fake accepts, once. */
export const FAKE_VERIFICATION_TOKEN = 'verification-token';

/** The message the fake refuses a verification link with, as the identity routes word it. */
export const FAKE_INVALID_LINK_MESSAGE = 'This link is no longer valid. Request a new one.';

/** The message the fake refuses a password with, as the identity routes word it. */
export const FAKE_PASSWORD_REJECTED_MESSAGE = 'Use a password of at least 12 characters.';

/** The message the fake refuses a registration with when registration is closed. */
export const FAKE_REGISTRATION_CLOSED_MESSAGE = 'Registration is not open.';

/**
 * How the fake answers `POST /api/auth/register` for a new address:
 * `verify` refuses it until the address is verified, as a deployment with
 * verification required does; `sign-in` issues a session; `reject-password`
 * fails the password policy; `closed` has registration switched off; and
 * `unreachable` fails the request before it reaches the routes.
 */
export type FakeRegistration = 'verify' | 'sign-in' | 'reject-password' | 'closed' | 'unreachable';

/**
 * How the fake answers `POST /api/auth/verify-email`: `sent` gives the neutral
 * 200 the identity router answers for every address, `rate-limited` a 429,
 * `unavailable` the refusal of a deployment with no sender, `broken` a 500 the
 * client does not model, and `unreachable` fails before reaching the routes.
 */
export type FakeVerificationRequest =
  'sent' | 'rate-limited' | 'unavailable' | 'broken' | 'unreachable';

/** The lifetime of every token the fake issues, in seconds. */
const TOKEN_LIFETIME_SECONDS = 900;

/**
 * Builds a JSON response.
 *
 * @param status - The HTTP status.
 * @param body - The JSON body.
 * @returns The response.
 */
function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  });
}

/**
 * Builds an unsigned token shaped like the access tokens the identity service
 * issues, unique per serial number.
 *
 * @param userId - The account the token names, or null for a token naming none.
 * @param serial - The token's serial number.
 * @returns The token.
 */
function fakeAccessToken(userId: string | null, serial: number): string {
  const subject = userId === null ? {} : { sub: userId };
  const claims = btoa(JSON.stringify({ ...subject, jti: String(serial) }));
  return `fake.${claims.replaceAll('+', '-').replaceAll('/', '_').replaceAll('=', '')}.unsigned`;
}

/**
 * Builds a refusal in the identity routes' error envelope.
 *
 * @param status - The HTTP status.
 * @param errorCode - The envelope's error code.
 * @param message - The envelope's message.
 * @returns The response.
 */
function refusal(status: number, errorCode: string, message: string): Response {
  return json(status, {
    success: false,
    status,
    message,
    request_id: 'fake-request',
    error_code: errorCode,
  });
}

/**
 * Reads one string field of a parsed JSON body.
 *
 * @param body - The parsed body.
 * @param field - The field's name.
 * @returns The field's value, or null when it is missing or not a string.
 */
function readString(body: unknown, field: string): string | null {
  if (typeof body !== 'object' || body === null || !(field in body)) {
    return null;
  }
  const value: unknown = Reflect.get(body, field);
  return typeof value === 'string' ? value : null;
}

/**
 * Reads a request body as JSON, or null for none.
 *
 * @param body - The request body.
 * @returns The parsed body.
 */
function readBody(body: BodyInit | null | undefined): unknown {
  return typeof body === 'string' ? JSON.parse(body) : null;
}

/**
 * Whether a body carries the fake account's credentials.
 *
 * @param body - The parsed login body.
 * @returns True for the right email and password.
 */
function isFakeAccount(body: unknown): boolean {
  if (typeof body !== 'object' || body === null) {
    return false;
  }
  return (
    'email' in body &&
    body.email === FAKE_EMAIL &&
    'password' in body &&
    body.password === FAKE_PASSWORD
  );
}

/** The identity routes and the session cookie they hold, in memory. */
export class FakeIdentity {
  /** Whether the refresh cookie is live. */
  hasSession: boolean;
  /** The account the refresh cookie belongs to, or null to issue tokens naming none. */
  userId: string | null = FAKE_USER_ID;
  /** How many times the console reloaded the page. */
  reloads = 0;
  /** The identity routes called, in order. */
  readonly calls: string[] = [];
  /** How a registration for a new address is answered. */
  registration: FakeRegistration = 'verify';
  /** Whether {@link FAKE_VERIFICATION_TOKEN} has been spent. */
  verificationSpent = false;
  /** Whether verification confirmations fail before reaching the routes. */
  verificationUnreachable = false;
  /** How many verification confirmations the fake has received. */
  verificationAttempts = 0;
  /** How a request for a new verification link is answered. */
  verificationRequest: FakeVerificationRequest = 'sent';
  /** The addresses new verification links were requested for, in order. */
  readonly verificationRequests: string[] = [];
  /** The auth client under test, built over this fake. */
  readonly client: AuthClient;
  /** How many tokens the fake has issued, for unique token values. */
  private issued = 0;

  /**
   * Builds the fake and its client.
   *
   * @param signedIn - Whether a session cookie is already held.
   */
  constructor(signedIn: boolean) {
    this.hasSession = signedIn;
    this.client = createConsoleAuth(
      {
        baseUrl: FAKE_API_BASE_URL,
        disableProactiveRefresh: true,
        clientOptions: { fetch: this.fetch, retries: 0 },
      },
      () => {
        this.reloads += 1;
      },
    );
  }

  /**
   * Issues a token response and holds the session.
   *
   * @returns The response.
   */
  private issue(): Response {
    this.issued += 1;
    this.hasSession = true;
    return json(200, {
      access_token: fakeAccessToken(this.userId, this.issued),
      token_type: 'Bearer',
      expires_in: TOKEN_LIFETIME_SECONDS,
    });
  }

  /**
   * Answers a registration the way the identity router does: a taken address
   * gets the same neutral 200 whatever the mode.
   *
   * @param body - The parsed registration body.
   * @returns The response.
   */
  private register(body: unknown): Promise<Response> {
    if (this.registration === 'unreachable') {
      return Promise.reject(new TypeError('Failed to fetch'));
    }
    if (this.registration === 'closed') {
      return Promise.resolve(
        refusal(403, 'REGISTRATION_DISABLED', FAKE_REGISTRATION_CLOSED_MESSAGE),
      );
    }
    if (this.registration === 'reject-password') {
      return Promise.resolve(refusal(422, 'PASSWORD_TOO_SHORT', FAKE_PASSWORD_REJECTED_MESSAGE));
    }
    if (readString(body, 'email') === FAKE_EMAIL) {
      return Promise.resolve(json(200, { registered: true }));
    }
    if (this.registration === 'sign-in') {
      return Promise.resolve(this.issue());
    }
    return Promise.resolve(
      refusal(
        403,
        'EMAIL_VERIFICATION_REQUIRED',
        'Check your email to confirm your address before signing in.',
      ),
    );
  }

  /**
   * Answers a verification link confirmation, accepting the known token once.
   *
   * @param body - The parsed confirmation body.
   * @returns The response.
   */
  private confirmVerification(body: unknown): Response {
    this.verificationAttempts += 1;
    if (readString(body, 'token') !== FAKE_VERIFICATION_TOKEN || this.verificationSpent) {
      return refusal(400, 'INVALID_LINK', FAKE_INVALID_LINK_MESSAGE);
    }
    this.verificationSpent = true;
    return json(200, { verified: true, user_id: FAKE_USER_ID });
  }

  /**
   * Answers a request for a new verification link. Every address gets the same
   * answer, as the identity router gives.
   *
   * @param body - The parsed request body.
   * @returns The response.
   */
  private requestVerification(body: unknown): Promise<Response> {
    this.verificationRequests.push(readString(body, 'email') ?? '');
    switch (this.verificationRequest) {
      case 'sent':
        return Promise.resolve(json(200, { sent: true }));
      case 'rate-limited':
        return Promise.resolve(refusal(429, 'RATE_LIMITED', 'Too many requests.'));
      case 'unavailable':
        return Promise.resolve(refusal(503, 'EMAIL_NOT_CONFIGURED', 'Email is not configured.'));
      case 'broken':
        return Promise.resolve(refusal(500, 'INTERNAL_ERROR', 'Internal server error.'));
      case 'unreachable':
        return Promise.reject(new TypeError('Failed to fetch'));
    }
  }

  /**
   * Answers one request the way the identity router does.
   *
   * @param input - The request URL.
   * @param init - The request options.
   * @returns The response.
   */
  private readonly fetch = (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const url = new URL(input instanceof Request ? input.url : String(input));
    this.calls.push(url.pathname);
    switch (url.pathname) {
      case '/api/auth/refresh':
        return Promise.resolve(
          this.hasSession ? this.issue() : json(401, { error_code: 'NO_SESSION' }),
        );
      case '/api/auth/login':
        return Promise.resolve(
          isFakeAccount(readBody(init?.body))
            ? this.issue()
            : json(401, { error_code: 'INVALID_CREDENTIALS' }),
        );
      case '/api/auth/register':
        return this.register(readBody(init?.body));
      case '/api/auth/verify-email':
        return this.requestVerification(readBody(init?.body));
      case '/api/auth/verify-email/confirm':
        return this.verificationUnreachable
          ? Promise.reject(new TypeError('Failed to fetch'))
          : Promise.resolve(this.confirmVerification(readBody(init?.body)));
      case '/api/auth/logout':
        this.hasSession = false;
        return Promise.resolve(new Response(null, { status: 204 }));
      default:
        return Promise.resolve(json(404, { detail: 'Not Found' }));
    }
  };
}
