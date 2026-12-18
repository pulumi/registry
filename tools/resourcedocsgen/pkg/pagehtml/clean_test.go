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

package pagehtml

import (
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"

	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
	nethtml "golang.org/x/net/html"
	"golang.org/x/net/html/atom"
)

func clean(t *testing.T, in string) (string, []Finding) {
	t.Helper()
	out, findings, err := Clean([]byte(in))
	require.NoError(t, err)
	return string(out), findings
}

// What Hugo writes, minified, for the registry's own markup.
const generated = `<h2 id=example-usage>Example Usage</h2>` +
	`<div><pulumi-chooser type=language options=csharp,go,typescript,python,yaml,java,hcl>` +
	`<div><pulumi-choosable type=language values=typescript>` +
	`<div class=highlight><pre tabindex=0 class=chroma><code class=language-typescript data-lang=typescript>` +
	`<span class=line><span class=cl><span class=kr>const</span> x: Map&lt;string, Output&lt;string&gt;&gt; = ` +
	`a &amp;&amp; b;</span></span>` +
	`</code></pre></div></pulumi-choosable></div></pulumi-chooser></div>` +
	`<dl class=resources-properties><dt class="property-optional" title=Optional>` +
	`<span id=name_csharp><a data-swiftype-name=resource-property data-swiftype-type=text href=#name_csharp ` +
	`style=color:inherit;text-decoration:inherit>Name</a></span>` +
	`<span class=property-indicator></span><span class=property-type>string</span></dt><dd>The name.</dd></dl>` +
	`<table><thead><tr><th style=text-align:left>Key<th>Value<tbody><tr><td style=text-align:left><code>a</code>` +
	`<td>b</table>` +
	`<table><tbody><tr><td><pulumi-tooltip>Old<span slot=content>This value is deprecated.</span>` +
	`</pulumi-tooltip><td class=enum-value><pulumi-tooltip><code>old</code>` +
	`<span slot=content>This value is deprecated.</span></pulumi-tooltip></table>` +
	`<div class="note note-info">` +
	`<svg class="ph-icon ph-icon--fill" fill="currentColor" aria-hidden="true" focusable="false">` +
	`<use href="/registry/icons/sprite.1d817a7f.svg#p-info-fill"/></svg><div class=content><p>Note.</div></div>` +
	`<ul><li><input checked disabled type=checkbox> done` +
	`<li><a href=https://example.com/a?b=1&amp;c=2 target=_blank rel="noopener noreferrer">link</a>` +
	`<li><a href=/docs/>relative</a><li><a href=mailto:someone@example.com>mail</a></ul>` +
	`<p><img src=https://example.com/logo.png alt=Logo width=120><br><em>a</em> <strong>b</strong> <del>c</del> ` +
	`a &lt; b<wbr>c<details><summary>More</summary><p>Hidden.</details><ol start=3><li>three</ol><hr>` +
	`<sup id=fnref:1><a href=#fn:1 class=footnote-ref role=doc-noteref>1</a></sup>`

func TestCleanLeavesGeneratedMarkupUntouched(t *testing.T) {
	t.Parallel()
	out, findings := clean(t, generated)
	assert.Equal(t, generated, out)
	assert.Empty(t, findings)
}

func TestCleanElements(t *testing.T) {
	t.Parallel()
	tests := []struct {
		name, in, want string
		findings       []Finding
	}{
		{
			name:     "an unknown element becomes text",
			in:       `<p>Set <region> to your region.</p>`,
			want:     `<p>Set &lt;region&gt; to your region.</p>`,
			findings: []Finding{{Kind: "element", Element: "region"}},
		},
		{
			name:     "its end tag becomes text too",
			in:       `<font color="red">red</font>`,
			want:     `&lt;font color=&#34;red&#34;&gt;red&lt;/font&gt;`,
			findings: []Finding{{Kind: "element", Element: "font"}},
		},
		{
			name:     "script goes with its body",
			in:       `<p>a</p><script>var x = "<p>";</script><p>b</p>`,
			want:     `<p>a</p><p>b</p>`,
			findings: []Finding{{Kind: "element", Element: "script"}},
		},
		{
			name:     "upper-case script goes too",
			in:       `a<SCRIPT SRC=//example.com/x.js></SCRIPT>b`,
			want:     `ab`,
			findings: []Finding{{Kind: "element", Element: "script"}},
		},
		{
			name:     "self-closing script takes what follows, as in a browser",
			in:       `a<script/>b</script>c`,
			want:     `ac`,
			findings: []Finding{{Kind: "element", Element: "script"}},
		},
		{
			name:     "an unclosed script takes the rest",
			in:       `a<script>b<p>c`,
			want:     `a`,
			findings: []Finding{{Kind: "element", Element: "script"}},
		},
		{
			name: "the other raw-text elements go with their bodies",
			in: `<style>p{}</style><iframe src=x></iframe><textarea><p></textarea>` +
				`<title>t</title><noscript><p></noscript><xmp><p></xmp><noembed>x</noembed>ok`,
			want: `ok`,
			findings: []Finding{
				{Kind: "element", Element: "style"},
				{Kind: "element", Element: "iframe"},
				{Kind: "element", Element: "textarea"},
				{Kind: "element", Element: "title"},
				{Kind: "element", Element: "noscript"},
				{Kind: "element", Element: "xmp"},
				{Kind: "element", Element: "noembed"},
			},
		},
		{
			name:     "plaintext takes the rest",
			in:       `a<plaintext>b</plaintext><p>c`,
			want:     `a`,
			findings: []Finding{{Kind: "element", Element: "plaintext"}},
		},
		{
			name: "elements with behavior become text",
			in: `<form action=/x><button>go</button></form><object data=x></object><embed src=x>` +
				`<base href=//example.com/><link rel=stylesheet href=x><meta http-equiv=refresh content=0>` +
				`<math><mi>x</mi></math>`,
			want: `&lt;form action=/x&gt;&lt;button&gt;go&lt;/button&gt;&lt;/form&gt;&lt;object data=x&gt;&lt;/object&gt;` +
				`&lt;embed src=x&gt;&lt;base href=//example.com/&gt;&lt;link rel=stylesheet href=x&gt;` +
				`&lt;meta http-equiv=refresh content=0&gt;&lt;math&gt;&lt;mi&gt;x&lt;/mi&gt;&lt;/math&gt;`,
			findings: []Finding{
				{Kind: "element", Element: "form"},
				{Kind: "element", Element: "button"},
				{Kind: "element", Element: "object"},
				{Kind: "element", Element: "embed"},
				{Kind: "element", Element: "base"},
				{Kind: "element", Element: "link"},
				{Kind: "element", Element: "meta"},
				{Kind: "element", Element: "math"},
				{Kind: "element", Element: "mi"},
			},
		},
		{
			name: "inside svg only use is kept",
			in: `<svg class=i><use href=/icons/sprite.svg#a /><animate attributeName=href />` +
				`<foreignObject><p>x</p></foreignObject></svg>`,
			want: `<svg class=i><use href=/icons/sprite.svg#a />&lt;animate attributeName=href /&gt;` +
				`&lt;foreignObject&gt;<p>x</p>&lt;/foreignObject&gt;</svg>`,
			findings: []Finding{
				{Kind: "element", Element: "animate"}, {Kind: "element", Element: "foreignobject"},
			},
		},
		{
			name:     "a text input becomes text",
			in:       `<input type=text name=q><input>`,
			want:     `&lt;input type=text name=q&gt;&lt;input&gt;`,
			findings: []Finding{{Kind: "element", Element: "input"}, {Kind: "element", Element: "input"}},
		},
		{
			name: "a checkbox is always disabled",
			in:   `<input type=checkbox>`,
			want: `<input type="checkbox" disabled="">`,
		},
		{
			name: "comments, doctypes and processing instructions are removed",
			in:   `a<!-- b --><!DOCTYPE html><?php c ?><![CDATA[ d ]]>e`,
			want: `ae`,
		},
		{
			name: "an unclosed comment takes the rest",
			in:   `a<!-- b <p>c`,
			want: `a`,
		},
		{
			name: "a tag cut off at the end is removed",
			in:   `a<div class="b`,
			want: `a`,
		},
		{
			name: "a lone angle bracket in text is written as an entity",
			in:   `a < b, 1<2, <3`,
			want: `a &lt; b, 1&lt;2, &lt;3`,
		},
		{
			name:     "an element name that isn't plain is not printed",
			in:       `<x"y>`,
			want:     `&lt;x&#34;y&gt;`,
			findings: []Finding{{Kind: "element", Element: "(other)"}},
		},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			t.Parallel()
			out, findings := clean(t, tt.in)
			assert.Equal(t, tt.want, out)
			assert.Equal(t, tt.findings, findings)
		})
	}
}

func TestCleanAttributes(t *testing.T) {
	t.Parallel()
	tests := []struct {
		name, in, want string
		findings       []Finding
	}{
		{
			name:     "an event handler is removed and the tag rewritten",
			in:       `<a href=/x onclick=go() class=y>z</a>`,
			want:     `<a href="/x" class="y">z</a>`,
			findings: []Finding{{Kind: "attribute", Element: "a", Attr: "onclick"}},
		},
		{
			name:     "upper-case names are read as a browser reads them",
			in:       `<IMG SRC=/a.png ONERROR=go()>`,
			want:     `<img src="/a.png">`,
			findings: []Finding{{Kind: "attribute", Element: "img", Attr: "onerror"}},
		},
		{
			name: "of two attributes with one name only the first is kept, as in a browser",
			in:   `<a href=/x href=javascript:y>z</a>`,
			want: `<a href="/x">z</a>`,
		},
		{
			name:     "so a refused first one takes the second with it",
			in:       `<a href=javascript:y href=/x>z</a>`,
			want:     `<a>z</a>`,
			findings: []Finding{{Kind: "link", Element: "a", Attr: "href"}},
		},
		{
			name: "attributes other elements may carry are removed",
			in:   `<p href=/x>a</p><div src=/x></div><span data-lang=go></span><a data-toggle=x srcset=/x></a>`,
			want: `<p>a</p><div></div><span></span><a></a>`,
			findings: []Finding{
				{Kind: "attribute", Element: "p", Attr: "href"},
				{Kind: "attribute", Element: "div", Attr: "src"},
				{Kind: "attribute", Element: "span", Attr: "data-lang"},
				{Kind: "attribute", Element: "a", Attr: "data-toggle"},
				{Kind: "attribute", Element: "a", Attr: "srcset"},
			},
		},
		{
			name: "aria attributes are kept",
			in:   `<span aria-label="Copy" aria-hidden=true>x</span>`,
			want: `<span aria-label="Copy" aria-hidden=true>x</span>`,
		},
		{
			name: "a tag with unusual spelling is rewritten even when everything in it is allowed",
			in:   `<a href = "/x"class=y>z</a>`,
			want: `<a href="/x" class="y">z</a>`,
		},
		{
			name: "a rewritten value is escaped",
			in:   `<a title='a "b" <c>' onclick=x>z</a>`,
			want: `<a title="a &#34;b&#34; &lt;c&gt;">z</a>`,
			findings: []Finding{
				{Kind: "attribute", Element: "a", Attr: "onclick"},
			},
		},
		{
			name: "a use element can only point at a sprite on this site",
			in: `<svg><use href=https://example.com/a.svg#b></use><use href=//example.com/a.svg#b></use>` +
				`<use xlink:href=/a.svg#b></use></svg>`,
			want: `<svg><use></use><use></use><use></use></svg>`,
			findings: []Finding{
				{Kind: "link", Element: "use", Attr: "href"},
				{Kind: "link", Element: "use", Attr: "href"},
				{Kind: "attribute", Element: "use", Attr: "xlink:href"},
			},
		},
		{
			name:     "an attribute name that isn't plain is not printed",
			in:       `<p a"b=c>x</p>`,
			want:     `<p>x</p>`,
			findings: []Finding{{Kind: "attribute", Element: "p", Attr: "(other)"}},
		},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			t.Parallel()
			out, findings := clean(t, tt.in)
			assert.Equal(t, tt.want, out)
			assert.Equal(t, tt.findings, findings)
		})
	}
}

func TestCleanKeepsOnlyTheSitesOwnContentClasses(t *testing.T) {
	t.Parallel()
	for in, want := range map[string]string{
		`<div class="note note-warning">a</div>`:            `<div class="note note-warning">a</div>`,
		`<span class=kd>a</span>`:                           `<span class=kd>a</span>`,
		`<code class=language-c++>a</code>`:                 `<code class=language-c++>a</code>`,
		`<div class="fixed inset-0 z-50 note">a</div>`:      `<div class="note">a</div>`,
		`<div class="absolute top-0 opacity-0">a</div>`:     `<div>a</div>`,
		`<div class=md:fixed>a</div>`:                       `<div>a</div>`,
		`<div class="note&#32;fixed">a</div>`:               `<div class="note">a</div>`,
		"<div class=\"note\tsticky\nline\">a</div>":         `<div class="note line">a</div>`,
		`<p class="highlight HIGHLIGHT notes x-note">a</p>`: `<p class="highlight">a</p>`,
	} {
		out, findings := clean(t, in)
		assert.Equal(t, want, out, in)
		if in == want {
			assert.Empty(t, findings, in)
		} else {
			assert.Equal(t, []Finding{{Kind: "class", Element: findings[0].Element, Attr: "class"}}, findings, in)
		}
	}
}

func TestCleanKeepsContentInsideItsContainer(t *testing.T) {
	t.Parallel()
	structure := []Finding{{Kind: "structure", Element: "content"}}
	for in, want := range map[string]string{
		// An end tag with nothing to close would close the element around the content.
		`a</div>b`:                   `ab`,
		`a</div></div></section>b`:   `ab`,
		`<div>a</div></div>b`:        `<div>a</div>b`,
		`<ul><li><div>a<li>b</div>c`: `<ul><li><div>a</div></li><li>bc</li></ul>`,
		`<dl><dd><div>a<dd>b</div>c`: `<dl><dd><div>a</div></dd><dd>bc</dd></dl>`,
		// An element left open would take in what follows the content.
		`<div>a`:                             `<div>a</div>`,
		`<table><tr><td>a`:                   `<table><tbody><tr><td>a</td></tr></tbody></table>`,
		`<b>a`:                               `<b>a</b>`,
		`<a href=/x>a`:                       `<a href="/x">a</a>`,
		`<span style=color:red><p>a</span>b`: `<span style="color:red"><p>ab</p></span>`,
		`<details><summary>a`:                `<details><summary>a</summary></details>`,
	} {
		out, findings := clean(t, in)
		assert.Equal(t, want, out, in)
		assert.Equal(t, structure, findings, in)
		assert.True(t, selfContained([]byte(out)), in)
	}

	// What Hugo's minifier leaves out is not an open element.
	for _, in := range []string{
		`<p>a<p>b`, `<ul><li>a<li>b</ul>`, `<table><thead><tr><th>a<tbody><tr><td>b</table>`,
		`<dl><dt>a<dd>b</dl>`, `a<br>b<hr><img src=/x.png>`, `<p>a</p></p>`,
	} {
		out, findings := clean(t, in)
		assert.Equal(t, in, out)
		assert.Empty(t, findings, in)
	}
	assert.Equal(t, "unbalanced tags", structure[0].String())
}

func TestLinkAllowed(t *testing.T) {
	t.Parallel()
	allowed := []string{
		"", "#anchor", "/docs/", "../x", "page.html?a=b:c", "//example.com/x", "?q=a:b",
		"http://example.com", "HTTPS://example.com", " https://example.com ", "mailto:a@example.com",
		"./a:b", "a/b:c",
	}
	for _, v := range allowed {
		assert.True(t, linkAllowed(v, true), "%q", v)
	}
	refused := []string{
		"javascript:x", "JaVaScRiPt:x", " javascript:x", "\x01javascript:x", "java\tscript:x",
		"java\nscript:x", "java\r\nscript:x", "data:text/html,x", "vbscript:x", "file:///etc/passwd",
		"blob:x", "ftp://example.com", "x-custom:y", "view-source:x",
	}
	for _, v := range refused {
		assert.False(t, linkAllowed(v, true), "%q", v)
	}
	assert.False(t, linkAllowed("mailto:a@example.com", false))
}

func TestCleanReadsLinkEntitiesAsABrowserDoes(t *testing.T) {
	t.Parallel()
	for _, href := range []string{
		`javascript&colon;x`, `&#106;avascript:x`, `&#x6A;avascript:x`, `java&Tab;script:x`,
		`java&NewLine;script:x`, `&#1;javascript:x`,
	} {
		out, findings := clean(t, `<a href="`+href+`">z</a><img src="`+href+`">`)
		assert.Equal(t, `<a>z</a><img>`, out, href)
		assert.Equal(t, []Finding{
			{Kind: "link", Element: "a", Attr: "href"}, {Kind: "link", Element: "img", Attr: "src"},
		}, findings, href)
	}
}

func TestStyleAllowed(t *testing.T) {
	t.Parallel()
	for _, v := range []string{
		"", "text-align:left", "color:inherit;text-decoration:inherit", "width: 9rem;", "COLOR: #fff",
		"display:block;margin-bottom:40px", "max-height:44px;max-width:100%", "border: 1px solid #ccc",
		"white-space:pre-wrap", "display:inline-block", "width:1200px", "color:#123456",
		"width:33.33333%", "font-size:1.125em", "margin:0 auto", "padding:.5em 1em", "font-size:1.5em;width:0",
	} {
		assert.True(t, styleAllowed(v), "%q", v)
	}
	for _, v := range []string{
		"position:fixed", "position:absolute;top:0", "background:url(//example.com/x)",
		"background-image:url(x)", "width:calc(100% - 1px)", "color:var(--x)", "color:red !important",
		`color:r\65 d`, "width:1px/**/", "z-index:9999", "opacity:0", "color", "behavior:x",
		"-moz-binding:x", "width:expression(x)", "content:'x'",
		"margin-top:-2000px", "margin:0 -4px", "margin-left: -1rem", "width:50000px", "padding:0,-1px",
		"margin:0-2000px", "width:1e6px", "width:9999vw", "width:2000em", "margin:0 - 4px", "width:+5px",
		"font-size:1.em", "width:100vh", "margin:auto-4px",
	} {
		assert.False(t, styleAllowed(v), "%q", v)
	}
}

func TestCleanIsStable(t *testing.T) {
	t.Parallel()
	for _, in := range hostile {
		once, _ := clean(t, in)
		twice, findings := clean(t, once)
		assert.Equal(t, once, twice, in)
		assert.Empty(t, findings, in)
	}
}

func TestCleanOutputParsesToAllowlistedMarkupOnly(t *testing.T) {
	t.Parallel()
	for _, in := range append(hostile, generated) {
		out, _ := clean(t, in)
		assertOnlyAllowlisted(t, out)
		assert.True(t, selfContained([]byte(out)), "%q", out)
	}
}

var hostile = []string{
	`<script>x</script>`, `<img src=x onerror=y>`, `<svg onload=x><script>y</script></svg>`,
	`<a href="javascript:x">y</a>`, `<iframe srcdoc="<script>x</script>">`,
	`<math><mtext><table><mglyph><style><img src onerror=x>`,
	`<svg><style><img src onerror=x></style></svg>`, `<svg><title><img src onerror=x></title></svg>`,
	`<noscript><p title="</noscript><img src onerror=x>">`, `<textarea><img src onerror=x>`,
	`<!--><img src onerror=x>-->`, `<!----!><img src onerror=x>-->`, `<![CDATA[<img src onerror=x>]]>`,
	`<svg><![CDATA[<img src onerror=x>]]></svg>`, `</p onclick=x>`, `<p/onclick=x>`, `<p onclick=x`,
	`<div><table><td><form><input type=image src onerror=x>`, `<select><option><img src onerror=x>`,
	`<template><img src onerror=x></template>`, `<a href="jav&#x0A;ascript:x">y</a>`,
	`<img src="x" style="background:url(javascript:x)">`, `<details open ontoggle=x>`,
	`<input type=checkbox autofocus onfocus=x>`, `<xmp><img src onerror=x></xmp><img src onerror=y>`,
	`<p title="><img src onerror=x>">`, `<p title='><img src onerror=x>'>`, "<p title=`><img src onerror=x>`>",
	`<a href=x onclick=y`, `<div data-content-end="x"></div><script>y</script>`,
	"<img\x00src=x onerror=y>", "<scr\x00ipt>x</scr\x00ipt>", `<<script>x</script>`, `<script<p>x</script>`,
	`<a href="&#x6A;&#x61;vascript:x">y</a>`, `<use href="data:image/svg+xml,x#y">`, `<svg><use href="/a.svg#b" onload=x>`,
	`<div class="fixed inset-0 z-50">x</div>`, `<p class="note&#9;absolute">x</p>`,
	`</div></div><b>x`, `<ul><li><div>a<li></div></div>x`, `<table><tr><td><a href=/x>`,
	`<p style="margin-top:-2000px">x</p>`, `<svg><b></svg></div>x`,
}

func assertOnlyAllowlisted(t *testing.T, fragment string) {
	t.Helper()
	nodes, err := nethtml.ParseFragment(strings.NewReader(fragment),
		&nethtml.Node{Type: nethtml.ElementNode, Data: "div", DataAtom: atom.Div})
	require.NoError(t, err)
	var walk func(n *nethtml.Node)
	walk = func(n *nethtml.Node) {
		switch n.Type {
		case nethtml.ElementNode:
			name := strings.ToLower(n.Data)
			attrs := make([]nethtml.Attribute, len(n.Attr))
			for i, a := range n.Attr {
				attrs[i] = nethtml.Attribute{Namespace: a.Namespace, Key: strings.ToLower(a.Key), Val: a.Val}
			}
			assert.True(t, elementAllowed(name, attrs), "element <%s> in %q", name, fragment)
			for _, a := range attrs {
				assert.Empty(t, attrProblem(name, a), "attribute %s on <%s> in %q", a.Key, name, fragment)
				if a.Key == "class" {
					_, dropped := filterClasses(a.Val)
					assert.False(t, dropped, "class %q on <%s> in %q", a.Val, name, fragment)
				}
			}
		case nethtml.CommentNode, nethtml.DoctypeNode:
			t.Errorf("comment or doctype in %q", fragment)
		case nethtml.TextNode, nethtml.DocumentNode, nethtml.ErrorNode, nethtml.RawNode:
		}
		for c := n.FirstChild; c != nil; c = c.NextSibling {
			walk(c)
		}
	}
	for _, n := range nodes {
		walk(n)
	}
}

func FuzzClean(f *testing.F) {
	for _, in := range append(hostile, generated) {
		f.Add(in)
	}
	f.Fuzz(func(t *testing.T, in string) {
		out, _, err := Clean([]byte(in))
		require.NoError(t, err)
		assertOnlyAllowlisted(t, string(out))
		assert.True(t, selfContained(out), "%q", out)
		again, findings, err := Clean(out)
		require.NoError(t, err)
		assert.Equal(t, string(out), string(again))
		assert.Empty(t, findings)
	})
}

func TestSummarize(t *testing.T) {
	t.Parallel()
	lines := Summarize([]Finding{
		{Kind: "element", Element: "region"},
		{Kind: "attribute", Element: "a", Attr: "onclick"},
		{Kind: "element", Element: "region"},
	})
	assert.Equal(t, []string{"2 x element <region>", "1 x attribute <a onclick>"}, lines)
}

// The golden files of the docs tests hold the markup the API docs templates
// write, so a template change that the allowlist doesn't cover fails here.
func TestCleanAllowsTheMarkupInTheDocsGoldenFiles(t *testing.T) {
	t.Parallel()
	root := filepath.Join("..", "..", "cmd", "docs", "testdata")
	// A start tag with an attribute, or a custom element. Placeholders in
	// description text, such as <name>, have neither.
	templateTag := regexp.MustCompile(`<(?:[a-z][a-z0-9]*-[a-z0-9-]+\b[^<>]*|[a-z][a-z0-9]*\s+[a-z-]+=[^<>]*)>`)
	pages := 0
	require.NoError(t, filepath.WalkDir(root, func(path string, d os.DirEntry, err error) error {
		if err != nil || d.IsDir() || !strings.HasSuffix(path, ".md.golden") {
			return err
		}
		data, err := os.ReadFile(path)
		if err != nil {
			return err
		}
		pages++
		for _, tag := range templateTag.FindAll(data, -1) {
			out, findings, err := cleanTokens(tag)
			require.NoError(t, err)
			if len(findings) > 0 {
				t.Errorf("%s: the allowlist changes %s to %s", path, tag, out)
			}
		}
		return nil
	}))
	assert.Positive(t, pages)
}
