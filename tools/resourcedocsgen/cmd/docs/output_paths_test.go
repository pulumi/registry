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
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"

	"github.com/pulumi/registry/tools/resourcedocsgen/internal/tests/util"
	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
)

const outputPathsSchemaFormat = `{
  "name": %q,
  "version": "1.0.0",
  "resources": {
    %q: {
      "properties": {"name": {"type": "string"}},
      "inputProperties": {"name": {"type": "string"}}
    }
  }
}`

// generateListedPackage generates docs for a package listed as "listed", whose
// schema declares schemaName and one resource with the given token.
func generateListedPackage(t *testing.T, schemaName, token string) (docsOutDir, navOutDir string, err error) {
	t.Helper()
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		fmt.Fprintf(w, outputPathsSchemaFormat, schemaName, token)
	}))
	t.Cleanup(server.Close)

	registryDir := t.TempDir()
	docsOutDir, navOutDir = t.TempDir(), t.TempDir()
	util.WriteFile(t,
		filepath.Join(registryDir, "themes", "default", "data", "registry", "packages", "listed.yaml"),
		`name: listed
title: listed
publisher: "contains-invalid-chars!!!"
repo_url: https://github.com/example/pulumi-listed
version: v1.0.0
schema_file_url: `+server.URL+"/v1.0.0/schema.json\n")

	cmd := resourceDocsFromRegistryCmd(http.DefaultClient)
	cmd.SetArgs([]string{
		"listed",
		"--baseDocsOutDir", docsOutDir,
		"--basePackageTreeJSONOutDir", navOutDir,
		"--registryDir", registryDir,
	})
	cmd.SilenceUsage = true
	return docsOutDir, navOutDir, cmd.Execute()
}

func TestNavFileIsNamedAfterListedPackage(t *testing.T) {
	t.Parallel()
	_, navOutDir, err := generateListedPackage(t, "other", "other:index:Thing")
	require.NoError(t, err)

	entries, err := os.ReadDir(navOutDir)
	require.NoError(t, err)
	var names []string
	for _, e := range entries {
		names = append(names, e.Name())
	}
	assert.Equal(t, []string{"listed.json"}, names)
}

func TestGenerationRefusesModuleNamesWithoutLetters(t *testing.T) {
	t.Parallel()
	_, _, err := generateListedPackage(t, "listed", "listed:-.:Thing")
	require.Error(t, err)
	assert.Contains(t, err.Error(), `refusing to write "-./`, "the error should name the file")
}
