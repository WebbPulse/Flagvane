# flagvane

The TypeScript SDK for Flagvane feature flags and experiments.

[Flagvane](https://flagvane.dev) serves feature flags to your app. The client polls your
environment's flags in the background and evaluates them locally, so a flag check never makes a
network call. It has no runtime dependencies.

## Install

```sh
npm install flagvane
```

Node.js 20 or newer is required. The package is ESM only.

## Your first flag

1. [Create a Flagvane account](https://flagvane.dev/register), then a project with a boolean flag
   whose key is `new-checkout`. Turn the flag on in the environment you want to read.
2. In the console, open the project's SDK keys page and create a server key for that environment.
   The key is shown once, so store it as a secret.
3. Save this as `first-flag.mjs`:

```js
import { FlagvaneClient } from 'flagvane';

const client = new FlagvaneClient({
  sdkKey: process.env.FLAGVANE_SDK_KEY ?? '',
  baseUrl: 'https://api.flagvane.dev',
});

if (!(await client.waitUntilReady(5000))) {
  console.warn('No flags loaded yet, so every flag returns its default.');
}

const enabled = client.booleanValue('new-checkout', false, { targetingKey: 'user-123' });
console.log(enabled ? 'new checkout' : 'old checkout');

await client.close();
```

4. Run it with your key:

```sh
FLAGVANE_SDK_KEY='<sdk key>' node first-flag.mjs
```

It prints `new checkout` while the flag is on for `user-123`. In a real service, create one client
when the process starts and close it when the process stops.

## Settings

- `sdkKey` belongs to one environment, and decides which environment's flags you get. Use a
  **server** key in code only you run. Use a **client** key in browsers and other public code: it
  reads only the flags marked as available to client-side SDKs.
- `baseUrl` is `https://api.flagvane.dev` for every project and environment.
- `targetingKey` identifies who the flag is evaluated for, such as a user id. The same key always
  gets the same side of a percentage rollout, unless you roll out by another attribute.

`stringValue`, `numberValue` and `jsonValue` work like `booleanValue`. Each has a `*Details`
method, such as `booleanDetails`, that also returns the reason, the matching rule and the variation
behind the value.

## Offline behaviour

Until the client has fetched a config, every flag resolves to the default you pass. If
Flagvane becomes unreachable later, the client keeps serving the last config it received.

## OpenFeature

The OpenFeature providers live in the `flagvane/openfeature` entry point. Install the OpenFeature
SDK you use alongside this package.

```ts
import { OpenFeature } from '@openfeature/server-sdk';
import { FlagvaneClient } from 'flagvane';
import { FlagvaneServerProvider } from 'flagvane/openfeature';

const client = new FlagvaneClient({
  sdkKey: '<sdk key>',
  baseUrl: 'https://api.flagvane.dev',
});
await OpenFeature.setProviderAndWait(new FlagvaneServerProvider(client));
```

In the browser, use `FlagvaneWebProvider` with `@openfeature/web-sdk`.

## React

```tsx
import { FlagvaneClient } from 'flagvane';
import { FlagvaneProvider, useFlag } from 'flagvane/react';

const client = new FlagvaneClient({
  sdkKey: '<sdk key>',
  baseUrl: 'https://api.flagvane.dev',
});

function Checkout() {
  const enabled = useFlag('new-checkout', false, { targetingKey: 'user-123' });
  return enabled ? <NewCheckout /> : <OldCheckout />;
}

export function App() {
  return (
    <FlagvaneProvider client={client}>
      <Checkout />
    </FlagvaneProvider>
  );
}
```

Use a client key here, because anyone can read it in the browser. The provider neither creates nor closes the client: create it once, outside rendering.

## Releases

Releases are published to npm from GitHub Actions through Trusted Publishing, with npm provenance
on every version.

## Support

Email [support@flagvane.dev](mailto:support@flagvane.dev), or open an issue on
[GitHub](https://github.com/WebbPulse/Flagvane/issues). Flagvane is made by WebbPulse.
