// Copyright 2026, Pulumi Corporation.
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
// http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

package docs

import (
	"bytes"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/pulumi/registry/tools/resourcedocsgen/internal/tests/util"
	"github.com/pulumi/registry/tools/resourcedocsgen/pkg/docs"
	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
)

const goodSchema = `{"name": "good", "version": "1.0.0", "resources": {"good:index:Thing": {}}}`

// duplicatePageSchema has two modules that both map to the "a/b" docs folder.
const duplicatePageSchema = `{"name": "dup", "version": "1.0.0", "resources": {
	"dup:a/b:Thing": {},
	"dup:a/../a/b:Other": {}
}}`

// panickingClient serves schemas by package name and panics for the "boom" package,
// standing in for a generator panic on that package's schema.
type panickingClient struct{ schemas map[string]string }

func (c panickingClient) Do(req *http.Request) (*http.Response, error) {
	name := strings.Split(strings.TrimPrefix(req.URL.Path, "/"), "/")[0]
	if name == "boom" {
		panic("generator blew up")
	}
	rec := httptest.NewRecorder()
	fmt.Fprint(rec, c.schemas[name])
	return rec.Result(), nil
}

func writeListing(t *testing.T, registryDir, name string) {
	t.Helper()
	util.WriteFile(t,
		filepath.Join(registryDir, "themes", "default", "data", "registry", "packages", name+".yaml"),
		fmt.Sprintf(`name: %[1]s
title: %[1]s
publisher: "contains-invalid-chars!!!"
repo_url: https://github.com/example/pulumi-%[1]s
version: v1.0.0
schema_file_url: https://schemas.example.com/%[1]s/v1.0.0/schema.json
`, name))
}

func TestDuplicateDocsPageIsAnError(t *testing.T) {
	t.Parallel()
	docsOutDir, navOutDir := t.TempDir(), t.TempDir()

	err := runListedPackage(t, strings.ReplaceAll(duplicatePageSchema, "dup", "listed"), docsOutDir, navOutDir)
	require.ErrorIs(t, err, docs.ErrDuplicateFile)
	assert.Contains(t, err.Error(), "_index.md")
}

func TestOneBadPackageDoesNotStopTheBuild(t *testing.T) {
	t.Parallel()
	registryDir := t.TempDir()
	for _, name := range []string{"good", "dup", "boom"} {
		writeListing(t, registryDir, name)
	}
	client := panickingClient{schemas: map[string]string{"good": goodSchema, "dup": duplicatePageSchema}}
	docsOutDir, navOutDir := t.TempDir(), t.TempDir()

	require.NoError(t, genResourceDocsForAllRegistryPackages(
		client, registryDir, docsOutDir, navOutDir, "", "", false, ""))
	assert.Contains(t, listFiles(t, docsOutDir), "good/api-docs/_index.md")
	assert.Contains(t, listFiles(t, navOutDir), "good.json")
}

func TestFailOnSkip(t *testing.T) {
	t.Parallel()
	registryDir := t.TempDir()
	writeListing(t, registryDir, "good")
	writeListing(t, registryDir, "dup")
	client := panickingClient{schemas: map[string]string{"good": goodSchema, "dup": duplicatePageSchema}}

	err := genResourceDocsForAllRegistryPackages(client, registryDir, t.TempDir(), t.TempDir(), "", "", true, "")
	require.Error(t, err)
	assert.Contains(t, err.Error(), "skipped 1 packages, and --failOnSkip is set")
}

func TestSkippedPackageKeepsItsEarlierOutput(t *testing.T) {
	t.Parallel()
	registryDir := t.TempDir()
	writeListing(t, registryDir, "dup")
	docsOutDir, navOutDir, schemasOutDir := t.TempDir(), t.TempDir(), t.TempDir()
	earlierPage := filepath.Join(docsOutDir, "dup", "api-docs", "_index.md")
	earlierNav := filepath.Join(navOutDir, "dup.json")
	earlierSchema := filepath.Join(schemasOutDir, "dup", "schema.json")
	for _, f := range []string{earlierPage, earlierNav, earlierSchema} {
		util.WriteFile(t, f, "earlier")
	}
	client := panickingClient{schemas: map[string]string{"dup": duplicatePageSchema}}

	require.NoError(t, genResourceDocsForAllRegistryPackages(
		client, registryDir, docsOutDir, navOutDir, schemasOutDir, "", false, ""))
	for _, f := range []string{earlierPage, earlierNav, earlierSchema} {
		b, err := os.ReadFile(f)
		require.NoError(t, err)
		assert.Equal(t, "earlier", string(b), f)
	}
}

func TestTooManyBadPackagesFailTheBuild(t *testing.T) {
	t.Parallel()
	registryDir := t.TempDir()
	writeListing(t, registryDir, "good")
	schemas := map[string]string{"good": goodSchema}
	for i := range 4 {
		name := fmt.Sprintf("dup%d", i)
		writeListing(t, registryDir, name)
		schemas[name] = strings.ReplaceAll(duplicatePageSchema, `"dup`, `"`+name)
	}

	err := genResourceDocsForAllRegistryPackages(
		panickingClient{schemas: schemas}, registryDir, t.TempDir(), t.TempDir(), "", "", false, "")
	require.Error(t, err)
	assert.Contains(t, err.Error(), "skipped 4 packages, more than the 3 allowed out of 5")
}

func TestMaxSkippedPackages(t *testing.T) {
	t.Parallel()
	assert.Equal(t, 3, maxSkippedPackages(5))
	assert.Equal(t, 3, maxSkippedPackages(150))
	assert.Equal(t, 8, maxSkippedPackages(400))
}

func TestOneBadPackageStillFailsASinglePackageRun(t *testing.T) {
	t.Parallel()
	registryDir := t.TempDir()
	writeListing(t, registryDir, "boom")

	cmd := resourceDocsFromRegistryCmd(panickingClient{})
	cmd.SilenceUsage = true
	cmd.SetArgs([]string{
		"boom",
		"--baseDocsOutDir", t.TempDir(),
		"--basePackageTreeJSONOutDir", t.TempDir(),
		"--registryDir", registryDir,
	})
	err := cmd.Execute()
	require.Error(t, err)
	assert.Contains(t, err.Error(), "generator blew up")
}

func TestReportSkippedPackages(t *testing.T) {
	t.Setenv("GITHUB_ACTIONS", "")
	var buf bytes.Buffer
	reportSkippedPackages(&buf, nil)
	assert.Empty(t, buf.String())

	reportSkippedPackages(&buf, []string{"zeta", "alpha"})
	assert.Equal(t, "Skipped 2 package(s) whose schema couldn't be documented: alpha, zeta\n", buf.String())

	t.Setenv("GITHUB_ACTIONS", "true")
	buf.Reset()
	reportSkippedPackages(&buf, []string{"alpha"})
	assert.Equal(t,
		"::error title=resourcedocsgen skipped packages::"+
			"Skipped 1 package(s) whose schema couldn't be documented: alpha\n",
		buf.String())
}

// deployedClient serves the live site's schemas from live.example.com and everything else
// through panickingClient.
type deployedClient struct {
	panickingClient
	deployed map[string]string
}

func (c deployedClient) Do(req *http.Request) (*http.Response, error) {
	if req.URL.Host != "live.example.com" {
		return c.panickingClient.Do(req)
	}
	name := strings.Split(req.URL.Path, "/")[3]
	rec := httptest.NewRecorder()
	schema, ok := c.deployed[name]
	if !ok {
		rec.WriteHeader(http.StatusNotFound)
	}
	fmt.Fprint(rec, schema)
	return rec.Result(), nil
}

const liveSchemaURL = "https://live.example.com/registry/packages/{name}/schema.json"

func TestSkippedPackageKeepsItsDeployedDocs(t *testing.T) {
	t.Parallel()
	registryDir := t.TempDir()
	writeListing(t, registryDir, "dup")
	docsOutDir, navOutDir, schemasOutDir := t.TempDir(), t.TempDir(), t.TempDir()
	deployed := strings.ReplaceAll(strings.ReplaceAll(goodSchema, "good", "dup"), "1.0.0", "0.9.0")
	client := deployedClient{
		panickingClient: panickingClient{schemas: map[string]string{"dup": duplicatePageSchema}},
		deployed:        map[string]string{"dup": deployed},
	}

	require.NoError(t, genResourceDocsForAllRegistryPackages(
		client, registryDir, docsOutDir, navOutDir, schemasOutDir, "", false, liveSchemaURL))
	assert.Contains(t, listFiles(t, docsOutDir), "dup/api-docs/_index.md")
	assert.Contains(t, listFiles(t, navOutDir), "dup.json")
	b, err := os.ReadFile(filepath.Join(schemasOutDir, "dup", "schema.json"))
	require.NoError(t, err)
	assert.Equal(t, deployed, string(b))
	_, err = os.Stat(filepath.Join(docsOutDir, "dup", "api-docs", sentinelFileName))
	assert.True(t, os.IsNotExist(err), "the deployed docs must not be cached as fresh")
	listing, err := os.ReadFile(
		filepath.Join(registryDir, "themes", "default", "data", "registry", "packages", "dup.yaml"))
	require.NoError(t, err)
	assert.Contains(t, string(listing), "\nversion: v0.9.0\n")
	assert.Contains(t, string(listing), "schema_file_url: https://schemas.example.com/dup/v1.0.0/schema.json")
}

func TestSetListedVersion(t *testing.T) {
	t.Parallel()
	for _, tc := range []struct{ before, after string }{
		{"version: v2.0.0", "version: v1.9.0"},
		{"version: 2.0.0", "version: 1.9.0"},
		{`version: "v2.0.0"`, `version: "v1.9.0"`},
		{"version: '2.0.0'", "version: '1.9.0'"},
	} {
		f := filepath.Join(t.TempDir(), "pkg.yaml")
		util.WriteFile(t, f, "name: pkg\n"+tc.before+"\nlanguages:\n  version: keep\n")
		require.NoError(t, setListedVersion(f, "v1.9.0"))
		b, err := os.ReadFile(f)
		require.NoError(t, err)
		assert.Equal(t, "name: pkg\n"+tc.after+"\nlanguages:\n  version: keep\n", string(b), tc.before)
	}
	f := filepath.Join(t.TempDir(), "pkg.yaml")
	util.WriteFile(t, f, "name: pkg\n")
	assert.Error(t, setListedVersion(f, "1.0.0"))
	f = filepath.Join(t.TempDir(), "pkg.yaml")
	util.WriteFile(t, f, "version: v2.0.0\n")
	for _, placeholder := range []string{"", "0.0.0-dev", "dev"} {
		assert.Error(t, setListedVersion(f, placeholder), placeholder)
	}
	b, err := os.ReadFile(f)
	require.NoError(t, err)
	assert.Equal(t, "version: v2.0.0\n", string(b))
}

func TestKeptPackageStillFailsOnSkip(t *testing.T) {
	t.Parallel()
	registryDir := t.TempDir()
	writeListing(t, registryDir, "dup")
	client := deployedClient{
		panickingClient: panickingClient{schemas: map[string]string{"dup": duplicatePageSchema}},
		deployed:        map[string]string{"dup": strings.ReplaceAll(goodSchema, "good", "dup")},
	}

	err := genResourceDocsForAllRegistryPackages(
		client, registryDir, t.TempDir(), t.TempDir(), "", "", true, liveSchemaURL)
	require.Error(t, err)
	assert.Contains(t, err.Error(), "skipped 1 packages, and --failOnSkip is set")
}

func TestNewPackageWithNoDeployedDocsIsStillSkipped(t *testing.T) {
	t.Parallel()
	registryDir := t.TempDir()
	writeListing(t, registryDir, "good")
	writeListing(t, registryDir, "boom")
	client := deployedClient{panickingClient: panickingClient{schemas: map[string]string{"good": goodSchema}}}
	docsOutDir := t.TempDir()

	require.NoError(t, genResourceDocsForAllRegistryPackages(
		client, registryDir, docsOutDir, t.TempDir(), "", "", false, liveSchemaURL))
	assert.Contains(t, listFiles(t, docsOutDir), "good/api-docs/_index.md")
	assert.NotContains(t, strings.Join(listFiles(t, docsOutDir), "\n"), "boom/")
}
