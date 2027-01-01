.PHONY: clean
clean:
	./scripts/clean.sh

.PHONY: ensure
ensure:
	./scripts/ensure.sh
	$(MAKE) sync-icons

.PHONY: lint
lint: lint-go lint-markdown lint-dark-logos
	yarn run lint

# The `-on-dark.svg` package marks are generated, so a new or replaced logo silently
# leaves them stale. This check is deterministic and offline, so it belongs here;
# its sibling scripts/classify-external-logos.py needs the network and is not run by
# `make lint`. See the "Dark Mode" section of AGENTS.md.
.PHONY: lint-dark-logos
lint-dark-logos:
	python3 ./scripts/generate-dark-logos.py --check

.PHONY: lint-markdown
lint-markdown: lint-shortcode-delimiters
	./scripts/lint/lint-markdown.js

# The auto-generated provider _index.md pages are skipped by the front-matter
# linter, yet a single malformed shortcode delimiter there fails the whole site build.
.PHONY: lint-shortcode-delimiters
lint-shortcode-delimiters:
	./scripts/lint/check-shortcode-delimiters.js

.PHONY: lint-go
lint-go: lint-resourcedocsgen

.PHONY: lint-resourcedocsgen
lint-resourcedocsgen:
	cd tools/resourcedocsgen/ && golangci-lint run --config ../../.golangci.yml

.PHONY: test
test: test-infra test-preview-comment test-publish-agent-branch test-unpack-preview-site test-list-buckets test-theme
	cd ./tools/resourcedocsgen && go test ./...

.PHONY: test-infra
test-infra:
	cd infrastructure && node --test redirects.test.js

# Unit tests for the OneTrust consent bridge and consent-gated YouTube embeds. jsdom comes
# from the root package.json, so the root and theme `yarn install`s must both have run.
.PHONY: test-theme
test-theme:
	yarn --cwd ./themes/default/theme run test

# Covers the URL mapping behind the pinned preview comment in scripts/ci/sync.sh. Offline
# and dependency-free, so it runs alongside the script linter in PR CI.
.PHONY: test-preview-comment
test-preview-comment:
	./scripts/ci/test-preview-comment.sh

# Covers the archive checks the PR preview deploy job runs before it unpacks the built site.
.PHONY: test-unpack-preview-site
test-unpack-preview-site:
	./scripts/ci/test-unpack-preview-site.sh

# Covers which buckets scripts/ci/list-buckets.sh reports as deletable. Offline: aws and curl are stubbed.
.PHONY: test-list-buckets
test-list-buckets:
	./scripts/ci/test-list-buckets.sh

# Covers the checks the check-links workflow applies before pushing the agent's branch.
.PHONY: test-publish-agent-branch
test-publish-agent-branch:
	node --test scripts/ci/publish-agent-branch.test.js

.PHONY: build
build: build-assets
	node scripts/apply-fixes.js
	hugo 2>&1 | grep -v -e 'WARN .* REF_NOT_FOUND'
	node scripts/split-sitemap.js

HUGO_SERVE := hugo serve --buildDrafts --buildFuture --ignoreVendorPaths="github.com/pulumi/registry/**/*" 2>&1 | grep -v -e 'WARN .* REF_NOT_FOUND'

HELPMAKEGO_VERSION := v0.1.0
HELPMAKEGO := bin/${HELPMAKEGO_VERSION}/helpmakego

# Ensure that `helpmakego` is installed at ${HELPMAKEGO} before it is used to resolve targets.
#
# This has the side effect of ensuring that the `bin` directory is present.
_ := $(shell if ! [ -x ${HELPMAKEGO} ]; then \
	GOBIN=$(shell pwd)/bin/${HELPMAKEGO_VERSION} go install github.com/iwahbe/helpmakego@${HELPMAKEGO_VERSION}; \
	fi \
)

# clean-site runs on Hugo's output, so its sources don't change the generated docs.
DOCSGEN_SRC_HASH := $(shell find tools/resourcedocsgen \( -name '*.go' -o -name '*.tmpl' -o -name 'go.sum' \) -not -path '*/pkg/pagehtml/*' -not -name 'clean_site*.go' | sort | xargs sha256sum | sha256sum | cut -d' ' -f1)

bin/resourcedocsgen: $(shell ${HELPMAKEGO} tools/resourcedocsgen)
	go build -C tools/resourcedocsgen -ldflags "-X github.com/pulumi/registry/tools/resourcedocsgen/cmd/docs.sourceHash=$(DOCSGEN_SRC_HASH)" -o ../../bin ./...

# Generate API docs for all packages, then versioned docs for blessed packages.
# Set SKIP_VERSIONED_DOCS=1 to skip versioned docs generation (e.g. when running in a parallel CI job).
# Set RESOURCEDOCSGEN_FAIL_ON_SKIP=1 to fail when any package's docs can't be generated, instead of skipping it.
# A skipped package's docs are regenerated from the schema at RESOURCEDOCSGEN_DEPLOYED_SCHEMA_URL ({name} is the
# package name), so it keeps the docs the live site has, and the version in its package YAML is set to match.
# Set it empty to turn that off.
RESOURCEDOCSGEN_DEPLOYED_SCHEMA_URL ?= https://www.pulumi.com/registry/packages/{name}/schema.json
.PHONY: api-docs
api-docs: bin/resourcedocsgen
	bin/resourcedocsgen docs registry \
		--baseDocsOutDir ./themes/default/content/registry/packages \
		--basePackageTreeJSONOutDir ./themes/default/static/registry/packages/navs \
		--baseSchemasOutDir ./themes/default/static/registry/packages \
		--baseLLMDocsOutDir ./llm-docs-out/registry/packages \
		$(if $(filter 1,$(RESOURCEDOCSGEN_FAIL_ON_SKIP)),--failOnSkip) \
		$(if $(RESOURCEDOCSGEN_DEPLOYED_SCHEMA_URL),--deployedSchemaURL '$(RESOURCEDOCSGEN_DEPLOYED_SCHEMA_URL)')
	$(if $(SKIP_VERSIONED_DOCS),,./scripts/generate-versioned-docs.sh)

# Generate the API docs for `content/registry/packages/<pkg>`, where <pkg> is the name of
# the package to be handed off to resourcedocsgen.
.SECONDEXPANSION: # Needed for content/registry/packages/% to have dependencies that reference %.
api-docs/%: .make/content/registry/packages/$$*/api-docs ;
.make/content/registry/packages/%/api-docs: bin/resourcedocsgen \
				themes/default/data/registry/packages/%.yaml \
				scripts/generate-versioned-docs.sh \
				$$(wildcard themes/default/content/registry/packages/%/*)
	@if [ -L ./content/registry/packages/$* ]; then rm ./content/registry/packages/$*; fi
	@if [ -L ./static/registry/packages/navs/$*.json ]; then rm ./static/registry/packages/navs/$*.json; fi
	bin/resourcedocsgen docs registry \
		--baseDocsOutDir ./content/registry/packages \
		--basePackageTreeJSONOutDir ./static/registry/packages/navs \
		--baseSchemasOutDir ./static/registry/packages \
		--baseLLMDocsOutDir ./llm-docs-out/registry/packages \
		$*
	$(if $(SKIP_VERSIONED_DOCS),,CONTENT_DIR=$(CURDIR)/content/registry/packages STATIC_DIR=$(CURDIR)/static/registry/packages ./scripts/generate-versioned-docs.sh $*)
	@mkdir -p "$(@D)"
	@touch $@

# Run hugo locally, ignoring REF_NOT_FOUND warnings
.PHONY: serve
serve:
	${HUGO_SERVE}

# pull-request.yml runs the build in a job with no credentials, then ci-pull-request with
# them on the public/ the build produced.
.PHONY: ci-pull-request-build
ci-pull-request-build: ensure
	./scripts/ci/pull-request-build.sh

.PHONY: ci-pull-request
ci-pull-request:
	./scripts/ci/pull-request.sh

.PHONY: ci-pull-request-closed
ci-pull-request-closed:
	./scripts/ci/pull-request-closed.sh

.PHONY: ci-scheduled
ci-scheduled:
	./scripts/ci/scheduled.sh

.PHONY: ci-build-site
ci-build-site: ensure
	./scripts/ci/build-site.sh

.PHONY: serve-assets
serve-assets:
	yarn --cwd ./themes/default/theme run start

.PHONY: serve-all
serve-all:
	./node_modules/.bin/concurrently --kill-others -r "${HUGO_SERVE}" "yarn --cwd ./themes/default/theme run start"

.PHONY: sync-icons
sync-icons:
	node scripts/sync-icons.js

.PHONY: build-icon-sprite
build-icon-sprite:
	node scripts/build-icon-sprite.js

.PHONY: fetch-github-stars
fetch-github-stars:
	node scripts/fetch-github-stars.js

.PHONY: build-assets
build-assets: ensure build-icon-sprite fetch-github-stars
	yarn --cwd ./themes/default/theme run build

.PHONY: ci_bucket_cleanup
ci_bucket_cleanup:
	./scripts/ci/bucket-cleanup.sh

.PHONY: check_links
check_links: ensure
	yarn run check-links

.PHONY: test_provider_api_docs
test_provider_api_docs: ensure build-assets bin/resourcedocsgen
	./scripts/ci/run-provider-tests.sh

.PHONY: run-browser-tests
run-browser-tests: ensure
	./scripts/run-api-docs-tests.sh
