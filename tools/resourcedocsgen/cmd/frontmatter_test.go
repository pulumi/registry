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

package cmd

import (
	"bytes"
	"os"
	"path/filepath"
	"testing"

	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
)

func TestFilterFrontMatter(t *testing.T) {
	t.Parallel()

	tests := []struct {
		name  string
		input string
		want  string
	}{
		{
			name: "allowed keys are kept as written",
			input: "---\ntitle: \"Example: Provider\"\nmeta_desc: Provides an overview.\n" +
				"description: Short.\nlayout: package\n---\n\nBody.\n",
			want: "---\ntitle: \"Example: Provider\"\nmeta_desc: Provides an overview.\n" +
				"description: Short.\nlayout: package\n---\n\nBody.\n",
		},
		{
			name:  "other keys are dropped",
			input: "---\ntitle: Example\nweight: 3\ncustom:\n  nested: true\nlayout: overview\n---\nBody.\n",
			want:  "---\ntitle: Example\nlayout: overview\n---\nBody.\n",
		},
		{
			name:  "keys are matched exactly",
			input: "---\ntitle: Example\nTitle: Other\n---\nBody.\n",
			want:  "---\ntitle: Example\n---\nBody.\n",
		},
		{
			name:  "a layout that isn't in use is dropped",
			input: "---\ntitle: Example\nlayout: something-else\n---\nBody.\n",
			want:  "---\ntitle: Example\n---\nBody.\n",
		},
		{
			name:  "a value that isn't a string is dropped",
			input: "---\ntitle: [a, b]\nmeta_desc: 42\ndescription:\nlayout: installation\n---\nBody.\n",
			want:  "---\nlayout: installation\n---\nBody.\n",
		},
		{
			name:  "comments are dropped",
			input: "---\n# a comment\ntitle: Example # trailing\n---\nBody.\n",
			want:  "---\ntitle: Example\n---\nBody.\n",
		},
		{
			name:  "empty front matter",
			input: "---\n---\nBody.\n",
			want:  "---\n---\nBody.\n",
		},
		{
			name:  "leading blank lines and a later rule in the body",
			input: "\n\n---\ntitle: Example\n---\nBefore.\n\n---\n\nAfter.\n",
			want:  "---\ntitle: Example\n---\nBefore.\n\n---\n\nAfter.\n",
		},
		{
			name:  "only the first block is front matter",
			input: "---\ntitle: One\n---\n---\ntitle: Two\n",
			want:  "---\ntitle: One\n---\n---\ntitle: Two\n",
		},
		{
			name:  "front matter that closes at the end of the file",
			input: "---\ntitle: Example\n---",
			want:  "---\ntitle: Example\n---\n",
		},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			t.Parallel()
			got, err := filterFrontMatter([]byte(tt.input), "test.md")
			require.NoError(t, err)
			assert.Equal(t, tt.want, string(got))
		})
	}
}

func TestFilterFrontMatterRefusesUnreadablePages(t *testing.T) {
	t.Parallel()

	for name, input := range map[string]string{
		"no front matter":   "# Title\n",
		"no closing line":   "---\ntitle: Example\n\nBody.\n",
		"invalid YAML":      "---\ntitle: [unclosed\n---\nBody.\n",
		"not a mapping":     "---\n- title\n---\nBody.\n",
		"a key set twice":   "---\ntitle: One\ntitle: Two\n---\nBody.\n",
		"TOML front matter": "+++\ntitle = \"Example\"\n+++\nBody.\n",
		"JSON front matter": "{\"title\": \"Example\"}\nBody.\n",
	} {
		t.Run(name, func(t *testing.T) {
			t.Parallel()
			_, err := filterFrontMatter([]byte(input), "test.md")
			assert.ErrorContains(t, err, "test.md")
		})
	}
}

func TestSanitizeDocsCmd_FiltersFrontMatter(t *testing.T) {
	t.Parallel()

	path := filepath.Join(t.TempDir(), "_index.md")
	require.NoError(t, os.WriteFile(path, []byte("---\ntitle: Example\nweight: 1\n---\nBody.\n"), 0o600))

	cmd := SanitizeDocsCmd()
	cmd.SetArgs([]string{"--in-place", path})
	require.NoError(t, cmd.Execute())

	got, err := os.ReadFile(path)
	require.NoError(t, err)
	assert.Equal(t, "---\ntitle: Example\n---\nBody.\n", string(got))
}

func TestSanitizeDocsCmd_RefusesUnreadableFrontMatter(t *testing.T) {
	t.Parallel()

	const original = "---\ntitle: [unclosed\n---\nBody.\n"
	path := filepath.Join(t.TempDir(), "_index.md")
	require.NoError(t, os.WriteFile(path, []byte(original), 0o600))

	cmd := SanitizeDocsCmd()
	cmd.SetArgs([]string{"--in-place", path})
	cmd.SetOut(new(bytes.Buffer))
	cmd.SetErr(new(bytes.Buffer))
	require.Error(t, cmd.Execute())

	got, err := os.ReadFile(path)
	require.NoError(t, err)
	assert.Equal(t, original, string(got), "a refused page should be left for the caller to remove")
}
