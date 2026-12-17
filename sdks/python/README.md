# flagvane

The Python SDK for Flagvane feature flags and experiments.

The client polls your environment's config snapshot in the background and evaluates every flag
locally, so a flag check never makes a network call. It has no runtime dependencies beyond the
standard library.

When the config service names a CDN copy of the snapshot, polls read that copy instead and fall
back to the config service, in the same poll, whenever the CDN fails.

## Install

```sh
pip install flagvane
```

The OpenFeature provider is an optional extra:

```sh
pip install "flagvane[openfeature]"
```

Python 3.10 or newer is required.

## Use

```python
from flagvane import FlagvaneClient

with FlagvaneClient("<sdk key>", base_url="<config service URL>") as client:
    client.wait_until_ready(timeout=5)
    if client.bool_value("new-checkout", False, {"targetingKey": "user-123"}):
        ...
```

`string_value`, `number_value` and `json_value` work the same way, and each `*_details` method
also returns the reason, the matching rule and the variation behind the value.

`AsyncFlagvaneClient` offers the same methods for asyncio services:

```python
from flagvane import AsyncFlagvaneClient

async with AsyncFlagvaneClient("<sdk key>", base_url="<config service URL>") as client:
    await client.wait_until_ready(timeout=5)
    enabled = client.bool_value("new-checkout", False, {"targetingKey": "user-123"})
```

## Offline behaviour

Until the client has fetched a config, every flag resolves to the default you pass. If the
config service becomes unreachable later, the client keeps serving the last config it received.
Either way it logs one warning per outage and keeps polling until the service is back.

## OpenFeature

```python
from openfeature import api

from flagvane import FlagvaneClient
from flagvane.openfeature import FlagvaneProvider

api.set_provider(FlagvaneProvider(FlagvaneClient("<sdk key>", base_url="<config service URL>")))
```

## Releases

Releases are published to PyPI from GitHub Actions through Trusted Publishing, with PEP 740
attestations on every file.
