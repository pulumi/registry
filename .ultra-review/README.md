# Ultra review: pulumi/registry data

The ultra review (Eon's `/review ultra`) is a multi-agent PR review that ends in a risk level and a route: back to the author, to a person, or would merge. Its engine lives in the `ultra-review` skill of Pulumi's internal skills repository. This directory holds only what is specific to this repository.

Eon runs ultra on a public repository only when that repository opts in, by setting its own default review kind to ultra in Eon's settings. Until then, every review here is Eon's medium review, and this directory changes nothing. On this repository Eon comments but never approves: people approve.

| Path | What |
|---|---|
| `profile.json` | This repository's tuning, below |
| `seats/docs.md` | The docs seat's defect gate |
| `seats/docs-polish.md` | The docs seat's polish gate (advisory) |

What `profile.json` sets, and why:

- **Docs seat.** Runs on a change that touches Markdown (`*.md`, including package landing pages) or a package YAML, on Sonnet. It holds registry docs to the same standard as `pulumi/docs`: it reads the Pulumi brand guide (terminology, writing style, voice and tone) and `pulumi/docs`'s style guide, content rules, review rules, fact-check criteria and prose rules, which the profile lists under `references`. The review fetches them when it starts, so the seat always judges against the current versions; it fetches only public documents, anonymously. It holds a change back only for a hand-edit to a generated landing page, a claim the checkout contradicts, a retired or wrong product name, positioning those rules forbid, Markdown that renders wrong, links that will break, recommending something not meant for new work, or a secret in published content. Voice, headings, terms and prose are polish, from a separate advisory gate: at most five nits, which never hold a change. `seats/docs.md` and `seats/docs-polish.md` have the rules.
- **No QA seat.** The profile has no `qa` block, so no review stands the site up or opens a preview.
- **Sensitive paths.** The engine's default path rules read words like `vault`, `secrets` or `auth` in file names as security code, and several package YAMLs have those names. This profile replaces them with one rule: everything under `.github/` is `secrets` (workflows run with deploy and publish credentials), which the engine always rates HIGH, issue templates and action pin bumps included. `infrastructure/` and `scripts/` are left to the deploy bright line below (the site build calls scripts outside `scripts/ci/` too, such as the search index and redirects).
- **Bright lines** (always a person): an edit to an existing file among the review's own rules or the agents' instructions (this directory, `.claude/`, `REVIEW.md`, `AGENTS.md`, `CLAUDE.md`), though adding or deleting one isn't held, as with every bright line; an edit to the workflows, scripts or infrastructure that deploy the live site and publish to the registry service; a change to a package's `publisher` or `repo_url`, which the `check-publish` job already holds for two approvals (`docs/architecture.md`). `schema_file_url` is left out on purpose: every version bump rewrites it, so the line would fire on nearly every package PR.
- **Routine.** pulumi-bot's "Publish Package Metadata" PRs are release promotions: only the risk agent runs, and the review leaves them to a person. A dependency pin bump gets the light seat set. Reviewability is off, as on Pulumi's other repositories.
- **Generated files** left out of the diff the seats read: `yarn.lock`, `go.sum`, the external logo treatment data, and the generated `-on-dark.svg` logos. Package landing pages are not on this list, so the docs seat sees a hand-edit to one.
- **Risk table, ship policy and PR rules** match Pulumi's other repositories: the bounded and broad revertible cells are MED, the intent binding, and `what_breaks`.

A review reads `profile.json` as committed at the PR's base, so a PR that edits it is judged by the old rules, and the new ones apply from the next PR.
