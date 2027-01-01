#!/usr/bin/env python3
"""Unit tests for publish_to_registry.py"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from publish_to_registry import (
    SPEC_PATTERN,
    Config,
    SpecResult,
    build_package_spec,
    build_specs,
    ensure_tools_installed,
    get_changed_packages,
    load_publishers,
    main,
    publish_with_retry,
    read_plan,
    validate_all,
    write_plan,
)


class TestGetChangedPackages(unittest.TestCase):
    @patch("publish_to_registry.subprocess.run")
    def test_returns_changed_files(self, mock_run):
        mock_run.return_value = MagicMock(
            stdout="themes/default/data/registry/packages/aws.yaml\n"
                   "themes/default/data/registry/packages/gcp.yaml\n",
            returncode=0,
        )

        result = get_changed_packages(Path("/repo"))

        self.assertEqual(result, [
            "themes/default/data/registry/packages/aws.yaml",
            "themes/default/data/registry/packages/gcp.yaml",
        ])

    @patch("publish_to_registry.subprocess.run")
    def test_returns_empty_on_no_changes(self, mock_run):
        mock_run.return_value = MagicMock(stdout="", returncode=0)

        result = get_changed_packages(Path("/repo"))

        self.assertEqual(result, [])

    @patch("publish_to_registry.subprocess.run")
    def test_returns_empty_on_git_error(self, mock_run):
        from subprocess import CalledProcessError
        mock_run.side_effect = CalledProcessError(1, "git")

        result = get_changed_packages(Path("/repo"))

        self.assertEqual(result, [])

    @patch("publish_to_registry.subprocess.run")
    def test_diffs_base_against_head(self, mock_run):
        mock_run.return_value = MagicMock(stdout="", returncode=0)

        get_changed_packages(Path("/repo"), "abc123")

        args = mock_run.call_args[0][0]
        self.assertEqual(args[:5], ["git", "diff", "--name-only", "abc123", "HEAD"])


class TestMainBase(unittest.TestCase):
    @patch.dict("os.environ", {"PULUMI_API_URL": "https://api.example.com"})
    @patch("publish_to_registry.get_changed_packages")
    @patch("publish_to_registry.commit_exists", return_value=False)
    def test_fails_when_base_missing_from_clone(self, mock_exists, mock_changed):
        with patch("sys.argv", ["publish_to_registry.py", "--base", "abc123"]):
            self.assertEqual(main(), 1)

        mock_changed.assert_not_called()

    @patch.dict("os.environ", {"PULUMI_API_URL": "https://api.example.com"})
    @patch("publish_to_registry.get_changed_packages", return_value=[])
    @patch("publish_to_registry.commit_exists", return_value=True)
    def test_diffs_against_supplied_base(self, mock_exists, mock_changed):
        with patch("sys.argv", ["publish_to_registry.py", "--base", "abc123"]):
            self.assertEqual(main(), 0)

        self.assertEqual(mock_changed.call_args[0][1], "abc123")


class TestPlan(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.plan_path = Path(self.scratch.name) / "plan.json"

    def test_round_trips_specs_and_errors(self):
        specs = ["pulumi/pulumi/aws@7.1.0", "opentofu/hashicorp/random@3.6.0"]
        errors = ["themes/default/data/registry/packages/x.yaml has no version field"]

        write_plan(self.plan_path, specs, errors)

        self.assertEqual(read_plan(self.plan_path), (specs, errors))

    def test_refuses_an_entry_that_is_not_a_spec(self):
        for entry in ["--dry-run", "pulumi/pulumi/aws", "pulumi/pulumi/aws@7.1.0 extra", ""]:
            self.plan_path.write_text(json.dumps({"specs": [entry], "errors": []}))
            with self.assertRaises(ValueError, msg=entry):
                read_plan(self.plan_path)

    def test_refuses_a_plan_of_the_wrong_type(self):
        for plan in [[], {"specs": "pulumi/pulumi/aws@7.1.0", "errors": []}, {"specs": []}]:
            self.plan_path.write_text(json.dumps(plan))
            with self.assertRaises(ValueError, msg=plan):
                read_plan(self.plan_path)

    @patch("publish_to_registry.publish_with_retry")
    @patch("publish_to_registry.build_specs")
    @patch("publish_to_registry.get_changed_packages")
    @patch("publish_to_registry.commit_exists", return_value=True)
    def test_plan_out_writes_the_plan_without_publishing(
        self, mock_exists, mock_changed, mock_build, mock_publish
    ):
        mock_changed.return_value = ["themes/default/data/registry/packages/aws.yaml"]
        mock_build.return_value = (["pulumi/pulumi/aws@7.1.0"], ["bad.yaml has no version field"])

        with patch("sys.argv", ["publish_to_registry.py", "--plan-out", str(self.plan_path)]):
            self.assertEqual(main(), 0)

        mock_publish.assert_not_called()
        self.assertEqual(
            read_plan(self.plan_path),
            (["pulumi/pulumi/aws@7.1.0"], ["bad.yaml has no version field"]),
        )

    @patch("publish_to_registry.publish_with_retry")
    @patch("publish_to_registry.get_changed_packages", return_value=[])
    @patch("publish_to_registry.commit_exists", return_value=True)
    def test_plan_out_writes_an_empty_plan_when_nothing_changed(
        self, mock_exists, mock_changed, mock_publish
    ):
        with patch("sys.argv", ["publish_to_registry.py", "--plan-out", str(self.plan_path)]):
            self.assertEqual(main(), 0)

        self.assertEqual(read_plan(self.plan_path), ([], []))

    @patch("publish_to_registry.commit_exists", return_value=False)
    def test_plan_out_fails_when_base_missing_from_clone(self, mock_exists):
        argv = ["publish_to_registry.py", "--base", "abc123", "--plan-out", str(self.plan_path)]
        with patch("sys.argv", argv):
            self.assertEqual(main(), 1)

        self.assertFalse(self.plan_path.exists())

    @patch.dict("os.environ", {"PULUMI_API_URL": "https://api.example.com"})
    @patch("publish_to_registry.publish_with_retry", return_value=True)
    def test_plan_in_publishes_the_planned_specs(self, mock_publish):
        write_plan(self.plan_path, ["pulumi/pulumi/aws@7.1.0"], [])

        with patch("sys.argv", ["publish_to_registry.py", "--plan-in", str(self.plan_path)]):
            self.assertEqual(main(), 0)

        self.assertEqual(mock_publish.call_args[0][0], ["pulumi/pulumi/aws@7.1.0"])

    @patch.dict("os.environ", {"PULUMI_API_URL": "https://api.example.com"})
    @patch("publish_to_registry.publish_with_retry", return_value=True)
    def test_plan_in_fails_after_publishing_when_the_plan_has_errors(self, mock_publish):
        write_plan(self.plan_path, ["pulumi/pulumi/aws@7.1.0"], ["bad.yaml has no version field"])

        with patch("sys.argv", ["publish_to_registry.py", "--plan-in", str(self.plan_path)]):
            self.assertEqual(main(), 1)

        mock_publish.assert_called_once()

    @patch.dict("os.environ", {"PULUMI_API_URL": "https://api.example.com"})
    @patch("publish_to_registry.publish_with_retry")
    def test_plan_in_refuses_a_malformed_plan(self, mock_publish):
        self.plan_path.write_text(json.dumps({"specs": ["--dry-run"], "errors": []}))

        with patch("sys.argv", ["publish_to_registry.py", "--plan-in", str(self.plan_path)]):
            self.assertEqual(main(), 1)

        mock_publish.assert_not_called()


class TestBuildPackageSpec(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.repo_root = Path(self.temp_dir.name)

        publishers_dir = self.repo_root / "tools/resourcedocsgen/pkg/publishers"
        publishers_dir.mkdir(parents=True)
        with open(publishers_dir / "publisher-names.json", "w") as f:
            json.dump({"Pulumi": "pulumi", "Pulumiverse": "pulumiverse"}, f)

        self.packages_dir = self.repo_root / "themes/default/data/registry/packages"
        self.packages_dir.mkdir(parents=True)

        self.publishers = {"Pulumi": "pulumi", "Pulumiverse": "pulumiverse"}

    def tearDown(self):
        self.temp_dir.cleanup()

    def _write_yaml(self, name: str, content: str):
        with open(self.packages_dir / f"{name}.yaml", "w") as f:
            f.write(content)

    def test_builds_pulumi_spec(self):
        self._write_yaml("aws", """
version: "6.50.0"
publisher: Pulumi
schema_file_url: "https://raw.githubusercontent.com/pulumi/pulumi-aws/..."
""")

        result = build_package_spec(
            "themes/default/data/registry/packages/aws.yaml",
            self.repo_root,
            self.publishers,
        )

        self.assertEqual(result.spec, "pulumi/pulumi/aws@6.50.0")
        self.assertIsNone(result.error)
        self.assertFalse(result.skipped)

    def test_builds_opentofu_spec(self):
        self._write_yaml("elasticstack", """
version: "v0.14.3"
publisher: Pulumi
schema_file_url: "https://example.com/registry.opentofu.org/schema.json"
""")

        result = build_package_spec(
            "themes/default/data/registry/packages/elasticstack.yaml",
            self.repo_root,
            self.publishers,
        )

        self.assertEqual(result.spec, "opentofu/pulumi/elasticstack@0.14.3")

    def test_strips_v_prefix_from_version(self):
        self._write_yaml("random", """
version: "v4.16.0"
publisher: Pulumi
""")

        result = build_package_spec(
            "themes/default/data/registry/packages/random.yaml",
            self.repo_root,
            self.publishers,
        )

        self.assertEqual(result.spec, "pulumi/pulumi/random@4.16.0")

    def test_skips_deprecated_package(self):
        self._write_yaml("old", """
version: "1.0.0"
publisher: Unregistered Publisher
deprecated: true
""")

        result = build_package_spec(
            "themes/default/data/registry/packages/old.yaml",
            self.repo_root,
            self.publishers,
        )

        self.assertIsNone(result.spec)
        self.assertIsNone(result.error)
        self.assertTrue(result.skipped)

    def test_errors_on_unregistered_publisher(self):
        self._write_yaml("stripe", """
version: "0.3.0-beta.4"
publisher: stripe
schema_file_url: "https://example.com/registry.opentofu.org/schema.json"
""")

        result = build_package_spec(
            "themes/default/data/registry/packages/stripe.yaml",
            self.repo_root,
            self.publishers,
        )

        self.assertIsNone(result.spec)
        self.assertFalse(result.skipped)
        self.assertIn("stripe", result.error)
        self.assertIn("publisher-names.json", result.error)

    def test_errors_on_absent_publisher_field(self):
        self._write_yaml("nameless", """
version: "1.0.0"
""")

        result = build_package_spec(
            "themes/default/data/registry/packages/nameless.yaml",
            self.repo_root,
            self.publishers,
        )

        self.assertIsNone(result.spec)
        self.assertFalse(result.skipped)
        self.assertIn("no publisher field", result.error)

    def test_errors_on_missing_version(self):
        self._write_yaml("broken", """
publisher: Pulumi
""")

        result = build_package_spec(
            "themes/default/data/registry/packages/broken.yaml",
            self.repo_root,
            self.publishers,
        )

        self.assertIsNone(result.spec)
        self.assertIsNotNone(result.error)
        self.assertIn("no version field", result.error)

    def test_skips_legacy_azure_native(self):
        self._write_yaml("azure-native-v1", """
version: "1.0.0"
publisher: Pulumi
""")

        result = build_package_spec(
            "themes/default/data/registry/packages/azure-native-v1.yaml",
            self.repo_root,
            self.publishers,
        )

        self.assertIsNone(result.spec)
        self.assertTrue(result.skipped)

    def test_skips_legacy_aws(self):
        self._write_yaml("aws-v5", """
version: "5.0.0"
publisher: Pulumi
""")

        result = build_package_spec(
            "themes/default/data/registry/packages/aws-v5.yaml",
            self.repo_root,
            self.publishers,
        )

        self.assertIsNone(result.spec)
        self.assertTrue(result.skipped)

    def test_errors_on_missing_file(self):
        result = build_package_spec(
            "themes/default/data/registry/packages/nonexistent.yaml",
            self.repo_root,
            self.publishers,
        )

        self.assertIsNone(result.spec)
        self.assertIsNotNone(result.error)
        self.assertIn("does not exist", result.error)

    def test_errors_on_invalid_yaml(self):
        self._write_yaml("invalid", "{{{{not valid yaml")

        result = build_package_spec(
            "themes/default/data/registry/packages/invalid.yaml",
            self.repo_root,
            self.publishers,
        )

        self.assertIsNone(result.spec)
        self.assertIsNotNone(result.error)
        self.assertIn("Failed to parse", result.error)


class TestValidateAll(unittest.TestCase):
    def _repo_with_packages(self, scratch: str, names: list[str]) -> Path:
        repo_root = Path(scratch)
        package_dir = repo_root / "themes/default/data/registry/packages"
        package_dir.mkdir(parents=True)
        for name in names:
            (package_dir / f"{name}.yaml").write_text("")
        return repo_root

    @patch("publish_to_registry.build_specs")
    def test_passes_when_every_package_builds_a_spec(self, mock_build_specs):
        mock_build_specs.return_value = (["pulumi/pulumi/aws@6.50.0"], [])
        with tempfile.TemporaryDirectory() as scratch:
            self.assertEqual(validate_all(self._repo_with_packages(scratch, ["aws"])), 0)

    @patch("publish_to_registry.build_specs")
    def test_fails_when_a_package_cannot_build_a_spec(self, mock_build_specs):
        mock_build_specs.return_value = ([], ["broken.yaml: missing version"])
        with tempfile.TemporaryDirectory() as scratch:
            self.assertEqual(validate_all(self._repo_with_packages(scratch, ["broken"])), 1)

    @patch("publish_to_registry.build_specs")
    def test_checks_every_package_yaml_not_just_changed_ones(self, mock_build_specs):
        mock_build_specs.return_value = ([], [])
        with tempfile.TemporaryDirectory() as scratch:
            validate_all(self._repo_with_packages(scratch, ["gcp", "aws"]))
        changed_files = mock_build_specs.call_args.args[0]
        self.assertEqual(changed_files, [
            "themes/default/data/registry/packages/aws.yaml",
            "themes/default/data/registry/packages/gcp.yaml",
        ])


class TestBuildSpecs(unittest.TestCase):
    @patch("publish_to_registry.load_publishers")
    @patch("publish_to_registry.build_package_spec")
    def test_builds_specs_and_collects_errors(self, mock_build, mock_publishers):
        mock_publishers.return_value = {"Pulumi": "pulumi"}
        mock_build.side_effect = [
            SpecResult("pulumi/pulumi/aws@6.50.0"),
            SpecResult("pulumi/pulumi/gcp@7.0.0"),
            SpecResult(None, skipped=True),
            SpecResult(None, error="missing version"),
        ]

        specs, errors = build_specs(
            [
                "themes/default/data/registry/packages/aws.yaml",
                "themes/default/data/registry/packages/gcp.yaml",
                "themes/default/data/registry/packages/deprecated.yaml",
                "themes/default/data/registry/packages/broken.yaml",
            ],
            Path("/repo"),
        )

        self.assertEqual(specs, [
            "pulumi/pulumi/aws@6.50.0",
            "pulumi/pulumi/gcp@7.0.0",
        ])
        self.assertEqual(errors, ["missing version"])


class TestEnsureToolsInstalled(unittest.TestCase):
    def setUp(self):
        self.repo_root = Path(tempfile.mkdtemp())
        (self.repo_root / "bin").mkdir()

    def touch(self, name):
        (self.repo_root / "bin" / name).write_text("")

    @patch("publish_to_registry.subprocess.run")
    def test_uses_the_binaries_in_bin_without_building(self, mock_run):
        self.touch("registry-mirror-discover")
        self.touch("registry-mirror-publish")

        discover, publish = ensure_tools_installed(self.repo_root)

        mock_run.assert_not_called()
        self.assertEqual(discover, self.repo_root / "bin" / "registry-mirror-discover")
        self.assertEqual(publish, self.repo_root / "bin" / "registry-mirror-publish")

    @patch("publish_to_registry.subprocess.run")
    def test_builds_both_tools_with_the_install_script_when_one_is_missing(self, mock_run):
        self.touch("registry-mirror-discover")

        ensure_tools_installed(self.repo_root)

        mock_run.assert_called_once_with(
            [str(self.repo_root / "scripts" / "ci" / "install-mirror-tools.sh"),
             "registry-mirror-discover", "registry-mirror-publish"],
            check=True,
        )

    @patch("publish_to_registry.subprocess.run")
    def test_refuses_to_build_when_building_is_off(self, mock_run):
        self.touch("registry-mirror-publish")

        with self.assertRaises(FileNotFoundError):
            ensure_tools_installed(self.repo_root, build=False)

        mock_run.assert_not_called()

    @patch.dict("os.environ", {"PULUMI_API_URL": "https://api.example.com"})
    @patch("publish_to_registry.publish_specs")
    @patch("publish_to_registry.subprocess.run")
    def test_publishing_a_plan_fails_instead_of_building_missing_tools(self, mock_run, mock_publish):
        plan = self.repo_root / "plan.json"
        write_plan(plan, ["pulumi/pulumi/aws@6.50.0"], [])

        argv = ["publish_to_registry.py", "--plan-in", str(plan), "--repo-root", str(self.repo_root)]
        with patch("sys.argv", argv):
            self.assertEqual(main(), 1)

        mock_run.assert_not_called()
        mock_publish.assert_not_called()


class TestPublishWithRetry(unittest.TestCase):
    @patch("publish_to_registry.ensure_tools_installed")
    @patch("publish_to_registry.publish_specs")
    def test_succeeds_on_first_attempt(self, mock_publish, mock_tools):
        mock_tools.return_value = (Path("/bin/discover"), Path("/bin/publish"))
        mock_publish.return_value = True
        config = Config(repo_root=Path("/repo"))

        result = publish_with_retry(["pulumi/pulumi/aws@6.50.0"], config)

        self.assertTrue(result)
        self.assertEqual(mock_publish.call_count, 1)

    @patch("publish_to_registry.ensure_tools_installed")
    @patch("publish_to_registry.publish_specs")
    @patch("publish_to_registry.time.sleep")
    def test_retries_on_failure(self, mock_sleep, mock_publish, mock_tools):
        mock_tools.return_value = (Path("/bin/discover"), Path("/bin/publish"))
        mock_publish.side_effect = [False, False, True]
        config = Config(repo_root=Path("/repo"), max_retries=3, initial_backoff=1)

        result = publish_with_retry(["pulumi/pulumi/aws@6.50.0"], config)

        self.assertTrue(result)
        self.assertEqual(mock_publish.call_count, 3)
        self.assertEqual(mock_sleep.call_count, 2)

    @patch("publish_to_registry.ensure_tools_installed")
    @patch("publish_to_registry.publish_specs")
    @patch("publish_to_registry.time.sleep")
    def test_fails_after_max_retries(self, mock_sleep, mock_publish, mock_tools):
        mock_tools.return_value = (Path("/bin/discover"), Path("/bin/publish"))
        mock_publish.return_value = False
        config = Config(repo_root=Path("/repo"), max_retries=3, initial_backoff=1)

        result = publish_with_retry(["pulumi/pulumi/aws@6.50.0"], config)

        self.assertFalse(result)
        self.assertEqual(mock_publish.call_count, 3)

    @patch("publish_to_registry.ensure_tools_installed")
    @patch("publish_to_registry.publish_specs")
    @patch("publish_to_registry.time.sleep")
    def test_exponential_backoff(self, mock_sleep, mock_publish, mock_tools):
        mock_tools.return_value = (Path("/bin/discover"), Path("/bin/publish"))
        mock_publish.side_effect = [False, False, False]
        config = Config(
            repo_root=Path("/repo"),
            max_retries=3,
            initial_backoff=10,
            max_backoff=30,
        )

        publish_with_retry(["pulumi/pulumi/aws@6.50.0"], config)

        mock_sleep.assert_any_call(10)
        mock_sleep.assert_any_call(20)

    @patch("publish_to_registry.ensure_tools_installed")
    @patch("publish_to_registry.publish_specs")
    @patch("publish_to_registry.time.sleep")
    def test_backoff_capped_at_max(self, mock_sleep, mock_publish, mock_tools):
        mock_tools.return_value = (Path("/bin/discover"), Path("/bin/publish"))
        mock_publish.side_effect = [False, False, False, False]
        config = Config(
            repo_root=Path("/repo"),
            max_retries=4,
            initial_backoff=10,
            max_backoff=30,
        )

        publish_with_retry(["pulumi/pulumi/aws@6.50.0"], config)

        calls = [call[0][0] for call in mock_sleep.call_args_list]
        self.assertEqual(calls, [10, 20, 30])


class TestPublishSpecsIntegration(unittest.TestCase):
    """Integration tests that run the actual discover/publish binaries."""

    @classmethod
    def setUpClass(cls):
        cls.repo_root = Path(__file__).parent.parent.parent
        cls.discover_bin = cls.repo_root / "bin" / "registry-mirror-discover"
        cls.publish_bin = cls.repo_root / "bin" / "registry-mirror-publish"

        if not cls.discover_bin.exists() or not cls.publish_bin.exists():
            raise unittest.SkipTest(
                "registry-mirror-tools binaries not found in bin/. "
                "Run 'make ensure' or install manually to run integration tests."
            )

    def test_dry_run_succeeds_with_valid_spec(self):
        """Verify the discover/publish pipeline works with --dry-run.

        This test catches issues like missing CLI arguments that mocks would miss.
        """
        import os
        from publish_to_registry import publish_specs

        env_backup = os.environ.copy()
        try:
            os.environ["PULUMI_API_URL"] = "https://api.pulumi.com"
            os.environ["PULUMI_ACCESS_TOKEN"] = "test-token"

            result = publish_specs(
                specs=["pulumi/pulumi/random@4.16.0"],
                repo_root=self.repo_root,
                discover_bin=self.discover_bin,
                publish_bin=self.publish_bin,
                dry_run=True,
            )

            self.assertTrue(result, "publish_specs with --dry-run should succeed")
        finally:
            os.environ.clear()
            os.environ.update(env_backup)


class TestEveryPackageResolves(unittest.TestCase):
    """Every committed package must build a spec, or the publish job fails after merge."""

    def test_every_package_yaml_resolves_a_publisher(self):
        repo_root = Path(__file__).resolve().parents[2]
        packages = repo_root / "themes/default/data/registry/packages"
        publishers = load_publishers(repo_root)

        errors, resolved = [], 0
        for yaml_path in sorted(packages.glob("*.yaml")):
            result = build_package_spec(
                str(yaml_path.relative_to(repo_root)), repo_root, publishers)
            if result.error:
                errors.append(result.error)
            elif result.spec:
                self.assertRegex(result.spec, f"^{SPEC_PATTERN.pattern}$")
                resolved += 1

        self.assertEqual(errors, [])
        self.assertGreater(resolved, 200, "the package directory should not be empty")


if __name__ == "__main__":
    unittest.main()
