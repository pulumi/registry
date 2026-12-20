// Copyright 2026, Pulumi Corporation.
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

package docs

import (
	"bytes"
	"context"
	"path/filepath"
	"testing"

	"github.com/pulumi/pulumi/pkg/v3/codegen/schema"
	"github.com/pulumi/pulumi/pkg/v3/resource/plugin"
	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
	"gopkg.in/yaml.v3"
)

func TestIndexFrontMatterKeepsDisplayNameInOneValue(t *testing.T) {
	t.Parallel()

	for name, displayName := range map[string]string{
		"plain":                         "Example",
		"quotes and ampersands":         `Example "Cloud" & Co <beta>`,
		"line breaks and backslash":     "Example\nkey: value\nother: x\\",
		"line and paragraph separators": "Example key: value ",
		"trailing backslash":            `Example\`,
	} {
		t.Run(name, func(t *testing.T) {
			t.Parallel()

			host := newHostWithTestProviders(filepath.Join("testdata", "TestGeneratePackage", "_schema"), nil)
			pctx, err := plugin.NewContextWithHost(context.Background(), nil, nil, host, "", "", nil, nil)
			require.NoError(t, err)
			pkg, diags, err := schema.BindSpec(schema.PackageSpec{
				Name:        "example",
				DisplayName: displayName,
				Version:     "1.0.0",
			}, schema.NewPluginLoader(pctx), schema.ValidationOptions{})
			require.NoError(t, err)
			require.False(t, diags.HasErrors(), "%v", diags)

			files, err := NewContext("test", pkg).GeneratePackage()
			require.NoError(t, err)
			index, ok := files["_index.md"]
			require.True(t, ok, "no _index.md in %v", keys(files))

			rest, ok := bytes.CutPrefix(index, []byte("---\n"))
			require.True(t, ok)
			end := bytes.Index(rest, []byte("\n---\n"))
			require.GreaterOrEqual(t, end, 0)

			var frontMatter map[string]any
			require.NoError(t, yaml.Unmarshal(rest[:end], &frontMatter))

			got := make([]string, 0, len(frontMatter))
			for k := range frontMatter {
				got = append(got, k)
			}
			assert.ElementsMatch(t, []string{"title", "title_tag", "meta_desc", "layout", "no_edit_this_page", "outputs"}, got)
			assert.Equal(t, displayName, frontMatter["title"])
			assert.Equal(t, displayName+" Package", frontMatter["title_tag"])
		})
	}
}

func keys(m map[string][]byte) []string {
	out := make([]string, 0, len(m))
	for k := range m {
		out = append(out, k)
	}
	return out
}
