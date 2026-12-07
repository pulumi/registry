---
# WARNING: this file was fetched from https://djoiyj6oj2oxz.cloudfront.net/docs/registry.opentofu.org/stripe/stripe/0.4.0/index.md
# Do not edit by hand unless you're certain you know what you are doing!
# *** WARNING: This file was auto-generated. Do not edit by hand unless you're certain you know what you are doing! ***
title: Stripe Provider
meta_desc: Provides an overview on how to configure the Pulumi Stripe provider.
layout: package
---

## Generate Provider

The Stripe provider must be installed as a Local Package by following the [instructions for Any Terraform Provider](https://www.pulumi.com/registry/packages/terraform-provider/):

```bash
pulumi package add terraform-provider stripe/stripe
```
## Overview

Manage Stripe and Metronome resources with Pulumi. Both API clients use the
top-level `apiKey` or `STRIPE_API_KEY`. Metronome receives that key as a Bearer
token. Standalone Metronome API tokens are not used.

Use Pulumi 1.15.4 or later for Metronome resources and actions.

Set `STRIPE_API_KEY` in the process environment. Metronome provisions access
automatically when API requests use the shared Stripe key.

See Metronome setup for provider aliases and transport
settings.
## Configuration Reference

- `apiKey` (String, Sensitive) Stripe API key. Can also be set via the STRIPE_API_KEY environment variable.
- `metronome` (Attributes) Optional Metronome transport settings. Uses the same Stripe API key as Stripe. (see below for nested schema)
- `stripeAccount` (String) Connected account context for Connect-scoped requests. Can also be set via the STRIPE_ACCOUNT environment variable.

<a id="nestedatt--metronome"></a>
### Nested Schema for `metronome`

Optional:

- `baseUrl` (String) HTTPS API origin; defaults to METRONOME_BASE_URL, then <https://api.metronome.com>.
- `caCertFile` (String) PEM CA file; defaults to METRONOME_CA_CERT_FILE.