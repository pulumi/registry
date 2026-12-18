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
package pagehtml

import (
	"strings"
	"testing"

	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
)

const (
	boundary      = "0123456789abcdef0123456789abcdef"
	otherBoundary = "ffffffffffffffffffffffffffffffff"
)

func cleanPage(t *testing.T, page string) (string, PageResult) {
	t.Helper()
	out, result, err := CleanPage([]byte(page), boundary)
	require.NoError(t, err)
	return string(out), result
}

func start(b string) string { return `<div hidden data-content-start=` + b + `></div>` }
func end(b string) string   { return `<div hidden data-content-end=` + b + `></div>` }

func TestCleanPageOnlyTouchesTheContentRegion(t *testing.T) {
	t.Parallel()
	head := `<!doctype html><html><head><script src=/js/bundle.js></script><style>p{}</style></head>` +
		`<body onload=init()><main>`
	foot := `</main><!-- footer --><script>window.x = "<p>";</script></body></html>`
	page := head + start(boundary) + `<p onclick=x>a</p><script>y</script>` + end(boundary) + foot

	out, result := cleanPage(t, page)
	assert.Equal(t, head+start(boundary)+`<p>a</p>`+end(boundary)+foot, out)
	assert.Equal(t, 1, result.Regions)
	assert.False(t, result.Unterminated)
	assert.Equal(t, []Finding{
		{Kind: "attribute", Element: "p", Attr: "onclick"}, {Kind: "element", Element: "script"},
	}, result.Findings)
}

func TestCleanPageReturnsACleanPageUnchanged(t *testing.T) {
	t.Parallel()
	page := `<body><script>x</script>` + start(boundary) + generated + end(boundary) + `<script>y</script></body>`
	out, result := cleanPage(t, page)
	assert.Equal(t, page, out)
	assert.Equal(t, 1, result.Regions)
	assert.Empty(t, result.Findings)
}

func TestCleanPageReadsQuotedMarkers(t *testing.T) {
	t.Parallel()
	page := `<div hidden data-content-start="` + boundary + `"></div>` + "\n<script>x</script>\n" +
		`<div hidden data-content-end="` + boundary + `"></div><script>y</script>`
	out, result := cleanPage(t, page)
	assert.Equal(t, `<div hidden data-content-start="`+boundary+`"></div>`+"\n\n"+
		`<div hidden data-content-end="`+boundary+`"></div><script>y</script>`, out)
	assert.Equal(t, 1, result.Regions)
}

func TestCleanPageHandlesEveryRegion(t *testing.T) {
	t.Parallel()
	page := `<script>a</script>` + start(boundary) + `<script>b</script>one` + end(boundary) +
		`<script>c</script>` + start(boundary) + `<script>d</script>two` + end(boundary) + `<script>e</script>`
	out, result := cleanPage(t, page)
	assert.Equal(t, `<script>a</script>`+start(boundary)+`one`+end(boundary)+
		`<script>c</script>`+start(boundary)+`two`+end(boundary)+`<script>e</script>`, out)
	assert.Equal(t, 2, result.Regions)
}

func TestCleanPageIgnoresMarkersWithAnotherValue(t *testing.T) {
	t.Parallel()
	// Content that writes its own end marker doesn't end the region.
	page := start(boundary) + `a` + end(otherBoundary) + `<script>x</script>` +
		`<div hidden data-content-end></div><script>y</script>b` + end(boundary) + `<script>z</script>`
	out, result := cleanPage(t, page)
	assert.Equal(t, start(boundary)+`a<div hidden=""></div><div hidden=""></div>b`+end(boundary)+`<script>z</script>`, out)
	assert.Equal(t, 1, result.Regions)
	assert.False(t, result.Unterminated)

	// And a page with no marker for this build's value has no region at all.
	page = start(otherBoundary) + `<script>x</script>` + end(otherBoundary)
	out, result = cleanPage(t, page)
	assert.Equal(t, page, out)
	assert.Zero(t, result.Regions)
}

func TestCleanPageWithoutAnEndMarkerCleansToTheEnd(t *testing.T) {
	t.Parallel()
	page := `<script>a</script>` + start(boundary) + `<p>b</p><script>c</script><footer>d</footer>`
	out, result := cleanPage(t, page)
	assert.Equal(t, `<script>a</script>`+start(boundary)+`<p>b</p>&lt;footer&gt;d&lt;/footer&gt;`, out)
	assert.True(t, result.Unterminated)
}

func TestCleanPageDropsATagTheEndMarkerWouldHaveCompleted(t *testing.T) {
	t.Parallel()
	page := start(boundary) + `<p>a</p><img src=/x.png title="` + end(boundary) + `<script>z</script>`
	out, _ := cleanPage(t, page)
	assert.Equal(t, start(boundary)+`<p>a</p>`+end(boundary)+`<script>z</script>`, out)
}

func TestCheckBoundary(t *testing.T) {
	t.Parallel()
	assert.NoError(t, CheckBoundary(boundary))
	for _, b := range []string{
		"", "abc", strings.Repeat("a", 31), strings.Repeat("A", 32), strings.Repeat("g", 32),
		strings.Repeat("a", 31) + `"`, strings.Repeat("a", 129),
	} {
		assert.Error(t, CheckBoundary(b), "%q", b)
	}
}
