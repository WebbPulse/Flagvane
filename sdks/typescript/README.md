# flagvane

The TypeScript SDK for Flagvane feature flags and experiments.

The client polls your environment's config snapshot in the background with the global `fetch` and
evaluates every flag locally, so a flag check never makes a network call. It has no runtime
dependencies.

When the config service names a CDN copy of the snapshot, polls read that copy instead and fall
back to the config service, in the same poll, whenever the CDN fails.

## Install

```sh
npm install flagvane
```

Node.js 20 or newer is required. The package is ESM only.

## Use

```ts
import { FlagvaneClient } from 'flagvane';

const client = new FlagvaneClient({
  sdkKey: '<sdk key>',
  baseUrl: '<config service URL>',
});

await client.waitUntilReady(5000);
if (client.booleanValue('new-checkout', false, { targetingKey: 'user-123' })) {
  // ...
}

await client.close();
```

`stringValue`, `numberValue` and `jsonValue` work the same way, and each `*Details` method also
returns the reason, the matching rule and the variation behind the value.

## Offline behaviour

Until the client has fetched a config, every flag resolves to the default you pass. If the config
service becomes unreachable later, the client keeps serving the last config it received.

## OpenFeature

The OpenFeature providers live in the `flagvane/openfeature` entry point. Install the OpenFeature
SDK you use alongside this package.

```ts
import { OpenFeature } from '@openfeature/server-sdk';
import { FlagvaneClient } from 'flagvane';
import { FlagvaneServerProvider } from 'flagvane/openfeature';

const client = new FlagvaneClient({ sdkKey: '<sdk key>', baseUrl: '<config service URL>' });
await OpenFeature.setProviderAndWait(new FlagvaneServerProvider(client));
```

In the browser, use `FlagvaneWebProvider` with `@openfeature/web-sdk`.

## React

```tsx
import { FlagvaneClient } from 'flagvane';
import { FlagvaneProvider, useFlag } from 'flagvane/react';

const client = new FlagvaneClient({ sdkKey: '<sdk key>', baseUrl: '<config service URL>' });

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

The provider neither creates nor closes the client: create it once, outside rendering.

## Releases

Releases are published to npm from GitHub Actions through Trusted Publishing, with npm provenance
on every version.
