# BUILD-AND-DEPLOY.md — pulumi/registry

This document describes the build, test, and deployment system for the `pulumi/registry` repository.

---

## Table of Contents

1. [Overview](#overview)
2. [Architecture Overview](#architecture-overview)
3. [Local Development](#local-development)
4. [Build System](#build-system)
   - [4.1 Makefile Targets](#41-makefile-targets)
   - [4.2 Hugo Build](#42-hugo-build)
   - [4.3 resourcedocsgen Tool](#43-resourcedocsgen-tool)
   - [4.4 CI Build Script](#44-ci-build-script-scriptscibuildsh)
     - [4.4.1 Package page HTML allowlist](#441-package-page-html-allowlist)
   - [4.5 Versioned Documentation](#45-versioned-documentation)
   - [4.7 Build Caching](#47-build-caching)
5. [GitHub Actions Workflows](#github-actions-workflows)
   - [5.1 pull-request.yml — PR Validation + Preview Deploy](#51-pull-requestyml--pr-validation--preview-deploy)
   - [5.2 push.yml — Production Build + Deploy](#52-pushyml--production-build--deploy)
   - [5.3 Other Workflows](#53-other-workflows)
6. [Deployment Infrastructure](#deployment-infrastructure)
   - [6.1 Pulumi IaC](#61-pulumi-iac)
   - [6.2 AWS Resources](#62-aws-resources)
   - [6.3 S3 Preview Bucket Lifecycle](#63-s3-preview-bucket-lifecycle)
   - [6.4 The Pinned Preview Comment](#64-the-pinned-preview-comment)
   - [6.5 Custom Redirects](#65-custom-redirects)
7. [Registry Publication](#registry-publication)
8. [Testing Strategy](#testing-strategy)
   - [8.1 Go Unit Tests](#81-go-unit-tests)
   - [8.2 Go Linting](#82-go-linting)
   - [8.3 Markdown Linting](#83-markdown-linting)
   - [8.4 Script Linting](#84-script-linting)
   - [8.5 Dark Logo Variants](#85-dark-logo-variants)
   - [8.6 Provider API Docs Tests](#86-provider-api-docs-tests)
   - [8.7 Browser Tests (Cypress)](#87-browser-tests-cypress)
     - [8.7.1 API Docs Crawl (mocha)](#871-api-docs-crawl-mocha)
   - [8.8 Link Checking](#88-link-checking)
9. [Environment & Secret Management](#environment--secret-management)
   - [9.1 Pulumi ESC](#91-pulumi-esc)
   - [9.2 Environment Variables Reference](#92-environment-variables-reference)
   - [9.3 Tool Version Matrix](#93-tool-version-matrix)
10. [Scheduled & Maintenance Tasks](#scheduled--maintenance-tasks)
11. [Troubleshooting](#troubleshooting)
12. [Pulumi Cloud Service Integration](#pulumi-cloud-service-integration)
   - [12.1 Two Parallel Systems](#121-two-parallel-systems)
   - [12.2 How the Publishers Bridge Them](#122-how-the-publishers-bridge-them)
   - [12.3 Pulumi Cloud Roles Summary](#123-pulumi-cloud-roles-summary)

---

## Overview

### Quick Reference: Common Commands

| Task | Command |
|---|---|
| Install all dependencies | `make ensure` |
| Build theme assets (CSS/JS) | `make build-assets` |
| Local development server | `make serve` |
| Full local dev (Hugo + asset watch) | `make serve-all` |
| Generate API docs for one provider | `make api-docs/<package>` |
| Run Go, infrastructure, preview-comment, publish-agent-branch, preview site archive, and theme unit tests (needs `make ensure` first) | `make test` |
| Run all linters | `make lint` |
| Run Markdown linter | `make lint-markdown` |
| Run Go linter | `make lint-go` |
| Run provider API docs tests | `make test_provider_api_docs` |
| Run browser tests | `make run-browser-tests` |
| Check links | `make check_links` |
| Full CI site build (production) | `make ci-build-site` |
| CI pull request preview, build half (no credentials) | `make ci-pull-request-build` |
| CI pull request preview, deploy half | `make ci-pull-request` |
| Bucket cleanup | `make ci_bucket_cleanup` |
| Clean build artifacts | `make clean` |

### Key Concepts

- **Hugo**: Static site generator that produces the final HTML from templates and content files.
- **Pulumi ESC (Environments, Secrets, and Configuration)**: Used for OIDC-based secret exchange; no long-lived secrets are stored directly in GitHub.
- **resourcedocsgen**: A Go tool (in `tools/resourcedocsgen/`) that generates provider API documentation from Pulumi provider schemas.
- **S3 origin bucket model**: Each build produces its own uniquely-named S3 bucket. A Pulumi IaC program reads a metadata file to determine which bucket to point CloudFront at. This means each PR commit gets its own preview URL, and production deploys atomically swap the CloudFront origin.

### Prerequisites

The canonical tool versions are tracked in `mise.toml`:

| Tool | Version |
|---|---|
| Go | 1.26.10 |
| Node.js | 26.15.0 |
| Yarn | 1.22.22 |
| Hugo | 0.169 (extended) |
| golangci-lint | 2.10.1 |
| yq | latest |

Go and Node.js are pinned to exact patch releases, in `mise.toml` and in every `setup-go` / `setup-node` step, since the eMudhra CA incident (#13055). Renovate opens a PR for each new Go or Node.js release, after its 3-day release-age delay, and merges it once CI passes, so security releases arrive without anyone bumping a pin by hand. The Go PR moves `mise.toml` and the `go` line in `tools/resourcedocsgen/go.mod` together, since `setup-go` reads that line; the Node.js PR moves `mise.toml` and every `node-version` input. The `registry-mirror-*` binary caches in `test-ci-scripts.yml` and the preview build are keyed on the resolved Go version, so they rebuild with it.

Dependency updates come from Renovate only. Its configuration is `renovate.json5` at the repo root, which extends Pulumi's shared preset and adds this repo's rules on top. First-party Pulumi packages and security fixes open PRs and automerge on their own. Go, Node.js and golangci-lint open grouped PRs and automerge once CI passes, majors included. GitHub Actions and Hugo open grouped PRs without approval but are merged by a reviewer: Hugo is still 0.x and can change rendered output with only build warnings, so check the preview first. A weekly lockfile-maintenance PR also opens without approval and is merged by a reviewer: it refreshes every `yarn.lock` within the existing version ranges, which is how fixes for indirect npm dependencies arrive, since Renovate can't target those individually in Yarn 1 lockfiles. Every other update waits on the Dependency Dashboard ([#7525](https://github.com/pulumi/registry/issues/7525)) until someone approves it. Third-party actions are pinned to a commit SHA with the release in a trailing comment (`@<sha> # v7.0.1`), and Docker actions as `docker://<image>:<tag>@sha256:<digest>`; Renovate reads both forms and bumps the pins. Dependabot is only an alert feed, which Renovate reads: don't add a `.github/dependabot.yml` or turn on Dependabot security updates, since both open PRs that duplicate Renovate's and skip its approval and release-age rules.

Install and manage all tools via [mise](https://mise.jdx.dev/):

```bash
mise trust && mise install
```

---

## Architecture Overview

```
                   ┌─────────────────────────────────────┐
                   │        pulumi/registry repo          │
                   │                                      │
                   │  themes/default/data/registry/       │
                   │    packages/*.yaml  ─────────────┐   │
                   │                                  ▼   │
                   │  tools/resourcedocsgen/ ──► generates API docs
                   │                                  │   │
                   │  themes/default/content/         │   │
                   │    registry/packages/ ◄──────────┤   │
                   │                                  │   │
                   │  llm-docs-out/registry/packages/ │   │
                   │    (LLM-friendly JSON) ◄─────────┘   │
                   │                                      │
                   │  Hugo build ◄── (reads content/)     │
                   │       │                              │
                   │       ▼                              │
                   │  public/  (built site)               │
                   └─────────────────────────────────────┘
                              │
                              │  scripts/ci/sync.sh
                              ▼
              ┌─────────────────────────────┐
              │  AWS S3 Origin Bucket        │
              │  registry-{env}-origin-      │
              │  {build-id}                  │
              └──────────────┬──────────────┘
                             │
                             │  Pulumi IaC (infrastructure/)
                             │  reads origin-bucket-metadata.json
                             ▼
              ┌─────────────────────────────┐
              │  AWS CloudFront Distribution │
              │  (per environment)           │
              └──────────────┬──────────────┘
                             │
                             ▼
                   pulumi.com/registry
```

### Two Environments

| Environment | AWS Account ID | Pulumi Stack | Purpose |
|---|---|---|---|
| testing | 571684982431 | `pulumi/registry/testing` | PR previews and test deployments |
| production | 388588623842 | `pulumi/registry/production` | Live site at pulumi.com/registry |

### Component Roles

| Component | Role |
|---|---|
| Hugo 0.169 (extended) | Static site generation from templates and content |
| resourcedocsgen | Generates provider API reference docs from Pulumi schemas |
| Pulumi IaC | Manages AWS resources; reads metadata file to update CloudFront origin |
| Algolia | Search index; production deploys build `search-index.json` with `scripts/search/main.js` and upload it to the origin bucket (`scripts/generate-search-index.sh`, then `scripts/ci/upload-search-index.sh`) for the search index update job to load |
| AWS S3 | Hosts built site content as a static website origin |
| AWS CloudFront | CDN serving the site; origin pointed at S3 bucket by Pulumi IaC |
| AWS SSM Parameter Store | Maps commit SHAs to their corresponding S3 origin buckets |

### Multi-Repo Touchpoints

- **`pulumi/pulumi-*` provider repos**: Trigger `publish-provider-update.yml` via a `resource-provider` `repository_dispatch` when a new provider version is released. Most get that step from `pulumi/ci-mgmt` templates.
- **`pulumi/terraform-to-pulumi-registry-pipeline`** (internal): Watches dynamically bridged Terraform providers, stores their generated schemas in S3, and triggers `publish-provider-update.yml` via a `push-provider-update` `repository_dispatch`.
- **Partner and community package repos**: Listed in `community-packages/package-list.json`. `generate-package-metadata.yml` reads their latest GitHub release, schema, and `docs/`.
- **`pulumi/ci-mgmt`**: Provider CI templates that send the `resource-provider` dispatch, and the source of `provider-ci/providers.json`, which `scripts/generate-versioned-docs.sh` reads.
- **`pulumi/registry-mirror-tools`**: Tools used by `scripts/generate-versioned-docs.sh` and `scripts/ci/publish_to_registry.py`.

See [docs/architecture.md](./docs/architecture.md) for how these fit together.

---

## Local Development

### Tool Installation

```bash
# Trust mise config and install all declared tools
mise trust && mise install
```

### First-Time Setup

```bash
# 1. Install Node.js dependencies (yarn packages, etc.)
make ensure

# 2. Build theme CSS and JavaScript assets
make build-assets

# 3. Start local dev server
make serve
```

`make serve` runs:

```
hugo serve --buildDrafts --buildFuture --ignoreVendorPaths="github.com/pulumi/registry/**/*"
```

`REF_NOT_FOUND` Hugo warnings are suppressed automatically.

### Hot-Reload Development

To watch both Hugo content changes and theme asset changes simultaneously:

```bash
make serve-all
```

This uses `concurrently` to run the Hugo server and the Yarn asset watcher (`yarn --cwd ./themes/default/theme run start`) in parallel. If either process exits, both are killed.

To watch only theme assets (without serving Hugo):

```bash
make serve-assets
```

### Generating API Docs for One Package

```bash
make api-docs/<package>
```

For example, to generate docs for the `aws` provider:

```bash
make api-docs/aws
```

This runs `bin/resourcedocsgen docs registry` for the named package, reading its YAML from `themes/default/data/registry/packages/aws.yaml` and writing generated content to `content/registry/packages/aws/` (at the repository root — note this differs from the path used by `scripts/ci/build.sh` in CI, which writes to `themes/default/content/registry/packages/`).

The Makefile uses `.SECONDEXPANSION` and a `.make/` sentinel directory so that `make api-docs/aws` is a no-op if neither the YAML file nor the existing content has changed since the last run.

### Building a Single Provider Locally vs. Full Build

For a single provider:

```bash
make api-docs/<package>
```

For a full local build (all providers, all content):

```bash
make build
```

`make build` runs `make build-assets`, then `scripts/apply-fixes.js`, then Hugo.

> **Memory note**: A full build requires significant RAM. The CI build sets
> `NODE_OPTIONS=--max_old_space_size=8192` to give Node 8 GB of heap. For full
> local builds, consider setting this in your shell:
>
> ```bash
> export NODE_OPTIONS="--max_old_space_size=8192"
> ```
>
> 32 GB+ of RAM is recommended for a complete build.

---

## Build System

### 4.1 Makefile Targets

All targets are defined in the repository root `Makefile`.

| Target | Command / Description |
|---|---|
| `clean` | Runs `scripts/clean.sh` |
| `ensure` | Runs `scripts/ensure.sh` — installs Node/Go/Hugo deps |
| `build` | `build-assets` → `apply-fixes.js` → `hugo` |
| `build-assets` | `ensure` → `yarn --cwd ./themes/default/theme run build` |
| `serve` | `hugo serve --buildDrafts --buildFuture` (suppress REF_NOT_FOUND) |
| `serve-assets` | `yarn --cwd ./themes/default/theme run start` (asset watch) |
| `serve-all` | Concurrent Hugo serve + asset watch |
| `api-docs/<pkg>` | Build API docs for a single package via `resourcedocsgen` |
| `bin/resourcedocsgen` | Compile resourcedocsgen from `tools/resourcedocsgen/` |
| `lint` | `lint-go` + `lint-markdown` + `yarn run lint` |
| `lint-go` | `lint-resourcedocsgen` |
| `lint-resourcedocsgen` | `golangci-lint run` in `tools/resourcedocsgen/` |
| `lint-markdown` | `scripts/lint/lint-markdown.js` |
| `test` | `go test ./...` in `tools/resourcedocsgen/` |
| `test_provider_api_docs` | `ensure` + `build-assets` + `bin/resourcedocsgen` → `scripts/ci/run-provider-tests.sh` |
| `run-browser-tests` | `ensure` → `scripts/run-api-docs-tests.sh` |
| `check_links` | `ensure` → `yarn run check-links` |
| `ci-pull-request-build` | `ensure` → `scripts/ci/pull-request-build.sh` (validate packages, `build.sh preview`) |
| `ci-pull-request` | `scripts/ci/pull-request.sh` (`sync.sh preview` on an already-built `public/`) |
| `ci-pull-request-closed` | `scripts/ci/pull-request-closed.sh` |
| `ci-scheduled` | `scripts/ci/scheduled.sh` |
| `ci-build-site` | `ensure` → `scripts/ci/build-site.sh` |
| `ci_bucket_cleanup` | `scripts/ci/bucket-cleanup.sh` |

### 4.2 Hugo Build

Hugo reads from the following key locations:

| Path | Role |
|---|---|
| `config/` | Hugo configuration (base URL, params, etc.) |
| `themes/default/` | The default Hugo theme |
| `themes/default/content/` | Content files (Markdown) |
| `themes/default/data/` | Data files (YAML) |
| `themes/default/static/` | Static assets |
| `public/` | Hugo output directory |

**Build order for a full CI build:**

1. `make build-assets` — compiles theme JS and CSS via `yarn --cwd ./themes/default/theme run build`
2. `resourcedocsgen docs registry` — generates provider API docs into `themes/default/content/registry/packages/`
3. `node scripts/apply-fixes.js` — post-processes Hugo content (see script for details)
4. `hugo --minify --buildFuture --templateMetrics -e <environment>` — generates `public/`
5. `yarn run minify-css` (i.e., `node scripts/minify-css.js`) — purges and minifies CSS in `public/`

The Hugo base URL differs between build modes:

- **preview**: `http://<origin-bucket-prefix>-<build-id>.s3-website.us-west-2.amazonaws.com`
- **update** (production): uses production base URL; Hugo env is set to `production`

### 4.3 resourcedocsgen Tool

**Location**: `tools/resourcedocsgen/`

**Building**:

```bash
# Via Makefile (recommended — uses helpmakego for dependency tracking)
make bin/resourcedocsgen

# Manual
go build -C tools/resourcedocsgen -o ../../bin ./...
```

The compiled binary is placed at `bin/resourcedocsgen`.

**Subcommands**:

| Subcommand | Purpose |
|---|---|
| `docs registry` | Generate API docs for all (or one) provider packages |
| `pkgversion` | Check the latest published version of a community provider on GitHub |
| `metadata from-github` | Generate package YAML metadata from a GitHub-hosted provider repo |
| `metadata from-urls` | Generate package YAML metadata from explicit schema/index URLs |

**Key flags for `docs registry`**:

```bash
bin/resourcedocsgen docs registry \
    --baseDocsOutDir themes/default/content/registry/packages \
    --basePackageTreeJSONOutDir themes/default/static/registry/packages/navs \
    --baseSchemasOutDir themes/default/static/registry/packages \
    --baseLLMDocsOutDir ./llm-docs-out/registry/packages \
    [<package-name>]
```

> **Note**: The paths above reflect `scripts/ci/build.sh` (CI runs). The Makefile's
> `make api-docs/<pkg>` target uses `./content/registry/packages` (repo root, without the
> `themes/default/` prefix) for `--baseDocsOutDir`, and similarly for the other `--base*` flags.

When `<package-name>` is omitted, all packages listed in `themes/default/data/registry/packages/` are processed.

**Input**: YAML files at `themes/default/data/registry/packages/*.yaml` — each file describes one provider (name, version, repo URL, schema file path, publisher, etc.)

**Output**:

- Generated docs at `themes/default/content/registry/packages/<pkg>/api-docs/`
- Package navigation JSON at `themes/default/static/registry/packages/navs/<pkg>.json`
- Schema JSON at `themes/default/static/registry/packages/<pkg>.json`
- LLM docs JSON at `llm-docs-out/registry/packages/<pkg>/api-docs/llm-docs.json` (only when `--baseLLMDocsOutDir` is set)

The format of `llm-docs.json` is specified in `docs/llm-markdown-spec.md`.

### 4.4 CI Build Script (`scripts/ci/build.sh`)

This is the master build script for CI runs. It accepts one argument: `preview` or `update`.

**Steps executed by `build.sh`**:

1. Calls `make build-assets` (theme CSS/JS compilation).
2. Computes a `build_identifier` (for preview: `pr-<number>-<sha8>`; for push: `push-<sha8>`).
3. Sets asset bundle paths:
   - `CSS_BUNDLE=static/css/styles.<id>.css`
   - `JS_BUNDLE=static/js/bundle.min.<id>.js`
4. **Restores cached API docs** from `.cache/api-docs/` into the Hugo content/static trees (see section 4.7 for details).
5. Runs `make api-docs`, which compiles `resourcedocsgen` and generates all provider API docs. The tool skips unchanged packages using sentinel files.
6. **Saves API docs** output (including sentinel files) back to `.cache/api-docs/` for the next run. Versioned packages (`@`-suffixed) are excluded — they have their own cache. LLM docs from `llm-docs-out/` are also cached to `.cache/api-docs/llm-docs/` and restored on the next run.
7. Runs `node ./scripts/apply-fixes.js`.
8. Runs Hugo with `--minify --buildFuture --templateMetrics`:
    - `preview` mode: sets `HUGO_BASEURL` to the S3 website URL and uses `-e preview`
    - `update` mode: uses `-e production`
9. Runs `bin/resourcedocsgen clean-site` over the rendered package pages (see section 4.4.1).
10. Runs `yarn run minify-css` to purge and minify CSS.

#### 4.4.1 Package page HTML allowlist

Package pages are built from text the registry doesn't write: landing pages fetched from each package's repository, and the descriptions in each package's schema. `resourcedocsgen clean-site` runs on Hugo's output and limits the content of every page under `public/registry/packages/` to the HTML elements, attributes, class names, link schemes and inline styles listed in `tools/resourcedocsgen/pkg/pagehtml/clean.go`. An element that isn't listed is written as visible text, and an attribute that isn't listed is removed. Content whose tags would close an element of the page around it, or leave one of its own open, is rewritten with every element closed (`unbalanced tags` in the output). The step prints what it changed for each package. It never fails the build because of a page's content.

- **Where the content is.** Every registry layout renders `.Content` through `layouts/partials/registry/package/content.html`, which writes an empty marker element before and after it. The markers carry `PACKAGE_CONTENT_BOUNDARY`, a random value `build.sh` makes for each build, which the partial reads with `getenv`. Don't pass it to Hugo as a site parameter: page content can read those with the `param` shortcode. A page has one content region, from its first start marker to its last end marker. Only what's between them is checked, so the site's own header, footer and scripts are left alone. A local `make serve` or `make build` sets no boundary, writes no markers and runs no check.
- **Which packages.** By default (`--enforce community`) pages are rewritten for every package except those whose metadata YAML names Pulumi as publisher and a repository in the `pulumi` GitHub organization. Those are checked and reported, and left as they are. Set `PACKAGE_HTML_ENFORCE` to `all` or `none` to change that for one build.
- **When you add markup.** If you change the API docs templates, a shortcode or a render hook so that it writes a new element, attribute or class name into page content, add it to the allowlist in `clean.go` and to the `generated` sample in `clean_test.go`. `TestCleanAllowsTheMarkupInTheDocsGoldenFiles` checks the allowlist against the golden files of the docs tests, so it fails when the templates start writing markup the allowlist doesn't cover. If you add a layout that renders page content, render it through the partial; `TestLayoutsRenderContentThroughTheMarkerPartial` fails otherwise.
- **Reading the output.** A line such as `"example": 3 changes on 1 pages (rewritten)` followed by `2 x element <region>` means the page had `<region>` in its text, usually a placeholder that should be in a code span upstream. The output names elements and attributes and never prints values from a page.

### 4.5 Versioned documentation

**Location**: `scripts/generate-versioned-docs.sh`

Blessed packages (first-party Pulumi providers listed in [ci-mgmt](https://github.com/pulumi/ci-mgmt)) get versioned API docs for the last 3 major versions. URLs use the `pkg@X.x` format:

- `/registry/packages/aws/` - latest version (e.g., v7.x)
- `/registry/packages/aws@6.x/` - previous major version
- `/registry/packages/aws@5.x/` - older major version

**How it works**:

1. `make api-docs/<pkg>` runs resourcedocsgen for the latest version, then calls `generate-versioned-docs.sh`
2. The script fetches the blessed packages list from ci-mgmt
3. For blessed packages, it discovers the last 3 major versions using `registry-mirror-discover`
4. For each older major version:
   - Downloads and caches the schema (schemas are 50MB+)
   - Fetches version-specific `_index.md` from GitHub or falls back to latest
   - Generates API docs with resourcedocsgen
   - Creates versioned nav JSON (e.g., `aws@6.x.json`)
   - Generates metadata YAML in `package_versions/` directory

**Generated output**:

| Output | Location |
|---|---|
| Versioned docs | `themes/default/content/registry/packages/<pkg>@<X>.x/api-docs/` |
| Versioned nav JSON | `themes/default/static/registry/packages/navs/<pkg>@<X>.x.json` |
| Version metadata | `themes/default/data/registry/package_versions/<pkg>@<X>.x.yaml` |

**Dependencies**:

- `registry-mirror-discover`: built via `go install` from `github.com/pulumi/registry-mirror-tools` at a pinned commit. PR previews and the `/preview` command build it in their `preview-mirror-tools` job, and the production, test-deploy and publish jobs build it on every run (see section 4.7). No job caches it.

**Hugo template handling**:

Templates parse versioned package names to extract the base name and version slug:

```go
{{ $rawPackageName := index $directories 2 }}
{{ $isVersioned := strings.Contains $rawPackageName "@" }}
{{ $basePackageName := cond $isVersioned (index (split $rawPackageName "@") 0) $rawPackageName }}
```

The version selector dropdown appears on package pages when multiple versions exist, reading from `$.Site.Data.registry.package_versions`.

### 4.7 Build Caching

Pull request previews use multiple cache layers to avoid redundant work, stored in the GitHub Actions cache and restored at the start of each build. The production build (`push.yml`), the test deploy (`testing-deploy.yml`) and publishing (`publish.yml`) restore no cache and build everything from scratch. Each job's access is set with the `cache-mode` workflow or job key:

| Workflow or job | `cache-mode` |
|---|---|
| `push.yml` `build` | `write-only`: restores nothing, and saves the Yarn and Go caches and `docs-cache-<run_id>` after a successful build, for previews to restore |
| `publish.yml`, `testing-deploy.yml` | `none` |
| `community-package-check.yml` `check`, `check-links.yml` `fix`, `generate-package-metadata.yml`, `publish-provider-update.yml` | `none` |
| `community-package-preview-command.yml` | `read` |
| Everything else | GitHub's default for the trigger |

#### GitHub Actions–level caches

| Cache | Key | Paths | What it stores |
|---|---|---|---|
| Node/Yarn | `node-cache-Linux-x64-yarn-<yarn.lock hash>` | `~/.cache/yarn/v6` | Yarn package cache |
| Go (resourcedocsgen) | `setup-go-...-<tools/resourcedocsgen/go.sum hash>` | `GOMODCACHE`, `GOCACHE` | Go module and build cache |
| Docs + schemas | `docs-cache-<run_id>` (restore key: `docs-cache-`) | `.cache/schemas`, `.cache/versioned-docs`, `.cache/api-docs` | API docs output, versioned docs, provider schemas, LLM docs JSON |

The preview build's docs cache uses `restore-keys: docs-cache-` so it falls back to the most recent previous run's cache when an exact match isn't found (the key includes `run_id`, so it's always unique). On a branch with no cache of its own, that is the latest production build's.

The `resourcedocsgen` Go job keys on the `go.sum` of the module it compiles, via `cache-dependency-path`. `setup-go` restores on an exact primary-key match and exposes no `restore-keys`. Jobs that compile no Go module set `cache: false` rather than falling back to the repo-root `go.mod`, which describes the Hugo theme module and never changes.

#### Incremental API docs generation

The `resourcedocsgen` tool skips unchanged packages using sentinel files. Each generated package directory contains a `.generated` file recording a cache key composed of:

- **SHA-256 of the package YAML metadata** — changes when the package version or config is updated.
- **Go toolchain version** — changes on Go upgrades.
- **Source hash** — a SHA-256 of all `.go`, `.tmpl`, and `go.sum` files in `tools/resourcedocsgen/`, injected at build time via `-ldflags`. Changes when the doc generation logic or templates change.
- **SHA-256 of the schema**, only when the schema URL isn't pinned. A URL is pinned when one of its path segments is the package version (with or without a leading `v`) or a full commit SHA, which is true of every package in the registry. Pinned packages are checked before any download. An unpinned URL, such as a branch used to preview unreleased docs, can serve a new schema while the YAML stays the same, so `resourcedocsgen` downloads it first and adds its hash to the key.

On each run, `resourcedocsgen` compares the computed cache key against the sentinel. If they match and the expected output files (api-docs, nav JSON, schema JSON) all exist, the package is skipped. Otherwise it regenerates.

The `scripts/ci/build.sh` script manages the cache lifecycle:

1. **Restore**: copies cached content from `.cache/api-docs/` into the Hugo content/static trees before running `resourcedocsgen`.
2. **Generate**: `make api-docs` runs `resourcedocsgen`, which skips fresh packages and regenerates stale ones.
3. **Save**: copies the generated output (including updated sentinel files) back to `.cache/api-docs/` for the next run.

LLM docs follow the same lifecycle: on restore, `.cache/api-docs/llm-docs/<pkg>/api-docs/` is copied to `llm-docs-out/registry/packages/<pkg>/api-docs/`; on save, the reverse copy is performed. Only `schema.json` (not the entire directory tree) is cached per package in the schema layer, to avoid persisting stale LLM doc files from older builds. LLM docs are stored uncompressed in the cache; `sync.sh` gzip-compresses them in place immediately before uploading to S3 (with `Content-Encoding: gzip`).

#### Versioned docs cache

Versioned docs (older major versions of blessed packages) are cached separately in `.cache/versioned-docs/`, which has three subdirectories: `content/`, `navs/`, and `metadata/`. The `generate-versioned-docs.sh` script restores from this cache before processing and saves back to it afterward.

Each versioned package directory has a `.generated` sentinel file, but unlike the API docs cache, it stores only the **schema URL** (not a full composite key). If the schema URL in the sentinel matches the current version's schema URL, generation is skipped. This means versioned docs only regenerate when the schema URL changes (i.e., when a new version is published for that major version line).

Provider schemas themselves are cached separately in `.cache/schemas/` (keyed by `<package>-v<version>.json`) since individual schemas can be 50MB+.

#### Cache invalidation triggers

| Trigger | What invalidates |
|---|---|
| Package YAML file changes | That specific package's API docs regenerate |
| Go source in `tools/resourcedocsgen/` changes | All API docs regenerate (source hash changes) |
| Go toolchain upgrade | All API docs regenerate |
| Schema URL changes for a versioned package | That specific versioned package regenerates |
| `registry-mirror-discover` commit hash changes | Nothing cached: every job that needs the binary builds it on every run |
| `yarn.lock` changes | Yarn cache miss, full `yarn install` |

---

## GitHub Actions Workflows

All workflow files live in `.github/workflows/`.

### Workflow Summary

| File | Name | Trigger |
|---|---|---|
| `pull-request.yml` | Pull request | PR to `master`; `workflow_dispatch` |
| `push.yml` | Build and deploy | Push to `master` |
| `publish.yml` | Publish to registry | Push to `master` |
| `testing-deploy.yml` | Build and deploy - test environment | `workflow_dispatch` |
| `pull-request-closed.yml` | Close pull request | PR closed |
| `check-go.yml` | Check Go | `workflow_call` (reusable) |
| `check-links.yml` | Scheduled jobs: Check links | Every Monday 3:00 PM UTC |
| `run-browser-tests.yml` | Scheduled jobs: Run browser tests | Daily 2:00 PM UTC |
| `generate-package-metadata.yml` | Check for Community Package Updates | Daily 5:30 AM + 5:30 PM UTC + push to `master` touching `package-list.json` |
| `community-package-check.yml` | Community package check | `workflow_dispatch` naming a PR and its head commit |
| `community-package-sweep.yml` | Community package check sweep | Every 5 minutes |
| `community-package-check-command.yml` | Community package /check command | `/check` comment on a package PR |
| `community-package-preview-command.yml` | Community package /preview command | `/preview` comment on a package PR |
| `community-package-policy.yml` | Community package pipeline policy | PR touching the pipeline sources |
| `publish-provider-update.yml` | provider docs build | `repository_dispatch` |
| `bucket-cleanup.yml` | Scheduled jobs: Bucket cleanup | Daily 3:00 PM UTC |
| `bucket-cleanup-testing.yml` | Scheduled jobs: Bucket cleanup testing | Daily 3:30 PM UTC |
| `repo-url-audit.yml` | Scheduled jobs: Repo URL audit | Every Monday 2:00 PM UTC |

### 5.1 `pull-request.yml` — PR Validation + Preview Deploy

**Trigger**: Pull request to `master`, or `workflow_dispatch` with a `pr` input (see below)

**ESC environment**: `github-secrets/pulumi-registry-pr` (OIDC, no long-lived secrets exported automatically). See [9.1](#91-pulumi-esc) for why PR runs use this environment.

**Flow**:

```
PR opened / committed
        │
        ├── resourcedocsgen (calls check-go.yml)
        │       ├── lint (golangci-lint)
        │       └── test (go test ./...)
        │
        ├── lint-markdown
        │       └── yarn install → make lint-markdown
        │
        ├── lint-scripts
        │       └── yarn install → yarn run lint → make test-preview-comment → make test-publish-agent-branch → make test-unpack-preview-site → theme yarn install → make test-theme
        │
        ├── lint-dark-logos
        │       └── make lint-dark-logos
        │
        ├── test-live-publish
        │       └── uv run publish_to_registry.py --validate-all
        │
        ├── test-provider-api-docs
        │       └── make ensure build-assets → make test_provider_api_docs
        │
        ├── test-infra
        │       └── make test-infra
        │
        ├── check-publish
        │       └── look up the PR author → python3 scripts/ci/community-package/cli.py check-publish
        │           (fails an automated PR that changes a package's publisher or repo_url, and any other PR that does so without two approvals of its latest commit from people with write access; fails an automated PR that adds a package until a person with write access approves its latest commit) → post fact-sheet
        │
        ├── preview-mirror-tools  (skipped for fork PRs; skipped for automation/tfgen-provider-docs label)
        │       ├── Sparse checkout: scripts/generate-versioned-docs.sh, tools/resourcedocsgen/go.mod
        │       ├── Fetch ESC secrets (read-only mirror-tools token from pulumi-registry-pr)
        │       └── go install registry-mirror-discover@<pinned commit> → upload artifact
        │
        ├── preview-build  (no secrets, no AWS, no OIDC; install scripts off)
        │       ├── Install Node 26, Go 1.26, Hugo 0.169
        │       ├── Download registry-mirror-discover
        │       ├── Materialize the PR's community-package entry
        │       ├── Validate community-packages/package-list.json
        │       ├── make ci-pull-request-build
        │       │       ├── scripts/ci/validate-packages.sh
        │       │       └── scripts/ci/build.sh preview
        │       └── Upload public/ and llm-docs-out/ as one zstd archive
        │
        ├── preview-deploy  (testing environment; runs no dependency code)
        │       ├── Configure AWS credentials → assume testing account role
        │       ├── Install s5cmd v2.3.0
        │       ├── Download the archive outside the checkout; scripts/ci/unpack-preview-site.sh refuses links, special files and paths outside public/ and llm-docs-out/
        │       └── scripts/ci/pull-request.sh → scripts/ci/sync.sh preview (SKIP_BROWSER_TESTS=true)
        │               ├── Create / reuse S3 bucket
        │               ├── s5cmd sync public/ → bucket
        │               ├── gzip -9 llm-docs-out/ (parallel pre-compress)
        │               ├── s5cmd sync llm-docs-out/ → bucket (Content-Encoding: gzip)
        │               ├── Write origin-bucket-metadata.json
        │               └── Update the pinned PR comment (preview URL + changed pages)
        │
        ├── preview-test  (no secrets)
        │       └── yarn install (scripts off) → cypress install → run-browser-tests.sh against the preview URL
        │
        └── sentinel (depends on all jobs above)
                └── Writes "Sentinel" GitHub status check = success
```

**What the preview split covers**: Only `preview-build` and `preview-test` install the PR's npm dependencies, and they hold no secrets and a read-only token, with install scripts off. Keep it that way: don't add a credential to those jobs, and don't run `yarn install`, `make` or other repo tooling in `preview-mirror-tools` or `preview-deploy`. `preview-deploy` still runs `scripts/ci/` from the PR branch, so the split protects against dependencies and content, not against someone who can push a branch here. The community-package `/preview` command (`community-package-preview-command.yml`) runs the same four jobs against the default branch's code (a `workflow_dispatch` run uses the branch it was dispatched on), after an `ack` job that answers the comment, and its `report-failure` job comments on the PR when any of them fails.

**Token permissions**: The workflow sets `permissions: {}`, so every job lists the `GITHUB_TOKEN` scopes it needs: `contents: read` for the lint, test, `resourcedocsgen`, `preview-build` and `preview-test` jobs; `contents: read` and `id-token: write` (Pulumi Cloud) for `preview-mirror-tools`; `contents: read`, `id-token: write` (AWS) and `pull-requests: write` (preview comment) for `preview-deploy`; `contents: read` and `pull-requests: write` (fact-sheet) for `check-publish`; `statuses: write` for `sentinel`; `pull-requests: read` for `dispatch-guard`; and `id-token: write` for `notify`. Give a new job a `permissions:` block of its own; without one it gets no scopes, so any API call or write it makes fails with a 403.

**Skipping preview for fork PRs**: Fork PRs are excluded at the workflow level. `preview-mirror-tools` has an `if:` condition that only allows it to run when `github.event.pull_request.head.repo.full_name == github.repository` (or on a `workflow_dispatch` run, which only people with write access can start), and the other preview jobs need it, so none of them is scheduled for PRs from forks. `pull-request.sh` also contains a defensive credential check (for `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY`) as a fallback, but this code path is not expected to be reached in practice.

**The `sentinel` job**: The sentinel job creates a GitHub status check called `"Sentinel"` only after all required jobs pass. This single required check simplifies branch protection rules. The sentinel job runs only for PRs from branches in this repository (condition: `github.event.pull_request.head.repo.full_name == github.repository`), or on a `workflow_dispatch` run.

**Dispatched runs**: a push made with the workflow `GITHUB_TOKEN` doesn't start a `pull_request` run, so the required `Sentinel` check would never report on it. For such a push, run `gh workflow run pull-request.yml --ref <branch> -f pr=<number>`. A dispatched run checks out the branch head rather than a merge commit, diffs against `origin/master`, and writes `Sentinel` on that head SHA. It also skips the `automation/tfgen-provider-docs` label check, which only the `pull_request` payload carries. A `dispatch-guard` job first checks that the `pr` input names an open, same-repository PR into `master` whose branch is the dispatched ref; if not, the preview, fact-sheet and `Sentinel` are skipped. A branch created before this trigger existed can't be dispatched: merge `master` into the branch or push a commit first.

**Key environment variables in `preview-build`**:

| Variable | Source |
|---|---|
| `GITHUB_TOKEN` | GitHub Actions default (`contents: read`) |
| `PREVIEW_PR`, `PREVIEW_HEAD_SHA` | The PR number and its head SHA; they name the preview bucket, and `preview-deploy` gets the same values from the job outputs |
| `NODE_OPTIONS` | Hardcoded: `--max_old_space_size=8192` |
| `ALGOLIA_APP_ID` | GitHub Actions variable |
| `ALGOLIA_APP_SEARCH_KEY` | GitHub Actions variable |

**Runner**: `pulumi-service-ubuntu-24.04-16core` for `preview-build` (large runner required for the full build) and `preview-deploy`

### 5.2 `push.yml` — Production Build + Deploy

**Trigger**: Push to `master`

**Concurrency**: `registry-production-deploy`, `cancel-in-progress: false`. One deploy runs at a time; while it runs, GitHub keeps only the newest pending run and cancels older pending ones. Each deploy builds the whole site from `master`, so the newest commit covers the skipped ones. Package publishing is in `publish.yml`, which is not in this group.

**ESC environment**: `github-secrets/pulumi-registry` for `release` and `notify`, and `github-secrets/pulumi-registry-pr` for `prepare` through the `build-mirror-tools` action (OIDC via `id-token: write`, granted only to the `prepare`, `upload`, `release`, and `notify` jobs)

**Jobs**: the deploy is five jobs in a row, plus a `notify` job that posts to Slack when one of them fails. Only `upload` and `release` assume the AWS role, and neither installs site dependencies or runs the site build. `build` and `smoke-test` have no cloud credentials and are not in the `production` environment.

| Job | Runner | Credentials | What it does |
|---|---|---|---|
| `prepare` | `ubuntu-latest` | ESC (read-only mirror-tools token) | Records the `master` commit every later job checks out, builds `registry-mirror-discover` with the `build-mirror-tools` action, and passes the environment's Algolia and `DEPLOYMENT_ENVIRONMENT` variables to `build` as outputs |
| `build` | `pulumi-service-ubuntu-24.04-16core` | none | `make ci-build-site`, then packs `public/`, `llm-docs-out/`, and `search-index.json` into the `site` artifact |
| `upload` | `pulumi-service-ubuntu-24.04-16core` | AWS role | Unpacks the `site` artifact, syncs it to a new origin bucket, and applies the S3 redirects there |
| `smoke-test` | `ubuntu-latest` | none | Runs the Cypress smoke tests against the new bucket's website URL |
| `release` | `ubuntu-latest` | ESC, AWS role | Writes `origin-bucket-metadata.json` from the `upload` job's output, then `pulumi up` to point CloudFront at the new bucket and CDN invalidation. When `prepare` comes from an earlier attempt ("Re-run failed jobs" doesn't run it again), it first fails if `master` has moved past the commit `prepare` recorded, so re-run all jobs to deploy the tip |

**Flow**:

```
Push to master
        │
        ├── prepare job
        │       ├── Checkout master, record its commit SHA
        │       └── .github/actions/build-mirror-tools
        │               ├── Fetch ESC secrets (OIDC)
        │               ├── scripts/ci/install-mirror-tools.sh registry-mirror-discover
        │               └── Upload bin/registry-mirror-* as the registry-mirror-tools artifact
        │
        ├── build job
        │       ├── Install Node 26, Go 1.26, Hugo 0.169
        │       ├── Download the registry-mirror-tools artifact into bin/
        │       ├── make ci-build-site
        │       │       ├── scripts/ci/build.sh update
        │       │       └── scripts/generate-search-index.sh
        │       │               └── Write search-index.json
        │       ├── Save the Yarn, Go and generated docs caches for PR previews
        │       ├── scripts/ci/package-site.sh
        │       └── Upload site.tar.zst as the site artifact
        │
        ├── upload job
        │       ├── Download the site artifact
        │       ├── scripts/ci/unpack-site.sh
        │       │       └── Refuse an archive holding anything but public/, llm-docs-out/,
        │       │           and search-index.json, or anything but files and directories
        │       ├── Install s5cmd v2.3.0
        │       ├── Configure AWS credentials
        │       │       └── Assume arn:aws:iam::388588623842:role/ContinuousDelivery
        │       ├── scripts/ci/upload.sh
        │       │       ├── scripts/ci/sync.sh update (SKIP_BROWSER_TESTS=true)
        │       │       │       ├── Create / reuse S3 bucket
        │       │       │       ├── s5cmd sync public/ → bucket
        │       │       │       ├── gzip -9 llm-docs-out/ (parallel pre-compress)
        │       │       │       ├── s5cmd sync llm-docs-out/ → bucket (Content-Encoding: gzip)
        │       │       │       └── Write origin-bucket-metadata.json
        │       │       ├── scripts/ci/upload-search-index.sh
        │       │       │       └── Upload search-index.json to S3
        │       │       └── scripts/ci/make-s3-redirects.sh
        │       │               └── Apply 301 redirects from scripts/redirects/
        │       └── Archive origin-bucket-metadata.json as artifact
        │
        ├── smoke-test job
        │       ├── yarn install
        │       └── scripts/run-browser-tests.sh <bucket website URL>
        │
        └── release job
                ├── Fetch ESC secrets (OIDC)
                ├── Install Pulumi CLI
                ├── yarn --cwd infrastructure install --frozen-lockfile --ignore-scripts
                ├── Write origin-bucket-metadata.json from the upload job's output
                ├── Configure AWS credentials
                └── scripts/ci/release.sh
                        ├── scripts/ci/login.sh
                        │       └── pulumi login && pulumi -C infrastructure stack select $PULUMI_STACK_NAME
                        ├── scripts/ci/run-pulumi.sh update
                        │       └── pulumi -C infrastructure update --yes
                        │           (reads origin-bucket-metadata.json, updates CloudFront)
                        └── scripts/ci/invalidate-docs-cdn.sh
                                └── Invalidate /registry/* on the www.pulumi.com CloudFront distribution
```

The infrastructure program's dependencies are installed with `--ignore-scripts`, so the Pulumi CLI downloads the AWS provider plugin when `pulumi up` runs.

**Key environment variables**:

| Variable | Source | Job |
|---|---|---|
| `GITHUB_TOKEN` | GitHub Actions default (`contents: read`) | `build` |
| `ALGOLIA_APP_ID` | GitHub Actions variable, through `prepare` | `build` |
| `ALGOLIA_APP_SEARCH_KEY` | GitHub Actions variable, through `prepare` | `build` |
| `DEPLOYMENT_ENVIRONMENT` | GitHub Actions variable | `build` (through `prepare`), `upload` |
| `NODE_OPTIONS` | Hardcoded: `--max_old_space_size=8192` | `build` |
| `PULUMI_ACCESS_TOKEN` | ESC output | `release` |
| `PULUMI_STACK_NAME` | GitHub Actions variable | `release` |
| `PULUMI_DOCS_STACK_NAME` | GitHub Actions variable | `release` |

### 5.3 Other Workflows

#### `testing-deploy.yml` — Manual Test Environment Deploy

Same build as `push.yml`, triggered manually via `workflow_dispatch`, and deploys to the testing environment (account `571684982431`, role `arn:aws:iam::571684982431:role/ContinuousDelivery`). Reads its Go version from `tools/resourcedocsgen/go.mod`, like production. Unlike production it has `cache-mode: none`, so it neither restores nor saves any cache.

Both this deploy and production build with `hugo -e production`, and both load OneTrust, but the output differs in one way: production uses the pulumi.com domain script id from `config/production/config.yaml`, while for `DEPLOYMENT_ENVIRONMENT=testing` `scripts/ci/build.sh` exports `HUGO_PARAMS_ONETRUSTDOMAINSCRIPT` (the OneTrust test domain script id, ending in `-test`), so www.pulumi-test.io loads the test script. PR previews (`-e preview`) and local builds use the test id from `config/_default/config.yml`. `layouts/partials/head.html` fails the build if no domain script id is set.

#### `pull-request-closed.yml` — PR Preview Cleanup

**Trigger**: PR closed (any PR from this repo, not forks)

Checks out the default branch, so the `Makefile` and cleanup script come from `master` rather than the closed PR's branch (as with any `pull_request` trigger, the workflow file itself still comes from the PR), and runs `make ci-pull-request-closed`, which calls `scripts/ci/pull-request-closed.sh`:

1. Fetches all commits associated with the closed PR from GitHub API.
2. For each commit, looks up the associated S3 bucket in SSM Parameter Store.
3. If a bucket is found and accessible, deletes it (`aws s3 rb ... --force`).
4. Posts a PR comment noting that previews have been removed.

Requires: AWS credentials only (the testing account `ContinuousDelivery` role, via OIDC). The job reads no ESC secrets and no Pulumi token. Its `GITHUB_TOKEN` is limited to `contents: read` and `pull-requests: write`, plus `id-token: write` for the AWS role.

#### `check-go.yml` — Reusable Go Lint + Test

A reusable `workflow_call` workflow. Called by `pull-request.yml` for `tools/resourcedocsgen/`.

Jobs:

- **lint**: Sparse checkout → golangci-lint v2.10.1 with `--config .golangci.yml`
- **test**: Sparse checkout → `go test ./... -v`

#### `check-links.yml` — Link Validation

**Trigger**: Every Monday at 3:00 PM UTC (cron: `0 15 * * MON`); also `workflow_dispatch`

Runs `make check_links` which calls `yarn run check-links`, which runs `node scripts/link-checker/check-links.js "https://www.pulumi.com/registry" 2` (2 retries on failure). The checker writes its filtered results to `.broken-links.json` (git-ignored; `internal` and `external` lists) and no longer posts to Slack itself.

If that file lists anything, the workflow hands it to `anthropics/claude-code-action`, which follows `.claude/commands/fix-broken-links/SKILL.md`: re-verify each link (the crawler has false positives), skip anything already covered by an open PR, then triage the rest -- source edit (for pages maintained in this repo) or S3 redirect -- and commit the fixes to a local `fix/broken-links-<date>` branch, with a PR description that audits every decision. Checker exclusions are proposed in that description for a person to add. Breakage on pages fetched from a provider repo is listed in the PR, grouped by first-party and third-party packages, but never filed as an issue: those links can't be fixed from here, and a weekly issue per provider would only pile up. The agent writes a one-line summary to `.broken-links-pr.txt`, and the `publish` job posts it to `#registry-ops` with the PR link. If the fix step fails, the Slack step still posts the broken-link count and a link to the run, and a checker that fails outright gets its own warning, so a failed week is never silent. On a clean run both steps are skipped, so nothing is posted.

The workflow runs as three jobs so the agent never holds a write credential:

- **`check`** runs the crawler with a read-only `GITHUB_TOKEN` and uploads `.broken-links.json`.
- **`fix`** runs the agent with only the Anthropic key and a read-only `GITHUB_TOKEN`, and `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB` keeps the key out of the commands the agent runs. It hands its branch to `publish` as a git bundle, with the PR description and Slack summary, in the `broken-links-handoff` artifact.
- **`publish`** is the only job that reads `PULUMI_BOT_TOKEN` from ESC. It checks out the commit the run started on, and that commit's `scripts/ci/publish-agent-branch.sh` re-checks the bundle (one ref, descends from that commit, every path on the allowlist and none on the denylist, no symlinks or submodules) and pushes the validated tree as one `pulumi-bot` commit, so the PR is opened by `pulumi-bot` and triggers `pull-request.yml` like a human-authored PR would. Because `pull-request.yml` then lints and builds that branch with write credentials, the allowlist in `check-links.yml` only admits data, never code or config: Markdown and images and redirect `.txt` files, with no dot-prefixed path parts. `make test-publish-agent-branch` covers the script and the workflow's patterns.

Node version: 24.x; Hugo 0.169.0 installed (required by `scripts/ensure.sh`, which `make check_links` depends on).

#### `run-browser-tests.yml` — Scheduled Browser Tests

**Trigger**: Daily at 2:00 PM UTC; also `workflow_dispatch`

Runs `make run-browser-tests` on a `pulumi-ubuntu-8core` runner. Assumes the production AWS role (`388588623842:role/ContinuousDelivery`) to be able to reach the live site.

Node version: 24.x; Hugo 0.169.0 installed.

#### `generate-package-metadata.yml` — Scheduled Community Package Check

**Trigger**: Daily at 5:30 AM UTC and 5:30 PM UTC; also `workflow_dispatch`, and a push to `master` that changes `community-packages/package-list.json`

**Flow**:

1. `generate-packages-list` job: Runs `python generate_package_list.py` in `community-packages/` to build a matrix of community provider repos to check.
2. `check-for-package-update` job (matrix, max-parallel: 8): For each provider, runs `resourcedocsgen pkgversion` to check if a new version is available. If so, runs `resourcedocsgen metadata from-github` to generate updated metadata and opens a PR via `.github/actions/new-provider-version-pr`.
3. Each provider publishes from a stable `<name>/publish-metadata` branch, so a provider with an open update PR gets that PR updated in place rather than a second one opened.

#### `community-package-*.yml` — Community Package Verified Check

The check pipeline gives a contributor who adds one entry to `community-packages/package-list.json` an automated, security-reviewed fact-sheet before a maintainer approves. It runs in two planes that never share a job: a secret-free plane that touches contributor input, and a privileged plane that never runs contributor code. `community-package-policy.yml` fails CI if any workflow mixes the two (`SecretCodeSeparationTests`).

- **`community-package-check.yml`** (`workflow_dispatch`, two jobs): its `check` job is the secret-free plane. It fetches the PR's file list with a read-only token, refuses the PR outright if it touches anything outside the allowlist, then reads the package's schema and docs at its latest GitHub release and probes without executing the package's code — downloads the plugin's release archive from where the CLI would look and lists it without unpacking or installing it (blocking), looks up the npm and PyPI SDKs at the release version, resolves the Go SDK, and lints the docs (advisory). A registry that cannot answer is reported as unverified, not as a missing SDK. An archive with a `PulumiPlugin` manifest at its top level gets an advisory row asking the maintainer to install it by hand. It writes a fact-sheet artifact and a one-word verdict. The plugin archive download is the only blocking probe, alongside successful docs generation and a present `docs/_index.md`.
- Its `report` job (write token, no secrets, no contributor code) downloads that artifact into `$RUNNER_TEMP/handoff`, outside its checkout, and does two things: it edits the pinned fact-sheet comment in place, stamping it with the head it checked, and it posts the verdict as a new comment. Editing notifies nobody, so without that second comment a contributor has to keep refreshing the page to learn the result.
- **`community-package-check-command.yml`** (`issue_comment`): dispatches a fresh check run when the author or a maintainer comments `/check` on its own line, authorized and rate-limited. It dispatches rather than re-runs, so the check also reaches a pull request whose own run GitHub parked.
- **`community-package-sweep.yml`** (schedule, every 5 minutes): the check has no `pull_request` trigger, because a fork PR from a first-time contributor parks such a run in `action_required` until a maintainer approves it, leaving the contributor with no fact-sheet and nothing for `/check` to re-run. The sweep is the automatic trigger instead: it dispatches a check for every open fork PR that changes the package list, once per head commit. It skips a PR whose branch lives in this repo: those are maintainer changes, such as a rename or a delist, that hand-edit package YAML the check would reject as generated, and a maintainer who wants the check on one can still run `/check`. It claims a head the moment it dispatches, by stamping the fact-sheet comment with it and leaving `⏳ Checking <head>` there until the check reports, and it skips a head that is already stamped. The claim lives on the pull request, which answers consistently. The Actions run list does not: while the sweep used that list as its record, matched by run title, it dropped a dispatched run often enough to re-check the same head hours later and post a second and third verdict comment. A dispatched run starts in the base repo, so GitHub does not gate it. The sweep only dispatches: it never runs a contributor's code. If the sweep itself fails, no community package pull request is checked and contributors get no fact-sheet until it recovers; the failed run is filed in Linear as a workflow failure like any other.
- **`community-package-preview-command.yml`** (`issue_comment`): builds an on-demand site preview when a maintainer comments `/preview`. A fork's own `pull_request` build gets no secrets, so this maintainer-triggered run stands in for it: it materializes the fork's entry as data and runs the same build, deploy and test jobs as a PR preview, from the default branch's code (or, for a `workflow_dispatch` run, the dispatched branch), never running the fork's code. Only `preview-mirror-tools` and `preview-deploy` hold credentials; the job that builds the package holds a read-only token and restores, but never saves, the docs cache (`cache-mode: read`).
- **`community-package-policy.yml`**: runs the toolchain's unit tests and `mypy --strict`, including the plane-separation test, on any PR touching the pipeline sources. It is not among `Sentinel Tower`'s `needs`, so it does not gate a merge today.

After merge, `generate-package-metadata.yml` (above) generates and publishes the package's docs metadata.

#### `publish-provider-update.yml` — Provider Doc Update via Repository Dispatch

**Trigger**: `repository_dispatch` with event types `resource-provider` or `push-provider-update`

Used by first-party Pulumi provider repos, and by `pulumi/terraform-to-pulumi-registry-pipeline` for dynamically bridged Terraform providers, to trigger documentation regeneration when a new provider version is released.

| Event type | Use case | Required inputs | Optional inputs |
|---|---|---|---|
| `resource-provider` | GitHub-hosted provider (Pulumi repo) | `project-shortname`, `ref` (version tag) | `schema-path` |
| `push-provider-update` | Opaque provider (no assumed GitHub structure) | `project-shortname`, `schema-url`, `index-url` | — |

For `resource-provider`: Calls `resourcedocsgen metadata from-github` → creates a PR. For `push-provider-update`: Refuses the event unless an entry in `.github/push-provider-update-sources.json` lists the package and prefixes of its `schema-url` and `index-url` (today the AnyTF pipeline's bucket for any package, and `pulumi/pulumi-hcl` for `hcl`), downloads schema from `schema-url`, extracts version from schema, checks the schema's publisher is in `publisher-names.json`, calls `resourcedocsgen metadata from-urls` → creates a PR.

#### `bucket-cleanup.yml` — Remove Stale S3 Preview Buckets

**Trigger**: Daily at 3:00 PM UTC; also `workflow_dispatch`

Runs `make ci_bucket_cleanup` which calls `scripts/ci/bucket-cleanup.sh`, which in turn calls `scripts/ci/remove-buckets.sh push` and `scripts/ci/remove-buckets.sh pr`.

It runs in the production account, where the deletable buckets are the `push` buckets more than 10 builds behind the one serving the site. For each deletable bucket:

1. Applies a lifecycle policy: all objects expire after 1 day.
2. Adds a `CleanupStarted` tag with a timestamp, and a `Commit` tag with the commit from the bucket's `metadata.json`.
3. If the bucket has been in cleanup state for 48+ hours, attempts `aws s3 rb`.
4. Gives up (with an error) if cleanup has been stalled for 7+ days.

Runs in the production environment (`388588623842:role/ContinuousDelivery`). Node 18.x / Go 1.20.x (older versions pinned in this workflow).

#### `bucket-cleanup-testing.yml` — Remove Leftover PR Preview Buckets

**Trigger**: Daily at 3:30 PM UTC; also `workflow_dispatch`

Runs `scripts/ci/remove-buckets.sh pr` in the testing environment (`571684982431:role/ContinuousDelivery`), where PR previews live. A preview bucket is deletable when its pull request is closed, whether or not it still has a `metadata.json` (an interrupted delete can remove that file first), and it's removed with the same lifecycle steps as above. `DEPLOYMENT_ENVIRONMENT` is empty here because preview buckets are named `registry--origin-pr-<number>-<sha>`. Test-deploy buckets (`registry-testing-origin-*`) aren't touched.

#### `repo-url-audit.yml` — Track Package Repo URL Drift

**Trigger**: Every Monday at 2:00 PM UTC; also `workflow_dispatch` with a `dry-run` input

Runs `scripts/ci/repo_url_audit.py`, which asks the GitHub API about every listed (non-`DEPRECATED`) package's `repo_url`. The API follows renames and transfers, and a package is reported when its repo has moved to a new owner or name, been archived, or returns 404. Case-only differences are ignored, since GitHub slugs are case-insensitive. The report is kept in a single open issue of type `Task`, found by the `<!-- repo-url-audit -->` marker in its body (not by label or type, which triage may change): the job rewrites the issue on each run, and closes it once nothing is left to fix. Each row says where the fix goes: the package YAML, the YAML plus `repoSlug` in `community-packages/package-list.json` (which `metadata from-github` rebuilds `repo_url` from), or `pulumi/terraform-to-pulumi-registry-pipeline` for dynamically bridged providers.

Uses the workflow's own `GITHUB_TOKEN` with `issues: write`. `--dry-run` prints the report to the job log instead of filing it.

---

## Deployment Infrastructure

### 6.1 Pulumi IaC

**Location**: `infrastructure/`

**Runtime**: Node.js (`runtime: nodejs`, per `infrastructure/Pulumi.yaml`)

**Purpose**: Manages AWS resources. After a successful build and sync, the CI pipeline runs `pulumi -C infrastructure update --yes`, which reads `origin-bucket-metadata.json` to determine the newly-built S3 bucket and updates the CloudFront origin accordingly.

**Stacks**:

| Stack file | Stack name | AWS account | Purpose |
|---|---|---|---|
| `Pulumi.yaml` | (base config) | — | Project definition |
| `Pulumi.testing.yaml` | testing | 571684982431 | Test environment |
| `Pulumi.production.yaml` | production | 388588623842 | Production environment |

**Key config values** (both stacks):

| Key | Purpose |
|---|---|
| `registry:pathToOriginBucketMetadata` | `../origin-bucket-metadata.json` — where Pulumi reads the newly built bucket |
| `registry:websiteLogsBucketName` | S3 bucket for CloudFront access logs |
| `registry:e2eTestsBucketName` | S3 bucket for Cypress test results |

### 6.2 AWS Resources

**IAM roles**: Both accounts have an `arn:aws:iam::<account>:role/ContinuousDelivery` role that CI assumes via OIDC or static key → role assumption.

**S3 origin buckets**: Public static website buckets named by the `origin_bucket_prefix()` + `build_identifier()` functions in `scripts/ci/common.sh`:

- Prefix: `registry-<deployment-env>-origin` (e.g., `registry-testing-origin`)
- Identifier for PRs: `pr-<number>-<sha8>` (e.g., `registry--origin-pr-42-a1b2c3d4`; the environment segment is empty for previews)
- Identifier for pushes: `push-<sha8>`

Each bucket is created as an S3 static website with `index.html` / `404.html` and public-read ACL.

**AWS SSM Parameter Store**: Each commit's bucket name is stored at:

```
/registry/commits/<full-sha>/bucket
```

This mapping is used by `pull-request-closed.sh` to find and delete preview buckets when a PR closes. A test deploy of a PR's commit records its bucket under the same key, so the script only deletes buckets named `…-origin-pr-<number>-…` and leaves any other bucket alone: the test site may still be served from it.

**CloudFront distributions**: Managed by the Pulumi IaC program. After each production push, Pulumi reads `origin-bucket-metadata.json` and updates the CloudFront origin to point to the new S3 bucket.

### 6.3 S3 Preview Bucket Lifecycle

```
PR commit pushed
       │
       ▼
scripts/ci/sync.sh preview
  1. aws s3 mb registry--origin-pr-<N>-<sha8>
  2. Enable static website hosting
  3. s5cmd sync public/ → bucket (--delete)
  3a. gzip -9 llm-docs.json files in llm-docs-out/ (parallel)
  3b. s5cmd sync llm-docs-out/ → bucket (Content-Encoding: gzip)
  4. Run Cypress smoke tests (skipped when SKIP_BROWSER_TESTS=true: the PR and `/preview` deploy jobs set it, and preview-test runs them instead)
  5. Write origin-bucket-metadata.json
  6. aws ssm put-parameter /registry/commits/<sha>/bucket = <bucket-name>
  7. Create or update the pinned PR comment with the preview URL and changed pages

PR merged or closed
       │
       ▼
scripts/ci/pull-request-closed.sh
  1. List all commits for the PR (GitHub API)
  2. For each commit: aws ssm get-parameter /registry/commits/<sha>/bucket
  3. If bucket exists: aws s3 rb s3://<bucket> --force
  4. aws ssm delete-parameter /registry/commits/<sha>/bucket
  5. Post PR comment: "Site previews have been removed."

Daily bucket-cleanup-testing.yml (3:30 PM UTC)
  - Catches any buckets not cleaned up by pull-request-closed.sh
  - Applies 1-day lifecycle expiration policy
  - Deletes bucket after 48+ hours in cleanup state
```

### 6.4 The Pinned Preview Comment

Each preview build maintains a **single** comment on the PR rather than adding one per commit. The comment is written by `post_preview_comment` in `scripts/ci/sync.sh`, and carries:

1. The preview URL for the current commit (`<bucket-website>/registry/`).
2. A **Changed pages** list — direct links to the pages the PR changed, so a reviewer lands on them instead of navigating the preview by hand.

**How it stays pinned**: the body opens with the HTML marker `<!-- registry-preview-link -->`. `upsert_github_pr_comment` (`scripts/ci/common.sh`) pages through the PR's comments looking for that marker on a comment authored by `github-actions[bot]` or `pulumi-bot`, then `PATCH`es that comment; it only `POST`s a new one when no match exists. Matching on the author as well as the marker means a contributor can't redirect the pinned comment by quoting the marker. The comment list is paginated deliberately — GitHub returns 30 comments per page by default, and an unpaginated search would miss the marker on a long PR and post a duplicate on every build.

**How changed pages are resolved**: `changed_pages_section` (`scripts/ci/common.sh`) reads the changed-file list from the GitHub API (`/pulls/<n>/files`), not a local `git diff`, so it works identically for the `pull_request` build and the maintainer-triggered `/preview` command. It collects every API page before mapping — `changed_paths_to_urls` de-duplicates only within a single invocation, so mapping page by page would double-list a package whose YAML and landing page straddle the 100-file page boundary. Each path is mapped under two rules:

| Changed path | URL |
|---|---|
| `themes/default/content/**/*.md` | Hugo's own rules (`content_path_to_url`) |
| `themes/default/data/registry/packages/<pkg>.yaml` | `/registry/packages/<pkg>/` |

The YAML rule is the one that matters most here: the generated `api-docs/` content is gitignored and never appears in a PR diff, so without it the list would be empty on most registry PRs. Results are de-duplicated, then filtered to URLs that actually rendered (`public/<url>index.html` exists), which drops removed files and `url:`/alias overrides rather than linking them as dead URLs. The list is capped at 50 entries with an "…and N more" line.

The whole block is reporting, not deployment: it is invoked as `post_preview_comment || log …` so a GitHub API hiccup can never fail an otherwise-good build. Conversely, because `sync.sh` runs under `set -o errexit`, a **failed** build or upload posts nothing. On PR previews the Cypress smoke test runs afterwards in the `preview-test` job, so the comment can appear before the tests finish, and a preview that then fails them still has its comment; the `Sentinel` status reports the failure.

`make test-preview-comment` (`scripts/ci/test-preview-comment.sh`) covers the mapping, the de-duplication, and the existence gate offline; it runs in the `Lint Scripts` PR job.

### 6.5 Custom Redirects

**Source files**: `scripts/redirects/` — pipe-delimited text files with `key | location` entries.

**Applied by**: `scripts/ci/make-s3-redirects.sh` as part of every production push (`scripts/ci/upload.sh`), to the new bucket before the site is pointed at it.

**Mechanism**: For each redirect entry, creates an S3 object key with a `WebsiteRedirectLocation` header, causing S3 to return a proper 301 HTTP redirect rather than an HTML meta-refresh. This improves SEO and supports URL anchors.

---

## Registry Publication

Publication is separate from the site deploy above. The deploy syncs the rendered Hugo pages to S3; publication writes each package's schema and docs into the **Pulumi Cloud registry service** at `https://api.pulumi.com/api/registry/packages/{source}/{publisher}/{name}/versions/{version}`, which is what `pulumi package add` resolves against and what the Pulumi Cloud console's registry UI reads. The two stores are updated by different steps and can disagree; a package can render on the site without having a registry entry, and vice versa.

There are two publishers, a primary and a fallback.

### Primary: `publish_to_registry.py`

**Location**: `scripts/ci/publish_to_registry.py`

**Runtime**: Python 3 (via `uv run --with pyyaml`; the `--plan-in` step needs only the standard library)

**Invoked**:

- On every push to `master` (in `publish.yml`). The `plan` job runs it with `--plan-out` to turn the push into a list of specs, with no credentials. The `publish` job then runs it with `--plan-in` (`Publish to registry (primary)`) to publish that list, using the `registry-mirror-discover` and `registry-mirror-publish` binaries the `tools` job built, after checking them against the checksums that job reported. If `tools` or `plan` fails, `publish` still runs, its primary step fails on the missing binaries or plan, and the fallback takes over. Binaries that don't match the checksums are deleted, which fails the primary step the same way. That workflow runs separately from `push.yml` and has no concurrency group, so every commit publishes its own package even when deploys are queued. `continue-on-error: true`, so its failure hands off to the fallback rather than failing the job.
- On demand, by running `publish.yml` from the Actions tab with a space-separated `specs` input (e.g. `pulumi/pulumi/meraki@0.5.3 pulumi/pulumi/sdwan@0.9.5`) and optionally `dry-run`. Use this to backfill versions a failed run never published. The legacy fallback does not run for a manual dispatch, because it would republish every package rather than the requested specs.
- In `--validate-all` mode on every PR (in `pull-request.yml`, `test-live-publish` job). That mode only turns every package YAML into a publish spec and reports the ones it cannot; it publishes nothing.

**What it does**:

1. Reads the package YAMLs changed by the push (`git diff --name-only <before> HEAD` against `themes/default/data/registry/packages/*.yaml`, where `<before>` is `github.event.before`). This covers every commit in a multi-commit push. A manual dispatch has no `before` and diffs against `HEAD~1`. If the `before` commit is missing from the clone (e.g. after a force push), the publisher fails rather than diff a narrower range and silently skip packages; publish the missed packages with a manual dispatch that names them in `specs`. Master's ruleset blocks force pushes, so this only happens through a ruleset bypass.
2. Turns each into a `{source}/{publisher}/{name}@{version}` spec, skipping packages with `deprecated: true` and the `azure-native-v*` / `aws-v<N>` legacy aliases.
3. Pipes those specs through `registry-mirror-discover | registry-mirror-publish`, both installed with `go install` from `github.com/pulumi/registry-mirror-tools` at the commit pinned in `REGISTRY_MIRROR_TOOLS_COMMIT`. Retries up to 3 times with exponential backoff (10s to 30s).

### Fallback: `push-registry.py`

**Location**: `scripts/ci/push-registry.py`

**Runtime**: Python 3 (via `uv run --with requests,pyyaml`)

**Invoked**: only when the primary publisher fails on a `push` — `publish.yml`'s `Push to the Live Registry (legacy fallback)` step never runs for a manual dispatch. It is also `continue-on-error: true`; when the primary fails and the fallback doesn't succeed, a Slack notification goes to `#registry-ops` (except on a dry run), and the job-level `notify` alerts if the publish job fails, is cancelled or times out. Nothing runs it on a PR.

**What it does**:

1. Reads all YAML files from `themes/default/data/registry/packages/*.yaml`.
2. For each package:
   - Skips packages with `deprecated: true`.
   - Skips packages whose name matches `azure-native-v*` (except `azure-native` itself) — these are aliases.
   - Skips packages whose name matches `aws-v<N>` — these are legacy versioned packages.
   - Calls the registry API above to check if this version already exists.
   - If it does not exist (404): downloads the schema from the provider repo or `schema_file_url`, corrects the version field if needed, and calls `pulumi package publish`.
   - If the package has an `installation-configuration.md` page (it is optional — only `_index.md` is required), passes it to `pulumi package publish` as `--installation-configuration`.
3. In `--dry-run` mode: prints the `pulumi package publish` command instead of running it.

`pulumi package publish --help` describes itself as publishing to the "Private Registry"; the hidden `--source` flag this script passes is what targets the public namespace instead of an organization's. The flag does not appear in `--help`, but it is accepted.

**Required environment variable**: `PULUMI_ACCESS_TOKEN`

**Optional**: `PULUMI_BACKEND_URL` (defaults to `https://api.pulumi.com/api`)

**Package source**: Determined by `schema_url`:

- Contains `registry.opentofu.org` → `source = "opentofu"`
- Otherwise → `source = "pulumi"`

**Publisher lookup**: `tools/resourcedocsgen/pkg/publishers/publisher-names.json` maps display names (as in YAML) to canonical publisher IDs.

---

## Testing Strategy

### 8.1 Go Unit Tests

```bash
make test
# Runs: make test-infra test-preview-comment test-publish-agent-branch test-unpack-preview-site test-theme, then cd tools/resourcedocsgen && go test ./...
```

`test-theme` runs the theme's TypeScript unit tests (the OneTrust consent bridge, consent-gated YouTube embeds, and the Algolia insights gate). It needs both the root `yarn install` (for `jsdom`) and the theme `yarn install` (for `tsc`), so run `make ensure` before `make test`.

The Go tests also run in CI via `check-go.yml` for `tools/resourcedocsgen/`; `test-preview-comment`, `test-publish-agent-branch`, `test-unpack-preview-site` and `test-theme` run in the `lint-scripts` PR job.

### 8.2 Go Linting

```bash
make lint-go
# Runs golangci-lint in:
#   tools/resourcedocsgen/
```

Config: `.golangci.yml` (repo root).

golangci-lint version: **v2.1.6** (specified in both `mise.toml` and `check-go.yml`).

### 8.3 Markdown Linting

```bash
make lint-markdown
# Runs: scripts/lint/lint-markdown.js
```

Node version used in CI: 23.x (in `pull-request.yml` `lint-markdown` job).

### 8.4 Script Linting

```bash
yarn run lint
# Runs: eslint scripts && prettier scripts --check
```

Lints all files under `scripts/` with ESLint and Prettier. Config defined in the root ESLint and Prettier config files.

Node version used in CI: 23.x.

To auto-fix formatting:

```bash
yarn run format
# Runs: prettier scripts --write
```

### 8.5 Dark Logo Variants

```bash
make lint-dark-logos
# Runs: python3 scripts/generate-dark-logos.py --check
```

The dark-mode package marks under `themes/default/assets/fingerprinted/logos/pkg/` (`<name>-on-dark.svg`) are generated from their light siblings, so adding or replacing a local logo leaves them stale. The check is deterministic, offline and stdlib-only, and runs in PR CI as the `lint-dark-logos` job. Regenerate with:

```bash
python3 scripts/generate-dark-logos.py
```

Its sibling, `scripts/classify-external-logos.py`, decides which packages with a third-party `logo_url` need a light chip in dark mode and writes `themes/default/data/registry/external_logo_treatment.yaml`. It downloads every external logo (and shells out to macOS `sips` for non-PNG rasters), so it is **not** wired into CI — run it by hand after adding a package with a `logo_url`, or when a vendor changes their logo. Its `--check` mode exits 2, rather than claiming the file is stale, if any logo could not be measured.

### 8.6 Provider API Docs Tests

```bash
make test_provider_api_docs
# Runs: scripts/ci/run-provider-tests.sh
```

Requires: `ensure`, `build-assets`, and `bin/resourcedocsgen` to have been built. Runs in PR CI as the `test-provider-api-docs` job.

Node version in CI: 23.x. Go version: stable (latest).

### 8.7 Browser Tests (Cypress)

**Config**: `cypress.config.js` — default base URL is `http://localhost:1313`. Specs live in `cypress/e2e/`.

**Reporters**: `cypress-multi-reporters` (config in `reporter-config.json`).

`scripts/run-browser-tests.sh <base-url> <specs> [retries]` runs one spec, or a comma-separated list, relative to `cypress/e2e/`. Every spec runs somewhere in CI:

| Spec | Runs in | Against |
|---|---|---|
| `site.cy.js`, `structured-data.cy.js` | The smoke test after each S3 upload: the `preview-test` job for PR previews and `/preview` (in `pull-request.yml` and `community-package-preview-command.yml`), and the `smoke-test` job for production and testing deploys | The deployed S3 website URL |
| `test-provider-api-docs.cy.js` | The `test-provider-api-docs` PR job (`make test_provider_api_docs`, see 8.6) | A local Hugo server |
| `opentofu-contract.cy.js` | `run-browser-tests.yml`, daily at 2:00 PM UTC | The live OpenTofu search API (the specs in `site.cy.js` stub it) |

Don't point a large spec at `https://www.pulumi.com`. The CloudFront WAF blocks an IP after 500 requests in 5 minutes, and the distribution serves that block as the site's 404 page, so it looks like missing pages rather than rate limiting.

#### 8.7.1 API Docs Crawl (mocha)

```bash
make run-browser-tests
# Runs: scripts/run-api-docs-tests.sh
```

Despite the target name, this is not Cypress. It downloads the current production registry bucket to `public/` and runs the mocha suite in `scripts/tests/` over every package's API docs. It runs daily in `run-browser-tests.yml`, after the Cypress step, and takes roughly 40–60 minutes.

### 8.8 Link Checking

```bash
make check_links
# Runs: yarn run check-links
# Which runs: node scripts/link-checker/check-links.js "https://www.pulumi.com/registry" 2
```

- Fetches the sitemap from `https://www.pulumi.com/registry/sitemap.xml`.
- Excludes API docs pages, SDK reference pages, and install/versions pages.
- Uses `broken-link-checker` with `filterLevel: 1` and GET requests.
- Up to 2 retries if broken links are found.
- Filters transient and bot-protection failures (`excludeAcceptable()`): all `429`s, `502`/`503`, and `401`/`403` on external hosts, among others. Known-noisy hosts (Maven Central, npm, Docker Hub, status pages, GitHub's own chrome on `github.com/pulumi/pulumi`) are in `getDefaultExcludedKeywords()`.
- Writes `.broken-links.json` (`{ generated, internal, external }`) at the repo root. In CI, `check-links.yml` feeds that file to the `fix-broken-links` skill, whose fixes become a PR; see the workflow section above.
- Many known-flaky domains are excluded (LinkedIn, YouTube, Twitter, etc.).

Runs every Monday at 3:00 PM UTC in CI.

---

## Environment & Secret Management

### 9.1 Pulumi ESC

**Environments**: `pulumi/github-secrets/pulumi-registry` and `pulumi/github-secrets/pulumi-registry-pr`

A workflow run on any branch can open whatever the OIDC trust policy lets this repository open, whatever the workflow file says, because the branch controls the workflow file. So the secrets are split by who can reach them:

- `pulumi-registry-pr` holds only what branch runs need: `REGISTRY_MIRROR_TOOLS_TOKEN`, a read-only token for the private `registry-mirror-tools` module, and `SLACK_WEBHOOK_URL`. Pull request runs, `test-ci-scripts.yml`, `testing-deploy.yml`, `/preview`, and the `build-mirror-tools` action open it.
- `pulumi-registry` holds the rest, including `PULUMI_BOT_TOKEN` and `PULUMI_ACCESS_TOKEN`, and is for workflows meant to run only on `master`. Several of them also have `workflow_dispatch`, so a branch can run its own copy: only the OIDC trust policy, which should let only `master` runs open this environment, keeps those runs out. Don't open it from a job that's meant to run on other branches.

`testing-deploy.yml`'s release job deploys with the Pulumi Cloud token its OIDC login returns, so the token's team needs access to the testing stack and the stacks it references.

Every workflow that reads ESC (all but `pull-request-closed.yml` and `claude.yml`, which read none) uses OIDC token exchange to authenticate with Pulumi ESC — no long-lived secrets are stored in GitHub Actions secrets directly (except for `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` used in the testing environment for PR preview deploys).

Each job that reads secrets runs `pulumi/auth-actions` to exchange its OIDC token for a Pulumi organization token, then passes that token to `pulumi/esc-action`. The job needs `id-token: write`. The auth step sets `export-environment-variables: false` so the token is available only to the ESC step, not to later steps in the job:

```yaml
- name: Authenticate to Pulumi Cloud
  id: pulumi-auth
  uses: pulumi/auth-actions@<sha> # v2.x.y
  with:
    organization: pulumi
    requested-token-type: urn:pulumi:token-type:access_token:organization
    export-environment-variables: false
- name: Fetch secrets from ESC
  id: esc-secrets
  uses: pulumi/esc-action@<sha> # v4.x.y
  with:
    pulumi-access-token: ${{ steps.pulumi-auth.outputs.pulumi-access-token }}
```

The environment and the variables to export come from workflow-level environment variables. `pulumi/esc-action` v4 requires the full `<org>/<project>/<environment>` name:

```yaml
ESC_ACTION_ENVIRONMENT: pulumi/github-secrets/pulumi-registry
ESC_ACTION_EXPORT_ENVIRONMENT_VARIABLES: false  # (or a specific mapping)
```

`pulumi/esc-action` v4 doesn't install the Pulumi CLI. Jobs that run `pulumi` (`push.yml`, `testing-deploy.yml`, `publish.yml`) install it with `pulumi/actions`.

### 9.2 Environment Variables Reference

| Variable | Source | Used in | Purpose |
|---|---|---|---|
| `PULUMI_ACCESS_TOKEN` | ESC (`pulumi-registry`) | production release, publish, scheduled bucket cleanup | Authenticate with Pulumi Cloud (the test release uses its OIDC token instead) |
| `AWS_ACCESS_KEY_ID` | GitHub secret | preview (testing) | Initial AWS auth for testing environment |
| `AWS_SECRET_ACCESS_KEY` | GitHub secret | preview (testing) | Initial AWS auth for testing environment |
| `AWS_CI_ROLE_ARN` | ESC | preview | IAM role to assume in testing account |
| `GITHUB_TOKEN` | GitHub Actions | build, preview, PR-closed cleanup, metadata | GitHub API access |
| `PULUMI_BOT_TOKEN` | ESC (`pulumi-registry`) | publish, metadata PRs, link-check PRs | Bot token for PR creation |
| `REGISTRY_MIRROR_TOOLS_TOKEN` | ESC (`pulumi-registry-pr`) | registry-mirror tools build (prepare, test deploy, publish, `preview-mirror-tools` in PR previews and `/preview`, `test-ci-scripts.yml`) | Read-only access to the private tools module |
| `ALGOLIA_APP_ID` | GitHub var | build, preview | Algolia application ID |
| `ALGOLIA_APP_SEARCH_KEY` | GitHub var | build, preview | Algolia public search key |
| `PULUMI_STACK_NAME` | GitHub var | release, scheduled bucket cleanup | Pulumi stack to select (e.g., `pulumi/registry/production`) |
| `PULUMI_DOCS_STACK_NAME` | GitHub var | release | Pulumi docs stack reference |
| `DEPLOYMENT_ENVIRONMENT` | GitHub var | build, scheduled bucket cleanup | e.g., `testing` or `production` |
| `NODE_OPTIONS` | Hardcoded | build, browser tests | `--max_old_space_size=8192` |
| `SLACK_ACCESS_TOKEN` | ESC | link check, cleanup | Slack Web API token for posting messages |
| `SLACK_WEBHOOK_URL` | ESC (both) | notify jobs | Slack incoming webhook for failure alerts |
| `ASSET_BUNDLE_ID` | `build.sh` (computed) | Hugo templates | Unique suffix for CSS/JS cache-busting |
| `PACKAGE_CONTENT_BOUNDARY` | `build.sh` (random per build) | Hugo templates (`getenv`), `clean-site` | Value of the markers around package page content (section 4.4.1) |
| `PACKAGE_HTML_ENFORCE` | Optional | `build.sh` | `community` (default), `all` or `none`: which packages' pages `clean-site` rewrites |
| `CSS_BUNDLE` / `JS_BUNDLE` | `build.sh` (computed) | Hugo templates | Paths to versioned asset bundles |

### 9.3 Tool Version Matrix

| Tool | `mise.toml` | `pull-request.yml` (preview) | `push.yml` (production) | `testing-deploy.yml` |
|---|---|---|---|---|
| Node.js | 26.15.0 | 26.15.0 | 26.15.0 | 26.15.0 |
| Go | 1.26.10 | `tools/resourcedocsgen/go.mod` | `tools/resourcedocsgen/go.mod` | `tools/resourcedocsgen/go.mod` |
| Hugo | 0.169 | 0.169.0 | 0.169.0 | 0.169.0 |
| golangci-lint | 2.10.1 | v2.10.1 (check-go.yml) | — | — |
| s5cmd | — | v2.3.0 | v2.3.0 | v2.3.0 |

Note: `mise.toml` and every CI workflow use Node 26.15.0.

---

## Scheduled & Maintenance Tasks

| Task | Schedule (UTC) | Workflow | Key Command |
|---|---|---|---|
| Community package metadata check | 5:30 AM + 5:30 PM daily | `generate-package-metadata.yml` | `python generate_package_list.py` → `resourcedocsgen pkgversion` / `metadata from-github` |
| Link check | 3:00 PM every Monday | `check-links.yml` | `make check_links` |
| Browser tests (scheduled) | 2:00 PM daily | `run-browser-tests.yml` | `make run-browser-tests` |
| Stale bucket cleanup | 3:00 PM daily | `bucket-cleanup.yml` | `make ci_bucket_cleanup` |
| Stale preview cleanup | 3:30 PM daily | `bucket-cleanup-testing.yml` | `scripts/ci/remove-buckets.sh pr` |
| Package repo URL drift | 2:00 PM every Monday | `repo-url-audit.yml` | `scripts/ci/repo_url_audit.py` |

---

## Troubleshooting

### Hugo version mismatch

**Symptom**: Build fails with template errors or unexpected output.

**Fix**: Ensure you are using Hugo 0.169 extended. Check with `hugo version`. If using mise: `mise install` will install the correct version. Ensure you have the **extended** variant (required for SCSS processing).

### Node out-of-memory error

**Symptom**: Node process killed during build with `FATAL ERROR: Reached heap limit`.

**Fix**: Set the Node memory limit before running the build:

```bash
export NODE_OPTIONS="--max_old_space_size=8192"
make build
```

This is set automatically in CI. If local builds still fail, consider increasing the value or ensuring adequate system RAM (32 GB+ recommended for full builds).

### PR preview not posting

**Symptom**: PR has no preview comment; no preview jobs ran.

**Cause**: PRs from forks do not have access to repository secrets. The preview jobs are skipped for them.

**Fix**: This is expected behavior for fork PRs. If you need a full preview, merge the fork into a branch on the upstream repo.

### `resourcedocsgen` schema fetch failure

**Symptom**: `resourcedocsgen docs registry` exits with a non-zero status; error mentions a specific provider.

**Cause**: The provider's schema URL (in its YAML file under `themes/default/data/registry/packages/`) may be unreachable, or the `version` field may reference a tag that does not exist in the provider's GitHub repo.

**Fix**: Check the YAML file for the failing provider. Verify that the version tag exists on the provider's GitHub repo and that the schema file path is correct.

### S3 bucket cleanup failures

**Symptom**: `bucket-cleanup.yml` or `bucket-cleanup-testing.yml` fails or leaves stale buckets.

**Cause**: The lifecycle policy approach means buckets are not immediately deleted. The 2-step process (apply lifecycle → wait 48h → delete) is intentional. Buckets that have been in cleanup state for 7+ days will cause the cleanup script to exit non-zero.

**Fix**: Manually inspect and delete the affected bucket via AWS console or CLI. Remove the associated SSM parameter.

### Pulumi stack selection failure

**Symptom**: `scripts/ci/login.sh` fails with "stack not found" or similar.

**Cause**: `PULUMI_STACK_NAME` environment variable is not set or does not match an available stack.

**Fix**: Ensure `PULUMI_STACK_NAME` is set correctly in the GitHub Actions environment variables for the relevant environment (testing or production). The stack must exist in the Pulumi Cloud org. Run `pulumi -C infrastructure stack ls` locally (with correct credentials) to confirm available stacks.

### `push-registry.py` publisher not found

**Symptom**: `push-registry.py` raises `Exception: Missing publisher entry for "<publisher-name>"`.

**Cause**: A package YAML file references a `publisher` display name that is not listed in `tools/resourcedocsgen/pkg/publishers/publisher-names.json`.

**Fix**: Add the publisher to `publisher-names.json` with the correct canonical identifier, or update the package YAML to use an already-registered publisher name.

---

## Pulumi Cloud Service Integration

### 12.1 Two Parallel Systems

The Pulumi Registry is actually **two separate but tightly coupled systems** that must remain in sync:

| System | URL | Primary Consumer | Data Source |
|---|---|---|---|
| **Static Hugo site** | `pulumi.com/registry` | Humans (browser) | YAML files in `themes/default/data/registry/packages/` |
| **Pulumi Cloud Registry API** | `api.pulumi.com/api/registry` | Pulumi CLI (`pulumi up`, `pulumi package add`) | Pulumi Cloud database (populated via `pulumi package publish`) |

These two systems are **not the same thing and do not share a data store**. The static site is rebuilt from YAML files on every push to `master`; it does not query the Pulumi Cloud API at runtime. The Pulumi Cloud API is a live service that stores package metadata independently.

The bridge between them is the publish workflow (`publish.yml`) that runs on every push to `master`: `scripts/ci/publish_to_registry.py` primarily, with `scripts/ci/push-registry.py` as a fallback if that fails. Either one publishes new package versions to the Pulumi Cloud API.

```
YAML files in repo                            Pulumi Cloud Registry API
(source of truth for                          (source of truth for CLI
 the static Hugo site)                         package resolution)
        │                                               │
        │  publish_to_registry.py, or push-registry.py  │
        │  if that fails (both on production push)      │
        └──────────────────────────────────────────────►│
                  registry-mirror-publish, or           │
                  pulumi package publish                │
```

**Consequence**: If publication fails on a particular package, the Hugo site will show the package correctly but the Pulumi CLI will not be able to resolve it. The two systems can drift. Both publish steps are `continue-on-error: true`, so a failure of either leaves the workflow green — only the Slack notification to `#registry-ops`, which fires when *both* fail, surfaces it.

**Consequence**: The static site does not support version browsing (no "select a version" dropdown) because Hugo generates a fixed set of pages from a fixed set of YAML files. Versioned snapshots (e.g., `aws-v6`) are implemented as entirely separate YAML files, separate Hugo pages, and separate API publication entries — not as a first-class versioned concept.

---

### 12.2 How the Publishers Bridge Them

On every push to `master`, `publish.yml` runs `scripts/ci/publish_to_registry.py`, which reads the package YAMLs changed by the push, turns each into a `{source}/{publisher}/{name}@{version}` spec, and pipes those through `registry-mirror-discover | registry-mirror-publish`.

If that step fails, `scripts/ci/push-registry.py` runs as the legacy fallback. It sweeps every package rather than just the changed ones:

1. Reads every YAML file from `themes/default/data/registry/packages/`.
2. For each package, queries `GET /api/registry/packages/{source}/{publisher}/{name}/versions/{version}` to check whether this exact version already exists in the API.
3. If it does **not** exist (404):
   - Downloads the provider schema JSON from the URL in the YAML file.
   - Corrects the `version` field in the schema if it is absent or inconsistent with the YAML.
   - Runs `pulumi package publish <schema.json> --readme <_index.md> --source <source> --publisher <publisher>` to register the version.
4. If it **does** exist (200): no-op.
5. Skips deprecated packages, `azure-native-v*` aliases, and `aws-v*` legacy versioned packages.

**On PRs**: the `test-live-publish` CI job runs `publish_to_registry.py --validate-all`, which turns every package YAML into a publish spec and reports the ones it cannot — catching an unparseable YAML, a missing version or publisher, or a publisher absent from `publisher-names.json`. It publishes nothing and never contacts the production API. `push-registry.py` does not run on PRs at all.

**Required credential**: `PULUMI_ACCESS_TOKEN` must be set. This is sourced from Pulumi ESC in CI.

---

### 12.3 Pulumi Cloud Roles Summary

Pulumi Cloud plays **four distinct roles** in this system:

| Role | Mechanism | Purpose |
|---|---|---|
| **Registry API** | `api.pulumi.com/api/registry` | Stores published package versions; queried by the Pulumi CLI for package and plugin resolution |
| **Secrets / ESC** | `github-secrets/pulumi-registry` (master) and `github-secrets/pulumi-registry-pr` (branch runs) environments | Provides CI secrets (tokens, keys) via OIDC; eliminates long-lived secrets in GitHub |
| **IaC State Backend** | `pulumi/registry/testing` and `pulumi/registry/production` stacks | Stores Terraform-like state for the AWS infrastructure (CloudFront, S3, policies) managed by `infrastructure/index.ts` |
| **Stack References** | `pulumi/dwh-workflows-*` stacks | Exposes runtime service URLs and IAM role ARNs as stack outputs, consumed by the build and deploy pipeline |

