---
# WARNING: this file was fetched from https://raw.githubusercontent.com/pulumi/pulumi-harness/v0.18.0/docs/_index.md
# Do not edit by hand unless you're certain you know what you are doing!
edit_url: https://github.com/pulumi/pulumi-harness/blob/v0.18.0/docs/_index.md
# *** WARNING: This file was auto-generated. Do not edit by hand unless you're certain you know what you are doing! ***
title: Harness Provider
meta_desc: Provides an overview on how to configure the Pulumi Harness provider.
layout: package
---

## Installation

The Harness provider is available as a package in all Pulumi languages:

* JavaScript/TypeScript: [`@pulumi/harness`](https://www.npmjs.com/package/@pulumi/harness)
* Python: [`pulumi-harness`](https://pypi.org/project/pulumi-harness/)
* Go: [`github.com/pulumi/pulumi-harness/sdk/go/harness`](https://github.com/pulumi/pulumi-harness)
* .NET: [`Pulumi.Harness`](https://www.nuget.org/packages/Pulumi.Harness)
* Java: [`com.pulumi/harness`](https://central.sonatype.com/artifact/com.pulumi/harness)

## Overview

This provider is built from the Harness Terraform provider. For an introduction to its resources and how they fit together, see the [Harness Terraform provider quickstart](https://developer.harness.io/harness-platform/use-harness-platform/automation/terraform-provider/harness-terraform-provider). Its examples are written in HCL, but the resources and arguments are the same in this provider.
## Example Usage

Configure the Harness provider for First Gen resources
```bash
pulumi config set harness:endpoint https://app.harness.io/gateway
pulumi config set harness:accountId ....
pulumi config set harness:apiKey ......
```

Configure the Harness provider for Next Gen resources
```bash
pulumi config set harness:endpoint https://app.harness.io/gateway
pulumi config set harness:accountId ....
pulumi config set harness:platformApiKey ......
```
### FME Admin API Endpoint

Use the optional `fmeAdminApiEndpoint` provider attribute or the `FME_ADMIN_API_ENDPOINT` environment variable to set the FME admin API endpoint explicitly. When neither is set, the provider derives it from `endpoint` by trimming trailing slashes and replacing a trailing `/gateway` with `/fme`.
## Configuration Reference
### Optional

- `accountId` (String) The Harness account id. This can also be set using the `HARNESS_ACCOUNT_ID` environment variable.
- `apiKey` (String) The Harness API key. This can also be set using the `HARNESS_API_KEY` environment variable. For more information to create an API key in FirstGen, see <https://docs.harness.io/article/smloyragsm-api-keys#create_an_api_key>.
- `endpoint` (String) The URL of the Harness API endpoint. The default is `https://app.harness.io/gateway`. This can also be set using the `HARNESS_ENDPOINT` environment variable.
- `fmeAdminApiEndpoint` (String) The URL of the Harness FME admin API endpoint. This can also be set using the `FME_ADMIN_API_ENDPOINT` environment variable.
- `platformApiKey` (String) The API key for the Harness next gen platform. This can also be set using the `HARNESS_PLATFORM_API_KEY` environment variable. For more information to create an API key in NextGen, see <https://developer.harness.io/harness-platform/use-harness-platform/automation/api/add-and-manage-api-keys>.