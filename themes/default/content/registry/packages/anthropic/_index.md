---
# WARNING: this file was fetched from https://raw.githubusercontent.com/pulumi/pulumi-anthropic/v0.1.0/docs/_index.md
# Do not edit by hand unless you're certain you know what you are doing!
edit_url: https://github.com/pulumi/pulumi-anthropic/blob/v0.1.0/docs/_index.md
# *** WARNING: This file was auto-generated. Do not edit by hand unless you're certain you know what you are doing! ***
title: Anthropic Provider
meta_desc: Provides an overview on how to configure the Pulumi Anthropic provider.
layout: package
---

## Installation

The Anthropic provider is available as a package in all Pulumi languages:

* JavaScript/TypeScript: [`@pulumi/anthropic`](https://www.npmjs.com/package/@pulumi/anthropic)
* Python: [`pulumi-anthropic`](https://pypi.org/project/pulumi-anthropic/)
* Go: [`github.com/pulumi/pulumi-anthropic/sdk/go/anthropic`](https://github.com/pulumi/pulumi-anthropic)
* .NET: [`Pulumi.Anthropic`](https://www.nuget.org/packages/Pulumi.Anthropic)
* Java: [`com.pulumi/anthropic`](https://central.sonatype.com/artifact/com.pulumi/anthropic)

## Overview

> **Public beta.** This provider is beta pre-release software, provided under your agreement with Anthropic, such as the [Commercial Terms of Service](https://www.anthropic.com/legal/commercial-terms), and the Beta Services section of the [Service Specific Terms](https://www.anthropic.com/legal/service-specific-terms).
As we continue development, there may be breaking changes that require updates to your configuration.
**We'd love your feedback!** Please share any suggestions, bug reports, feature requests, or general thoughts by [filing an issue](https://github.com/pulumi/pulumi-anthropic/issues/new).

The Anthropic provider manages resources in your Anthropic organization, such as workspaces and service accounts. It also manages Claude Managed Agents resources, such as agents, environments, and vaults.
## Example Usage

```bash
pulumi config set anthropic:organizationId 00000000-0000-0000-0000-000000000000
```
## Authentication

With the default `platform`, a provider configuration uses the first of these credentials that is set:

1. `apiKey`, `authToken`, or `profile` in the provider configuration
2. `ANTHROPIC_API_KEY`
3. `ANTHROPIC_AUTH_TOKEN`
4. The [`ant` CLI](https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart) profile named by `ANTHROPIC_PROFILE`
5. Workload identity federation: `ANTHROPIC_FEDERATION_RULE_ID`, `ANTHROPIC_ORGANIZATION_ID`, and `ANTHROPIC_IDENTITY_TOKEN_FILE` or `ANTHROPIC_IDENTITY_TOKEN_COMMAND`. In CI, use a federation profile instead of these variables, unless each identity token works only once.
6. The `ant` CLI's active profile

If set, `ANTHROPIC_IDENTITY_TOKEN_COMMAND` contains the command that will be used to fetch OIDC identity tokens for token exchanges. This command is run on each token exchange, which allows the provider to authenticate via workload identity federation even within systems like GitHub Actions that issue single-use, short-lived identity tokens. The command is split on whitespace and run without a shell. Users that need shell features should write a shell script and pass it as the command.

The credential you need depends on the resource:

|                                            Resources                                            |                                                                                                                            Credential                                                                                                                             |
|-------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Workspaces, workspace members, external keys, telemetry destinations, and organization webhooks | An Admin API key or a profile with the `org:admin` scope                                                                                                                                                                                                          |
| Service accounts and federation                                                                 | A profile with the `org:admin` scope                                                                                                                                                                                                                              |
| RBAC, plugin marketplaces, and Claude Tag                                                       | An [Enterprise Admin API key](https://platform.claude.com/docs/en/manage-claude/admin-api-keys#create-a-key-for-a-claude-enterprise-organization) with that feature's [scopes](https://platform.claude.com/docs/en/manage-claude/enterprise-admin-api-key-scopes) |
| Claude Managed Agents                                                                           | An API key or profile for the workspace                                                                                                                                                                                                                           |
| MCP tunnels and their certificates                                                              | A federation profile with the `workspace:manage_tunnels` or `org:admin` scope                                                                                                                                                                                     |
## Security

- **State.** Pulumi state contains your configuration, including system prompts, tool schemas, memory content, and inline skill files. Only values marked as secrets are encrypted. Mark sensitive values as [secrets](https://www.pulumi.com/docs/iac/concepts/secrets/), and restrict access to your state backend.
- **Secrets.** Pass credentials, such as vault credential secrets, as Pulumi secrets: for example, with `pulumi config set --secret`.
- **MCP server URLs.** State contains the MCP server URLs of every agent that Pulumi reads, including the agents that the beta `getAgents` function lists. Put tokens in a vault credential instead of the URL.
- **Credentials on the machine.** Your Pulumi program and the other providers it uses run with the Anthropic credentials in your environment and in `~/.config/anthropic`. Run only programs and packages that you trust.
- **Least privilege.** Prefer workload identity federation or a key scoped to one workspace. With an organization-level credential, pin the versions of the packages and plugins your program uses, and review changes to them.
## AWS and Google Cloud

Set `platform` to manage resources on Claude Models on Google Cloud (Anthropic managed) or Claude Platform on AWS.
Both need the `workspaceId` of an existing workspace and use your cloud credentials.

```bash
pulumi config set anthropic:platform aws
pulumi config set anthropic:awsRegion us-east-1
pulumi config set anthropic:awsAccountId 123456789012
pulumi config set anthropic:workspaceId wrkspc_01...
```

```bash
pulumi config set anthropic:platform google_cloud
pulumi config set anthropic:googleCloudProject my-project
pulumi config set anthropic:workspaceId wrkspc_01...
```
## Amazon Bedrock

Set `platform` to `bedrock` to manage Claude Managed Agents on Amazon Bedrock.
Only `anthropic.beta.BedrockAgent`, `anthropic.beta.BedrockMemoryStore`, `anthropic.beta.BedrockMemory`, and their functions are available there, and they aren't available on any other platform.

```bash
pulumi config set anthropic:platform bedrock
pulumi config set anthropic:awsRegion us-east-1
pulumi config set anthropic:awsAccountId 123456789012
pulumi config set anthropic:workspaceId proj_example
```

- **Credentials.** The provider uses the AWS default credential chain, or `awsProfile`, and stops if the credentials belong to another account. Unset `AWS_BEARER_TOKEN_BEDROCK`: Claude Managed Agents doesn't accept an Amazon Bedrock API key, so the provider stops if it's set.
- **Availability.** If your AWS account doesn't have Claude Managed Agents in `awsRegion`, or the project doesn't exist, a run that reads or deletes a resource stops with `Cannot tell whether the resource exists` and keeps the resource in state.
- **Project.** `workspaceId` is the Amazon Bedrock project ID: `default` or a `proj_...` ID. It defaults to `default`. The provider doesn't check that the project exists.
- **Other settings.** `organizationId`, `profile`, `apiKey`, `authToken`, and `baseUrl` aren't available. The provider ignores `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, and `ANTHROPIC_BASE_URL`, and stops if `ANTHROPIC_BEDROCK_BASE_URL` is set.
- **Unchecked accounts.** With `awsAccountId` set to `unchecked`, the provider can't tell whether a resource belongs to another AWS account.
## Moving resources

A resource can't move to another platform, cloud account, project, or region. Agents, skills, tunnels, and the other resources inside a workspace can't move to another workspace.
Recreate the resource in the new location, or remove it with `pulumi state delete` and import one that already exists there.
## Configuration Reference
### Optional

- `apiKey` (String, Sensitive) An API key or Admin API key. Can also be set with the `ANTHROPIC_API_KEY` environment variable (`ANTHROPIC_AWS_API_KEY` when `platform` is `aws`). Not available when `platform` is `googleCloud` or `bedrock`. Conflicts with `authToken` and `profile`.
- `authToken` (String, Sensitive) A bearer token, a Google access token when `platform` is `googleCloud`, or an API key when `platform` is `aws`. Can also be set with the `ANTHROPIC_AUTH_TOKEN` environment variable when `platform` is `anthropic`. Not available when `platform` is `bedrock`. Conflicts with `apiKey` and `profile`.
- `awsAccountId` (String) The ID of the AWS account to manage. Required when `platform` is `aws` or `bedrock`. The provider stops if the credentials belong to another account. Set to `unchecked` to skip the check. When `platform` is `aws`, an API key requires `unchecked`.
- `awsProfile` (String) The AWS profile to sign requests with when `platform` is `aws` or `bedrock`. Defaults to the AWS default credential chain.
- `awsRegion` (String) The AWS region of the workspace, or of Amazon Bedrock. Required when `platform` is `aws` or `bedrock`.
- `baseUrl` (String) The API base URL. Can also be set with the `ANTHROPIC_BASE_URL` environment variable. Conflicts with `profile`. Applies only when `platform` is `anthropic`.
- `betas` (List of String) Values to send in the `anthropic-beta` header for every resource and function that has a `betas` attribute, in addition to that attribute's values.
- `googleCloudLocation` (String) The Google Cloud location when `platform` is `googleCloud`. Defaults to `global`.
- `googleCloudProject` (String) The Google Cloud project ID. Required when `platform` is `googleCloud`.
- `organizationId` (String) The UUID of the organization to manage, shown in the Claude Console settings and by `ant auth status`. Required when `platform` is `anthropic` and not allowed otherwise. The provider stops if the credentials belong to another organization. Set to `unchecked` to skip the check.
- `platform` (String) Where to manage resources: `anthropic` (the default), `aws` for Claude Platform on AWS, `googleCloud` for Claude Models on Google Cloud (Anthropic managed), or `bedrock` for Amazon Bedrock.
- `profile` (String) The name of an `ant` CLI or workload identity federation profile. The block uses this profile and ignores `ANTHROPIC_API_KEY` and `ANTHROPIC_AUTH_TOKEN`. Conflicts with `apiKey`, `authToken`, and `baseUrl`. Applies only when `platform` is `anthropic`.
- `workspaceId` (String) The `wrkspc_...` ID of the workspace to manage. Required when `platform` is `aws` or `googleCloud`. The provider stops if the credentials are for another workspace. Omit it for an organization-level credential. When `platform` is `bedrock`, the Amazon Bedrock project ID instead: a `proj_...` ID, or `default` (used when unset). The provider doesn't check that the project exists.