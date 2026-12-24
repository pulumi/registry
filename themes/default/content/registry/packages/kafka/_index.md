---
# WARNING: this file was fetched from https://raw.githubusercontent.com/pulumi/pulumi-kafka/v3.13.6/docs/_index.md
# Do not edit by hand unless you're certain you know what you are doing!
edit_url: https://github.com/pulumi/pulumi-kafka/blob/v3.13.6/docs/_index.md
title: Kafka Provider
meta_desc: Provides an overview on how to configure the Pulumi Kafka provider.
layout: package
---

## Installation

The Kafka provider is available as a package in all Pulumi languages:

* JavaScript/TypeScript: [`@pulumi/kafka`](https://www.npmjs.com/package/@pulumi/kafka)
* Python: [`pulumi-kafka`](https://pypi.org/project/pulumi-kafka/)
* Go: [`github.com/pulumi/pulumi-kafka/sdk/v3/go/kafka`](https://github.com/pulumi/pulumi-kafka)
* .NET: [`Pulumi.Kafka`](https://www.nuget.org/packages/Pulumi.Kafka)
* Java: [`com.pulumi/kafka`](https://central.sonatype.com/artifact/com.pulumi/kafka)

## Overview

The Kafka provider is used to interact with [Apache Kafka](https://kafka.apache.org/) clusters. The provider allows you to manage Kafka topics, ACLs, quotas, and SCRAM credentials. It supports various authentication methods including TLS, SASL/PLAIN, SASL/SCRAM, AWS IAM, and OAuth.
## Example Usage
### Basic Configuration with TLS

```bash
pulumi config set --path 'kafka:bootstrapServers[0]' localhost:9092
pulumi config set kafka:caCert <value>
pulumi config set kafka:clientCert <value>
pulumi config set --secret kafka:clientKey <value>
pulumi config set kafka:tlsEnabled true
```
### SASL/PLAIN Authentication

```bash
pulumi config set --path 'kafka:bootstrapServers[0]' localhost:9092
pulumi config set kafka:saslMechanism plain
pulumi config set kafka:saslUsername pulumi
pulumi config set --secret kafka:saslPassword <kafka_password>
pulumi config set kafka:tlsEnabled true
```
### SASL/SCRAM Authentication

```bash
pulumi config set --path 'kafka:bootstrapServers[0]' localhost:9092
pulumi config set kafka:saslMechanism scram-sha256
pulumi config set kafka:saslUsername pulumi
pulumi config set --secret kafka:saslPassword <kafka_password>
pulumi config set kafka:tlsEnabled true
```
### AWS MSK with IAM Authentication (Using AssumeRole)

```bash
pulumi config set --path 'kafka:bootstrapServers[0]' b-1.msk-cluster.xxx.kafka.us-east-1.amazonaws.com:9098
pulumi config set kafka:tlsEnabled true
pulumi config set kafka:saslMechanism aws-iam
pulumi config set kafka:saslAwsRegion us-east-1
pulumi config set kafka:saslAwsRoleArn arn:aws:iam::123456789012:role/kafka-pulumi-role
```
### AWS MSK with IAM Authentication (Using AWS Profile)

```bash
pulumi config set --path 'kafka:bootstrapServers[0]' b-1.msk-cluster.xxx.kafka.us-east-1.amazonaws.com:9098
pulumi config set kafka:tlsEnabled true
pulumi config set kafka:saslMechanism aws-iam
pulumi config set kafka:saslAwsRegion us-east-1
pulumi config set kafka:saslAwsProfile production
```
### AWS MSK with IAM Authentication (Using Static Credentials)

```bash
pulumi config set --path 'kafka:bootstrapServers[0]' b-1.msk-cluster.xxx.kafka.us-east-1.amazonaws.com:9098
pulumi config set kafka:tlsEnabled true
pulumi config set kafka:saslMechanism aws-iam
pulumi config set kafka:saslAwsRegion us-east-1
pulumi config set --secret kafka:saslAwsAccessKey <value>
pulumi config set --secret kafka:saslAwsSecretKey <value>
pulumi config set --secret kafka:saslAwsToken <value>
```

{{< chooser language "typescript,python,go,csharp,java,yaml,hcl" >}}
{{% choosable language typescript %}}
```typescript
import * as pulumi from "@pulumi/pulumi";
import * as vault from "@pulumi/vault";

const creds = vault.aws.getAccessCredentials({
    backend: "aws",
    type: "sts",
    role: "kafka-access-role",
});
```

{{% /choosable %}}
{{% choosable language python %}}
```python
import pulumi
import pulumi_vault as vault

creds = vault.aws.get_access_credentials(backend="aws",
    type="sts",
    role="kafka-access-role")
```

{{% /choosable %}}
{{% choosable language csharp %}}
```csharp
using System.Collections.Generic;
using System.Linq;
using Pulumi;
using Vault = Pulumi.Vault;

return await Deployment.RunAsync(() =>
{
    var creds = Vault.Aws.GetAccessCredentials.Invoke(new()
    {
        Backend = "aws",
        Type = "sts",
        Role = "kafka-access-role",
    });

});

```

{{% /choosable %}}
{{% choosable language go %}}
```go
package main

import (
	"github.com/pulumi/pulumi-vault/sdk/v7/go/vault/aws"
	"github.com/pulumi/pulumi/sdk/v3/go/pulumi"
)

func main() {
	pulumi.Run(func(ctx *pulumi.Context) error {
		_, err := aws.GetAccessCredentials(ctx, &aws.GetAccessCredentialsArgs{
			Backend: "aws",
			Type:    pulumi.StringRef("sts"),
			Role:    "kafka-access-role",
		}, nil)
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
variables:
  creds:
    fn::invoke:
      function: vault:aws:getAccessCredentials
      arguments:
        backend: aws
        type: sts
        role: kafka-access-role
```

{{% /choosable %}}
{{% choosable language java %}}
```java
package generated_program;

import com.pulumi.Context;
import com.pulumi.Pulumi;
import com.pulumi.core.Output;
import com.pulumi.vault.aws.AwsFunctions;
import com.pulumi.vault.aws.inputs.GetAccessCredentialsArgs;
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
        final var creds = AwsFunctions.getAccessCredentials(GetAccessCredentialsArgs.builder()
            .backend("aws")
            .type("sts")
            .role("kafka-access-role")
            .build());

    }
}
```

{{% /choosable %}}
{{% choosable language hcl %}}
```hcl
terraform {
  required_providers {
    vault = {
      source = "pulumi/vault"
    }
  }
}

data "vault_aws_access_credentials" "creds" {
  backend = "aws"
  type    = "sts"
  role    = "kafka-access-role"
}

```

{{% /choosable %}}
{{< /chooser >}}
### OAuth2 Authentication

```bash
pulumi config set --path 'kafka:bootstrapServers[0]' localhost:9092
pulumi config set kafka:saslMechanism oauthbearer
pulumi config set --secret kafka:saslTokenUrl https://oauth.example.com/oauth2/token
pulumi config set --path 'kafka:saslOauthScopes[0]' kafka:read
pulumi config set --path 'kafka:saslOauthScopes[1]' kafka:write
pulumi config set kafka:tlsEnabled true
```
### Redpanda Compatibility

When using with [Redpanda](https://redpanda.com/), you may need to force a specific Kafka protocol version:

```bash
pulumi config set --path 'kafka:bootstrapServers[0]' localhost:9092
pulumi config set kafka:kafkaVersion 2.1.0
```
## Configuration Reference
### Required

- `bootstrapServers` (List of String) A list of kafka brokers
### Optional

- `caCert` (String) CA certificate file to validate the server's certificate.
- `caCertFile` (String, Deprecated) Path to a CA certificate file to validate the server's certificate.
- `clientCert` (String) The client certificate.
- `clientCertFile` (String, Deprecated) Path to a file containing the client certificate.
- `clientKey` (String, Sensitive) The private key that the certificate was issued for.
- `clientKeyFile` (String, Sensitive, Deprecated) Path to a file containing the private key that the certificate was issued for.
- `clientKeyPassphrase` (String, Sensitive) The passphrase for the private key that the certificate was issued for.
- `kafkaVersion` (String) The version of Kafka protocol to use in `$MAJOR.$MINOR.$PATCH` format. Some features may not be available on older versions. Default is 2.7.0.
- `saslAwsAccessKey` (String, Sensitive) The AWS access key.
- `saslAwsContainerAuthorizationTokenFile` (String) Path to a file containing the AWS pod identity authorization token
- `saslAwsContainerCredentialsFullUri` (String, Sensitive) URI to retrieve AWS credentials from
- `saslAwsCredsDebug` (Boolean) Set this to true to turn AWS credentials debug.
- `saslAwsExternalId` (String, Sensitive) External ID of the AWS IAM role to assume
- `saslAwsProfile` (String) AWS profile name to use
- `saslAwsRegion` (String) AWS region where MSK is deployed.
- `saslAwsRoleArn` (String) Arn of an AWS IAM role to assume
- `saslAwsSecretKey` (String, Sensitive) The AWS secret key.
- `saslAwsSharedConfigFiles` (List of String) List of paths to AWS shared config files.
- `saslAwsToken` (String, Sensitive) The AWS session token. Only required if you are using temporary security credentials.
- `saslMechanism` (String) SASL mechanism, can be plain, scram-sha512, scram-sha256, aws-iam
- `saslOauthScopes` (List of String) OAuth scopes to request when using the oauthbearer mechanism
- `saslPassword` (String, Sensitive) Password for SASL authentication.
- `saslTokenUrl` (String, Sensitive) The url to retrieve oauth2 tokens from, when using sasl mechanism oauthbearer
- `saslUsername` (String) Username for SASL authentication.
- `skipTlsVerify` (Boolean) Set this to true only if the target Kafka server is an insecure development instance.
- `timeout` (Number) Timeout in seconds
- `tlsEnabled` (Boolean) Enable communication with the Kafka Cluster over TLS.