import json
import os
import subprocess
import unittest
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/publish-provider-update.yml"
CHECK = "Check the sender may publish this package from these URLs"


def _job() -> dict[str, Any]:
    return yaml.safe_load(WORKFLOW.read_text())["jobs"]["build-provider-docs"]


def _check() -> dict[str, Any]:
    return next(s for s in _job()["steps"] if s.get("name") == CHECK)


def _sources() -> list[dict[str, Any]]:
    return json.loads((ROOT / _check()["env"]["SOURCES"]).read_text())


def _sender(name: str) -> dict[str, Any]:
    return next(s for s in _sources() if s["sender"] == name)


ANYTF = _sender("pulumi/terraform-to-pulumi-registry-pipeline")
HCL = _sender("pulumi/pulumi-hcl")
SCHEMA = ANYTF["schemaPrefix"] + "stripe/stripe/0.4.0/schema.json"
INDEX = ANYTF["indexPrefix"] + "stripe/stripe/0.4.0/index.md"
HCL_SCHEMA = HCL["schemaPrefix"] + "52a39b2913fee84789a3cc231b62dff2a6bd700d/registry/schema.json"
HCL_INDEX = HCL["indexPrefix"] + "52a39b2913fee84789a3cc231b62dff2a6bd700d/registry/_index.md"


def _run(name: str, schema_url: str, index_url: str) -> subprocess.CompletedProcess[str]:
    step = _check()
    env = {"PATH": os.environ["PATH"], **step["env"], "PROVIDER_SHORT_NAME": name,
           "PROVIDER_SCHEMA_URL": schema_url, "PROVIDER_INDEX_URL": index_url}
    return subprocess.run(["bash", "-e", "-c", step["run"]], env=env, cwd=ROOT, capture_output=True, text=True)


class PushProviderUpdateSourcesTest(unittest.TestCase):
    def test_accepts_the_urls_the_anytf_pipeline_sends(self) -> None:
        self.assertEqual(_run("stripe", SCHEMA, INDEX).returncode, 0)

    def test_accepts_the_urls_the_hcl_release_sends(self) -> None:
        self.assertEqual(_run("hcl", HCL_SCHEMA, HCL_INDEX).returncode, 0)

    def test_refuses_the_hcl_repository_for_another_package(self) -> None:
        self.assertNotEqual(_run("random", HCL_SCHEMA, HCL_INDEX).returncode, 0)

    def test_refuses_a_schema_from_another_host(self) -> None:
        result = _run("stripe", "https://example.com/schema.json", INDEX)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("schema-url", result.stdout)

    def test_refuses_an_index_from_another_host(self) -> None:
        self.assertNotEqual(_run("stripe", SCHEMA, "https://example.com/index.md").returncode, 0)

    def test_refuses_a_host_that_only_starts_like_an_allowed_one(self) -> None:
        lookalike = SCHEMA.replace(".cloudfront.net/", ".cloudfront.net.example.com/")
        self.assertNotEqual(_run("stripe", lookalike, INDEX).returncode, 0)

    def test_refuses_plain_http(self) -> None:
        self.assertNotEqual(_run("stripe", SCHEMA.replace("https://", "http://"), INDEX).returncode, 0)

    def test_refuses_a_schema_from_the_docs_folder(self) -> None:
        self.assertNotEqual(_run("stripe", INDEX, INDEX).returncode, 0)

    def test_every_prefix_is_https_and_ends_in_a_slash(self) -> None:
        for source in _sources():
            for prefix in (source["schemaPrefix"], source["indexPrefix"]):
                self.assertTrue(prefix.startswith("https://"), prefix)
                self.assertTrue(prefix.endswith("/"), prefix)

    def test_runs_after_checkout_and_before_anything_fetches_the_urls(self) -> None:
        names = [s.get("name") for s in _job()["steps"]]
        check = names.index(CHECK)
        self.assertLess(names.index("checkout registry repo"), check)
        self.assertLess(check, names.index("Fetch upstream schema"))
        self.assertLess(check, names.index("Generate Package Metadata"))


class JobSplitTests(unittest.TestCase):
    def test_no_job_that_generates_metadata_holds_credentials(self) -> None:
        for name in ("publish-provider-update.yml", "generate-package-metadata.yml", "update-package-metadata.yml"):
            jobs = yaml.safe_load((ROOT / ".github/workflows" / name).read_text())["jobs"]
            for job_name, job in jobs.items():
                uses = [str(step.get("uses", "")) for step in job.get("steps", [])]
                generates = any("resourcedocsgen metadata" in str(step.get("run", "")) for step in job.get("steps", []))
                holds_secrets = any(u.startswith("pulumi/esc-action@") for u in uses)
                if generates:
                    self.assertFalse(holds_secrets, f"{name}: {job_name}")
                    self.assertEqual(job["permissions"], {"contents": "read"}, f"{name}: {job_name}")


if __name__ == "__main__":
    unittest.main()
