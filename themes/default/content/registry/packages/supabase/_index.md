---
# WARNING: this file was fetched from https://djoiyj6oj2oxz.cloudfront.net/docs/registry.opentofu.org/supabase/supabase/1.12.1/index.md
# Do not edit by hand unless you're certain you know what you are doing!
# *** WARNING: This file was auto-generated. Do not edit by hand unless you're certain you know what you are doing! ***
title: Supabase Provider
meta_desc: Provides an overview on how to configure the Pulumi Supabase provider.
layout: package
---

## Generate Provider

The Supabase provider must be installed as a Local Package by following the [instructions for Any Terraform Provider](https://www.pulumi.com/registry/packages/terraform-provider/):

```bash
pulumi package add terraform-provider supabase/supabase
```
## Overview

**The Supabase provider is currently under active development and is considered Beta quality.**

*During this period of active development contributions may be slower to be reviewed, and all breaking changes are being held for the next major release.*

[Supabase](https://supabase.com/) is the Postgres development platform: an open source backend for building web and mobile applications. The Supabase provider allows Pulumi to manage resources hosted on the platform, using the [Supabase Management API](https://supabase.com/docs/reference/api/introduction).

You can use this provider to:

- Version control your project settings in Git
- Set up CI/CD pipelines for automatically provisioning projects and branches
## Getting started

- Follow the step-by-step tutorial to create or import a project, manage its settings and mirror them to branches.
- See the [CI/CD example](https://github.com/supabase/supabase-action-example/tree/main/supabase/remotes) for a working pipeline.
- Browse the resources and functions in the navigation for the full list of what you can manage.
## Authentication

The provider authenticates with a Supabase personal access token. Create one in the [Supabase Dashboard](https://supabase.com/dashboard/account/tokens) under `Account preferences` > `Access Tokens`. For least privilege, create a scoped token limited to the organizations and projects Pulumi manages.

Set the token in the `SUPABASE_ACCESS_TOKEN` environment variable, which is also the variable the Supabase CLI reads:

```shell
export SUPABASE_ACCESS_TOKEN="<your-access-token>"
```

Alternatively, set `accessToken` in the provider configuration. Avoid committing a literal token to version control. Read it from a file or a sensitive variable instead.

In CI, store the token as a secret and expose it to the Pulumi run as `SUPABASE_ACCESS_TOKEN`. For example, use a GitHub Actions secret or a sensitive variable in HCP Pulumi.
## Example Usage

<!-- This snippet is inline because no test plans it. -->

{{< chooser language "typescript,python,go,csharp,java,yaml" >}}
{{% choosable language typescript %}}
```yaml
# Pulumi.yaml provider configuration file
name: configuration-example
runtime: nodejs

```
```typescript
import * as pulumi from "@pulumi/pulumi";
import * as supabase from "@pulumi/supabase";

// organization_id is shown in the Dashboard URL, and under
// Organization Settings > Organization Details, where it is labeled
// "Organization slug".
const example = new supabase.Project("example", {
    organizationId: "<your-organization-id>",
    name: "my-project",
    region: "us-east-1",
    databasePasswordWo: databasePassword,
    databasePasswordWoVersion: 1,
});
```
{{% /choosable %}}
{{% choosable language python %}}
```yaml
# Pulumi.yaml provider configuration file
name: configuration-example
runtime: python

```
```python
import pulumi
import pulumi_supabase as supabase

# organization_id is shown in the Dashboard URL, and under
# Organization Settings > Organization Details, where it is labeled
# "Organization slug".
example = supabase.Project("example",
    organization_id="<your-organization-id>",
    name="my-project",
    region="us-east-1",
    database_password_wo=database_password,
    database_password_wo_version=1)
```
{{% /choosable %}}
{{% choosable language csharp %}}
```yaml
# Pulumi.yaml provider configuration file
name: configuration-example
runtime: dotnet

```
```csharp
using System.Collections.Generic;
using System.Linq;
using Pulumi;
using Supabase = Pulumi.Supabase;

return await Deployment.RunAsync(() =>
{
    // organization_id is shown in the Dashboard URL, and under
    // Organization Settings > Organization Details, where it is labeled
    // "Organization slug".
    var example = new Supabase.Project("example", new()
    {
        OrganizationId = "<your-organization-id>",
        Name = "my-project",
        Region = "us-east-1",
        DatabasePasswordWo = databasePassword,
        DatabasePasswordWoVersion = 1,
    });

});

```
{{% /choosable %}}
{{% choosable language go %}}
```yaml
# Pulumi.yaml provider configuration file
name: configuration-example
runtime: go

```
```go
package main

import (
	"github.com/pulumi/pulumi-pulumi-provider/sdks/go/supabase/supabase"
	"github.com/pulumi/pulumi/sdk/v3/go/pulumi"
)

func main() {
	pulumi.Run(func(ctx *pulumi.Context) error {
		// organization_id is shown in the Dashboard URL, and under
		// Organization Settings > Organization Details, where it is labeled
		// "Organization slug".
		_, err := supabase.NewProject(ctx, "example", &supabase.ProjectArgs{
			OrganizationId:            pulumi.String("<your-organization-id>"),
			Name:                      pulumi.String("my-project"),
			Region:                    pulumi.String("us-east-1"),
			DatabasePasswordWo:        pulumi.Any(databasePassword),
			DatabasePasswordWoVersion: pulumi.Float64(1),
		})
		if err != nil {
			return err
		}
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

```
```yaml
resources:
  # organization_id is shown in the Dashboard URL, and under
  # Organization Settings > Organization Details, where it is labeled
  # "Organization slug".
  example:
    type: supabase:Project
    properties:
      organizationId: <your-organization-id>
      name: my-project
      region: us-east-1
      databasePasswordWo: ${databasePassword}
      databasePasswordWoVersion: 1
```
{{% /choosable %}}
{{% choosable language java %}}
```yaml
# Pulumi.yaml provider configuration file
name: configuration-example
runtime: java

```
```java
package generated_program;

import com.pulumi.Context;
import com.pulumi.Pulumi;
import com.pulumi.core.Output;
import com.pulumi.supabase.Project;
import com.pulumi.supabase.ProjectArgs;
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
        // organization_id is shown in the Dashboard URL, and under
        // Organization Settings > Organization Details, where it is labeled
        // "Organization slug".
        var example = new Project("example", ProjectArgs.builder()
            .organizationId("<your-organization-id>")
            .name("my-project")
            .region("us-east-1")
            .databasePasswordWo(databasePassword)
            .databasePasswordWoVersion(1.0)
            .build());

    }
}
```
{{% /choosable %}}
{{< /chooser >}}

See the `supabase.Project` resource for all arguments.
## Releases

Release notes are in the changelog. Pin a version in `requiredProviders` and review the changelog before upgrading.
## Support

- Report bugs and request features in the GitHub issues.
- To contribute, read the contributing guide.
## Configuration Reference

- `accessToken` (String, Sensitive) Supabase access token. Can also be set via the `SUPABASE_ACCESS_TOKEN` environment variable. When both are specified, the provider configuration takes precedence over the environment variable. Generate a token from the [Supabase Dashboard](https://supabase.com/dashboard/account/tokens).
- `endpoint` (String) Supabase API endpoint. Can also be set via the `SUPABASE_API_ENDPOINT` environment variable. If neither is set, defaults to `https://api.supabase.com`. When both are specified, the provider configuration takes precedence over the environment variable.