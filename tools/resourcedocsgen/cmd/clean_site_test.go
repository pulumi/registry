// Copyright 2026, Pulumi Corporation.
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//	http://www.apache.org/licenses/LICENSE-2.0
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
	"regexp"
	"strings"
	"testing"

	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
)

const testBoundary = "0123456789abcdef0123456789abcdef"

func writeTestFile(t *testing.T, path, content string) {
	t.Helper()
	require.NoError(t, os.MkdirAll(filepath.Dir(path), 0o755))
	require.NoError(t, os.WriteFile(path, []byte(content), 0o600))
}

func testPage(content string) string {
	return `<body><script>site()</script><div hidden data-content-start=` + testBoundary + `></div>` +
		content + `<div hidden data-content-end=` + testBoundary + `></div></body>`
}

// testSite lays out a community package, a versioned copy of it, a package
// Pulumi publishes and one with no metadata, each with the same page.
func testSite(t *testing.T, content string) (siteDir, metadataDir string) {
	t.Helper()
	root := t.TempDir()
	siteDir = filepath.Join(root, "public", "registry", "packages")
	metadataDir = filepath.Join(root, "metadata")

	writeTestFile(t, filepath.Join(metadataDir, "community.yaml"),
		"publisher: Someone\nrepo_url: https://github.com/someone/pulumi-community\n")
	writeTestFile(t, filepath.Join(metadataDir, "ours.yaml"),
		"publisher: Pulumi\nrepo_url: https://github.com/pulumi/pulumi-ours\n")
	writeTestFile(t, filepath.Join(metadataDir, "claims-pulumi.yaml"),
		"publisher: Pulumi\nrepo_url: https://github.com/someone/pulumi-claims\n")
	writeTestFile(t, filepath.Join(metadataDir, "lookalike.yaml"),
		"publisher: Pulumi\nrepo_url: https://github.com/pulumi-fan/pulumi-lookalike\n")

	for _, pkg := range []string{"community", "community@1.2.3", "ours", "claims-pulumi", "lookalike", "unlisted"} {
		writeTestFile(t, filepath.Join(siteDir, pkg, "api-docs", "thing", "index.html"), testPage(content))
	}
	writeTestFile(t, filepath.Join(siteDir, "index.html"), `<body><script>list()</script></body>`)
	writeTestFile(t, filepath.Join(siteDir, "community", "schema.json"), `{"description": "<script>x</script>"}`)
	return siteDir, metadataDir
}

func runCleanSite(t *testing.T, args ...string) (string, error) {
	t.Helper()
	cmd := CleanSiteCmd()
	var out bytes.Buffer
	cmd.SetOut(&out)
	cmd.SetErr(&out)
	cmd.SetArgs(args)
	err := cmd.Execute()
	return out.String(), err
}

func readPage(t *testing.T, siteDir, pkg string) string {
	t.Helper()
	data, err := os.ReadFile(filepath.Join(siteDir, pkg, "api-docs", "thing", "index.html"))
	require.NoError(t, err)
	return string(data)
}

const (
	dirtyContent = `<p onclick=x>a <region></p><script>y</script>`
	cleanContent = `<p>a &lt;region&gt;</p>`
)

func TestCleanSiteRewritesCommunityPackagesOnly(t *testing.T) {
	siteDir, metadataDir := testSite(t, dirtyContent)
	t.Setenv(boundaryEnv, testBoundary)

	out, err := runCleanSite(t, "--siteDir", siteDir, "--metadataDir", metadataDir)
	require.NoError(t, err)

	for _, pkg := range []string{"community", "community@1.2.3", "claims-pulumi", "lookalike", "unlisted"} {
		assert.Equal(t, testPage(cleanContent), readPage(t, siteDir, pkg), pkg)
	}
	assert.Equal(t, testPage(dirtyContent), readPage(t, siteDir, "ours"))

	assert.Contains(t, out, "Checked 7 pages with 6 content regions; rewrote 5.\n")
	assert.Contains(t, out, `"community": 6 changes on 2 pages (rewritten)`+"\n"+
		"    2 x attribute <p onclick>\n    2 x element <region>\n    2 x element <script>\n")
	assert.Contains(t, out, `"ours": 3 changes on 1 pages (reported only)`+"\n")

	schema, err := os.ReadFile(filepath.Join(siteDir, "community", "schema.json"))
	require.NoError(t, err)
	assert.Equal(t, `{"description": "<script>x</script>"}`, string(schema))
}

func TestCleanSiteEnforceModes(t *testing.T) {
	t.Parallel()
	t.Run("all", func(t *testing.T) {
		t.Parallel()
		siteDir, metadataDir := testSite(t, dirtyContent)
		_, err := runCleanSite(t, "--siteDir", siteDir, "--metadataDir", metadataDir,
			"--boundary", testBoundary, "--enforce", "all")
		require.NoError(t, err)
		assert.Equal(t, testPage(cleanContent), readPage(t, siteDir, "ours"))
		assert.Equal(t, testPage(cleanContent), readPage(t, siteDir, "community"))
	})
	t.Run("none", func(t *testing.T) {
		t.Parallel()
		siteDir, metadataDir := testSite(t, dirtyContent)
		out, err := runCleanSite(t, "--siteDir", siteDir, "--metadataDir", metadataDir,
			"--boundary", testBoundary, "--enforce", "none")
		require.NoError(t, err)
		assert.Equal(t, testPage(dirtyContent), readPage(t, siteDir, "community"))
		assert.Contains(t, out, `"community": 6 changes on 2 pages (reported only)`)
	})
	t.Run("unknown", func(t *testing.T) {
		t.Parallel()
		siteDir, metadataDir := testSite(t, dirtyContent)
		_, err := runCleanSite(t, "--siteDir", siteDir, "--metadataDir", metadataDir,
			"--boundary", testBoundary, "--enforce", "some")
		require.Error(t, err)
		assert.Equal(t, testPage(dirtyContent), readPage(t, siteDir, "community"))
	})
}

func TestCleanSiteLeavesCleanPagesAlone(t *testing.T) {
	t.Parallel()
	siteDir, metadataDir := testSite(t, cleanContent)
	page := filepath.Join(siteDir, "community", "api-docs", "thing", "index.html")
	before, err := os.Stat(page)
	require.NoError(t, err)

	out, err := runCleanSite(t, "--siteDir", siteDir, "--metadataDir", metadataDir, "--boundary", testBoundary)
	require.NoError(t, err)
	assert.Equal(t, "Checked 7 pages with 6 content regions; rewrote 0.\n", out)

	after, err := os.Stat(page)
	require.NoError(t, err)
	assert.Equal(t, before.ModTime(), after.ModTime())
}

func TestCleanSiteFailsWhenNoPageHasARegion(t *testing.T) {
	t.Parallel()
	siteDir, metadataDir := testSite(t, dirtyContent)
	other := strings.Repeat("f", 32)
	_, err := runCleanSite(t, "--siteDir", siteDir, "--metadataDir", metadataDir, "--boundary", other)
	require.ErrorContains(t, err, "no page under")
	assert.Equal(t, testPage(dirtyContent), readPage(t, siteDir, "community"))
}

func TestCleanSiteNeedsABoundary(t *testing.T) {
	siteDir, metadataDir := testSite(t, dirtyContent)
	t.Setenv(boundaryEnv, "")
	_, err := runCleanSite(t, "--siteDir", siteDir, "--metadataDir", metadataDir)
	require.ErrorContains(t, err, "content boundary")
	_, err = runCleanSite(t, "--siteDir", siteDir, "--metadataDir", metadataDir, "--boundary", "short")
	require.ErrorContains(t, err, "content boundary")
}

func TestCleanSiteFailsWithoutMetadata(t *testing.T) {
	t.Parallel()
	siteDir, _ := testSite(t, dirtyContent)
	_, err := runCleanSite(t, "--siteDir", siteDir, "--metadataDir", t.TempDir(), "--boundary", testBoundary)
	require.ErrorContains(t, err, "no package metadata")
	assert.Equal(t, testPage(dirtyContent), readPage(t, siteDir, "community"))
}

func TestCleanSiteReportsAPageWithNoEndMarker(t *testing.T) {
	t.Parallel()
	siteDir, metadataDir := testSite(t, cleanContent)
	page := filepath.Join(siteDir, "community", "index.html")
	writeTestFile(t, page, `<div hidden data-content-start=`+testBoundary+`></div><p>a</p><script>x</script>`)

	out, err := runCleanSite(t, "--siteDir", siteDir, "--metadataDir", metadataDir, "--boundary", testBoundary)
	require.NoError(t, err)
	assert.Contains(t, out, `No end marker, so checked to the end of the page: "community/index.html"`)
	data, err := os.ReadFile(page)
	require.NoError(t, err)
	assert.Equal(t, `<div hidden data-content-start=`+testBoundary+`></div><p>a</p>`, string(data))
}

func TestPackageOfPage(t *testing.T) {
	t.Parallel()
	assert.Equal(t, "aws", packageOfPage(filepath.Join("aws", "api-docs", "s3", "bucket", "index.html")))
	assert.Equal(t, "aws", packageOfPage(filepath.Join("aws@6.0.0", "index.html")))
	assert.Equal(t, "index.html", packageOfPage("index.html"))
}

// Every layout must render page content through the partial that writes the
// markers clean-site looks for. One that printed .Content itself would put a
// page's content outside the checked region.
func TestLayoutsRenderContentThroughTheMarkerPartial(t *testing.T) {
	t.Parallel()
	layouts := filepath.Join("..", "..", "..", "themes", "default", "layouts")
	partial := filepath.Join(layouts, "partials", "registry", "package", "content.html")
	// Reads .Content only to build JSON-LD, which it writes through jsonify.
	structuredData := filepath.Join(layouts, "partials", "registry", "structured-data.html")

	// The page's own .Content, as opposed to a resource's ($res.Content, (…).Content).
	rendersContent := regexp.MustCompile(`(?:^|[^\w.)])(?:\.Page)?\.Content\b`)
	comment := regexp.MustCompile(`(?s)\{\{-?\s*/\*.*?\*/\s*-?\}\}`)

	uses := 0
	require.NoError(t, filepath.WalkDir(layouts, func(path string, d os.DirEntry, err error) error {
		if err != nil || d.IsDir() || !strings.HasSuffix(path, ".html") {
			return err
		}
		data, err := os.ReadFile(path)
		if err != nil {
			return err
		}
		text := comment.ReplaceAllString(string(data), "")
		uses += strings.Count(text, `partial "registry/package/content.html" .`)
		if path == partial || path == structuredData {
			return nil
		}
		for _, line := range strings.Split(text, "\n") {
			if rendersContent.MatchString(line) {
				t.Errorf("%s renders page content outside registry/package/content.html: %s",
					path, strings.TrimSpace(line))
			}
		}
		return nil
	}))
	assert.Equal(t, 5, uses, "layouts that render the content partial")

	data, err := os.ReadFile(partial)
	require.NoError(t, err)
	assert.Contains(t, string(data), `data-content-start="{{ . }}"></div>{{ end -}}`+"\n{{ .Content }}\n")
	assert.Contains(t, string(data),
		"{{ .Content }}\n"+`{{- with getenv "PACKAGE_CONTENT_BOUNDARY" }}<div hidden data-content-end="{{ . }}">`)
	assert.NotContains(t, string(data), "site.Params", "page content can read site parameters")
}
