import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

WORKFLOW = Path(__file__).resolve().parents[2] / ".github/workflows/sentinel-fork.yml"


def _refusal_step() -> str:
    return yaml.safe_load(WORKFLOW.read_text())["jobs"]["report"]["steps"][0]["run"]


def _path_check() -> str:
    return re.search(r"<<'PY'\n(.*?)\nPY\n", _refusal_step(), re.S).group(1)


def _outside(paths: list[bytes]) -> list[str]:
    with tempfile.NamedTemporaryFile(delete=False) as listing:
        listing.write(b"".join(p + b"\0" for p in paths))
    result = subprocess.run([sys.executable, "-I", "-", listing.name], input=_path_check(),
                            capture_output=True, text=True, check=True)
    Path(listing.name).unlink()
    return result.stdout.splitlines()


class ForkSentinelPathTests(unittest.TestCase):
    def test_data_paths_pass(self) -> None:
        self.assertEqual(_outside([
            b"community-packages/package-list.json",
            b"tools/resourcedocsgen/pkg/publishers/publisher-names.json",
            b"themes/default/data/registry/packages/acme-cloud.yaml",
            b"themes/default/content/registry/packages/acme-cloud/_index.md",
            b"themes/default/content/registry/packages/acme-cloud/how-to-guides/setup.md",
            b"README.md",
            b"docs/adding-a-new-package.md",
        ]), [])

    def test_anything_a_run_can_execute_is_refused(self) -> None:
        refused = [
            b".github/workflows/pull-request.yml",
            b"scripts/ci/build.sh",
            b"Makefile",
            b"package.json",
            b"yarn.lock",
            b"themes/default/layouts/partials/head.html",
            b"themes/default/theme/package.json",
            b"tools/resourcedocsgen/pkg/docs/gen.go",
            b"docs/nested/page.md",
            b"themes/default/data/registry/packages/acme.json",
        ]
        self.assertEqual(len(_outside(refused)), len(refused))

    def test_a_name_with_a_newline_is_refused_whole(self) -> None:
        self.assertEqual(_outside([b"docs/a.md\n.github/x"]), [repr("docs/a.md\n.github/x")])

    def test_a_file_outside_the_data_paths_fails_the_step(self) -> None:
        self.assertRegex(_refusal_step(), r'if \[ -n "\$outside" \]; then\n(?:.*\n){1,3}?\s*exit 1\n')

    def test_an_empty_listing_is_refused(self) -> None:
        self.assertEqual(_outside([]), ["(no files)"])


if __name__ == "__main__":
    unittest.main()
