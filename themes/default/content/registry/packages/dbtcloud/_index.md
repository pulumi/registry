---
# WARNING: this file was fetched from https://raw.githubusercontent.com/pulumi/pulumi-dbtcloud/v1.11.16/docs/_index.md
# Do not edit by hand unless you're certain you know what you are doing!
edit_url: https://github.com/pulumi/pulumi-dbtcloud/blob/v1.11.16/docs/_index.md
# *** WARNING: This file was auto-generated. Do not edit by hand unless you're certain you know what you are doing! ***
title: dbt Cloud Provider
meta_desc: Provides an overview on how to configure the Pulumi dbt Cloud provider.
layout: package
---

## Installation

The dbt Cloud provider is available as a package in all Pulumi languages:

* JavaScript/TypeScript: [`@pulumi/dbtcloud`](https://www.npmjs.com/package/@pulumi/dbtcloud)
* Python: [`pulumi-dbtcloud`](https://pypi.org/project/pulumi-dbtcloud/)
* Go: [`github.com/pulumi/pulumi-dbtcloud/sdk/go/dbtcloud`](https://github.com/pulumi/pulumi-dbtcloud)
* .NET: [`Pulumi.DbtCloud`](https://www.nuget.org/packages/Pulumi.DbtCloud)
* Java: [`com.pulumi/dbtcloud`](https://central.sonatype.com/artifact/com.pulumi/dbtcloud)

## Provider configuration

```bash
pulumi config set dbtcloud:accountId <dbt_cloud_account_id>
pulumi config set --secret dbtcloud:token <dbt_cloud_token>
pulumi config set dbtcloud:hostUrl https://cloud.getdbt.com/api
pulumi config set dbtcloud:timeoutSeconds 60
pulumi config set dbtcloud:maxRetries 10
pulumi config set dbtcloud:retryIntervalSeconds 10
pulumi config set dbtcloud:disableRetry false
pulumi config set dbtcloud:skipCredentialsValidation false
pulumi config set --path 'dbtcloud:retriableStatusCodes[0]' 429
pulumi config set --path 'dbtcloud:retriableStatusCodes[1]' 500
pulumi config set --path 'dbtcloud:retriableStatusCodes[2]' 502
pulumi config set --path 'dbtcloud:retriableStatusCodes[3]' 503
pulumi config set --path 'dbtcloud:retriableStatusCodes[4]' 504
```
## Configuration Reference
### Optional

- `accountId` (Number) Account identifier for your dbt Cloud implementation. Instead of setting the parameter, you can set the environment variable `DBT_CLOUD_ACCOUNT_ID`
- `disableRetry` (Boolean) If set to true, the provider will not retry requests that fail due to rate limiting. Defaults to false.
- `hostUrl` (String) URL for your dbt Cloud deployment. Instead of setting the parameter, you can set the environment variable `DBT_CLOUD_HOST_URL` - Defaults to <https://cloud.getdbt.com/api>
- `maxRetries` (Number) The maximum number of retries to attempt for requests that fail due to rate limiting. Defaults to 3 retries.
- `retriableStatusCodes` (List of String) List of HTTP status codes that should be retried when encountered. Defaults to [429, 500, 502, 503, 504].
- `retryIntervalSeconds` (Number) The number of seconds to wait before retrying a request that failed due to rate limiting. Defaults to 10 seconds.
- `skipCredentialsValidation` (Boolean) If set to true, the provider will not validate credentials during initialization. This can be useful for testing and for dbt Cloud API implementations that do not have standard authentication available. Defaults to false.
- `timeoutSeconds` (Number) The timeout duration in seconds for HTTP requests to the dbt Cloud API. Defaults to 30 seconds.
- `token` (String, Sensitive) API token for your dbt Cloud. Instead of setting the parameter, you can set the environment variable `DBT_CLOUD_TOKEN`