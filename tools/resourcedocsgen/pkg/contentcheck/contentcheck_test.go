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

package contentcheck

import (
	"testing"

	"github.com/stretchr/testify/assert"
)

func TestCheckAllowsCommonPackageMarkup(t *testing.T) {
	t.Parallel()

	page := `---
title: Example
layout: package
---

<!-- a comment -->
<div align="center"><img src="https://example.com/logo.png" alt="Logo" width="200"></div>

Text with a <br> break, <a href="https://example.com" target="_blank">a link</a>, and
<a href="/registry/packages/example/">a relative one</a>. Mail <a href="mailto:a@example.com">us</a>.

- [x] <input type="checkbox" checked disabled> done

[Markdown](https://example.com) and ![image](images/a.png) and <https://example.com>.

## Heading {#custom-id .some-class}

{{< chooser language "typescript,python" >}}
{{% choosable language typescript %}}

` + "```html\n<script>this is code</script>\n{{</* notashortcode */>}}\n```" + `

Inline ` + "`<iframe>`" + ` code is fine.

{{% /choosable %}}
{{< /chooser >}}

{{% notes type="info" %}}
See [the docs]({{< relref "/docs" >}}).
{{% /notes %}}
`
	assert.Empty(t, Check([]byte(page)))
}

func TestCheckReportsWhatIsNotAllowed(t *testing.T) {
	t.Parallel()

	tests := []struct {
		name string
		page string
		want []Finding
	}{
		{
			name: "tag",
			page: "Text <iframe src=\"https://example.com\"></iframe>\n",
			want: []Finding{{1, KindTag, "iframe"}, {1, KindTag, "/iframe"}},
		},
		{
			name: "html block tag",
			page: "<object data=\"x\">\n</object>\n",
			want: []Finding{{1, KindTag, "object"}, {2, KindTag, "/object"}},
		},
		{
			name: "attribute",
			page: "<img src=\"a.png\" onload=\"x()\" style=\"position:fixed\">\n",
			want: []Finding{{1, KindAttribute, "img onload"}, {1, KindAttribute, "img style"}},
		},
		{
			name: "placeholder that looks like a tag",
			page: "Set `HOST` to <host>:<port>.\n",
			want: []Finding{{1, KindTag, "host"}, {1, KindTag, "port"}},
		},
		{
			name: "input that isn't a checkbox",
			page: "<input type=\"password\">\n",
			want: []Finding{{1, KindAttribute, "input type=password"}},
		},
		{
			name: "html url scheme, with an entity and a tab",
			page: "<a href=\"java&#x09;script:void(0)\">x</a>\n",
			want: []Finding{{1, KindURL, "a href java script:void(0)"}},
		},
		{
			name: "markdown link scheme",
			page: "One\n\n[x](javascript:void(0))\n",
			want: []Finding{{3, KindURL, "link javascript:void(0)"}},
		},
		{
			name: "reference link scheme",
			page: "[x][ref]\n\n[ref]: vbscript:x\n",
			want: []Finding{{1, KindURL, "link vbscript:x"}},
		},
		{
			name: "image scheme",
			page: "![x](data:text/html,x)\n",
			want: []Finding{{1, KindURL, "image data:text/html,x"}},
		},
		{
			name: "autolink scheme",
			page: "<javascript:void(0)>\n",
			want: []Finding{{1, KindURL, "link javascript:void(0)"}},
		},
		{
			name: "heading attribute",
			page: "## Title {#ok onclick=\"x()\"}\n",
			want: []Finding{{1, KindHeadingAttribute, "onclick"}},
		},
		{
			name: "shortcode, even in a code block",
			page: "```\n{{< youtube abc >}}\n```\n",
			want: []Finding{{2, KindShortcode, "youtube"}},
		},
		{
			name: "line numbers count the front matter",
			page: "---\ntitle: X\n---\n\nText\n<script>x</script>\n",
			want: []Finding{{6, KindTag, "script"}, {6, KindTag, "/script"}},
		},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			t.Parallel()
			assert.Equal(t, tt.want, Check([]byte(tt.page)))
		})
	}
}

func TestCheckDescription(t *testing.T) {
	t.Parallel()

	assert.Empty(t, CheckDescription("A plain description: nothing to see."))
	assert.Empty(t, CheckDescription(
		`The <span pulumi-lang-nodejs="bucketName" pulumi-lang-python="bucket_name">bucket_name</span> to use.`))
	assert.Empty(t, CheckDescription(
		"{{% examples %}}\n## Example Usage\n{{% example %}}\nx\n{{% /example %}}\n{{% /examples %}}"))
	assert.Equal(t, []Finding{{1, KindAttribute, "span onclick"}},
		CheckDescription(`<span onclick="x()">name</span>`))
	assert.Equal(t, []Finding{{1, KindShortcode, "examples"}}, Check([]byte("{{% examples %}}\n")),
		"examples is only allowed in schema descriptions")
}

func TestScheme(t *testing.T) {
	t.Parallel()

	for u, want := range map[string]string{
		"https://example.com":   "https",
		"HTTP://example.com":    "http",
		"mailto:a@example.com":  "mailto",
		"  \x01javascript:x":    "javascript",
		"jav\nascript:x":        "javascript",
		"/registry/packages/":   "",
		"../a.png":              "",
		"//example.com/a":       "",
		"#anchor":               "",
		"?q=a:b":                "",
		"images/a:b.png":        "",
		":nothing":              "",
		"1http://example.com":   "",
		"a+b-c.d:rest":          "a+b-c.d",
		"page.md#section:other": "",
	} {
		assert.Equal(t, want, Scheme(u), "Scheme(%q)", u)
	}
}
