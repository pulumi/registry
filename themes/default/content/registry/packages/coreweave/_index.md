---
# WARNING: this file was fetched from https://raw.githubusercontent.com/pulumi/pulumi-coreweave/v1.1.0/docs/_index.md
# Do not edit by hand unless you're certain you know what you are doing!
edit_url: https://github.com/pulumi/pulumi-coreweave/blob/v1.1.0/docs/_index.md
title: CoreWeave Provider
meta_desc: Provides an overview on how to configure the Pulumi CoreWeave provider.
layout: package
---

## Installation

The CoreWeave provider is available as a package in all Pulumi languages:

* JavaScript/TypeScript: [`@pulumi/coreweave`](https://www.npmjs.com/package/@pulumi/coreweave)
* Python: [`pulumi-coreweave`](https://pypi.org/project/pulumi-coreweave/)
* Go: [`github.com/pulumi/pulumi-coreweave/sdk/go/coreweave`](https://github.com/pulumi/pulumi-coreweave)
* .NET: [`Pulumi.CoreWeave`](https://www.nuget.org/packages/Pulumi.CoreWeave)
* Java: [`com.pulumi/coreweave`](https://central.sonatype.com/artifact/com.pulumi/coreweave)

## Example Usage

```bash
pulumi config set --secret coreweave:token <coreweave_api_token>
```

{{< chooser language "typescript,python,go,csharp,java,yaml,hcl" >}}
{{% choosable language typescript %}}
```typescript
import * as pulumi from "@pulumi/pulumi";

const config = new pulumi.Config();
// CoreWeave API token in the form `CW-SECRET-[secret]`. Can also be set via the COREWEAVE_API_TOKEN environment variable.
const coreweaveApiToken = config.require("coreweaveApiToken");
```

{{% /choosable %}}
{{% choosable language python %}}
```python
import pulumi

config = pulumi.Config()
# CoreWeave API token in the form `CW-SECRET-[secret]`. Can also be set via the COREWEAVE_API_TOKEN environment variable.
coreweave_api_token = config.require("coreweaveApiToken")
```

{{% /choosable %}}
{{% choosable language csharp %}}
```csharp
using System.Collections.Generic;
using System.Linq;
using Pulumi;

return await Deployment.RunAsync(() =>
{
    var config = new Config();
    // CoreWeave API token in the form `CW-SECRET-[secret]`. Can also be set via the COREWEAVE_API_TOKEN environment variable.
    var coreweaveApiToken = config.Require("coreweaveApiToken");
});

```

{{% /choosable %}}
{{% choosable language go %}}
```go
package main

import (
	"github.com/pulumi/pulumi/sdk/v3/go/pulumi"
	"github.com/pulumi/pulumi/sdk/v3/go/pulumi/config"
)

func main() {
	pulumi.Run(func(ctx *pulumi.Context) error {
		cfg := config.New(ctx, "")
		// CoreWeave API token in the form `CW-SECRET-[secret]`. Can also be set via the COREWEAVE_API_TOKEN environment variable.
		coreweaveApiToken := cfg.Require("coreweaveApiToken")
		return nil
	})
}
```

{{% /choosable %}}
{{% choosable language yaml %}}
```yaml
configuration:
  coreweaveApiToken:
    type: string
```

{{% /choosable %}}
{{% choosable language java %}}
```java
package generated_program;

import com.pulumi.Context;
import com.pulumi.Pulumi;
import com.pulumi.core.Output;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Map;
import java.io.File;
import java.nio.file.Files;
import java.nio.file.Paths;

public class App {
    public static void main(String[] args) {
        Pulumi.run(App::stack);
    }

    public static void stack(Context ctx) {
        final var config = ctx.config();
        final var coreweaveApiToken = config.require("coreweaveApiToken");
    }
}
```

{{% /choosable %}}
{{% choosable language hcl %}}
```hcl
variable "coreweaveApiToken" {
  type        = string
  description = "CoreWeave API token in the form `CW-SECRET-[secret]`. Can also be set via the COREWEAVE_API_TOKEN environment variable."
}
```

{{% /choosable %}}
{{< /chooser >}}
## Configuration Reference
### Optional

- `endpoint` (String) CoreWeave API Endpoint. This can also be set via the COREWEAVE_API_ENDPOINT environment variable, which takes precedence. Defaults to `https://api.coreweave.com/`
- `httpTimeout` (String) Timeout for each CoreWeave API and Object Storage S3 HTTP attempt. This can also be set via the COREWEAVE_HTTP_TIMEOUT environment variable, which takes precedence. When unset, CoreWeave API attempts default to 10 seconds and S3 attempts default to 30 seconds. Values near or below service latency can cause request timeouts.
- `s3Endpoint` (String) CoreWeave S3 Endpoint, used for CoreWeave Object Storage. This can also be set via the COREWEAVE_S3_ENDPOINT environment variable, which takes precedence. Defaults to `https://cwobject.com`
- `token` (String, Sensitive) CoreWeave API Token in the form `CW-SECRET-<secret>`. This can also be set via the COREWEAVE_API_TOKEN environment variable, which takes precedence.