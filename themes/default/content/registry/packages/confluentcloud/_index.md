---
# WARNING: this file was fetched from https://raw.githubusercontent.com/pulumi/pulumi-confluentcloud/v2.93.0/docs/_index.md
# Do not edit by hand unless you're certain you know what you are doing!
edit_url: https://github.com/pulumi/pulumi-confluentcloud/blob/v2.93.0/docs/_index.md
title: Confluent Provider
meta_desc: Provides an overview on how to configure the Pulumi Confluent provider.
layout: package
---

## Installation

The Confluent provider is available as a package in all Pulumi languages:

* JavaScript/TypeScript: [`@pulumi/confluentcloud`](https://www.npmjs.com/package/@pulumi/confluentcloud)
* Python: [`pulumi-confluentcloud`](https://pypi.org/project/pulumi-confluentcloud/)
* Go: [`github.com/pulumi/pulumi-confluentcloud/sdk/v2/go/confluentcloud`](https://github.com/pulumi/pulumi-confluentcloud)
* .NET: [`Pulumi.ConfluentCloud`](https://www.nuget.org/packages/Pulumi.ConfluentCloud)
* Java: [`com.pulumi/confluentcloud`](https://central.sonatype.com/artifact/com.pulumi/confluentcloud)

## Overview

Simplify Apache Kafka Pulumi deployment with the Confluent Pulumi Provider. Manage Environments, Kafka Clusters, Kafka Topics, Kafka ACLs, Service Accounts, and more in Confluent.

Use the Confluent provider to deploy and manage [Confluent Cloud](https://www.confluent.io/confluent-cloud/) infrastructure. You must provide appropriate credentials to use the provider.
## Example Usage


##### Option #1: Manage multiple clusters in the same Pulumi Stack
```bash
pulumi config set --secret confluentcloud:cloudApiKey <confluent_cloud_api_key>
pulumi config set --secret confluentcloud:cloudApiSecret <confluent_cloud_api_secret>
```
#### Option #2: Manage a single Kafka cluster in the same Pulumi Stack
```bash
pulumi config set confluentcloud:kafkaId <kafka_id>
pulumi config set confluentcloud:kafkaRestEndpoint <kafka_rest_endpoint>
pulumi config set --secret confluentcloud:kafkaApiKey <kafka_api_key>
pulumi config set --secret confluentcloud:kafkaApiSecret <kafka_api_secret>
```
#### Option #3: Manage a single Schema Registry cluster in the same Pulumi Stack
```bash
pulumi config set confluentcloud:schemaRegistryId <schema_registry_id>
pulumi config set confluentcloud:schemaRegistryRestEndpoint <schema_registry_rest_endpoint>
pulumi config set --secret confluentcloud:schemaRegistryApiKey <schema_registry_api_key>
pulumi config set --secret confluentcloud:schemaRegistryApiSecret <schema_registry_api_secret>
```
## Enable Confluent Cloud Access

Confluent Cloud requires API keys to manage access and authentication to different parts of the service. An API key consists of a key and a secret. You can create and manage API keys by using either the [Confluent Cloud CLI](https://docs.confluent.io/ccloud-cli/current/index.html) or the [Confluent Cloud Console](https://confluent.cloud/). Learn more about Confluent Cloud API Key access [here](https://docs.confluent.io/cloud/current/client-apps/api-keys.html#ccloud-api-keys).
## Provider Authentication

Confluent Pulumi provider allows authentication by using environment variables or static credentials.
### Environment Variables

Run the following commands to set the `CONFLUENT_CLOUD_API_KEY` and `CONFLUENT_CLOUD_API_SECRET` environment variables:

```shell
# Option #1: Manage multiple clusters in the same Pulumi Stack
$ export CONFLUENT_CLOUD_API_KEY="<cloud_api_key>"
$ export CONFLUENT_CLOUD_API_SECRET="<cloud_api_secret>"

# Option #2: Manage a single Kafka cluster in the same Pulumi Stack
$ export CONFLUENT_CLOUD_API_KEY="<cloud_api_key>"
$ export CONFLUENT_CLOUD_API_SECRET="<cloud_api_secret>"
$ export KAFKA_ID="<kafka_id>"
$ export KAFKA_REST_ENDPOINT="<kafka_rest_endpoint>"
$ export KAFKA_API_KEY="<kafka_api_key>"
$ export KAFKA_API_SECRET="<kafka_api_secret>"

# Option #2: Manage a single Schema Registry cluster in the same Pulumi Stack
$ export SCHEMA_REGISTRY_ID="<schema_registry_id>"
$ export SCHEMA_REGISTRY_REST_ENDPOINT="<schema_registry_rest_endpoint>"
$ export SCHEMA_REGISTRY_API_KEY="<schema_registry_api_key>"
$ export SCHEMA_REGISTRY_API_SECRET="<schema_registry_api_secret>"
```

> **Note:** Quotation marks are required around the API key and secret strings.
### OAuth Credentials

> **Note:** Authentication using the `oauth` credentials block is available in **General Availability** for all customers. However, it's recommended to try OAuth features in non-production environments before rolling out to production.

Confluent Pulumi provider allows authentication by using OAuth credentials. You can use the `oauth` block to configure the provider with OAuth credentials.

```shell
# Option #1: Provide Identity Provider client id and secret, token retrieval URL, and the established Identity Pool ID
provider "confluent" {
  oauth {
    oauth_external_token_url = var.oauth_external_token_url            # the URL to retrieve the token from your Identity Provider, such as "https://mycompany.okta.com/oauth2/abc123/v1/token"
    oauth_external_client_id  = var.oauth_external_client_id           # the client id of your Identity Provider authorization server
    oauth_external_client_secret = var.oauth_external_client_secret    # the client secret of your Identity Provider authorization server
    oauth_identity_pool_id = var.oauth_identity_pool_id                # the established Identity Pool ID on Confluent Cloud based on your Identity Provider
    oauth_external_token_scope = var.oauth_external_token_scope        # the application client scope, might be required by your Identity Provider, such as Microsoft Azure Entra ID requires "api://<client_id>/.default" scope
  }
}
# Token refresh capability is supported by Confluent Provider for Option #1.

# Option #2: Provide a static token from the Identity Provider the established Identity Pool ID
provider "confluent" {
  oauth {
    oauth_external_access_token = var.oauth_external_access_token    # the static access token from your Identity Provider, please ensure it is not expired
    oauth_identity_pool_id = var.oauth_identity_pool_id              # the established Identity Pool ID on Confluent Cloud based on your Identity Provider
  }
}
# Token refresh capability is NOT supported by Confluent Provider for Option #2.
```

Complete examples (with Okta and Microsoft Azure Entra ID as identity provider) for using OAuth credentials with the Confluent Pulumi Provider can be found here.

> **Note:** You still need `cloudApiKey` and `cloudApiSecret` to manage below Confluent Cloud resources/data-sources as they are not supported with OAuth credentials yet:
* `confluentcloud.CatalogIntegration` resource and data-source.
* `confluentcloud.CustomConnectorPlugin` resource.
* `confluentcloud.FlinkArtifact` resource.
* `confluentcloud.TableflowTopic` resource and data-source.

> **Note:** An Identity Provider must be set up first on Confluent Cloud before using the OAuth credentials for Pulumi Provider. You can find more information about Identity Provider setting up [here](https://docs.confluent.io/cloud/current/security/authenticate/workload-identities/identity-providers/oauth/identity-providers.htmll).

> **Note:** After Identity Provider is set up, an Identity Pool must be added and assigned proper RBAC roles to manage Confluent Cloud resources/data-sources with corresponding scope, more details can be found [here](https://docs.confluent.io/cloud/current/security/authenticate/workload-identities/identity-providers/oauth/identity-pools.html).

> **Note:** `oauthExternalTokenScope` could be optional or required based on your Identity Provider. For example, Microsoft Azure Entra ID requires `api://<client_id>/.default` scope to retrieve the token, while Okta does not require any scope.

> **Note:** To switch your Pulumi configuration from API key/secret authentication to OAuth, update your provider configuration by removing any references to variables such as `cloudApiKey`, `flinkApiKey`, `kafkaApiKey`, `schemaRegistryApiKey`, and similar variables. Also, remove any `credentials` blocks from resources like `confluentcloud.KafkaTopic`, `confluentcloud.Schema`, and `confluentcloud.FlinkStatement`. Instead, specify your authentication details within the `oauth {}` block. After making these changes, apply your configuration to start using OAuth.

> **Warning:** Without proper Identity Provider setup, Identity Pool creation and RBAC roles assignment, the OAuth credentials will not work with Confluent Pulumi Provider.
## Retries and Rate Limits

Confluent Cloud APIs are rate-limited. When a request is rate-limited (`429 Too Many Requests`) or fails with a server or network error, the provider retries it before failing the operation. Set `maxRetries` (or the `TF_PROVIDER_CONFLUENT_MAX_RETRIES` environment variable) to change the number of retries:

```bash
pulumi config set confluentcloud:maxRetries 20
```

Requests to the API keys, IAM, RBAC, Connect and Org APIs, where large configurations are most often rate-limited, always retry at least a minimum number of times, even when `maxRetries` is lower:

|  Requests to   |                                                                                                                           Made by                                                                                                                            |           Retries           |
|----------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-----------------------------|
| API keys       | the `confluentcloud.ApiKey` and `confluentcloud.TfImporter` resources                                                                                                                                                                                                | `maxRetries`, at least 12  |
| IAM            | the `confluentcloud.ServiceAccount`, `confluentcloud.Invitation` and `confluentcloud.TfImporter` resources, and the `confluentcloud.ServiceAccount`, `confluentcloud.getUser`, `confluentcloud.getUsers` and `confluentcloud.Invitation` functions                                              | `maxRetries`, at least 12  |
| RBAC           | the `confluentcloud.RoleBinding` and `confluentcloud.TfImporter` resources, and the `confluentcloud.RoleBinding` function                                                                                                                                             | `maxRetries`, at least 12  |
| Connect        | the `confluentcloud.Connector` and `confluentcloud.TfImporter` resources                                                                                                                                                                                              | `maxRetries`, at least 12  |
| Org            | the `confluentcloud.Environment`, `confluentcloud.KafkaCluster`, `confluentcloud.ApiKey` and `confluentcloud.TfImporter` resources, and the `confluentcloud.Environment`, `confluentcloud.getEnvironments`, `confluentcloud.getOrganization` and `confluentcloud.getSchemaRegistryClusters` functions | `maxRetries`, at least 9   |
| All other APIs |                                                                                                                                                                                                                                                              | `maxRetries` (default `6`) |

> **Note:** `maxRetries` must be at least `4`.

> **Note:** If a large `pulumi preview` or `pulumi up` still fails with `429 Too Many Requests`, lower Pulumi's `-parallelism` (the default is 10) or raise `maxRetries`. Each extra retry can wait about 30 seconds, so with `maxRetries = 20` the provider can take about 8 minutes to report an API that stays rate-limited.

> **Note:** Before each retry the provider waits a random time (jitter), so that requests that failed at the same time don't all retry at the same moment. A request that gets `429 Too Many Requests` or `503 Service Unavailable` waits a random 1–2 seconds before the first retry. Each later wait is about 1.6 times longer, up to 15–30 seconds, and never shorter than the `Retry-After` response header asks. A `Retry-After` of 30 seconds or more gets up to 20% extra. Other server and network errors wait about 1 second before the first retry, then each wait is 1.6 times longer, up to 30 seconds, plus up to 20%.
## Timeouts

Each create, read, update and delete operation has a time limit. The limit covers the operation's API requests, their retries, and any wait for Confluent Cloud to finish. When it's reached, the operation fails, usually with a `context deadline exceeded` error.

- **Default:** 20 minutes, including function reads.
- **Resource defaults:** resources that wait for Confluent Cloud, such as a Dedicated Kafka cluster or a network, set their own. The **Timeouts** section of the resource's page lists them.
- **Your own value:** those resources accept a `timeouts` block for the operations their page lists. A value can be higher or lower than the default and uses Go duration syntax, such as `90m` or `6h`.

{{< chooser language "typescript,python,go,csharp,java,yaml,hcl" >}}
{{% choosable language typescript %}}
```typescript
import * as pulumi from "@pulumi/pulumi";
import * as confluentcloud from "@pulumi/confluentcloud";

const dedicated = new confluentcloud.KafkaCluster("dedicated", {});
```

{{% /choosable %}}
{{% choosable language python %}}
```python
import pulumi
import pulumi_confluentcloud as confluentcloud

dedicated = confluentcloud.KafkaCluster("dedicated")
```

{{% /choosable %}}
{{% choosable language csharp %}}
```csharp
using System.Collections.Generic;
using System.Linq;
using Pulumi;
using ConfluentCloud = Pulumi.ConfluentCloud;

return await Deployment.RunAsync(() =>
{
    var dedicated = new ConfluentCloud.KafkaCluster("dedicated");

});

```

{{% /choosable %}}
{{% choosable language go %}}
```go
package main

import (
	"github.com/pulumi/pulumi-confluentcloud/sdk/v2/go/confluentcloud"
	"github.com/pulumi/pulumi/sdk/v3/go/pulumi"
)

func main() {
	pulumi.Run(func(ctx *pulumi.Context) error {
		_, err := confluentcloud.NewKafkaCluster(ctx, "dedicated", nil)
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
resources:
  dedicated:
    type: confluentcloud:KafkaCluster
```

{{% /choosable %}}
{{% choosable language java %}}
```java
package generated_program;

import com.pulumi.Context;
import com.pulumi.Pulumi;
import com.pulumi.core.Output;
import com.pulumi.confluentcloud.KafkaCluster;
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
        var dedicated = new KafkaCluster("dedicated");

    }
}
```

{{% /choosable %}}
{{% choosable language hcl %}}
```hcl
terraform {
  required_providers {
    confluentcloud = {
      source = "pulumi/confluentcloud"
    }
  }
}

resource "confluentcloud_kafka_cluster" "dedicated" {
  lifecycle {
    create_before_destroy = true
  }
}
```

{{% /choosable %}}
{{< /chooser >}}

The limit doesn't apply to:

- A whole `pulumi up`. Only each operation is limited.
- Imports. The read that Pulumi runs after an import is limited to 20 minutes.
- Fixed pauses between some steps (up to 5 minutes), file uploads, and the API requests of `confluentcloud.ConnectArtifact`. These finish first, so an operation can run past a shorter limit.

> **Note:** `pulumi destroy` uses the `timeouts` values saved in state when the resource was last created or updated, not the ones in your configuration. A new `delete` value, or a new default after a provider upgrade, takes effect after the resource's next create or update. Changing only the `timeouts` block doesn't count as an update. An imported resource starts with the resource's defaults.

> **Note:** If a create times out after Confluent Cloud has started creating the resource, Pulumi usually marks it as tainted, and the next `pulumi up` replaces it. If it finishes provisioning later, run `pulumi untaint` to keep it. `confluentcloud.ApiKey` and `confluentcloud.SchemaExporter` are saved to state only once they're ready. If one isn't in state after a timed-out create, delete the new API key or import the schema exporter before you apply again.