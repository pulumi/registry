---
# WARNING: this file was fetched from https://djoiyj6oj2oxz.cloudfront.net/docs/registry.opentofu.org/elastic/elasticstack/0.18.1/index.md
# Do not edit by hand unless you're certain you know what you are doing!
title: Elasticstack Provider
meta_desc: Provides an overview on how to configure the Pulumi Elasticstack provider.
layout: package
---

## Generate Provider

The Elasticstack provider must be installed as a Local Package by following the [instructions for Any Terraform Provider](https://www.pulumi.com/registry/packages/terraform-provider/):

```bash
pulumi package add terraform-provider elastic/elasticstack
```
## Overview

The Elasticstack provider provides the resources to interact with Elastic stack products, including:
* Elastic Stack (Self managed, Elastic Cloud hosted, ECK managed)
* Elasticsearch Serverless (API authentication only)

It is recommended to setup at least minimum security, <https://www.elastic.co/guide/en/elasticsearch/reference/current/security-minimal-setup.html>
in order to interact with the Elasticsearch and be able to use the provider's full capabilities

The provider uses Pulumi protocol version 6 that is compatible with Pulumi CLI version 1.0 and later.
## Authentication

The Elasticstack provider offers few different ways of providing credentials for authentication.
The following methods are supported:

* Static credentials
* Environment variables
* Each `elasticsearch` resource supports an `elasticsearchConnection` block, allowing use of the same provider to configure many different clusters at the same time

A resource-level `elasticsearchConnection` or `kibanaConnection` block **replaces**, rather than merges with, the provider-level `elasticsearch` or `kibana` (and `fleet`) block for that resource. Nothing is inherited from the provider-level block, so the connection block must be complete: its own `endpoints` plus credentials. A block that only sets, for example, `headers` fails with a "client not configured" error.

Environment variables (for example `ELASTICSEARCH_ENDPOINTS`, `ELASTICSEARCH_USERNAME` and `KIBANA_ENDPOINT`) **override** the corresponding fields of a connection block when set, rather than acting only as a fallback (`ELASTICSEARCH_BEARER_TOKEN`, `ELASTICSEARCH_ES_CLIENT_AUTHENTICATION` and `ELASTICSEARCH_CA_FINGERPRINT` do so only when non-empty). A connection block is therefore only self-contained when the matching environment variables are unset. `KIBANA_ENDPOINT` yields to the URL configured in `kibanaConnection` only when `TF_ELASTICSTACK_PREFER_CONFIGURED_KIBANA_ENDPOINT` is set to `true`.

To avoid repeating the same values across resources, share them with a Pulumi `locals` block. Per-resource settings, such as an `es-security-runas-user` header, can be added on top of the shared values:

{{< chooser language "typescript,python,go,csharp,java,yaml" >}}
{{% choosable language typescript %}}
```typescript
import * as pulumi from "@pulumi/pulumi";
import * as elasticstack from "@pulumi/elasticstack";

const config = new pulumi.Config();
const elasticsearchPassword = config.require("elasticsearchPassword");
const esConnection = {
    endpoints: ["https://my-cluster.example.com:9200"],
    username: "elastic",
    password: elasticsearchPassword,
};
const example = new elasticstack.ElasticsearchSecurityRole("example", {
    name: "example",
    clusters: ["monitor"],
    elasticsearchConnections: [{
        endpoints: esConnection.endpoints,
        username: esConnection.username,
        password: esConnection.password,
    }],
});
// Add per-resource settings, such as a run-as header, on top of the shared values.
const exampleElasticsearchSecurityApiKey = new elasticstack.ElasticsearchSecurityApiKey("example", {
    name: "example",
    elasticsearchConnections: [{
        endpoints: esConnection.endpoints,
        username: esConnection.username,
        password: esConnection.password,
        headers: {
            "es-security-runas-user": "example-user",
        },
    }],
});
```
{{% /choosable %}}
{{% choosable language python %}}
```python
import pulumi
import pulumi_elasticstack as elasticstack

config = pulumi.Config()
elasticsearch_password = config.require("elasticsearchPassword")
es_connection = {
    "endpoints": ["https://my-cluster.example.com:9200"],
    "username": "elastic",
    "password": elasticsearch_password,
}
example = elasticstack.ElasticsearchSecurityRole("example",
    name="example",
    clusters=["monitor"],
    elasticsearch_connections=[{
        "endpoints": es_connection["endpoints"],
        "username": es_connection["username"],
        "password": es_connection["password"],
    }])
# Add per-resource settings, such as a run-as header, on top of the shared values.
example_elasticsearch_security_api_key = elasticstack.ElasticsearchSecurityApiKey("example",
    name="example",
    elasticsearch_connections=[{
        "endpoints": es_connection["endpoints"],
        "username": es_connection["username"],
        "password": es_connection["password"],
        "headers": {
            "es-security-runas-user": "example-user",
        },
    }])
```
{{% /choosable %}}
{{% choosable language csharp %}}
```csharp
using System.Collections.Generic;
using System.Linq;
using Pulumi;
using Elasticstack = Pulumi.Elasticstack;

return await Deployment.RunAsync(() =>
{
    var config = new Config();
    var elasticsearchPassword = config.Require("elasticsearchPassword");
    var esConnection =
    {
        { "endpoints", new[]
        {
            "https://my-cluster.example.com:9200",
        } },
        { "username", "elastic" },
        { "password", elasticsearchPassword },
    };

    var example = new Elasticstack.ElasticsearchSecurityRole("example", new()
    {
        Name = "example",
        Clusters = new[]
        {
            "monitor",
        },
        ElasticsearchConnections = new[]
        {
            new Elasticstack.Inputs.ElasticsearchSecurityRoleElasticsearchConnectionArgs
            {
                Endpoints = esConnection.Endpoints,
                Username = esConnection.Username,
                Password = esConnection.Password,
            },
        },
    });

    // Add per-resource settings, such as a run-as header, on top of the shared values.
    var exampleElasticsearchSecurityApiKey = new Elasticstack.ElasticsearchSecurityApiKey("example", new()
    {
        Name = "example",
        ElasticsearchConnections = new[]
        {
            new Elasticstack.Inputs.ElasticsearchSecurityApiKeyElasticsearchConnectionArgs
            {
                Endpoints = esConnection.Endpoints,
                Username = esConnection.Username,
                Password = esConnection.Password,
                Headers =
                {
                    { "es-security-runas-user", "example-user" },
                },
            },
        },
    });

});

```
{{% /choosable %}}
{{% choosable language go %}}
```go
package main

import (
	"github.com/pulumi/pulumi-pulumi-provider/sdks/go/elasticstack/elasticstack"
	"github.com/pulumi/pulumi/sdk/v3/go/pulumi"
	"github.com/pulumi/pulumi/sdk/v3/go/pulumi/config"
)

func main() {
	pulumi.Run(func(ctx *pulumi.Context) error {
		cfg := config.New(ctx, "")
		elasticsearchPassword := cfg.Require("elasticsearchPassword")
		esConnection := map[string]interface{}{
			"endpoints": []string{
				"https://my-cluster.example.com:9200",
			},
			"username": "elastic",
			"password": elasticsearchPassword,
		}
		_, err := elasticstack.NewElasticsearchSecurityRole(ctx, "example", &elasticstack.ElasticsearchSecurityRoleArgs{
			Name: pulumi.String("example"),
			Clusters: pulumi.StringArray{
				pulumi.String("monitor"),
			},
			ElasticsearchConnections: elasticstack.ElasticsearchSecurityRoleElasticsearchConnectionArray{
				&elasticstack.ElasticsearchSecurityRoleElasticsearchConnectionArgs{
					Endpoints: esConnection.Endpoints,
					Username:  pulumi.String(esConnection.Username),
					Password:  pulumi.String(esConnection.Password),
				},
			},
		})
		if err != nil {
			return err
		}
		// Add per-resource settings, such as a run-as header, on top of the shared values.
		_, err = elasticstack.NewElasticsearchSecurityApiKey(ctx, "example", &elasticstack.ElasticsearchSecurityApiKeyArgs{
			Name: pulumi.String("example"),
			ElasticsearchConnections: elasticstack.ElasticsearchSecurityApiKeyElasticsearchConnectionArray{
				&elasticstack.ElasticsearchSecurityApiKeyElasticsearchConnectionArgs{
					Endpoints: esConnection.Endpoints,
					Username:  pulumi.String(esConnection.Username),
					Password:  pulumi.String(esConnection.Password),
					Headers: pulumi.StringMap{
						"es-security-runas-user": pulumi.String("example-user"),
					},
				},
			},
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
configuration:
  # A resource-level elasticsearch_connection block replaces the provider-level
  # elasticsearch block, so it must be complete. Share the values with locals.
  elasticsearchPassword:
    type: string
resources:
  example:
    type: elasticstack:ElasticsearchSecurityRole
    properties:
      name: example
      clusters:
        - monitor
      elasticsearchConnections:
        - endpoints: ${esConnection.endpoints}
          username: ${esConnection.username}
          password: ${esConnection.password}
  # Add per-resource settings, such as a run-as header, on top of the shared values.
  exampleElasticsearchSecurityApiKey:
    type: elasticstack:ElasticsearchSecurityApiKey
    name: example
    properties:
      name: example
      elasticsearchConnections:
        - endpoints: ${esConnection.endpoints}
          username: ${esConnection.username}
          password: ${esConnection.password}
          headers:
            es-security-runas-user: example-user
variables:
  esConnection:
    endpoints:
      - https://my-cluster.example.com:9200
    username: elastic
    password: ${elasticsearchPassword}
```
{{% /choosable %}}
{{% choosable language java %}}
```java
package generated_program;

import com.pulumi.Context;
import com.pulumi.Pulumi;
import com.pulumi.core.Output;
import com.pulumi.elasticstack.ElasticsearchSecurityRole;
import com.pulumi.elasticstack.ElasticsearchSecurityRoleArgs;
import com.pulumi.elasticstack.inputs.ElasticsearchSecurityRoleElasticsearchConnectionArgs;
import com.pulumi.elasticstack.ElasticsearchSecurityApiKey;
import com.pulumi.elasticstack.ElasticsearchSecurityApiKeyArgs;
import com.pulumi.elasticstack.inputs.ElasticsearchSecurityApiKeyElasticsearchConnectionArgs;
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
        final var config = ctx.config();
        final var elasticsearchPassword = config.get("elasticsearchPassword");
        final var esConnection = Map.ofEntries(
            Map.entry("endpoints", List.of("https://my-cluster.example.com:9200")),
            Map.entry("username", "elastic"),
            Map.entry("password", elasticsearchPassword)
        );

        var example = new ElasticsearchSecurityRole("example", ElasticsearchSecurityRoleArgs.builder()
            .name("example")
            .clusters("monitor")
            .elasticsearchConnections(ElasticsearchSecurityRoleElasticsearchConnectionArgs.builder()
                .endpoints(esConnection.endpoints())
                .username(esConnection.username())
                .password(esConnection.password())
                .build())
            .build());

        // Add per-resource settings, such as a run-as header, on top of the shared values.
        var exampleElasticsearchSecurityApiKey = new ElasticsearchSecurityApiKey("exampleElasticsearchSecurityApiKey", ElasticsearchSecurityApiKeyArgs.builder()
            .name("example")
            .elasticsearchConnections(ElasticsearchSecurityApiKeyElasticsearchConnectionArgs.builder()
                .endpoints(esConnection.endpoints())
                .username(esConnection.username())
                .password(esConnection.password())
                .headers(Map.of("es-security-runas-user", "example-user"))
                .build())
            .build());

    }
}
```
{{% /choosable %}}
{{< /chooser >}}
### Static credentials
#### Elasticsearch

Default static credentials can be provided by adding the `username`, `password` and `endpoints` in the `elasticsearch` block:

{{< chooser language "typescript,python,go,csharp,java,yaml" >}}
{{% choosable language typescript %}}
```yaml
# Pulumi.yaml provider configuration file
name: configuration-example
runtime: nodejs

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

Alternatively an `apiKey` can be specified instead of `username` and `password`:

```yaml
# Pulumi.yaml provider configuration file
name: configuration-example
runtime:

```

Or a `bearerToken` can be used for JWT-based authentication:

```yaml
# Pulumi.yaml provider configuration file
name: configuration-example
runtime:

```
#### Kibana

Default static credentials can be provided by adding the `username`, `password` and `endpoints` in the `kibana` block:

```yaml
# Pulumi.yaml provider configuration file
name: configuration-example
runtime:

```

If no credentials are supplied the provider will fall back to using those provided in the `elasticsearch` block.
### Environment Variables

The provider configuration can be specified through environment variables.

For Elasticsearch resources, you can use the following variables:
- `ELASTICSEARCH_USERNAME` - The username to use for Elasticsearch authentication
- `ELASTICSEARCH_PASSWORD` - The password to use for Elasticsearch authentication
- `ELASTICSEARCH_ENDPOINTS` - A comma separated list of Elasticsearch hosts to connect to
- `ELASTICSEARCH_API_KEY` - An Elasticsearch API key to use instead of `ELASTICSEARCH_USERNAME` and `ELASTICSEARCH_PASSWORD`
- `ELASTICSEARCH_BEARER_TOKEN` - A bearer token to use for Elasticsearch authorization header.
- `ELASTICSEARCH_ES_CLIENT_AUTHENTICATION` - The shared secret for the Elasticsearch authorization header.
- `ELASTICSEARCH_CA_FINGERPRINT` - SHA-256 hex fingerprint (64 hexadecimal characters, no colons or separators) of the server TLS certificate used to pin the connection instead of a full CA chain.

Kibana resources will re-use any Elasticsearch credentials specified, these may be overridden with the following variables:
- `KIBANA_USERNAME` - The username to use for Kibana authentication
- `KIBANA_PASSWORD` - The password to use for Kibana authentication
- `KIBANA_ENDPOINT` - The Kibana host to connect to
- `KIBANA_API_KEY` - An Elasticsearch API key to use instead of `KIBANA_USERNAME` and `KIBANA_PASSWORD`
- `KIBANA_BEARER_TOKEN` - A bearer token to use for Kibana authorization header

Fleet resources will re-use any Kibana or Elasticsearch credentials specified, and send the Kibana `headers` on Fleet requests unless an explicit Fleet endpoint (`fleet.endpoint` or `FLEET_ENDPOINT`) is set. Configuring `fleet.headers` replaces the inherited headers (it does not merge), and `{}` sends none. Credentials may be overridden with the following variables:
- `FLEET_USERNAME` - The username to use for Fleet authentication
- `FLEET_PASSWORD` - The password to use for Fleet authentication
- `FLEET_ENDPOINT` - The Kibana host to connect to. ** Note the Fleet API is hosted within Kibana. This must be a Kibana HTTP host **
- `FLEET_API_KEY` - API key to use for authentication to Fleet
- `FLEET_BEARER_TOKEN` - A bearer token to use for Fleet authorization header

```yaml
# Pulumi.yaml provider configuration file
name: configuration-example
runtime:

```
### Per resource credentials

See docs related to the specific resources.
## Example Usage

{{< chooser language "typescript,python,go,csharp,java,yaml" >}}
{{% choosable language typescript %}}
```yaml
# Pulumi.yaml provider configuration file
name: configuration-example
runtime: nodejs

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
## Configuration Reference

- `elasticsearch` (Block List) Elasticsearch connection configuration block. (see below for nested schema)
- `fleet` (Block List) Fleet connection configuration block. (see below for nested schema)
- `kibana` (Block List) Kibana connection configuration block. (see below for nested schema)

<a id="nestedblock--elasticsearch"></a>
### Nested Schema for `elasticsearch`

Optional:

- `apiKey` (String, Sensitive) API Key to use for authentication to Elasticsearch
- `bearerToken` (String, Sensitive) Bearer Token to use for authentication to Elasticsearch
- `caData` (String) PEM-encoded custom Certificate Authority certificate
- `caFile` (String) Path to a custom Certificate Authority certificate
- `caFingerprint` (String) SHA-256 hex fingerprint (64 hexadecimal characters, no colons or separators) of the server TLS certificate used to pin the connection instead of a full CA chain
- `certData` (String) PEM encoded certificate for client auth
- `certFile` (String) Path to a file containing the PEM encoded certificate for client auth
- `endpoints` (List of String, Sensitive) A list of endpoints where the pulumi provider will point to, this must include the http(s) schema and port number.
- `esClientAuthentication` (String, Sensitive) ES Client Authentication field to be used with the JWT token
- `headers` (Map of String, Sensitive) A list of headers to be sent with each request to Elasticsearch.
- `insecure` (Boolean) Disable TLS certificate validation
- `keyData` (String, Sensitive) PEM encoded private key for client auth
- `keyFile` (String) Path to a file containing the PEM encoded private key for client auth
- `password` (String, Sensitive) Password to use for API authentication to Elasticsearch.
- `username` (String) Username to use for API authentication to Elasticsearch.

<a id="nestedblock--fleet"></a>
### Nested Schema for `fleet`

Optional:

- `apiKey` (String, Sensitive) API Key to use for authentication to Fleet.
- `bearerToken` (String, Sensitive) Bearer Token to use for authentication to Fleet.
- `caCerts` (List of String) A list of paths to CA certificates to validate the certificate presented by the Fleet server.
- `endpoint` (String, Sensitive) The Fleet server where the pulumi provider will point to, this must include the http(s) schema and port number.
- `headers` (Map of String, Sensitive) A map of headers to be sent with each request to Fleet. Fleet inherits `kibana.headers` unless an explicit Fleet endpoint (`fleet.endpoint` or `FLEET_ENDPOINT`) is set. When configured, `fleet.headers` replaces the inherited set rather than merging with it, and `{}` sends no custom headers. Credentials are still inherited when an explicit endpoint is set. Kibana API calls made by Fleet resources use `kibana.headers` only. Custom header values may appear in provider debug logs: Authorization is masked, but arbitrary custom proxy-token headers are not generally redacted.
- `insecure` (Boolean) Disable TLS certificate validation
- `password` (String, Sensitive) Password to use for API authentication to Fleet.
- `username` (String) Username to use for API authentication to Fleet.

<a id="nestedblock--kibana"></a>
### Nested Schema for `kibana`

Optional:

- `apiKey` (String, Sensitive) API Key to use for authentication to Kibana
- `bearerToken` (String, Sensitive) Bearer Token to use for authentication to Kibana
- `caCerts` (List of String) A list of paths to CA certificates to validate the certificate presented by the Kibana server.
- `endpoints` (List of String, Sensitive) A comma-separated list of endpoints where the pulumi provider will point to, this must include the http(s) schema and port number.
- `headers` (Map of String, Sensitive) A map of headers to be sent with each request to Kibana. Custom header values may appear in provider debug logs: Authorization is masked, but arbitrary custom proxy-token headers are not generally redacted.
- `insecure` (Boolean) Disable TLS certificate validation
- `password` (String, Sensitive) Password to use for API authentication to Kibana.
- `username` (String) Username to use for API authentication to Kibana.