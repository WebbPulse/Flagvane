# flagvane

The Python SDK for Flagvane feature flags and experiments.

[Flagvane](https://flagvane.dev) serves feature flags to your app. The client polls your
environment's flags in the background and evaluates them locally, so a flag check never makes a
network call. It has no runtime dependencies beyond the standard library.

## Install

```sh
pip install flagvane
```

The OpenFeature provider is an optional extra:

```sh
pip install "flagvane[openfeature]"
```

Python 3.10 or newer is required.

## Your first flag

1. [Create a Flagvane account](https://flagvane.dev/register), then a project with a boolean flag
   whose key is `new-checkout`. Turn the flag on in the environment you want to read.
2. In the console, open the project's SDK keys page and create a server key for that environment.
   The key is shown once, so store it as a secret.
3. Save this as `first_flag.py`:

```python
import os

from flagvane import FlagvaneClient

with FlagvaneClient(os.environ["FLAGVANE_SDK_KEY"], base_url="https://api.flagvane.dev") as client:
    if not client.wait_until_ready(timeout=5):
        print("No flags loaded yet, so every flag returns its default.")
    enabled = client.bool_value("new-checkout", False, {"targetingKey": "user-123"})
    print("new checkout" if enabled else "old checkout")
```

4. Run it with your key:

```sh
FLAGVANE_SDK_KEY='<sdk key>' python first_flag.py
```

It prints `new checkout` while the flag is on for `user-123`. In a real service, create one client
when the process starts and close it when the process stops.

## Settings

- The SDK key belongs to one environment, and decides which environment's flags you get. Use a
  **server** key in code only you run. A **client** key is for public code: it reads only the flags
  marked as available to client-side SDKs.
- `base_url` is `https://api.flagvane.dev` for every project and environment.
- `targetingKey` identifies who the flag is evaluated for, such as a user id. The same key always
  gets the same side of a percentage rollout, unless you roll out by another attribute.

`string_value`, `number_value` and `json_value` work like `bool_value`. Each has a `*_details`
method, such as `bool_details`, that also returns the reason, the matching rule and the variation
behind the value.

## asyncio

`AsyncFlagvaneClient` offers the same methods for asyncio services:

```python
import asyncio
import os

from flagvane import AsyncFlagvaneClient


async def main() -> None:
    async with AsyncFlagvaneClient(
        os.environ["FLAGVANE_SDK_KEY"], base_url="https://api.flagvane.dev"
    ) as client:
        await client.wait_until_ready(timeout=5)
        print(client.bool_value("new-checkout", False, {"targetingKey": "user-123"}))


asyncio.run(main())
```

## Offline behaviour

Until the client has fetched a config, every flag resolves to the default you pass. If
Flagvane becomes unreachable later, the client keeps serving the last config it received.
Either way it logs one warning per outage and keeps polling until the service is back.

## OpenFeature

```python
import os

from openfeature import api

from flagvane import FlagvaneClient
from flagvane.openfeature import FlagvaneProvider

client = FlagvaneClient(os.environ["FLAGVANE_SDK_KEY"], base_url="https://api.flagvane.dev")
api.set_provider_and_wait(FlagvaneProvider(client))
```

`set_provider_and_wait` needs `openfeature-sdk` 0.10 or newer. On older versions, call
`api.set_provider`, which waits by itself.

## Releases

Releases are published to PyPI from GitHub Actions through Trusted Publishing, with PEP 740
attestations on every file.

## Support

Email [support@flagvane.dev](mailto:support@flagvane.dev), or open an issue on
[GitHub](https://github.com/WebbPulse/Flagvane/issues). Flagvane is made by WebbPulse.
