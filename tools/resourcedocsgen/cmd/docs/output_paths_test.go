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
	"fmt"
	"io/fs"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"testing"

	"github.com/pulumi/registry/tools/resourcedocsgen/internal/tests/util"
	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
)

// runListedPackage generates docs for a package listed as "listed" whose
// schema is schemaJSON, and returns the command's error.
func runListedPackage(t *testing.T, schemaJSON, docsOutDir, navOutDir string) error {
	t.Helper()
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		fmt.Fprint(w, schemaJSON)
	}))
	t.Cleanup(server.Close)

	registryDir := t.TempDir()
	util.WriteFile(t,
		filepath.Join(registryDir, "themes", "default", "data", "registry", "packages", "listed.yaml"),
		`name: listed
title: listed
publisher: "contains-invalid-chars!!!"
repo_url: https://github.com/example/pulumi-listed
version: v1.0.0
schema_file_url: `+server.URL+"/v1.0.0/schema.json\n")

	cmd := resourceDocsFromRegistryCmd(http.DefaultClient)
	cmd.SilenceUsage = true
	cmd.SetArgs([]string{
		"listed",
		"--baseDocsOutDir", docsOutDir,
		"--basePackageTreeJSONOutDir", navOutDir,
		"--registryDir", registryDir,
	})
	return cmd.Execute()
}

func listFiles(t *testing.T, root string) []string {
	t.Helper()
	var files []string
	require.NoError(t, filepath.WalkDir(root, func(p string, d fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if !d.IsDir() {
			rel, err := filepath.Rel(root, p)
			require.NoError(t, err)
			files = append(files, filepath.ToSlash(rel))
		}
		return nil
	}))
	return files
}

func TestPackageTreeIsNamedAfterListedPackage(t *testing.T) {
	t.Parallel()
	docsOutDir, navOutDir := t.TempDir(), t.TempDir()
	schema := `{"name": "other", "version": "1.0.0", "resources": {"other:index:Thing": {}}}`

	require.NoError(t, runListedPackage(t, schema, docsOutDir, navOutDir))
	assert.Equal(t, []string{"listed.json"}, listFiles(t, navOutDir),
		"the navigation file should be named after the listed package, not the schema's name")
}

func TestNestedModuleNamesStillGenerate(t *testing.T) {
	t.Parallel()
	docsOutDir, navOutDir := t.TempDir(), t.TempDir()
	schema := `{"name": "listed", "version": "1.0.0", "resources": {"listed:net/v1:Thing": {}}}`

	require.NoError(t, runListedPackage(t, schema, docsOutDir, navOutDir))
	assert.Contains(t, listFiles(t, docsOutDir), "listed/api-docs/net/v1/thing/_index.md")
}

func TestOutputPathSegmentsNeedALetterOrDigit(t *testing.T) {
	t.Parallel()
	for _, token := range []string{
		"listed:a/-/b:Thing",
		"listed:..:Thing",
	} {
		t.Run(token, func(t *testing.T) {
			t.Parallel()
			parent := t.TempDir()
			docsOutDir, navOutDir := filepath.Join(parent, "docs"), filepath.Join(parent, "nav")
			schema := fmt.Sprintf(`{"name": "listed", "version": "1.0.0", "resources": {%q: {}}}`, token)

			err := runListedPackage(t, schema, docsOutDir, navOutDir)
			require.Error(t, err)
			assert.Contains(t, err.Error(), "without a letter or digit")
			for _, f := range listFiles(t, parent) {
				assert.Regexp(t, `^docs/listed/api-docs/`, f, "a file was written outside the package's folder")
			}
		})
	}
}
