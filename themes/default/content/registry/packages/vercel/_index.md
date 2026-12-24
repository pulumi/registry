---
# WARNING: this file was fetched from https://raw.githubusercontent.com/pulumiverse/pulumi-vercel/v5.34.0/docs/_index.md
# Do not edit by hand unless you're certain you know what you are doing!
edit_url: https://github.com/pulumiverse/pulumi-vercel/blob/v5.34.0/docs/_index.md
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

Use the Vercel provider to manage Vercel resources with Pulumi.

For CI/CD, we recommend OpenID Connect (OIDC). The provider exchanges each job's identity token for a short-lived Vercel access token, so you don't need to store a personal access token in CI.

- GitHub Actions
- Separate plan and apply permissions
- HCP Pulumi
- Migrate from a personal access token
- When to use a personal access token
## Authenticating with OIDC

Use version `5.32.2` or later of the Vercel provider for these examples.

1. In your Vercel team's **Settings → Build and Deployment → OIDC Policies**, create a [Vercel CLI policy](https://vercel.com/docs/cli/oidc#create-a-vercel-cli-policy). Match the issuer, audience (`aud`), and claims that identify your job.
2. Select the projects and commands the job needs. Under **Scopes enabled**, check that the policy includes `read:team` so the provider can look up your team.
3. Set `team` to the slug or ID of the team that owns the policy.

{{< chooser language "typescript,python,go,csharp,java,yaml" >}}
{{% choosable language typescript %}}
```yaml
# Pulumi.yaml provider configuration file
name: configuration-example
runtime: nodejs
config:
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

Request a fresh OIDC token in each job and set the `VERCEL_TERRAFORM_OIDC_TOKEN` environment variable. On HCP Pulumi, use the workspace's workload identity instead.

Avoid passing the token as a Pulumi input variable. Pulumi can save it in the plan file and reuse it during apply, when it may have expired or lack write access.
### GitHub Actions

In the policy, select GitHub Actions and restrict access to your repository and plan workflow. For example, the default audience for the `acme/web` repository is `https://github.com/acme`.

Give the job `id-token: write` so it can request an OIDC token. This example masks the token in the logs and passes it only to `pulumi preview`:

```yaml
jobs:
  plan:
    runs-on: ubuntu-latest
    permissions:
      contents: read
      id-token: write
    steps:
      - uses: actions/checkout@v4
      - uses: pulumi/setup-pulumi@v3
      - run: pulumi up
      - name: Plan with Vercel OIDC
        shell: bash
        run: |
          token=$(curl -fsS \
            -H "Authorization: bearer $ACTIONS_ID_TOKEN_REQUEST_TOKEN" \
            "$ACTIONS_ID_TOKEN_REQUEST_URL" | jq -er '.value')
          echo "::add-mask::$token"
          VERCEL_TERRAFORM_OIDC_TOKEN="$token" pulumi preview
```

If your policy uses a custom audience, add `-G --data-urlencode "audience=YOUR_AUDIENCE"` to the `curl` command.
### Separate plan and apply permissions

Vercel matches policies against the claims in the job's OIDC token, regardless of which Pulumi command you run. Use different claims for each policy so a plan job can't use the apply policy:

- **Plan:** Match the plan workflow. Grant `read:team` and the read permissions needed to refresh resources and read functions.
- **Apply:** Match a separate workflow on a protected branch. Require approval before the job requests its own token. Grant `read:team` and the read and write permissions needed to apply changes.

Vercel [combines the permissions of all selected CLI commands](https://vercel.com/docs/cli/oidc#understand-command-based-permissions). Check **Scopes enabled** on the plan policy to make sure none of those commands grant write access.

If multiple policies match, use `oidcPolicyId` or `VERCEL_TERRAFORM_OIDC_POLICY_ID` to select one. A job can select any policy it matches.
### Migrate from a personal access token

1. Move operations that require a user to a separate configuration. Set up OIDC policies and job tokens for the remaining operations.
2. Remove `apiToken` from the provider configuration and unset `VERCEL_API_TOKEN` in CI. **`VERCEL_API_TOKEN` takes precedence over all OIDC environment variables.**
3. Run a new plan and an approved apply with OIDC. Once no jobs depend on the old token, revoke it and delete the stored secret.

The provider checks environment variables only when you omit `apiToken`, `oidcToken`, and `oidcTokenFilePath` from the provider configuration. It uses the first nonempty value in this order:

1. `VERCEL_API_TOKEN`
2. `VERCEL_TERRAFORM_OIDC_TOKEN`
3. `VERCEL_TERRAFORM_OIDC_TOKEN_FILE_PATH`
4. `TFC_WORKLOAD_IDENTITY_TOKEN_VERCEL`
### Long-running jobs

The provider needs a valid OIDC token to renew the Vercel access token. For long runs, have your CI system keep a fresh OIDC token in a file. Point `VERCEL_TERRAFORM_OIDC_TOKEN_FILE_PATH` or `oidcTokenFilePath` at that file. The provider rereads it on each exchange.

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
### Multiple teams

Each exchange grants access to one team. Create a policy on each team and use a separate provider configuration for each.
## When to use a personal access token

Use a [personal access token](https://vercel.com/account/tokens) for local runs without OIDC or for operations that require a user, such as deleting a project or managing OIDC policies. Set `VERCEL_API_TOKEN` only where needed.

[Scoping the token](https://vercel.com/docs/accounts/access-tokens#token-scoping-levels) to a team or project limits which resources it can access, but doesn't make it read-only.

To manage policies with Pulumi, use vercel.OidcFederationPolicy with `client = "vercel"` in a separate configuration authenticated as a user. The OIDC access token belongs to the Vercel CLI app and can't manage its own policy.
## Configuration Reference

- `apiToken` (String, Sensitive) The Vercel API token used to authenticate the provider. You can also set it with the `VERCEL_API_TOKEN` environment variable. For CI/CD, we recommend OIDC.
- `oidcPolicyId` (String) The ID of the OIDC federation policy to exchange the OIDC token with. Only needed when more than one policy of the team matches the token. This can also be specified with the `VERCEL_TERRAFORM_OIDC_POLICY_ID` shell environment variable.
- `oidcToken` (String, Sensitive) The identity token issued to your job. For CI/CD, use the `VERCEL_TERRAFORM_OIDC_TOKEN` environment variable or the `TFC_WORKLOAD_IDENTITY_TOKEN_VERCEL` workload identity token on HCP Pulumi. Requires `team` and a matching Vercel CLI OIDC policy on that team.
- `oidcTokenFilePath` (String) The path to a file containing the OIDC token to exchange for a short-lived Vercel access token. The file is read again every time the access token is about to expire, so prefer it over `oidcToken` when the OIDC token is rotated during a run. This can also be specified with the `VERCEL_TERRAFORM_OIDC_TOKEN_FILE_PATH` shell environment variable.
- `team` (String) The default team slug or ID for resources and functions. Required for OIDC. Find both values in your team's settings in the Vercel dashboard.