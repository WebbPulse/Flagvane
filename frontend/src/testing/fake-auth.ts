/**
 * An in-memory identity service for component tests: a real `@webbpulse/auth`
 * client over a fake `fetch` answering the `/api/auth` routes.
 */

import { createAuthClient, type AuthClient } from '@webbpulse/auth';

/** The API origin the fake answers on. */
const FAKE_API_BASE_URL = 'https://api.test';

/** The account the fake accepts. */
export const FAKE_EMAIL = 'ada@example.com';

/** The password of {@link FAKE_EMAIL}. */
export const FAKE_PASSWORD = 'correct horse battery staple';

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
  /** The auth client under test, built over this fake. */
  readonly client: AuthClient<never>;
  /** How many tokens the fake has issued, for unique token values. */
  private issued = 0;

  /**
   * Builds the fake and its client.
   *
   * @param signedIn - Whether a session cookie is already held.
   */
  constructor(signedIn: boolean) {
    this.hasSession = signedIn;
    this.client = createAuthClient<never>({
      baseUrl: FAKE_API_BASE_URL,
      disableProactiveRefresh: true,
      clientOptions: { fetch: this.fetch, retries: 0 },
    });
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
      access_token: `token-${String(this.issued)}`,
      token_type: 'Bearer',
      expires_in: TOKEN_LIFETIME_SECONDS,
    });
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
      case '/api/auth/logout':
        this.hasSession = false;
        return Promise.resolve(new Response(null, { status: 204 }));
      default:
        return Promise.resolve(json(404, { detail: 'Not Found' }));
    }
  };
}
