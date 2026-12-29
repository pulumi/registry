---
# WARNING: this file was fetched from https://raw.githubusercontent.com/pulumi/pulumi-aiven/v6.63.1/docs/_index.md
# Do not edit by hand unless you're certain you know what you are doing!
edit_url: https://github.com/pulumi/pulumi-aiven/blob/v6.63.1/docs/_index.md
title: Aiven Provider
meta_desc: Provides an overview on how to configure the Pulumi Aiven provider.
layout: package
---

## Installation

The Aiven provider is available as a package in all Pulumi languages:

* JavaScript/TypeScript: [`@pulumi/aiven`](https://www.npmjs.com/package/@pulumi/aiven)
* Python: [`pulumi-aiven`](https://pypi.org/project/pulumi-aiven/)
* Go: [`github.com/pulumi/pulumi-aiven/sdk/v6/go/aiven`](https://github.com/pulumi/pulumi-aiven)
* .NET: [`Pulumi.Aiven`](https://www.nuget.org/packages/Pulumi.Aiven)
* Java: [`com.pulumi/aiven`](https://central.sonatype.com/artifact/com.pulumi/aiven)

## Overview

The Pulumi provider for [Aiven](https://aiven.io/), your AI-ready open source data platform.
## Authentication
Sign up for Aiven and [create a personal token](https://aiven.io/docs/platform/howto/create_authentication_token).

You can also create an [application user](https://aiven.io/docs/platform/howto/manage-application-users) and use its token for accessing the Aiven Provider.
## Example usage

```bash
pulumi config set --secret aiven:apiToken <aiven_api_token>
```
## Environment variables

* For authentication, you can set the `AIVEN_TOKEN` to your token value.
* To use beta resources, set `PROVIDER_AIVEN_ENABLE_BETA` to any value.
* To allow IP filters to be purged, set `AIVEN_ALLOW_IP_FILTER_PURGE` to any value. This feature prevents accidental purging of IP filters, which can cause you to lose access to services.
* To read resources without their secrets, set `AIVEN_INCLUDE_SECRETS` to `false`. By default, the provider requests secrets, which needs a token with a [role that can read them](https://aiven.io/docs/tools/api/secret-redaction).
## Resource options
The list of options in this document is not comprehensive. However, most map directly to the [Aiven REST API](https://api.aiven.io/doc/) properties.