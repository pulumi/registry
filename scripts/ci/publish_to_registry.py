#!/usr/bin/env python3
"""
Publish changed packages to the Pulumi registry using registry-mirror-tools.

Runs registry-mirror-discover and registry-mirror-publish with retry logic.
Falls back to push-registry.py on failure.

Install the pinned dependencies first:
    uv pip install --require-hashes --requirement scripts/ci/requirements.txt

Usage:
    python3 scripts/ci/publish_to_registry.py
    python3 scripts/ci/publish_to_registry.py --dry-run

publish.yml runs it in two steps, so the step that publishes needs only the standard library:
    python3 scripts/ci/publish_to_registry.py --plan-out plan.json
    python3 scripts/ci/publish_to_registry.py --plan-in plan.json
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

REGISTRY_MIRROR_TOOLS_COMMIT = "6d4ee709a4b2aebc8ebd66872ef14a1e773da8c5"
PUBLISHER_NAMES_RELPATH = "tools/resourcedocsgen/pkg/publishers/publisher-names.json"
SPEC_PATTERN = re.compile(r"[a-z0-9-]+/[A-Za-z0-9._-]+/[A-Za-z0-9._-]+@[A-Za-z0-9._+-]+")

@dataclass
class Config:
    repo_root: Path
    max_retries: int = 3
    initial_backoff: int = 10
    max_backoff: int = 30
    dry_run: bool = False


def commit_exists(repo_root: Path, rev: str) -> bool:
    result = subprocess.run(
        ["git", "cat-file", "-e", f"{rev}^{{commit}}"],
        cwd=repo_root,
        capture_output=True,
    )
    return result.returncode == 0


def get_changed_packages(repo_root: Path, base: str = "HEAD~1") -> list[str]:
    """Get list of changed package YAML files from git diff."""
    try:
        result = subprocess.run(
            ["git", "diff", "--name-only", base, "HEAD", "--",
             "themes/default/data/registry/packages/*.yaml"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=True,
        )
        return [f for f in result.stdout.strip().split("\n") if f]
    except subprocess.CalledProcessError:
        return []


def load_publishers(repo_root: Path) -> dict[str, str]:
    """Load publisher display name to slug mapping."""
    publishers_path = repo_root / PUBLISHER_NAMES_RELPATH
    with open(publishers_path) as f:
        return json.load(f)


def load_yaml_file(yaml_path: Path) -> dict | None:
    """Load and parse a YAML file, returning None on error."""
    import yaml

    try:
        with open(yaml_path) as f:
            return yaml.safe_load(f)
    except (OSError, yaml.YAMLError) as e:
        print(f"Error loading {yaml_path}: {e}")
        return None


class SpecResult:
    """Result of building a package spec."""

    def __init__(self, spec: str | None, error: str | None = None, skipped: bool = False):
        self.spec = spec
        self.error = error
        self.skipped = skipped


def build_package_spec(
    yaml_file: str,
    repo_root: Path,
    publishers: dict[str, str],
) -> SpecResult:
    """Build a package spec string from a YAML file path.

    Returns a SpecResult with:
    - spec set if successful
    - skipped=True for expected skips (legacy, deprecated)
    - error set for unexpected failures that should cause the workflow to fail
    """
    yaml_path = repo_root / yaml_file
    if not yaml_path.exists():
        return SpecResult(None, error=f"{yaml_file} does not exist")

    pkg = yaml_path.stem

    if pkg.startswith("azure-native-v") or pkg.startswith("aws-v"):
        return SpecResult(None, skipped=True)

    data = load_yaml_file(yaml_path)
    if data is None:
        return SpecResult(None, error=f"Failed to parse {yaml_file}")

    version = data.get("version")
    publisher_display = data.get("publisher")
    schema_url = data.get("schema_file_url")

    if data.get("deprecated"):
        return SpecResult(None, skipped=True)

    if not version:
        return SpecResult(None, error=f"{yaml_file} has no version field")

    if not publisher_display:
        return SpecResult(None, error=f"{yaml_file} has no publisher field")

    if publisher_display not in publishers:
        return SpecResult(None, error=(
            f'{yaml_file} has publisher "{publisher_display}", which is not in '
            f"{PUBLISHER_NAMES_RELPATH}"
        ))

    publisher = publishers[publisher_display]
    source = "opentofu" if schema_url and "opentofu" in schema_url else "pulumi"
    version = version.lstrip("v")

    return SpecResult(f"{source}/{publisher}/{pkg}@{version}")


def build_specs(changed_files: list[str], repo_root: Path) -> tuple[list[str], list[str]]:
    """Build package specs from changed YAML files.

    Returns a tuple of (specs, errors) where errors are messages for packages
    that failed to parse unexpectedly.
    """
    publishers = load_publishers(repo_root)
    specs = []
    errors = []
    for yaml_file in changed_files:
        result = build_package_spec(yaml_file, repo_root, publishers)
        if result.spec:
            specs.append(result.spec)
        elif result.error:
            errors.append(result.error)
    return specs, errors


def ensure_tools_installed(repo_root: Path) -> tuple[Path, Path]:
    """Install registry-mirror-tools if not present."""
    bin_dir = repo_root / "bin"
    bin_dir.mkdir(exist_ok=True)

    discover_bin = bin_dir / "registry-mirror-discover"
    publish_bin = bin_dir / "registry-mirror-publish"

    env = os.environ.copy()
    env["GOBIN"] = str(bin_dir)
    env["GOPRIVATE"] = "github.com/pulumi"

    for tool, bin_path in [("registry-mirror-discover", discover_bin),
                           ("registry-mirror-publish", publish_bin)]:
        if not bin_path.exists():
            print(f"Installing {tool}...")
            subprocess.run(
                ["go", "install",
                 f"github.com/pulumi/registry-mirror-tools/cmd/{tool}@{REGISTRY_MIRROR_TOOLS_COMMIT}"],
                env=env,
                check=True,
            )

    return discover_bin, publish_bin


def publish_specs(
    specs: list[str],
    repo_root: Path,
    discover_bin: Path,
    publish_bin: Path,
    dry_run: bool = False,
) -> bool:
    """Run discover and publish pipeline for the given specs."""
    specs_input = "\n".join(specs)

    publish_cmd = [str(publish_bin), str(repo_root)]
    if dry_run:
        publish_cmd.append("--dry-run")

    discover = subprocess.Popen(
        [str(discover_bin), str(repo_root)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )

    publish = subprocess.Popen(
        publish_cmd,
        stdin=discover.stdout,
        text=True,
    )

    discover.stdin.write(specs_input)
    discover.stdin.close()
    discover.stdout.close()

    publish.wait()
    discover.wait()

    return discover.returncode == 0 and publish.returncode == 0


def publish_with_retry(specs: list[str], config: Config) -> bool:
    """Publish specs with exponential backoff retry.

    Assumes specs is non-empty. Returns True on success, False on failure.
    """
    discover_bin, publish_bin = ensure_tools_installed(config.repo_root)

    print("Packages to publish:")
    for spec in specs:
        print(f"  {spec}")
    print()

    backoff = config.initial_backoff
    for attempt in range(1, config.max_retries + 1):
        print(f"Attempt {attempt} of {config.max_retries}...")

        if publish_specs(specs, config.repo_root, discover_bin, publish_bin, config.dry_run):
            print("Successfully published packages")
            return True

        if attempt < config.max_retries:
            print(f"Publish failed, retrying in {backoff}s...")
            time.sleep(backoff)
            backoff = min(backoff * 2, config.max_backoff)

    print(f"Failed to publish after {config.max_retries} attempts")
    return False


def write_plan(path: Path, specs: list[str], errors: list[str]) -> None:
    """Record the specs to publish, and the packages that could not be turned into one."""
    with open(path, "w") as f:
        json.dump({"specs": specs, "errors": errors}, f, indent=2)
        f.write("\n")


def read_plan(path: Path) -> tuple[list[str], list[str]]:
    """Read a plan written by write_plan, refusing anything that is not a list of specs."""
    with open(path) as f:
        plan = json.load(f)

    if not isinstance(plan, dict):
        raise ValueError("the plan is not a JSON object")

    specs = plan.get("specs")
    errors = plan.get("errors")
    for name, value in (("specs", specs), ("errors", errors)):
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise ValueError(f"the plan's {name} is not a list of strings")

    for spec in specs:
        if not SPEC_PATTERN.fullmatch(spec):
            raise ValueError(f"{spec!r} is not a package spec")

    return specs, errors


def validate_all(repo_root: Path) -> int:
    package_dir = repo_root / "themes/default/data/registry/packages"
    yaml_files = sorted(str(p.relative_to(repo_root)) for p in package_dir.glob("*.yaml"))
    specs, errors = build_specs(yaml_files, repo_root)

    print(f"{len(yaml_files)} package YAML files, {len(specs)} publishable specs")
    if not errors:
        return 0

    print(f"\n{len(errors)} package(s) could not be turned into a publish spec:")
    for error in errors:
        print(f"  - {error}")
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Publish changed packages to the registry"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be published without actually publishing",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path(__file__).parent.parent.parent,
        help="Path to the registry repository root",
    )
    parser.add_argument(
        "--max-retries",
        type=int,
        default=3,
        help="Maximum number of retry attempts (default: 3)",
    )
    parser.add_argument(
        "--specs",
        nargs="*",
        help="Package specs to publish (default: detect from git diff)",
    )
    parser.add_argument(
        "--base",
        default="HEAD~1",
        help="Commit to diff HEAD against when detecting changed packages (default: HEAD~1)",
    )
    parser.add_argument(
        "--plan-out",
        type=Path,
        help="Write the specs to publish to this file and stop, without publishing",
    )
    parser.add_argument(
        "--plan-in",
        type=Path,
        help="Publish the specs in a file written by --plan-out",
    )
    parser.add_argument(
        "--validate-all",
        action="store_true",
        help="Build a spec for every package YAML and report errors without publishing",
    )
    args = parser.parse_args()

    if args.validate_all:
        return validate_all(args.repo_root.resolve())

    if not args.plan_out and not os.environ.get("PULUMI_API_URL"):
        print("Error: PULUMI_API_URL environment variable is required")
        return 1

    config = Config(
        repo_root=args.repo_root.resolve(),
        max_retries=args.max_retries,
        dry_run=args.dry_run,
    )

    errors = []
    specs = []
    if args.plan_in:
        try:
            specs, errors = read_plan(args.plan_in)
        except (OSError, ValueError) as e:
            print(f"Error reading {args.plan_in}: {e}")
            return 1
    elif args.specs:
        specs = args.specs
    else:
        if not commit_exists(config.repo_root, args.base):
            # Diffing a narrower range could report success while skipping packages, so fail and let the operator name the specs.
            print(
                f"Error: base commit {args.base} is not in the clone (force push?), "
                f"so the packages changed in {args.base}..HEAD can't be detected. "
                "Re-run publish.yml via workflow_dispatch with the changed packages as specs."
            )
            return 1
        changed_files = get_changed_packages(config.repo_root, args.base)
        if changed_files:
            print(f"Changed package files: {changed_files}")
            specs, errors = build_specs(changed_files, config.repo_root)
        else:
            print("No package YAML files changed")

    if args.plan_out:
        write_plan(args.plan_out, specs, errors)
        print(f"Wrote {len(specs)} spec(s) and {len(errors)} error(s) to {args.plan_out}")
        return 0

    if errors:
        print("Errors building package specs:")
        for error in errors:
            print(f"  - {error}")

    if specs:
        if not publish_with_retry(specs, config):
            print("registry-mirror-publish failed, push-registry.py will attempt fallback")
            return 1
    else:
        print("No packages to publish")

    if errors:
        print("Failing due to errors building some package specs")
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
