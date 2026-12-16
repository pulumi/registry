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

package cmd

import (
	"bytes"
	"os"
	"path/filepath"
	"testing"

	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
)

func runCheckDocs(t *testing.T, args ...string) (stdout, stderr string, err error) {
	t.Helper()
	cmd := CheckDocsCmd()
	var out, errOut bytes.Buffer
	cmd.SetOut(&out)
	cmd.SetErr(&errOut)
	cmd.SetArgs(args)
	err = cmd.Execute()
	return out.String(), errOut.String(), err
}

func TestCheckDocsCmd(t *testing.T) {
	t.Parallel()
	dir := t.TempDir()
	clean := filepath.Join(dir, "clean.md")
	flagged := filepath.Join(dir, "flagged.md")
	require.NoError(t, os.WriteFile(clean, []byte("---\ntitle: X\n---\n\n[ok](https://example.com)\n"), 0o600))
	require.NoError(t, os.WriteFile(flagged, []byte("---\ntitle: X\n---\n\n<blink>x</blink>\n"), 0o600))

	t.Run("reports and succeeds", func(t *testing.T) {
		t.Parallel()
		out, errOut, err := runCheckDocs(t, clean, flagged)
		require.NoError(t, err)
		assert.Equal(t, flagged+":5: tag: blink\n"+flagged+":5: tag: /blink\n", out)
		assert.Contains(t, errOut, "2 finding(s) in 1 of 2 file(s)")
	})

	t.Run("strict fails when something is found", func(t *testing.T) {
		t.Parallel()
		_, _, err := runCheckDocs(t, "--strict", flagged)
		require.Error(t, err)
	})

	t.Run("strict passes a clean page", func(t *testing.T) {
		t.Parallel()
		out, _, err := runCheckDocs(t, "--strict", clean)
		require.NoError(t, err)
		assert.Empty(t, out)
	})

	t.Run("github annotations", func(t *testing.T) {
		t.Parallel()
		out, _, err := runCheckDocs(t, "--github-annotations", flagged)
		require.NoError(t, err)
		assert.Contains(t, out, "::warning file="+flagged+",line=5::tag: blink\n")
	})

	t.Run("missing file", func(t *testing.T) {
		t.Parallel()
		_, _, err := runCheckDocs(t, filepath.Join(dir, "nope.md"))
		require.Error(t, err)
	})
}
