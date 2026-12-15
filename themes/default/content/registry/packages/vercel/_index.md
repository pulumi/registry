---
# WARNING: this file was fetched from https://raw.githubusercontent.com/pulumiverse/pulumi-vercel/v5.32.1/docs/_index.md
# Do not edit by hand unless you're certain you know what you are doing!
edit_url: https://github.com/pulumiverse/pulumi-vercel/blob/v5.32.1/docs/_index.md
# *** WARNING: This file was auto-generated. Do not edit by hand unless you're certain you know what you are doing! ***
title: Vercel Provider
meta_desc: Provides an overview on how to configure the Pulumi Vercel provider.
layout: package
---

## Installation

The Vercel provider is available as a package in all Pulumi languages:

* JavaScript/TypeScript: [`@pulumi/vercel`](https://www.npmjs.com/package/@pulumi/vercel)
* Python: [`pulumi-vercel`](https://pypi.org/project/pulumi-vercel/)
* Go: [`github.com/pulumiverse/pulumi-vercel/sdk/v5/go/vercel`](https://github.com/pulumi/pulumi-vercel)
* .NET: [`Pulumi.Vercel`](https://www.nuget.org/packages/Pulumi.Vercel)
* Java: [`com.pulumi/vercel`](https://central.sonatype.com/artifact/com.pulumi/vercel)

## Overview

The Vercel provider is used to interact with resources supported by Vercel.
The provider needs to be configured with the proper credentials before it can be used.

Use the navigation to the left to read about the available resources.
## Example Usage

{{< chooser language "typescript,python,go,csharp,java,yaml" >}}
{{% choosable language typescript %}}
```yaml
# Pulumi.yaml provider configuration file
name: configuration-example
runtime: nodejs
config:
    vercel:apiToken:
        value: 'TODO: var.vercel_api_token'
    vercel:team:
        value: your_team_slug_or_id

```

```typescript
import * as pulumi from "@pulumi/pulumi";

```

{{% /choosable %}}
{{% choosable language python %}}
```yaml
# Pulumi.yaml provider configuration file
name: configuration-example
runtime: python
config:
    vercel:apiToken:
        value: 'TODO: var.vercel_api_token'
    vercel:team:
        value: your_team_slug_or_id

```

```python
import pulumi

```

{{% /choosable %}}
{{% choosable language csharp %}}
```yaml
# Pulumi.yaml provider configuration file
name: configuration-example
runtime: dotnet
config:
    vercel:apiToken:
        value: 'TODO: var.vercel_api_token'
    vercel:team:
        value: your_team_slug_or_id

```

```csharp
using System.Collections.Generic;
using System.Linq;
using Pulumi;

return await Deployment.RunAsync(() =>
{
});

```

{{% /choosable %}}
{{% choosable language go %}}
```yaml
# Pulumi.yaml provider configuration file
name: configuration-example
runtime: go
config:
    vercel:apiToken:
        value: 'TODO: var.vercel_api_token'
    vercel:team:
        value: your_team_slug_or_id

```

```go
package main

import (
	"github.com/pulumi/pulumi/sdk/v3/go/pulumi"
)

func main() {
	pulumi.Run(func(ctx *pulumi.Context) error {
		return nil
	})
}
```

{{% /choosable %}}
{{% choosable language yaml %}}
```yaml
# Pulumi.yaml provider configuration file
name: configuration-example
runtime: yaml
config:
    vercel:apiToken:
        value: 'TODO: var.vercel_api_token'
    vercel:team:
        value: your_team_slug_or_id

```

```yaml
{}
```

{{% /choosable %}}
{{% choosable language java %}}
```yaml
# Pulumi.yaml provider configuration file
name: configuration-example
runtime: java
config:
    vercel:apiToken:
        value: 'TODO: var.vercel_api_token'
    vercel:team:
        value: your_team_slug_or_id

```

```java
package generated_program;

import com.pulumi.Context;
import com.pulumi.Pulumi;
import com.pulumi.core.Output;
import java.util.List;
import java.util.ArrayList;
import java.util.Map;
import java.io.File;
import java.nio.file.Files;
import java.nio.file.Paths;

public class App {
    public static void main(String[] args) {
        Pulumi.run(App::stack);
    }

    public static void stack(Context ctx) {
    }
}
```

{{% /choosable %}}
{{< /chooser >}}
## Authenticating with OIDC

Instead of a long-lived `apiToken`, the provider can authenticate with an OIDC token issued by an external identity provider, such as your CI/CD provider. The provider exchanges it for a short-lived Vercel access token, so there is no Vercel secret to store or rotate.

The team needs an OIDC federation policy for the Vercel CLI that matches the issuer and claims of the OIDC token. Create it from the team's Build and Deployment settings, or with the `vercel.OidcFederationPolicy` resource using `client = "vercel"`. The permissions of the policy decide what the provider can manage. They must include `read:team`, which the provider needs to look up the team.

Then give the OIDC token to the provider with `oidcToken` or `oidcTokenFilePath`, and set `team` to the team of the policy:

```yaml
# Pulumi.yaml provider configuration file
name: configuration-example
runtime:
config:
    vercel:oidcTokenFilePath:
        value: /var/run/secrets/tokens/vercel
    vercel:team:
        value: your_team_slug_or_id

```

The access token is short-lived. The provider exchanges the OIDC token again shortly before the access token expires, which only works while the OIDC token is itself still valid: after that, the run fails when the access token expires. GitHub Actions OIDC tokens, for example, are valid for about 5 minutes. For longer runs, use `oidcTokenFilePath` with a file that is kept up to date, which the provider reads again on every exchange.

When authenticating with OIDC:

- The access token only gives access to the team set in `team`. To manage several teams, create a policy on each team and use one provider configuration per team.
- The access token belongs to the Vercel CLI app rather than to a user. Vercel API endpoints that require a user, such as the ones behind `vercel.OidcFederationPolicy`, reject it.
- Prefer the environment variables to Pulumi variables for the OIDC token. Pulumi saves variable values in plan files, so applying a saved plan would exchange the OIDC token from the time of the plan, which may have expired.
- Environment variables are only read when the provider configuration sets none of `apiToken`, `oidcToken` and `oidcTokenFilePath`. `VERCEL_API_TOKEN` takes precedence over the OIDC ones, and the provider warns when both are set.
## Configuration Reference

- `apiToken` (String, Sensitive) The Vercel API Token to use. This can also be specified with the `VERCEL_API_TOKEN` shell environment variable. Tokens can be created from your [Vercel settings](https://vercel.com/account/tokens).
- `oidcPolicyId` (String) The ID of the OIDC federation policy to exchange the OIDC token with. Only needed when more than one policy of the team matches the token. This can also be specified with the `VERCEL_TERRAFORM_OIDC_POLICY_ID` shell environment variable.
- `oidcToken` (String, Sensitive) An OIDC token issued by an external identity provider, such as your CI/CD provider, to exchange for a short-lived Vercel access token instead of using an `apiToken`. This can also be specified with the `VERCEL_TERRAFORM_OIDC_TOKEN` shell environment variable. Requires `team`, and an OIDC federation policy for the Vercel CLI on that team that matches the token.
- `oidcTokenFilePath` (String) The path to a file containing the OIDC token to exchange for a short-lived Vercel access token. The file is read again every time the access token is about to expire, so prefer it over `oidcToken` when the OIDC token is rotated during a run. This can also be specified with the `VERCEL_TERRAFORM_OIDC_TOKEN_FILE_PATH` shell environment variable.
- `team` (String) The default Vercel Team to use when creating resources or reading functions. This can be provided as either a team slug, or team ID. The slug and ID are both available from the Team Settings page in the Vercel dashboard.