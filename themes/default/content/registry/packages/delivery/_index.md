---
# WARNING: this file was fetched from https://raw.githubusercontent.com/pulumi/pulumi-delivery/v0.5.0/docs/_index.md
# Do not edit by hand unless you're certain you know what you are doing!
edit_url: https://github.com/pulumi/pulumi-delivery/blob/v0.5.0/docs/_index.md
title: Pulumi Delivery
meta_desc: Pulumi Delivery lets you write your release pipeline as a Pulumi program and promote each release through stages, stacks, jobs and approval gates.
layout: package
---

Pulumi Delivery runs your delivery pipeline as a Pulumi program. The program declares sources, stages, stacks, jobs and approval gates. Pulumi Cloud runs each release through the stages in order.

## Status

Pulumi Delivery is in public preview. Behavior, the SDK, the API and the routes under `preview` can change before general availability.

## Setup

### What you need

- A Pulumi Cloud organization on any edition.
- Pulumi CLI v3.277.0 or later.
- Linux, macOS or Windows.
- A Pulumi Cloud backend. Delivery does not work with a file backend or with self-hosted Pulumi Cloud.

### Connect your version control

Set up the Pulumi integration for your forge.

- [GitHub app](https://www.pulumi.com/docs/integrations/version-control/github-app/)
- [GitLab](https://www.pulumi.com/docs/integrations/version-control/gitlab/)
- [Bitbucket](https://www.pulumi.com/docs/integrations/version-control/bitbucket/)
- [Azure DevOps](https://www.pulumi.com/docs/integrations/version-control/azure-devops-integration/)
- Entire
- Cursor Origin

Give the integration access to each repository that a source names and to the repository of the pipeline program. Pulumi Cloud picks the integration of your organization whose account (GitHub), group (GitLab), workspace (Bitbucket), organization and project (Azure DevOps), installation (Entire) or namespace (Cursor Origin) holds the repository.

Write the `repository` of a source like this:

- GitHub: `owner/repo`
- GitLab: `group/subgroup/repo`, the full path
- Bitbucket: `workspace/repo`
- Azure DevOps: `org/project/repo`
- Entire: `project/repo`, the path after `et/` (or `gh/` for a mirror)
- Cursor Origin: `namespace/repo`

### Install the SDK

Install the SDK in the directory of the pipeline program, with the package manager of your language:

- TypeScript: `npm install @pulumi/delivery`
- Python: add `pulumi_delivery` to `requirements.txt`, then run `pulumi install`
- Go: `go get github.com/pulumi/pulumi-delivery/sdk`
- C#: `dotnet add package Pulumi.Delivery`
- Java: add the dependency `com.pulumi:delivery` to `pom.xml`

A YAML or HCL program needs no SDK.

Commit the dependency file that the command changes, such as `package.json` and its lock file. The hosted runner runs `pulumi install` for your program and installs the SDK from that file.

The Pulumi CLI downloads the provider plugin when a program needs it.

### Create the stacks

Create the pipeline stack, which is the stack of the program that declares the pipeline. In this guide it is `acme/shop-delivery/main`.

Create each target stack before the first run. A target stack must be an ordinary stack in the organization of the pipeline. A pipeline stack or a run stack cannot be a target. A run fails with "The target stack ... does not exist. Create it first." if a stack is missing.

### Config and cloud credentials

A target stack keeps its config and secrets in its own config file in the source repository, or in an ESC environment. Values in the `config` of a member are plain strings. Delivery rejects a secret config value when you register.

Delivery does not use Deployment settings and does not do an OIDC exchange of its own. You have two ways to give a member cloud credentials.

- Pass the credentials in the `environment` of the member. A secret value in `environment` stays secret.
- Use an ESC environment with OIDC, for example one that uses `fn::open::aws-login` with `oidc`. Import the environment in the config file of the target stack, for example `Pulumi.dev.yaml`:

  ```yaml
  environment:
    - aws-login/dev-sandbox
  ```

A member update runs with a short-lived token of the identity that the pipeline runs as, see [Permissions](#permissions). That identity must have permission to open the ESC environment. Otherwise the update fails with "you do not have permission to open environment '<org>/<project>/<env>'".

## Concepts

- **Pipeline program and pipeline stack.** The pipeline is a Pulumi program in a repository. You register it with `pulumi delivery register` on the pipeline stack. Registering starts no run.
- **Run.** A run takes one release through the stages. Each run has its own run stack, named `<pipeline stack>-r<run number>`. Run stacks do not appear in stack lists or search. Open one from the page of its run. Do not run `pulumi up` on a run stack.
- **Stage.** A stage is a step of the pipeline. It waits for other stages with `from` and for a gate with `when`. A stage deploys one run at a time. A newer run replaces a run that waits for the stage or a gate, but not a run that the stage already admitted.
- **Member.** A member is a resource that does work in a stage. `Stacks` updates one or more existing stacks. `Job` runs a command. `Artifact` publishes a value for other pipelines.
- **Source and release.** A source is a repository and branch. A source locks its commit when the run first creates it, so all stages of a run work on the same code. The sources you declare form the release, which has a release number. Read it from `pipeline.releaseNumber`, and the commit of a source from `source.commit`. Both are unknown during registration and preview, and known in a run.
- **Trigger.** A trigger is a setting on a source that decides whether a change starts a run. See [Triggers](#triggers).

Declare every source at the top level of the program. A source that a member output creates after the first pass cannot lock a commit, so the run fails.

## Getting started

This guide builds a pipeline with a `dev` stage and a `prod` stage. The `dev` stage updates a stack and runs a smoke check. The `prod` stage waits for an approval and then updates a second stack.

### Repository layout

```
delivery/        the pipeline program
  Pulumi.yaml
  ...            the program and dependency files of your language
  smoke.sh
infra/           the project of the target stacks
  Pulumi.yaml
```

The repository is `acme/shop` on GitHub, and the branch is `main`.

### The target stack project

`infra/Pulumi.yaml` declares one config value and one output:

```yaml
name: shop-infra
runtime: yaml
config:
  environment:
    type: string
outputs:
  endpoint: https://${environment}.shop.example.com
```

Create the two target stacks:

```sh
cd infra
pulumi stack init acme/shop-infra/dev
pulumi stack init acme/shop-infra/prod
```

### The pipeline program

Write the pipeline program in `delivery/`, in your language. [Install the SDK](#install-the-sdk) lists the dependency of each language.

{{< chooser language "typescript,python,go,csharp,java,yaml,hcl" >}}

{{% choosable language typescript %}}

`delivery/Pulumi.yaml`:

```yaml
name: shop-delivery
runtime: nodejs
```

`delivery/package.json`:

```json
{
  "name": "shop-delivery",
  "private": true,
  "dependencies": {
    "@pulumi/delivery": "^0.1.0",
    "@pulumi/pulumi": "^3.0.0"
  },
  "devDependencies": {
    "typescript": "^5.0.0",
    "@types/node": "^22.0.0"
  }
}
```

`delivery/index.ts`:

```typescript
import * as delivery from "@pulumi/delivery";

const app = new delivery.GitHubSource("app", { repository: "acme/shop", branch: "main", trigger: true });

const pipeline = new delivery.Pipeline("shop");

const dev = new delivery.Stage("dev", { pipeline });
const prod = new delivery.Stage("prod", {
    pipeline,
    from: [dev],
    when: delivery.approval({ approvers: ["your-colleague"] }),
});

const devStacks = new delivery.Stacks("dev", {
    stage: dev,
    stacks: {
        app: {
            stack: "shop-infra/dev",
            source: app,
            directory: "infra",
            config: { environment: "dev" },
        },
    },
});

new delivery.Job("smoke", {
    stage: dev,
    source: app,
    directory: "delivery",
    command: "sh smoke.sh",
    environment: {
        ENDPOINT: devStacks.outputs.apply(outputs => String(outputs["app"]["endpoint"])),
    },
});

new delivery.Stacks("prod", {
    stage: prod,
    stacks: {
        app: {
            stack: "shop-infra/prod",
            source: app,
            directory: "infra",
            config: { environment: "prod" },
        },
    },
});
```

{{% /choosable %}}

{{% choosable language python %}}

`delivery/Pulumi.yaml`:

```yaml
name: shop-delivery
runtime: python
```

`delivery/requirements.txt`:

```text
pulumi>=3.0.0,<4.0.0
pulumi_delivery>=0.1.0
```

`delivery/__main__.py`:

```python
import pulumi_delivery as delivery

app = delivery.GitHubSource("app", repository="acme/shop", branch="main", trigger=True)

pipeline = delivery.Pipeline("shop")

dev = delivery.Stage("dev", pipeline=pipeline)
prod = delivery.Stage(
    "prod",
    pipeline=pipeline,
    from_=[dev],
    when=delivery.RuleArgs(kind="approval", approvers=["your-colleague"]),
)

dev_stacks = delivery.Stacks(
    "dev",
    stage=dev,
    stacks={
        "app": delivery.StacksEntryArgs(
            stack="shop-infra/dev",
            source=app,
            directory="infra",
            config={"environment": "dev"},
        ),
    },
)

delivery.Job(
    "smoke",
    stage=dev,
    source=app,
    directory="delivery",
    command="sh smoke.sh",
    environment={
        "ENDPOINT": dev_stacks.outputs.apply(lambda outputs: str(outputs["app"]["endpoint"])),
    },
)

delivery.Stacks(
    "prod",
    stage=prod,
    stacks={
        "app": delivery.StacksEntryArgs(
            stack="shop-infra/prod",
            source=app,
            directory="infra",
            config={"environment": "prod"},
        ),
    },
)
```

{{% /choosable %}}

{{% choosable language go %}}

`delivery/Pulumi.yaml`:

```yaml
name: shop-delivery
runtime: go
```

Run `go mod init shop-delivery` and `go get github.com/pulumi/pulumi-delivery/sdk` in `delivery/`.

`delivery/main.go`:

```go
package main

import (
	"fmt"

	"github.com/pulumi/pulumi-delivery/sdk/go/delivery"
	"github.com/pulumi/pulumi/sdk/v3/go/pulumi"
)

func main() {
	pulumi.Run(func(ctx *pulumi.Context) error {
		app, err := delivery.NewGitHubSource(ctx, "app", &delivery.GitHubSourceArgs{
			Repository: pulumi.String("acme/shop"),
			Branch:     pulumi.String("main"),
			Trigger:    pulumi.Bool(true),
		})
		if err != nil {
			return err
		}

		pipeline, err := delivery.NewPipeline(ctx, "shop", nil)
		if err != nil {
			return err
		}

		dev, err := delivery.NewStage(ctx, "dev", &delivery.StageArgs{Pipeline: pipeline})
		if err != nil {
			return err
		}
		prod, err := delivery.NewStage(ctx, "prod", &delivery.StageArgs{
			Pipeline: pipeline,
			From:     delivery.StageArray{dev},
			When: delivery.RuleArgs{
				Kind:      pulumi.String(delivery.RuleKindApproval),
				Approvers: pulumi.StringArray{pulumi.String("your-colleague")},
			},
		})
		if err != nil {
			return err
		}

		devStacks, err := delivery.NewStacks(ctx, "dev", &delivery.StacksArgs{
			Stage: dev,
			Stacks: delivery.StacksEntryMap{
				"app": delivery.StacksEntryArgs{
					Stack:     pulumi.String("shop-infra/dev"),
					Source:    app,
					Directory: pulumi.String("infra"),
					Config:    pulumi.StringMap{"environment": pulumi.String("dev")},
				},
			},
		})
		if err != nil {
			return err
		}

		_, err = delivery.NewJob(ctx, "smoke", &delivery.JobArgs{
			Stage:     dev,
			Source:    app,
			Directory: pulumi.String("delivery"),
			Command:   pulumi.String("sh smoke.sh"),
			Environment: pulumi.StringMap{
				"ENDPOINT": devStacks.Outputs.ApplyT(func(outputs map[string]map[string]interface{}) string {
					return fmt.Sprint(outputs["app"]["endpoint"])
				}).(pulumi.StringOutput),
			},
		})
		if err != nil {
			return err
		}

		_, err = delivery.NewStacks(ctx, "prod", &delivery.StacksArgs{
			Stage: prod,
			Stacks: delivery.StacksEntryMap{
				"app": delivery.StacksEntryArgs{
					Stack:     pulumi.String("shop-infra/prod"),
					Source:    app,
					Directory: pulumi.String("infra"),
					Config:    pulumi.StringMap{"environment": pulumi.String("prod")},
				},
			},
		})
		return err
	})
}
```

{{% /choosable %}}

{{% choosable language csharp %}}

`delivery/Pulumi.yaml`:

```yaml
name: shop-delivery
runtime: dotnet
```

Create a console project in `delivery/` and run `dotnet add package Pulumi.Delivery`.

`delivery/Program.cs`:

```csharp
using Pulumi;
using Pulumi.Delivery;
using Pulumi.Delivery.Inputs;

return await Deployment.RunAsync(() =>
{
    var app = new GitHubSource("app", new GitHubSourceArgs
    {
        Repository = "acme/shop",
        Branch = "main",
        Trigger = true,
    });

    var pipeline = new Pipeline("shop");

    var dev = new Stage("dev", new StageArgs { Pipeline = pipeline });
    var prod = new Stage("prod", new StageArgs
    {
        Pipeline = pipeline,
        From = { dev },
        When = new RuleArgs { Kind = "approval", Approvers = { "your-colleague" } },
    });

    var devStacks = new Stacks("dev", new StacksArgs
    {
        Stage = dev,
        Stacks =
        {
            ["app"] = new StacksEntryArgs
            {
                Stack = "shop-infra/dev",
                Source = app,
                Directory = "infra",
                Config = { ["environment"] = "dev" },
            },
        },
    });

    new Job("smoke", new JobArgs
    {
        Stage = dev,
        Source = app,
        Directory = "delivery",
        Command = "sh smoke.sh",
        Environment =
        {
            ["ENDPOINT"] = devStacks.Outputs.Apply(outputs => outputs["app"]["endpoint"].ToString()!),
        },
    });

    new Stacks("prod", new StacksArgs
    {
        Stage = prod,
        Stacks =
        {
            ["app"] = new StacksEntryArgs
            {
                Stack = "shop-infra/prod",
                Source = app,
                Directory = "infra",
                Config = { ["environment"] = "prod" },
            },
        },
    });
});
```

{{% /choosable %}}

{{% choosable language java %}}

`delivery/Pulumi.yaml`:

```yaml
name: shop-delivery
runtime: java
```

Add the dependency `com.pulumi:delivery` to `delivery/pom.xml`.

`delivery/src/main/java/myproject/App.java`:

```java
package myproject;

import com.pulumi.Pulumi;
import com.pulumi.delivery.GitHubSource;
import com.pulumi.delivery.GitHubSourceArgs;
import com.pulumi.delivery.Job;
import com.pulumi.delivery.JobArgs;
import com.pulumi.delivery.Pipeline;
import com.pulumi.delivery.Stacks;
import com.pulumi.delivery.StacksArgs;
import com.pulumi.delivery.Stage;
import com.pulumi.delivery.StageArgs;
import com.pulumi.delivery.inputs.RuleArgs;
import com.pulumi.delivery.inputs.StacksEntryArgs;
import java.util.Map;

public class App {
    public static void main(String[] args) {
        Pulumi.run(ctx -> {
            var app = new GitHubSource("app", GitHubSourceArgs.builder()
                .repository("acme/shop")
                .branch("main")
                .trigger(true)
                .build());

            var pipeline = new Pipeline("shop");

            var dev = new Stage("dev", StageArgs.builder().pipeline(pipeline).build());
            var prod = new Stage("prod", StageArgs.builder()
                .pipeline(pipeline)
                .from(dev)
                .when(RuleArgs.builder().kind("approval").approvers("your-colleague").build())
                .build());

            var devStacks = new Stacks("dev", StacksArgs.builder()
                .stage(dev)
                .stacks(Map.of("app", StacksEntryArgs.builder()
                    .stack("shop-infra/dev")
                    .source(app)
                    .directory("infra")
                    .config(Map.of("environment", "dev"))
                    .build()))
                .build());

            new Job("smoke", JobArgs.builder()
                .stage(dev)
                .source(app)
                .directory("delivery")
                .command("sh smoke.sh")
                .environment(devStacks.outputs().applyValue(outputs ->
                    Map.of("ENDPOINT", String.valueOf(outputs.get("app").get("endpoint")))))
                .build());

            new Stacks("prod", StacksArgs.builder()
                .stage(prod)
                .stacks(Map.of("app", StacksEntryArgs.builder()
                    .stack("shop-infra/prod")
                    .source(app)
                    .directory("infra")
                    .config(Map.of("environment", "prod"))
                    .build()))
                .build());
        });
    }
}
```

{{% /choosable %}}

{{% choosable language yaml %}}

A YAML program lives in `delivery/Pulumi.yaml` itself:

```yaml
name: shop-delivery
runtime: yaml
resources:
  app:
    type: delivery:GitHubSource
    properties:
      repository: acme/shop
      branch: main
      trigger: true
  shop:
    type: delivery:Pipeline
  dev:
    type: delivery:Stage
    properties:
      pipeline: ${shop}
  prod:
    type: delivery:Stage
    properties:
      pipeline: ${shop}
      from:
        - ${dev}
      when:
        kind: approval
        approvers:
          - your-colleague
  devStacks:
    type: delivery:Stacks
    properties:
      stage: ${dev}
      stacks:
        app:
          stack: shop-infra/dev
          source: ${app}
          directory: infra
          config:
            environment: dev
  smoke:
    type: delivery:Job
    properties:
      stage: ${dev}
      source: ${app}
      directory: delivery
      command: sh smoke.sh
      environment:
        ENDPOINT: ${devStacks.outputs["app"]["endpoint"]}
  prodStacks:
    type: delivery:Stacks
    properties:
      stage: ${prod}
      stacks:
        app:
          stack: shop-infra/prod
          source: ${app}
          directory: infra
          config:
            environment: prod
```

{{% /choosable %}}

{{% choosable language hcl %}}

`delivery/Pulumi.yaml`:

```yaml
name: shop-delivery
runtime: hcl
```

`delivery/main.tf`:

```hcl
terraform {
  required_providers {
    delivery = {
      source = "pulumi/delivery"
    }
  }
}

resource "delivery_git_hub_source" "app" {
  repository = "acme/shop"
  branch     = "main"
  trigger    = true
}

resource "delivery_pipeline" "shop" {
}

resource "delivery_stage" "dev" {
  pipeline = delivery_pipeline.shop
}

resource "delivery_stage" "prod" {
  pipeline = delivery_pipeline.shop
  from     = [delivery_stage.dev]
  when = {
    kind      = "approval"
    approvers = ["your-colleague"]
  }
}

resource "delivery_stacks" "dev" {
  stage = delivery_stage.dev
  stacks = {
    app = {
      stack     = "shop-infra/dev"
      source    = delivery_git_hub_source.app
      directory = "infra"
      config    = { environment = "dev" }
    }
  }
}

resource "delivery_job" "smoke" {
  stage     = delivery_stage.dev
  source    = delivery_git_hub_source.app
  directory = "delivery"
  command   = "sh smoke.sh"
  environment = {
    ENDPOINT = tostring(delivery_stacks.dev.outputs["app"]["endpoint"])
  }
}

resource "delivery_stacks" "prod" {
  stage = delivery_stage.prod
  stacks = {
    app = {
      stack     = "shop-infra/prod"
      source    = delivery_git_hub_source.app
      directory = "infra"
      config    = { environment = "prod" }
    }
  }
}
```

{{% /choosable %}}

{{< /chooser >}}

Replace `acme/shop` and `your-colleague` with your repository and the Pulumi user name of the person who approves `prod`. It can be your own.

`delivery/smoke.sh` prints the endpoint of the `dev` stack. It writes one output to the file that `DELIVERY_OUTPUTS` names.

```sh
set -eu
echo "Checking $ENDPOINT"
echo "{\"checked\": \"$ENDPOINT\"}" > "$DELIVERY_OUTPUTS"
```

### Register the pipeline

Commit everything and push it to the branch that tracks the pipeline. A run checks out the pipeline program from that repository. Tell Delivery where the program lives with `delivery:source` in the stack config.

```sh
cd delivery
pulumi install
pulumi stack init acme/shop-delivery/main
git add -A && git commit -m "Add the delivery pipeline" && git push
```

Set `delivery:source` in `Pulumi.main.yaml`. If the stack config has no `delivery:source`, `pulumi delivery register` detects the repository URL and the program directory from your Git checkout and writes them to the file. Commit the file after that.

```yaml
config:
  delivery:source:
    url: https://github.com/acme/shop
    branch: main
    directory: delivery
```

Register the pipeline:

```sh
pulumi delivery register
```

Registering is explicit. A plain `pulumi up` on the pipeline stack does not register the pipeline. It runs the pipeline from your checkout, see [Run from your checkout](#run-from-your-checkout). `pulumi delivery register` accepts the flags of `pulumi up`. Changing `delivery:source` updates the provider in place and does not replace any resource.

A successful registration prints `Registered the pipeline of <stack>` and a link to the pipeline. In the following cases the command fails instead, with an error message of its own, and nothing registers.

- The checkout has uncommitted changes. Commit the changes.
- The commit is not on the tracked branch. Commit, push and merge it, then register again.
- The update has no git commit. Run the command from a Git checkout.

`delivery:source` is the recommended, explicit way to say where the program lives. `url` is the clone URL and is required. `branch` and `directory` are optional. `directory` is relative to the repository root. If you omit a value, the service chooses it. The URL must not contain credentials, because the config is stored with the stack in plain text.

A push to the tracked branch updates the pipeline: Delivery runs `pulumi up` on the pipeline stack. A run never changes the pipeline definition.

### Run from your checkout

A plain `pulumi up` on the pipeline stack starts a run and waits until it ends. The command prints the link of the run once. The members run in Pulumi Cloud as you, so you need write access to the pipeline stack and to the target stacks.

The run uses the stages, gates and approvals of the pipeline. When a stage waits for a gate, the command prints what it waits for and keeps waiting. When a newer release replaces the run at a stage, the command fails and names that release.

A member does not run again when its inputs and the commits of its sources are the same as in your last `pulumi up`. The command then reports the member as unchanged. A member runs when one of its inputs changes, when its source has a new commit, or when a member that it depends on ran. All entries of a `Stacks` member run together.

When a member fails, the command fails with the reason and a link to the log of the member. Press Ctrl-C to stop the run. Members that are already running finish, and no new member starts.

A pipeline that you did not register has no triggers and cannot be dispatched. Register it to get both.

### Watch the run

Open the Delivery page of your organization in the console and select the run. The `dev` stage updates `acme/shop-infra/dev` and runs the smoke job. The `prod` stage then waits at its gate.

Ask `your-colleague` to approve the `prod` gate in the console. The `prod` stage then updates `acme/shop-infra/prod`.

From now on, a push to `main` starts a run. You can also start a run with the "Run pipeline" button on the Delivery page, or with the API. A second dispatch with the same optional `key` returns the first run.

```sh
curl -X POST \
  -H "Authorization: token $PULUMI_ACCESS_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"key": "first-run"}' \
  https://api.pulumi.com/api/preview/stacks/acme/shop-delivery/main/delivery/dispatch
```

## Triggers

A source without `trigger` is part of the release but never starts a run. Use this for a shared library repository.

Set `trigger: true` on a `GitHubSource`, `GitLabSource`, `BitbucketSource`, `AzureDevOpsSource`, `EntireSource` or `OriginSource` to start a run on every push to the branch.

Set `trigger: { paths: [...] }` to start a run only when a push changes a file that matches one of the paths:

{{< chooser language "typescript,python,go,csharp,java,yaml,hcl" >}}

{{% choosable language typescript %}}

```typescript
const app = new delivery.GitHubSource("app", {
    repository: "acme/shop",
    branch: "main",
    trigger: { paths: ["src/**", "delivery/**"] },
});
```

{{% /choosable %}}

{{% choosable language python %}}

```python
app = delivery.GitHubSource(
    "app",
    repository="acme/shop",
    branch="main",
    trigger=delivery.SourceTriggerArgs(paths=["src/**", "delivery/**"]),
)
```

{{% /choosable %}}

{{% choosable language go %}}

```go
app, err := delivery.NewGitHubSource(ctx, "app", &delivery.GitHubSourceArgs{
	Repository: pulumi.String("acme/shop"),
	Branch:     pulumi.String("main"),
	Trigger: delivery.SourceTriggerArgs{
		Paths: pulumi.StringArray{pulumi.String("src/**"), pulumi.String("delivery/**")},
	},
})
```

{{% /choosable %}}

{{% choosable language csharp %}}

```csharp
var app = new GitHubSource("app", new GitHubSourceArgs
{
    Repository = "acme/shop",
    Branch = "main",
    Trigger = new SourceTriggerArgs { Paths = { "src/**", "delivery/**" } },
});
```

{{% /choosable %}}

{{% choosable language java %}}

```java
var app = new GitHubSource("app", GitHubSourceArgs.builder()
    .repository("acme/shop")
    .branch("main")
    .trigger(SourceTriggerArgs.builder().paths("src/**", "delivery/**").build())
    .build());
```

{{% /choosable %}}

{{% choosable language yaml %}}

```yaml
app:
  type: delivery:GitHubSource
  properties:
    repository: acme/shop
    branch: main
    trigger:
      paths:
        - src/**
        - delivery/**
```

{{% /choosable %}}

{{% choosable language hcl %}}

```hcl
resource "delivery_git_hub_source" "app" {
  repository = "acme/shop"
  branch     = "main"
  trigger = {
    paths = ["src/**", "delivery/**"]
  }
}
```

{{% /choosable %}}

{{< /chooser >}}

Cursor Origin push events do not list the changed files, so a `paths` trigger on an `OriginSource` starts a run on every push to the branch.

Set `trigger: true` on a `PipelineSource` to start a run when the named stage of another pipeline deploys a new release. Both pipelines must be in the same organization.

{{< chooser language "typescript,python,go,csharp,java,yaml,hcl" >}}

{{% choosable language typescript %}}

```typescript
const platform = new delivery.PipelineSource("platform", {
    pipeline: "platform-delivery/main",
    stage: "prod",
    trigger: true,
});
```

{{% /choosable %}}

{{% choosable language python %}}

```python
platform = delivery.PipelineSource(
    "platform",
    pipeline="platform-delivery/main",
    stage="prod",
    trigger=True,
)
```

{{% /choosable %}}

{{% choosable language go %}}

```go
platform, err := delivery.NewPipelineSource(ctx, "platform", &delivery.PipelineSourceArgs{
	Pipeline: pulumi.String("platform-delivery/main"),
	Stage:    pulumi.String("prod"),
	Trigger:  pulumi.Bool(true),
})
```

{{% /choosable %}}

{{% choosable language csharp %}}

```csharp
var platform = new PipelineSource("platform", new PipelineSourceArgs
{
    Pipeline = "platform-delivery/main",
    Stage = "prod",
    Trigger = true,
});
```

{{% /choosable %}}

{{% choosable language java %}}

```java
var platform = new PipelineSource("platform", PipelineSourceArgs.builder()
    .pipeline("platform-delivery/main")
    .stage("prod")
    .trigger(true)
    .build());
```

{{% /choosable %}}

{{% choosable language yaml %}}

```yaml
platform:
  type: delivery:PipelineSource
  properties:
    pipeline: platform-delivery/main
    stage: prod
    trigger: true
```

{{% /choosable %}}

{{% choosable language hcl %}}

```hcl
resource "delivery_pipeline_source" "platform" {
  pipeline = "platform-delivery/main"
  stage    = "prod"
  trigger  = true
}
```

{{% /choosable %}}

{{< /chooser >}}

`trigger` must be `true` or, on a source with a repository, an object with a non-empty `paths` list. `false` is an error. Leave the setting out instead.

## Patterns

The examples in this section assume the `delivery` import, a source `repo` and a `pipeline` as in [Getting started](#getting-started). A stage reads only the outputs of its own members, its sources and the pipelines it reads with a `PipelineSource`. Do not pass the output of a member in one stage to a member in a later stage.

### One stage per environment from a helper function

Write a function that adds the members of one environment to a stage. Call it once for each stage.

{{< chooser language "typescript,python,go,csharp,java,hcl" >}}

{{% choosable language typescript %}}

```typescript
function deploy(stage: delivery.Stage, name: string, region: string) {
    const app = new delivery.Stacks(name, {
        stage,
        stacks: { app: { stack: `shop-app/${name}`, source: repo, directory: "app" } },
    });
    new delivery.Job(`smoke-${name}`, {
        stage,
        source: repo,
        directory: "delivery",
        command: "sh smoke.sh",
        environment: {
            ENDPOINT: app.outputs.apply(o => String(o["app"]["endpoint"])),
            EXPECTED_REGION: region,
        },
    });
}

const dev = new delivery.Stage("dev", { pipeline });
deploy(dev, "dev", "eu-central-1");
const staging = new delivery.Stage("staging", { pipeline, from: [dev] });
deploy(staging, "staging", "eu-west-1");
const prod = new delivery.Stage("prod", { pipeline, from: [staging], when: delivery.approval() });
deploy(prod, "prod", "us-west-2");
```

{{% /choosable %}}

{{% choosable language python %}}

```python
def deploy(stage: delivery.Stage, name: str, region: str):
    app = delivery.Stacks(
        name,
        stage=stage,
        stacks={"app": delivery.StacksEntryArgs(stack=f"shop-app/{name}", source=repo, directory="app")},
    )
    delivery.Job(
        f"smoke-{name}",
        stage=stage,
        source=repo,
        directory="delivery",
        command="sh smoke.sh",
        environment={
            "ENDPOINT": app.outputs.apply(lambda o: str(o["app"]["endpoint"])),
            "EXPECTED_REGION": region,
        },
    )

dev = delivery.Stage("dev", pipeline=pipeline)
deploy(dev, "dev", "eu-central-1")
staging = delivery.Stage("staging", pipeline=pipeline, from_=[dev])
deploy(staging, "staging", "eu-west-1")
prod = delivery.Stage("prod", pipeline=pipeline, from_=[staging], when=delivery.RuleArgs(kind="approval"))
deploy(prod, "prod", "us-west-2")
```

{{% /choosable %}}

{{% choosable language go %}}

```go
func deploy(ctx *pulumi.Context, repo *delivery.GitHubSource, stage *delivery.Stage, name, region string) error {
	app, err := delivery.NewStacks(ctx, name, &delivery.StacksArgs{
		Stage: stage,
		Stacks: delivery.StacksEntryMap{
			"app": delivery.StacksEntryArgs{
				Stack:     pulumi.String("shop-app/" + name),
				Source:    repo,
				Directory: pulumi.String("app"),
			},
		},
	})
	if err != nil {
		return err
	}
	_, err = delivery.NewJob(ctx, "smoke-"+name, &delivery.JobArgs{
		Stage:     stage,
		Source:    repo,
		Directory: pulumi.String("delivery"),
		Command:   pulumi.String("sh smoke.sh"),
		Environment: pulumi.StringMap{
			"ENDPOINT": app.Outputs.ApplyT(func(o map[string]map[string]interface{}) string {
				return fmt.Sprint(o["app"]["endpoint"])
			}).(pulumi.StringOutput),
			"EXPECTED_REGION": pulumi.String(region),
		},
	})
	return err
}

// In pulumi.Run:
dev, err := delivery.NewStage(ctx, "dev", &delivery.StageArgs{Pipeline: pipeline})
if err != nil {
	return err
}
if err := deploy(ctx, repo, dev, "dev", "eu-central-1"); err != nil {
	return err
}
staging, err := delivery.NewStage(ctx, "staging", &delivery.StageArgs{
	Pipeline: pipeline,
	From:     delivery.StageArray{dev},
})
if err != nil {
	return err
}
if err := deploy(ctx, repo, staging, "staging", "eu-west-1"); err != nil {
	return err
}
prod, err := delivery.NewStage(ctx, "prod", &delivery.StageArgs{
	Pipeline: pipeline,
	From:     delivery.StageArray{staging},
	When:     delivery.RuleArgs{Kind: pulumi.String(delivery.RuleKindApproval)},
})
if err != nil {
	return err
}
return deploy(ctx, repo, prod, "prod", "us-west-2")
```

{{% /choosable %}}

{{% choosable language csharp %}}

```csharp
void Deploy(Stage stage, string name, string region)
{
    var app = new Stacks(name, new StacksArgs
    {
        Stage = stage,
        Stacks =
        {
            ["app"] = new StacksEntryArgs { Stack = $"shop-app/{name}", Source = repo, Directory = "app" },
        },
    });
    new Job($"smoke-{name}", new JobArgs
    {
        Stage = stage,
        Source = repo,
        Directory = "delivery",
        Command = "sh smoke.sh",
        Environment =
        {
            ["ENDPOINT"] = app.Outputs.Apply(o => o["app"]["endpoint"].ToString()!),
            ["EXPECTED_REGION"] = region,
        },
    });
}

var dev = new Stage("dev", new StageArgs { Pipeline = pipeline });
Deploy(dev, "dev", "eu-central-1");
var staging = new Stage("staging", new StageArgs { Pipeline = pipeline, From = { dev } });
Deploy(staging, "staging", "eu-west-1");
var prod = new Stage("prod", new StageArgs
{
    Pipeline = pipeline,
    From = { staging },
    When = new RuleArgs { Kind = "approval" },
});
Deploy(prod, "prod", "us-west-2");
```

{{% /choosable %}}

{{% choosable language java %}}

```java
static void deploy(GitHubSource repo, Stage stage, String name, String region) {
    var app = new Stacks(name, StacksArgs.builder()
        .stage(stage)
        .stacks(Map.of("app", StacksEntryArgs.builder()
            .stack("shop-app/" + name)
            .source(repo)
            .directory("app")
            .build()))
        .build());
    new Job("smoke-" + name, JobArgs.builder()
        .stage(stage)
        .source(repo)
        .directory("delivery")
        .command("sh smoke.sh")
        .environment(app.outputs().applyValue(o -> Map.of(
            "ENDPOINT", String.valueOf(o.get("app").get("endpoint")),
            "EXPECTED_REGION", region)))
        .build());
}

// In Pulumi.run:
var dev = new Stage("dev", StageArgs.builder().pipeline(pipeline).build());
deploy(repo, dev, "dev", "eu-central-1");
var staging = new Stage("staging", StageArgs.builder().pipeline(pipeline).from(dev).build());
deploy(repo, staging, "staging", "eu-west-1");
var prod = new Stage("prod", StageArgs.builder()
    .pipeline(pipeline)
    .from(staging)
    .when(RuleArgs.builder().kind("approval").build())
    .build());
deploy(repo, prod, "prod", "us-west-2");
```

{{% /choosable %}}

{{% choosable language hcl %}}

```hcl
locals {
  regions = {
    dev     = "eu-central-1"
    staging = "eu-west-1"
    prod    = "us-west-2"
  }
  stages = {
    dev     = delivery_stage.dev
    staging = delivery_stage.staging
    prod    = delivery_stage.prod
  }
}

resource "delivery_stage" "dev" {
  pipeline = delivery_pipeline.shop
}

resource "delivery_stage" "staging" {
  pipeline = delivery_pipeline.shop
  from     = [delivery_stage.dev]
}

resource "delivery_stage" "prod" {
  pipeline = delivery_pipeline.shop
  from     = [delivery_stage.staging]
  when     = { kind = "approval" }
}

resource "delivery_stacks" "app" {
  for_each = local.regions
  stage    = local.stages[each.key]
  stacks = {
    app = {
      stack     = "shop-app/${each.key}"
      source    = delivery_git_hub_source.repo
      directory = "app"
    }
  }
}

resource "delivery_job" "smoke" {
  for_each  = local.regions
  stage     = local.stages[each.key]
  source    = delivery_git_hub_source.repo
  directory = "delivery"
  command   = "sh smoke.sh"
  environment = {
    ENDPOINT        = tostring(delivery_stacks.app[each.key].outputs["app"]["endpoint"])
    EXPECTED_REGION = each.value
  }
}
```

{{% /choosable %}}

{{< /chooser >}}

Use this pattern when the environments differ only in a few values. Resource names must be unique, so build them from the environment name. HCL uses `for_each` over the environments instead of a function. YAML has no functions, so write out the members of each stage. The region comes from the config file of each target stack (`aws:region` in `Pulumi.<stack>.yaml`), not from the pipeline. The `region` argument only tells the smoke test which region to expect.

### Smoke test after each deploy

Put a `Job` in the same stage as the `Stacks` member. The job reads the outputs of that member. It does not read the outputs of an earlier stage. The example above passes the endpoint in `ENDPOINT`. This is the `smoke.sh` for it:

```sh
set -eu
for attempt in 1 2 3 4 5; do
  if curl -fsS "$ENDPOINT/health" > /dev/null; then
    echo "{\"checked\": \"$ENDPOINT\"}" > "$DELIVERY_OUTPUTS"
    exit 0
  fi
  sleep 10
done
echo "Smoke test failed for $ENDPOINT" >&2
exit 1
```

A job that exits with a non-zero code fails, and its stage fails. A stage that depends on it with `from` then does not start. Use `curl -fsS` so that an HTTP error status gives a non-zero exit code. Retry in the script, because a new deployment can need some seconds to answer. See [Retry a failed run](#retry-a-failed-run) to run the job again.

### Stacks that deploy together

Put the stacks in one `Stacks` group when they depend on each other and you want to update them in the same step.

{{< chooser language "typescript,python,go,csharp,java,yaml,hcl" >}}

{{% choosable language typescript %}}

```typescript
new delivery.Stacks("platform", {
    stage: dev,
    stacks: {
        network: { stack: "shop-network/dev", source: repo, directory: "network" },
        app: { stack: "shop-app/dev", source: repo, directory: "app" },
    },
});
```

{{% /choosable %}}

{{% choosable language python %}}

```python
delivery.Stacks(
    "platform",
    stage=dev,
    stacks={
        "network": delivery.StacksEntryArgs(stack="shop-network/dev", source=repo, directory="network"),
        "app": delivery.StacksEntryArgs(stack="shop-app/dev", source=repo, directory="app"),
    },
)
```

{{% /choosable %}}

{{% choosable language go %}}

```go
_, err = delivery.NewStacks(ctx, "platform", &delivery.StacksArgs{
	Stage: dev,
	Stacks: delivery.StacksEntryMap{
		"network": delivery.StacksEntryArgs{
			Stack: pulumi.String("shop-network/dev"), Source: repo, Directory: pulumi.String("network"),
		},
		"app": delivery.StacksEntryArgs{
			Stack: pulumi.String("shop-app/dev"), Source: repo, Directory: pulumi.String("app"),
		},
	},
})
```

{{% /choosable %}}

{{% choosable language csharp %}}

```csharp
new Stacks("platform", new StacksArgs
{
    Stage = dev,
    Stacks =
    {
        ["network"] = new StacksEntryArgs { Stack = "shop-network/dev", Source = repo, Directory = "network" },
        ["app"] = new StacksEntryArgs { Stack = "shop-app/dev", Source = repo, Directory = "app" },
    },
});
```

{{% /choosable %}}

{{% choosable language java %}}

```java
new Stacks("platform", StacksArgs.builder()
    .stage(dev)
    .stacks(Map.of(
        "network", StacksEntryArgs.builder().stack("shop-network/dev").source(repo).directory("network").build(),
        "app", StacksEntryArgs.builder().stack("shop-app/dev").source(repo).directory("app").build()))
    .build());
```

{{% /choosable %}}

{{% choosable language yaml %}}

```yaml
platform:
  type: delivery:Stacks
  properties:
    stage: ${dev}
    stacks:
      network:
        stack: shop-network/dev
        source: ${repo}
        directory: network
      app:
        stack: shop-app/dev
        source: ${repo}
        directory: app
```

{{% /choosable %}}

{{% choosable language hcl %}}

```hcl
resource "delivery_stacks" "platform" {
  stage = delivery_stage.dev
  stacks = {
    network = {
      stack     = "shop-network/dev"
      source    = delivery_git_hub_source.repo
      directory = "network"
    }
    app = {
      stack     = "shop-app/dev"
      source    = delivery_git_hub_source.repo
      directory = "app"
    }
  }
}
```

{{% /choosable %}}

{{< /chooser >}}

The program of the `app` stack reads the outputs of the `network` stack with a stack reference:

{{< chooser language "typescript,python,go,csharp,java,yaml,hcl" >}}

{{% choosable language typescript %}}

```typescript
const network = new pulumi.StackReference("acme/shop-network/dev");
const subnetId = network.getOutput("subnetId");
```

{{% /choosable %}}

{{% choosable language python %}}

```python
network = pulumi.StackReference("acme/shop-network/dev")
subnet_id = network.get_output("subnetId")
```

{{% /choosable %}}

{{% choosable language go %}}

```go
network, err := pulumi.NewStackReference(ctx, "acme/shop-network/dev", nil)
if err != nil {
	return err
}
subnetID := network.GetOutput(pulumi.String("subnetId"))
```

{{% /choosable %}}

{{% choosable language csharp %}}

```csharp
var network = new StackReference("acme/shop-network/dev");
var subnetId = network.GetOutput("subnetId");
```

{{% /choosable %}}

{{% choosable language java %}}

```java
var network = new StackReference("acme/shop-network/dev");
var subnetId = network.output("subnetId");
```

{{% /choosable %}}

{{% choosable language yaml %}}

```yaml
resources:
  network:
    type: pulumi:pulumi:StackReference
    properties:
      name: acme/shop-network/dev
variables:
  subnetId: ${network.outputs["subnetId"]}
```

{{% /choosable %}}

{{% choosable language hcl %}}

```hcl
resource "pulumi_stack_reference" "network" {
  name = "acme/shop-network/dev"
}

locals {
  subnet_id = pulumi_stack_reference.network.outputs["subnetId"]
}
```

{{% /choosable %}}

{{< /chooser >}}

The entries of a group run together, and they read the new outputs of each other. A group is one unit for dependencies and a retry, and each entry uses one concurrency slot. See [Limits](./#limits). Keep a group small. Put stacks that need no shared step in separate groups.

### Combined gates

Use `allOf()` when a stage needs more than one rule. The stage waits until all rules pass. In TypeScript, build the rule with `allOfOutput()` and the `Output` form of each rule, because `rules` does not accept the promise that a plain rule function returns. In the other languages, write the rule as a value with `kind` set to `all` and its `rules`.

{{< chooser language "typescript,python,go,csharp,java,yaml,hcl" >}}

{{% choosable language typescript %}}

```typescript
const prod = new delivery.Stage("prod", {
    pipeline,
    from: [staging],
    when: delivery.allOfOutput({
        rules: [
            delivery.approvalOutput({ approvers: ["your-colleague"] }),
            delivery.manualOutput({ name: "dashboards", description: "Check the dashboards first." }),
        ],
    }),
});
```

{{% /choosable %}}

{{% choosable language python %}}

```python
prod = delivery.Stage(
    "prod",
    pipeline=pipeline,
    from_=[staging],
    when=delivery.RuleArgs(kind="all", rules=[
        delivery.RuleArgs(kind="approval", approvers=["your-colleague"]),
        delivery.RuleArgs(kind="manual", name="dashboards", description="Check the dashboards first."),
    ]),
)
```

{{% /choosable %}}

{{% choosable language go %}}

```go
prod, err := delivery.NewStage(ctx, "prod", &delivery.StageArgs{
	Pipeline: pipeline,
	From:     delivery.StageArray{staging},
	When: delivery.RuleArgs{
		Kind: pulumi.String(delivery.RuleKindAll),
		Rules: delivery.RuleArray{
			delivery.RuleArgs{
				Kind:      pulumi.String(delivery.RuleKindApproval),
				Approvers: pulumi.StringArray{pulumi.String("your-colleague")},
			},
			delivery.RuleArgs{
				Kind:        pulumi.String(delivery.RuleKindManual),
				Name:        pulumi.String("dashboards"),
				Description: pulumi.String("Check the dashboards first."),
			},
		},
	},
})
```

{{% /choosable %}}

{{% choosable language csharp %}}

```csharp
var prod = new Stage("prod", new StageArgs
{
    Pipeline = pipeline,
    From = { staging },
    When = new RuleArgs
    {
        Kind = "all",
        Rules =
        {
            new RuleArgs { Kind = "approval", Approvers = { "your-colleague" } },
            new RuleArgs { Kind = "manual", Name = "dashboards", Description = "Check the dashboards first." },
        },
    },
});
```

{{% /choosable %}}

{{% choosable language java %}}

```java
var prod = new Stage("prod", StageArgs.builder()
    .pipeline(pipeline)
    .from(staging)
    .when(RuleArgs.builder()
        .kind("all")
        .rules(
            RuleArgs.builder().kind("approval").approvers("your-colleague").build(),
            RuleArgs.builder().kind("manual").name("dashboards").description("Check the dashboards first.").build())
        .build())
    .build());
```

{{% /choosable %}}

{{% choosable language yaml %}}

```yaml
prod:
  type: delivery:Stage
  properties:
    pipeline: ${shop}
    from:
      - ${staging}
    when:
      kind: all
      rules:
        - kind: approval
          approvers:
            - your-colleague
        - kind: manual
          name: dashboards
          description: Check the dashboards first.
```

{{% /choosable %}}

{{% choosable language hcl %}}

```hcl
resource "delivery_stage" "prod" {
  pipeline = delivery_pipeline.shop
  from     = [delivery_stage.staging]
  when = {
    kind = "all"
    rules = [
      {
        kind      = "approval"
        approvers = ["your-colleague"]
      },
      {
        kind        = "manual"
        name        = "dashboards"
        description = "Check the dashboards first."
      },
    ]
  }
}
```

{{% /choosable %}}

{{< /chooser >}}

Use `anyOf()` when one of the rules is enough. The `manual()` rule gives the person who continues the gate a description of what to check. See [Gates](#gates) for the other rules and for how to continue a manual gate.

### Upstream and downstream pipelines

The upstream pipeline publishes an `Artifact` in a stage. The downstream pipeline reads it with a `PipelineSource`.

In the upstream pipeline:

{{< chooser language "typescript,python,go,csharp,java,yaml,hcl" >}}

{{% choosable language typescript %}}

```typescript
new delivery.Artifact("clusterEndpoint", { stage: prod, value: cluster.endpoint });
```

{{% /choosable %}}

{{% choosable language python %}}

```python
delivery.Artifact("clusterEndpoint", stage=prod, value=cluster.endpoint)
```

{{% /choosable %}}

{{% choosable language go %}}

```go
_, err = delivery.NewArtifact(ctx, "clusterEndpoint", &delivery.ArtifactArgs{
	Stage: prod,
	Value: cluster.Endpoint,
})
```

{{% /choosable %}}

{{% choosable language csharp %}}

```csharp
new Artifact("clusterEndpoint", new ArtifactArgs
{
    Stage = prod,
    Value = cluster.Endpoint.Apply(endpoint => (object)endpoint),
});
```

{{% /choosable %}}

{{% choosable language java %}}

```java
new Artifact("clusterEndpoint", ArtifactArgs.builder()
    .stage(prod)
    .value(cluster.endpoint().applyValue(endpoint -> (Object) endpoint))
    .build());
```

{{% /choosable %}}

{{% choosable language yaml %}}

```yaml
clusterEndpoint:
  type: delivery:Artifact
  properties:
    stage: ${prod}
    value: ${cluster.endpoint}
```

{{% /choosable %}}

{{% choosable language hcl %}}

```hcl
resource "delivery_artifact" "clusterEndpoint" {
  stage = delivery_stage.prod
  value = local.cluster_endpoint
}
```

{{% /choosable %}}

{{< /chooser >}}

In the downstream pipeline:

{{< chooser language "typescript,python,go,csharp,java,yaml,hcl" >}}

{{% choosable language typescript %}}

```typescript
const platform = new delivery.PipelineSource("platform", {
    pipeline: "platform-delivery/main",
    stage: "prod",
    trigger: true,
});

new delivery.Stacks("app", {
    stage: dev,
    stacks: {
        app: {
            stack: "shop-app/dev",
            source: repo,
            directory: "app",
            config: { clusterEndpoint: platform.artifacts["clusterEndpoint"] },
        },
    },
});
```

{{% /choosable %}}

{{% choosable language python %}}

```python
platform = delivery.PipelineSource(
    "platform",
    pipeline="platform-delivery/main",
    stage="prod",
    trigger=True,
)

delivery.Stacks(
    "app",
    stage=dev,
    stacks={
        "app": delivery.StacksEntryArgs(
            stack="shop-app/dev",
            source=repo,
            directory="app",
            config={"clusterEndpoint": platform.artifacts["clusterEndpoint"]},
        ),
    },
)
```

{{% /choosable %}}

{{% choosable language go %}}

```go
platform, err := delivery.NewPipelineSource(ctx, "platform", &delivery.PipelineSourceArgs{
	Pipeline: pulumi.String("platform-delivery/main"),
	Stage:    pulumi.String("prod"),
	Trigger:  pulumi.Bool(true),
})
if err != nil {
	return err
}

_, err = delivery.NewStacks(ctx, "app", &delivery.StacksArgs{
	Stage: dev,
	Stacks: delivery.StacksEntryMap{
		"app": delivery.StacksEntryArgs{
			Stack:     pulumi.String("shop-app/dev"),
			Source:    repo,
			Directory: pulumi.String("app"),
			Config: pulumi.StringMap{
				"clusterEndpoint": platform.Artifacts.MapIndex(pulumi.String("clusterEndpoint")).
					ApplyT(func(v interface{}) string { return fmt.Sprint(v) }).(pulumi.StringOutput),
			},
		},
	},
})
```

{{% /choosable %}}

{{% choosable language csharp %}}

```csharp
var platform = new PipelineSource("platform", new PipelineSourceArgs
{
    Pipeline = "platform-delivery/main",
    Stage = "prod",
    Trigger = true,
});

new Stacks("app", new StacksArgs
{
    Stage = dev,
    Stacks =
    {
        ["app"] = new StacksEntryArgs
        {
            Stack = "shop-app/dev",
            Source = repo,
            Directory = "app",
            Config =
            {
                ["clusterEndpoint"] = platform.Artifacts.Apply(artifacts => artifacts["clusterEndpoint"].ToString()!),
            },
        },
    },
});
```

{{% /choosable %}}

{{% choosable language java %}}

```java
var platform = new PipelineSource("platform", PipelineSourceArgs.builder()
    .pipeline("platform-delivery/main")
    .stage("prod")
    .trigger(true)
    .build());

new Stacks("app", StacksArgs.builder()
    .stage(dev)
    .stacks(Map.of("app", StacksEntryArgs.builder()
        .stack("shop-app/dev")
        .source(repo)
        .directory("app")
        .config(platform.artifacts().applyValue(artifacts ->
            Map.of("clusterEndpoint", String.valueOf(artifacts.get("clusterEndpoint")))))
        .build()))
    .build());
```

{{% /choosable %}}

{{% choosable language yaml %}}

```yaml
platform:
  type: delivery:PipelineSource
  properties:
    pipeline: platform-delivery/main
    stage: prod
    trigger: true
app:
  type: delivery:Stacks
  properties:
    stage: ${dev}
    stacks:
      app:
        stack: shop-app/dev
        source: ${repo}
        directory: app
        config:
          clusterEndpoint: ${platform.artifacts["clusterEndpoint"]}
```

{{% /choosable %}}

{{% choosable language hcl %}}

```hcl
resource "delivery_pipeline_source" "platform" {
  pipeline = "platform-delivery/main"
  stage    = "prod"
  trigger  = true
}

resource "delivery_stacks" "app" {
  stage = delivery_stage.dev
  stacks = {
    app = {
      stack     = "shop-app/dev"
      source    = delivery_git_hub_source.repo
      directory = "app"
      config = {
        clusterEndpoint = tostring(delivery_pipeline_source.platform.artifacts["clusterEndpoint"])
      }
    }
  }
}
```

{{% /choosable %}}

{{< /chooser >}}

Both pipelines must be in the same organization. With `trigger: true`, each new release of the upstream stage starts a run of the downstream pipeline. The `artifacts` map is secret as a whole when one artifact is secret. A secret value in `config` is rejected, so pass such a value in `environment`.

### One repository, several pipelines

A monorepo can hold the programs of several pipelines. Give each pipeline its own program directory, its own pipeline stack and a source that triggers only on its own paths. Set `directory` in `delivery:source` of each pipeline stack to the directory of its program.

{{< chooser language "typescript,python,go,csharp,java,yaml,hcl" >}}

{{% choosable language typescript %}}

```typescript
// delivery/shop/index.ts
const repo = new delivery.GitHubSource("repo", {
    repository: "acme/monorepo",
    branch: "main",
    trigger: { paths: ["shop/**", "delivery/shop/**"] },
});
const pipeline = new delivery.Pipeline("shop");
```

{{% /choosable %}}

{{% choosable language python %}}

```python
# delivery/shop/__main__.py
repo = delivery.GitHubSource(
    "repo",
    repository="acme/monorepo",
    branch="main",
    trigger=delivery.SourceTriggerArgs(paths=["shop/**", "delivery/shop/**"]),
)
pipeline = delivery.Pipeline("shop")
```

{{% /choosable %}}

{{% choosable language go %}}

```go
// delivery/shop/main.go
repo, err := delivery.NewGitHubSource(ctx, "repo", &delivery.GitHubSourceArgs{
	Repository: pulumi.String("acme/monorepo"),
	Branch:     pulumi.String("main"),
	Trigger: delivery.SourceTriggerArgs{
		Paths: pulumi.StringArray{pulumi.String("shop/**"), pulumi.String("delivery/shop/**")},
	},
})
if err != nil {
	return err
}
pipeline, err := delivery.NewPipeline(ctx, "shop", nil)
```

{{% /choosable %}}

{{% choosable language csharp %}}

```csharp
// delivery/shop/Program.cs
var repo = new GitHubSource("repo", new GitHubSourceArgs
{
    Repository = "acme/monorepo",
    Branch = "main",
    Trigger = new SourceTriggerArgs { Paths = { "shop/**", "delivery/shop/**" } },
});
var pipeline = new Pipeline("shop");
```

{{% /choosable %}}

{{% choosable language java %}}

```java
// delivery/shop/src/main/java/myproject/App.java
var repo = new GitHubSource("repo", GitHubSourceArgs.builder()
    .repository("acme/monorepo")
    .branch("main")
    .trigger(SourceTriggerArgs.builder().paths("shop/**", "delivery/shop/**").build())
    .build());
var pipeline = new Pipeline("shop");
```

{{% /choosable %}}

{{% choosable language yaml %}}

```yaml
# delivery/shop/Pulumi.yaml
resources:
  repo:
    type: delivery:GitHubSource
    properties:
      repository: acme/monorepo
      branch: main
      trigger:
        paths:
          - shop/**
          - delivery/shop/**
  shop:
    type: delivery:Pipeline
```

{{% /choosable %}}

{{% choosable language hcl %}}

```hcl
# delivery/shop/main.tf
resource "delivery_git_hub_source" "repo" {
  repository = "acme/monorepo"
  branch     = "main"
  trigger = {
    paths = ["shop/**", "delivery/shop/**"]
  }
}

resource "delivery_pipeline" "shop" {
}
```

{{% /choosable %}}

{{< /chooser >}}

The pipeline in `delivery/search` is the same, with `search/**` and `delivery/search/**` as the paths. A push that changes only `search/` then starts only the `search` pipeline. Every pipeline needs its own pipeline stack, for example `acme/shop-delivery/main` and `acme/search-delivery/main`. Register each one with `pulumi delivery register` in its own directory.

## Recover a run

Delivery never retries a member by itself. A person retries a failed run or cancels an active run. Use the console, or these API routes:

```sh
curl -X POST -H "Authorization: token $PULUMI_ACCESS_TOKEN" \
  https://api.pulumi.com/api/preview/stacks/acme/shop-delivery/main/delivery/runs/<run number>/retry

curl -X POST -H "Authorization: token $PULUMI_ACCESS_TOKEN" \
  https://api.pulumi.com/api/preview/stacks/acme/shop-delivery/main/delivery/runs/<run number>/cancel
```

### Retry a failed run

First fix the cause of the failure, for example create a missing target stack. A retry runs only the failed members again. A `Stacks` group is one unit, so a retry runs all entries of a group again when one entry failed. Members that succeeded keep their results.

A retry uses the same commit, the same recorded values and the same release as the failed run. A change that you push later does not reach the retry. A fix outside the repository, for example a missing stack, does.

Only a failed run can be retried. Use rollback instead when a newer release was deployed to the stage of a failed member, a newer run waits for that stage, or the run stack no longer exists.

### Cancel an active run

You can cancel a run while a gate waits or while a member runs. The run shows "canceled" at once, but a running update can take some minutes to stop. Wait until the update ends before you start recovery on its stack. The stack of a canceled member can need `pulumi refresh`.

## Operate a stage

These actions create a new run for one stage. The new run uses the release, the recorded values and the outputs of an earlier run. It does not read the latest values. The actions skip the gate of the stage. Use the console, or the API under `preview/stacks/<org>/<project>/<stack>/delivery/stages/<stage>/`.

- Rollback deploys an earlier release that deployed to the stage before, and pauses the stage. Newer runs wait until you resume the stage.
- Redeploy deploys the current release of the stage again.
- Force-promote moves a release to a stage.
- Pause stops a stage from admitting new runs. A run that holds the stage keeps it. Resume lets the stage admit runs again.

## Writing pipelines

- Each member names `source`, `directory` and `stage`. A program has one `Pipeline`. Stage names are unique.
- `config` and `environment` values are plain strings. `config` cannot hold secrets. A secret in `environment` stays secret.
- Normal code decides which stages and members a run has. You can use `if`, loops and `.apply` on member outputs.
- A resource that is not a Delivery resource must use a member output to wait for a member. `dependsOn` orders only Delivery members.
- The provider rejects error hooks on members.
- A `PipelineSource` reads the release that a stage of another pipeline deployed. Read its artifacts from `artifacts`.
- `pulumi.getStack()` returns the name of the run stack. Do not derive resource names from it.

### Job outputs

A job writes its outputs as a JSON object, at most 1 MiB, to the file that `DELIVERY_OUTPUTS` names. Each key is one output. Write an output as `{"value": ..., "secret": true}` to mark it secret. An output is also secret when it contains the value of a secret environment variable of the job.

### Runner settings

A `Job` and each entry of a `Stacks` member accept two settings for the runner.

- `image` sets the container image the member runs in. The default is the Pulumi image. Use it to pin the Pulumi CLI or language versions, for example `pulumi/pulumi-nodejs:3.272.0`. The image needs `bash`, `curl`, `gzip` and the Pulumi CLI on `PATH`. For a private registry, set `image.credentials` with a `username` and a `password`. The password is a secret.
- `preRunCommands` is a list of bash commands. They run in the project directory after the dependencies are installed and before the Pulumi command or the command of the job. Each command runs as its own step, so environment changes do not carry over.

{{< chooser language "typescript,python,go,csharp,java,yaml,hcl" >}}

{{% choosable language typescript %}}

```typescript
new delivery.Job("smoke", {
    stage: prod,
    source: code,
    directory: "delivery",
    command: "./scripts/smoke.sh",
    image: { reference: "pulumi/pulumi-nodejs:3.272.0" },
    preRunCommands: ["npm run build"],
});
```

{{% /choosable %}}

{{% choosable language python %}}

```python
delivery.Job(
    "smoke",
    stage=prod,
    source=code,
    directory="delivery",
    command="./scripts/smoke.sh",
    image=delivery.ImageArgs(reference="pulumi/pulumi-nodejs:3.272.0"),
    pre_run_commands=["npm run build"],
)
```

{{% /choosable %}}

{{% choosable language go %}}

```go
_, err = delivery.NewJob(ctx, "smoke", &delivery.JobArgs{
	Stage:          prod,
	Source:         code,
	Directory:      pulumi.String("delivery"),
	Command:        pulumi.String("./scripts/smoke.sh"),
	Image:          delivery.ImageArgs{Reference: pulumi.String("pulumi/pulumi-nodejs:3.272.0")},
	PreRunCommands: pulumi.StringArray{pulumi.String("npm run build")},
})
```

{{% /choosable %}}

{{% choosable language csharp %}}

```csharp
new Job("smoke", new JobArgs
{
    Stage = prod,
    Source = code,
    Directory = "delivery",
    Command = "./scripts/smoke.sh",
    Image = new ImageArgs { Reference = "pulumi/pulumi-nodejs:3.272.0" },
    PreRunCommands = { "npm run build" },
});
```

{{% /choosable %}}

{{% choosable language java %}}

```java
new Job("smoke", JobArgs.builder()
    .stage(prod)
    .source(code)
    .directory("delivery")
    .command("./scripts/smoke.sh")
    .image(ImageArgs.builder().reference("pulumi/pulumi-nodejs:3.272.0").build())
    .preRunCommands("npm run build")
    .build());
```

{{% /choosable %}}

{{% choosable language yaml %}}

```yaml
smoke:
  type: delivery:Job
  properties:
    stage: ${prod}
    source: ${code}
    directory: delivery
    command: ./scripts/smoke.sh
    image:
      reference: pulumi/pulumi-nodejs:3.272.0
    preRunCommands:
      - npm run build
```

{{% /choosable %}}

{{% choosable language hcl %}}

```hcl
resource "delivery_job" "smoke" {
  stage            = delivery_stage.prod
  source           = delivery_git_hub_source.code
  directory        = "delivery"
  command          = "./scripts/smoke.sh"
  image            = { reference = "pulumi/pulumi-nodejs:3.272.0" }
  pre_run_commands = ["npm run build"]
}
```

{{% /choosable %}}

{{< /chooser >}}

A `Job` also accepts `runner`, like a `Stacks` entry. On a `Pipeline`, `runner` is the pool that runs the pipeline program.

### Environment variables

Jobs and the `pulumi up` of a `Stacks` member see the identity of the run as environment variables.

| Variable | Value |
| --- | --- |
| `DELIVERY_RUN` | The run number. |
| `DELIVERY_RELEASE` | The release number. |
| `DELIVERY_STAGE` | The stage. |
| `DELIVERY_COMMIT` | The commit of the source of the member. |
| `DELIVERY_PIPELINE` | The pipeline stack. |
| `DELIVERY_STACK` | The target stack of a member update. |

The names `PULUMI_ACCESS_TOKEN`, `PULUMI_BACKEND_URL` and all names that start with `DELIVERY_` are reserved. Do not set them. A member update and a job each get a short-lived Pulumi token in `PULUMI_ACCESS_TOKEN`. The token acts as the identity that the member runs as, with at most the permissions of that identity. It cannot take the pipeline actions that [Permissions](#permissions) lists. A job can use it to call the Pulumi CLI or the Pulumi Cloud API, for example `pulumi env version tag`, when that identity has the access the command needs.

The variables are not set in a manual `pulumi up`, so use a fallback, for example `process.env.DELIVERY_RUN ?? "manual"`. A tag or setting that uses them changes in every release.

### Gates

Gates are rules in `when`.

- `approval()` needs approvals and the Approvals feature.
- `manual()` waits until someone continues the gate. It works on every plan.
- `http()` calls a URL at an interval and waits until the response passes a check. See [HTTP gates](#http-gates).
- `allOf()` and `anyOf()` combine rules. You can nest them up to three levels.

`approval()` takes `approvers` (user names or team names) and `count`. Anyone eligible can approve, including the person who started the run or pushed the commit. If you name no approvers, anyone with the `pipeline:approve` permission on the pipeline stack can approve, which Stack Write and Stack Admin grant. Only someone the approval accepts can reject it. A name that matches no user or team keeps the gate waiting. An approval gate shows a preview of the stack updates. The preview can be partial, and "Not available" is not the same as "no changes".

`manual()` takes an optional `name` and `description`, as the other rules do. The default name is `manual`. Names are unique within a gate. The console shows the description to the person who continues the gate. Use `approval()` when named people must approve or you need several approvals. Otherwise use `manual()`.

#### HTTP gates

`http()` makes Pulumi Cloud call a URL on an interval. The gate passes when the `successExpression` is true. A request error or a check that does not pass never fails the run by itself. The gate keeps waiting until a check passes or the `timeout` ends the wait. **The `timeout` defaults to 24 hours**, so a gate that never passes fails its run after one day. Cancelling the run or a newer run that replaces it also ends the wait. Requests can repeat, so the endpoint must be safe to call more than once.

{{< chooser language "typescript,python,go,csharp,java,yaml,hcl" >}}

{{% choosable language typescript %}}

```typescript
const prod = new delivery.Stage("prod", {
    pipeline,
    from: [staging],
    when: delivery.http({
        url: "https://status.example.com/api/health",
        successExpression: 'status == 200 && body.status == "ok"',
    }),
});
```

{{% /choosable %}}

{{% choosable language python %}}

```python
prod = delivery.Stage(
    "prod",
    pipeline=pipeline,
    from_=[staging],
    when=delivery.RuleArgs(
        kind="http",
        url="https://status.example.com/api/health",
        success_expression='status == 200 && body.status == "ok"',
    ),
)
```

{{% /choosable %}}

{{% choosable language go %}}

```go
prod, err := delivery.NewStage(ctx, "prod", &delivery.StageArgs{
	Pipeline: pipeline,
	From:     delivery.StageArray{staging},
	When: delivery.RuleArgs{
		Kind:              pulumi.String(delivery.RuleKindHttp),
		Url:               pulumi.String("https://status.example.com/api/health"),
		SuccessExpression: pulumi.String(`status == 200 && body.status == "ok"`),
	},
})
```

{{% /choosable %}}

{{% choosable language csharp %}}

```csharp
var prod = new Stage("prod", new StageArgs
{
    Pipeline = pipeline,
    From = { staging },
    When = new RuleArgs
    {
        Kind = "http",
        Url = "https://status.example.com/api/health",
        SuccessExpression = "status == 200 && body.status == \"ok\"",
    },
});
```

{{% /choosable %}}

{{% choosable language java %}}

```java
var prod = new Stage("prod", StageArgs.builder()
    .pipeline(pipeline)
    .from(staging)
    .when(RuleArgs.builder()
        .kind("http")
        .url("https://status.example.com/api/health")
        .successExpression("status == 200 && body.status == \"ok\"")
        .build())
    .build());
```

{{% /choosable %}}

{{% choosable language yaml %}}

```yaml
prod:
  type: delivery:Stage
  properties:
    pipeline: ${shop}
    from:
      - ${staging}
    when:
      kind: http
      url: https://status.example.com/api/health
      successExpression: status == 200 && body.status == "ok"
```

{{% /choosable %}}

{{% choosable language hcl %}}

```hcl
resource "delivery_stage" "prod" {
  pipeline = delivery_pipeline.shop
  from     = [delivery_stage.staging]
  when = {
    kind               = "http"
    url                = "https://status.example.com/api/health"
    success_expression = "status == 200 && body.status == \"ok\""
  }
}
```

{{% /choosable %}}

{{< /chooser >}}

Use `httpOutput()` when a header or the body is a secret, for example `headers: { Authorization: config.requireSecret("token") }`. The whole rule is then a secret `Output`. Use it inside `allOfOutput()` or `anyOfOutput()` like the other rules.

| Input | Meaning |
|---|---|
| `url` | Required. It must use `https`, contain no credentials and be at most 2048 bytes. Pulumi Cloud calls public addresses only, and refuses private, loopback, link-local and cloud-metadata addresses. It does not follow redirects, so a 3xx response is the answer. |
| `method` | `GET` (default), `POST`, `PUT`, `PATCH` or `HEAD`. |
| `headers` | At most 50 headers and 8 KiB in total. Each name can appear once, and names compare without case. Pulumi Cloud sets some headers itself and refuses them: `Host`, `Content-Length`, `Connection`, `Keep-Alive`, `Proxy-Authenticate`, `Proxy-Authorization`, `TE`, `Trailer`, `Transfer-Encoding` and `Upgrade`. Values can be secrets. |
| `body` | At most 16 KiB. It can be a secret. |
| `interval` | Time between checks, a Go duration of whole seconds from `10s` to `1h`. The default is `30s`. Checks are at least one interval apart, and can come later when Pulumi Cloud is busy. |
| `requestTimeout` | Time allowed for one request, a Go duration of whole seconds from `1s` to `20s`, and at most `interval`. The default is `10s`. |
| `timeout` | How long the gate may wait in total, counted from when the gate opens for a run. A Go duration of whole seconds from `1m` to `168h` (7 days), and at least `interval`. The default is `24h`. When it passes without a check passing, the run fails with a message such as `The HTTP check "probe" did not pass within 24h.` |
| `successExpression` | Required. A [CEL](https://cel.dev) expression of at most 1024 bytes that returns a boolean. |

The expression can use these variables:

- `status` is the HTTP status code, an integer.
- `headers` maps the names of the response headers, in lower case, to their values. Several values of one header are joined with `, `.
- `body` is the parsed JSON when the response body is valid JSON, and the body as a string otherwise. A response body can be at most 64 KiB. A larger response is an error.

Supported:

- Field and index access: `body.status`, `body.items[0]`, `headers["content-type"]`.
- `has(body.field)`, and the macros `all` and `exists`.
- `&&`, `||`, `!`, the conditional `a ? b : c`, and comparisons.
- `in` with a list of constants: `status in [200, 204]`.
- `size()`, `contains()`, `startsWith()` and `endsWith()`.
- The conversions `int()`, `uint()`, `double()`, `bool()` and `string()`, and arithmetic on numbers.

Not supported:

- The macros `map`, `filter` and `exists_one`, and `matches` (regular expressions).
- Concatenation of strings or lists, timestamps and durations, and `dyn()`.
- A comparison of two response fields: one side must be a plain value. `body.status == "ok"` works, `body.a == body.b` does not.
- Arithmetic on values that are not numbers. Convert response fields first: `double(body.errors) / double(body.total) < 0.01`.
- Lists and maps that contain anything but constants.

A field that the response lacks makes the evaluation fail, and the gate keeps waiting. Guard optional fields with `has()`: `has(body.status) && body.status == "ok"`.

Numbers in a JSON body are read as floating point. Integers above 2^53 lose precision, so return such values as strings and compare them as strings.

More examples:

- `status in [200, 204]`
- `body.checks.all(c, c.status == "ok")`
- `!body.checks.exists(c, c.status != "ok")`
- `size(body.items) >= 3`
- `headers["content-type"].contains("json")`

The console shows the result of the last check on the gate: the status code, whether it passed, or an error such as a timeout or a refused address. It never shows the URL, the headers, the body or the expression. The `name` and `description` of a rule are visible in the console, and an http rule does not accept a secret there, so keep secrets out of them.

#### Continue a manual gate

Continue a manual gate in the console, or with a POST to the `continue` route:

```sh
curl -X POST -H "Authorization: token $PULUMI_ACCESS_TOKEN" -H "Content-Type: application/json" -d '{}' \
  https://api.pulumi.com/api/preview/stacks/acme/shop-delivery/main/delivery/runs/<run number>/gates/<gate id>/continue
```

The body is a JSON object. A request without a body gets a 400 response. A gate with several manual conditions needs the name of the condition: `-d '{"condition":"<manual name>"}'`. A gate with one manual condition takes an empty object. A 409 response that says the gate is not open means that someone already continued it.

A system can continue a gate by itself. Read the run with `GET .../delivery/runs/<run number>`. In `stages`, find the stage of the deployment. If `stages[].gate.status` is `open`, use `stages[].gate.id`. Continue that gate with `POST .../delivery/runs/<run number>/gates/<gate id>/continue`. An approval condition in `stages[].gate.conditions` has a `changeRequestId`. Approve it with `POST /api/change-requests/<org>/<change request id>/approve`, the header `Content-Type: application/json` and the body `{}`. Approving needs a user token (see [Permissions](#permissions)). Pass the run number to the system through a resource that the stack updates anyway. For an ECS blue/green deployment, put it in the `hookDetails` of the lifecycle hook:

{{< chooser language "typescript,python,go,csharp,java" >}}

{{% choosable language typescript %}}

```typescript
hookDetails: JSON.stringify({
    run: process.env.DELIVERY_RUN,
    release: process.env.DELIVERY_RELEASE,
    commit: process.env.DELIVERY_COMMIT,
}),
```

{{% /choosable %}}

{{% choosable language python %}}

```python
hook_details=json.dumps({
    "run": os.environ.get("DELIVERY_RUN"),
    "release": os.environ.get("DELIVERY_RELEASE"),
    "commit": os.environ.get("DELIVERY_COMMIT"),
}),
```

{{% /choosable %}}

{{% choosable language go %}}

```go
details, err := json.Marshal(map[string]string{
	"run":     os.Getenv("DELIVERY_RUN"),
	"release": os.Getenv("DELIVERY_RELEASE"),
	"commit":  os.Getenv("DELIVERY_COMMIT"),
})
if err != nil {
	return err
}

// In the lifecycle hook:
HookDetails: pulumi.String(string(details)),
```

{{% /choosable %}}

{{% choosable language csharp %}}

```csharp
HookDetails = JsonSerializer.Serialize(new Dictionary<string, string?>
{
    ["run"] = Environment.GetEnvironmentVariable("DELIVERY_RUN"),
    ["release"] = Environment.GetEnvironmentVariable("DELIVERY_RELEASE"),
    ["commit"] = Environment.GetEnvironmentVariable("DELIVERY_COMMIT"),
}),
```

{{% /choosable %}}

{{% choosable language java %}}

```java
// import static com.pulumi.codegen.internal.Serialization.*;
.hookDetails(serializeJson(jsonObject(
    jsonProperty("run", System.getenv("DELIVERY_RUN")),
    jsonProperty("release", System.getenv("DELIVERY_RELEASE")),
    jsonProperty("commit", System.getenv("DELIVERY_COMMIT")))))
```

{{% /choosable %}}

{{< /chooser >}}

Do not write the run number into the environment variables of a Lambda function. That changes the function in every run.

## Permissions

- A pipeline runs as a service principal. Without `servicePrincipal` on the `Pipeline`, Delivery generates one for the pipeline. When you register, Delivery gives the generated principal write access to the target stacks that you can grant access to, and warns about the others.
- To run as a service principal of your own, set `servicePrincipal: { userId }` on the `Pipeline` to its ID or login, and give that principal access to the target stacks yourself.
- To run as a team, set `servicePrincipal: { teamName }`. The pipeline then runs as the team, with the roles of the team, and the team needs access to the target stacks. Set `userId` or `teamName`, not both.
- Only a registration by a person (`pulumi delivery register`) can set or change the principal. A push that changes it fails to register, and the pipeline keeps its definition.
- A `Stage`, a `Job` and each entry of a `Stacks` resource can also set `servicePrincipal: { userId }` or `servicePrincipal: { teamName }`. A job or an entry runs as the identity it names, else as the identity of its stage, else as the identity of the pipeline.

{{< chooser language "typescript,python,go,csharp,java,yaml,hcl" >}}

{{% choosable language typescript %}}

```typescript
const prod = new delivery.Stage("prod", {
    pipeline,
    servicePrincipal: { teamName: "platform-prod" },
});

new delivery.Stacks("prod", {
    stage: prod,
    stacks: {
        api: { stack: "api/prod", source: repo, directory: "api" },
        billing: {
            stack: "billing/prod",
            source: repo,
            directory: "billing",
            servicePrincipal: { userId: "service-principal:0b6f1c2e-5d3a-4f7b-9c1d-2e8a7b6c5d4f" },
        },
    },
});

new delivery.Job("migrate", {
    stage: prod,
    source: repo,
    directory: "db",
    command: "sh migrate.sh",
    servicePrincipal: { userId: "service-principal:7a2d9e4b-1c6f-4e8a-b3d5-9f0c2a7e6b1d" },
});
```

{{% /choosable %}}

{{% choosable language python %}}

```python
prod = delivery.Stage(
    "prod",
    pipeline=pipeline,
    service_principal=delivery.PipelineServicePrincipalArgs(team_name="platform-prod"),
)

delivery.Stacks(
    "prod",
    stage=prod,
    stacks={
        "api": delivery.StacksEntryArgs(stack="api/prod", source=repo, directory="api"),
        "billing": delivery.StacksEntryArgs(
            stack="billing/prod",
            source=repo,
            directory="billing",
            service_principal=delivery.PipelineServicePrincipalArgs(
                user_id="service-principal:0b6f1c2e-5d3a-4f7b-9c1d-2e8a7b6c5d4f",
            ),
        ),
    },
)

delivery.Job(
    "migrate",
    stage=prod,
    source=repo,
    directory="db",
    command="sh migrate.sh",
    service_principal=delivery.PipelineServicePrincipalArgs(
        user_id="service-principal:7a2d9e4b-1c6f-4e8a-b3d5-9f0c2a7e6b1d",
    ),
)
```

{{% /choosable %}}

{{% choosable language go %}}

```go
prod, err := delivery.NewStage(ctx, "prod", &delivery.StageArgs{
	Pipeline:         pipeline,
	ServicePrincipal: delivery.PipelineServicePrincipalArgs{TeamName: pulumi.String("platform-prod")},
})
if err != nil {
	return err
}

_, err = delivery.NewStacks(ctx, "prod", &delivery.StacksArgs{
	Stage: prod,
	Stacks: delivery.StacksEntryMap{
		"api": delivery.StacksEntryArgs{
			Stack: pulumi.String("api/prod"), Source: repo, Directory: pulumi.String("api"),
		},
		"billing": delivery.StacksEntryArgs{
			Stack:     pulumi.String("billing/prod"),
			Source:    repo,
			Directory: pulumi.String("billing"),
			ServicePrincipal: delivery.PipelineServicePrincipalArgs{
				UserId: pulumi.String("service-principal:0b6f1c2e-5d3a-4f7b-9c1d-2e8a7b6c5d4f"),
			},
		},
	},
})
if err != nil {
	return err
}

_, err = delivery.NewJob(ctx, "migrate", &delivery.JobArgs{
	Stage:     prod,
	Source:    repo,
	Directory: pulumi.String("db"),
	Command:   pulumi.String("sh migrate.sh"),
	ServicePrincipal: delivery.PipelineServicePrincipalArgs{
		UserId: pulumi.String("service-principal:7a2d9e4b-1c6f-4e8a-b3d5-9f0c2a7e6b1d"),
	},
})
```

{{% /choosable %}}

{{% choosable language csharp %}}

```csharp
var prod = new Stage("prod", new StageArgs
{
    Pipeline = pipeline,
    ServicePrincipal = new PipelineServicePrincipalArgs { TeamName = "platform-prod" },
});

new Stacks("prod", new StacksArgs
{
    Stage = prod,
    Stacks =
    {
        ["api"] = new StacksEntryArgs { Stack = "api/prod", Source = repo, Directory = "api" },
        ["billing"] = new StacksEntryArgs
        {
            Stack = "billing/prod",
            Source = repo,
            Directory = "billing",
            ServicePrincipal = new PipelineServicePrincipalArgs
            {
                UserId = "service-principal:0b6f1c2e-5d3a-4f7b-9c1d-2e8a7b6c5d4f",
            },
        },
    },
});

new Job("migrate", new JobArgs
{
    Stage = prod,
    Source = repo,
    Directory = "db",
    Command = "sh migrate.sh",
    ServicePrincipal = new PipelineServicePrincipalArgs
    {
        UserId = "service-principal:7a2d9e4b-1c6f-4e8a-b3d5-9f0c2a7e6b1d",
    },
});
```

{{% /choosable %}}

{{% choosable language java %}}

```java
var prod = new Stage("prod", StageArgs.builder()
    .pipeline(pipeline)
    .servicePrincipal(PipelineServicePrincipalArgs.builder().teamName("platform-prod").build())
    .build());

new Stacks("prod", StacksArgs.builder()
    .stage(prod)
    .stacks(Map.of(
        "api", StacksEntryArgs.builder().stack("api/prod").source(repo).directory("api").build(),
        "billing", StacksEntryArgs.builder()
            .stack("billing/prod")
            .source(repo)
            .directory("billing")
            .servicePrincipal(PipelineServicePrincipalArgs.builder()
                .userId("service-principal:0b6f1c2e-5d3a-4f7b-9c1d-2e8a7b6c5d4f")
                .build())
            .build()))
    .build());

new Job("migrate", JobArgs.builder()
    .stage(prod)
    .source(repo)
    .directory("db")
    .command("sh migrate.sh")
    .servicePrincipal(PipelineServicePrincipalArgs.builder()
        .userId("service-principal:7a2d9e4b-1c6f-4e8a-b3d5-9f0c2a7e6b1d")
        .build())
    .build());
```

{{% /choosable %}}

{{% choosable language yaml %}}

```yaml
prod:
  type: delivery:Stage
  properties:
    pipeline: ${shop}
    servicePrincipal:
      teamName: platform-prod
prodStacks:
  type: delivery:Stacks
  properties:
    stage: ${prod}
    stacks:
      api:
        stack: api/prod
        source: ${repo}
        directory: api
      billing:
        stack: billing/prod
        source: ${repo}
        directory: billing
        servicePrincipal:
          userId: service-principal:0b6f1c2e-5d3a-4f7b-9c1d-2e8a7b6c5d4f
migrate:
  type: delivery:Job
  properties:
    stage: ${prod}
    source: ${repo}
    directory: db
    command: sh migrate.sh
    servicePrincipal:
      userId: service-principal:7a2d9e4b-1c6f-4e8a-b3d5-9f0c2a7e6b1d
```

{{% /choosable %}}

{{% choosable language hcl %}}

```hcl
resource "delivery_stage" "prod" {
  pipeline          = delivery_pipeline.shop
  service_principal = { team_name = "platform-prod" }
}

resource "delivery_stacks" "prod" {
  stage = delivery_stage.prod
  stacks = {
    api = {
      stack     = "api/prod"
      source    = delivery_git_hub_source.repo
      directory = "api"
    }
    billing = {
      stack             = "billing/prod"
      source            = delivery_git_hub_source.repo
      directory         = "billing"
      service_principal = { user_id = "service-principal:0b6f1c2e-5d3a-4f7b-9c1d-2e8a7b6c5d4f" }
    }
  }
}

resource "delivery_job" "migrate" {
  stage             = delivery_stage.prod
  source            = delivery_git_hub_source.repo
  directory         = "db"
  command           = "sh migrate.sh"
  service_principal = { user_id = "service-principal:7a2d9e4b-1c6f-4e8a-b3d5-9f0c2a7e6b1d" }
}
```

{{% /choosable %}}

{{< /chooser >}}

The `api` stack runs as the `platform-prod` team, from its stage. The `billing` stack and the `migrate` job run as service principals of their own.

- A registration by a person adds each identity that a stage, a job or an entry names to the identities of the pipeline. It needs `stack_access:update` on the pipeline stack, and the person must hold every permission that the identity holds. A user-defined service principal gets write access to the pipeline stack only, so give it access to its target stacks yourself.
- A push can move a stage, a job or an entry to any identity that is already on that list. A push that names any other identity fails to register, and the pipeline keeps its definition.
- On the Free edition, a pipeline runs as the admin of the organization, and a registration that sets `servicePrincipal` on a stage, a job or an entry fails. Teams need a plan that has teams.
- Write access to the branch of the pipeline program gives deploy access to every stack that the principal of the pipeline can reach. Protect that branch.
- The principal of the pipeline needs read access to the upstream pipeline stack of a `PipelineSource`, and to the ESC environments that the pipeline stack and the target stacks import. Your own access is not enough.
- Each action on a pipeline needs its own permission on the pipeline stack. No permission implies another, and `stack:write` grants none of them.

  | Action | Permission |
  |---|---|
  | Start a run | `pipeline:dispatch` |
  | Cancel a run | `pipeline:cancel` |
  | Retry a run | `pipeline:retry` |
  | Redeploy a stage | `pipeline:redeploy` |
  | Roll back a stage | `pipeline:rollback` |
  | Force-promote a release to a stage | `pipeline:force_promote` |
  | Continue a manual gate | `pipeline:approve` |
  | Pause or resume a stage | `pipeline:pause` |

  Stack Write and Stack Admin grant all eight, and an organization admin holds Stack Admin on every stack. Stack Read grants none. A custom role gets these permissions only when you add them to it.
- Any token whose role grants the permission can take the action, including organization and team tokens. The token that a member update or a job gets cannot cancel, retry, pause, resume, roll back, redeploy, force-promote or continue a gate.
- Changing the pipeline, including adding or removing a gate, needs `stack:write` on the pipeline stack or push access to the branch of the pipeline program. A gate is only as strong as those grants.
- Approving needs a user token and read access to the pipeline stack. Organization and team tokens cannot approve. An approval that names approvers accepts those users and teams. An approval that names nobody accepts anyone with `pipeline:approve` on the pipeline stack.
- Rejecting an approval, which closes its change request and fails the run, needs the same eligibility as approving it. Anyone else gets a 403 error, and the gate keeps waiting.
- An approval preview runs with the same credential as an update. Only people with write access to the repository can add code that runs in a preview.

## Limits

| Limit | Value |
|---|---|
| Members in a pipeline | 1,000 (each entry of a `Stacks` group counts as one) |
| Stages in a pipeline | 1,000 |
| Sources in a pipeline | 100 |
| Config of a member or a `Stacks` entry | 100 keys and 64 KiB |
| Passes in a run | 5,000, then the run fails |
| Time limit of a pass | 1 hour |
| Time limit of a member | 2 hours. Set `timeout` on a `Job` or a `Stacks` entry, as a Go duration such as `30m`, from 5m to 24h. |
| Job outputs | 1 MiB |
| Run stacks | Deleted 90 days after the run ends |

A pass is one execution of the pipeline program on the run stack. A failed pass starts again up to 3 times in a row. A pass that makes progress resets the count.

Each entry of a `Stacks` group uses one concurrency slot of your organization. A group with more entries than the concurrency limit of your organization can block itself, and registration records a warning for it.

## Known limitations

- `CustomVCSSource` and forges without webhooks are not available.
- No Windows runners.
- The config of the pipeline stack comes from its config file in the repository. Commit it. Only the default Pulumi Cloud secrets provider is tested.
- Delivery does not detect a cycle between stages. Such a run waits until you cancel it.
- The `artifacts` map of a `PipelineSource` is secret as a whole when one artifact is secret.
- You cannot delete a pipeline stack while runs are in progress. Deleting a pipeline stack stops the pipeline and deletes its run stacks. After you restore the stack, run `pulumi delivery register` on it to register the pipeline again.
- You cannot move a pipeline stack to another organization. You cannot rename or move a run stack.
