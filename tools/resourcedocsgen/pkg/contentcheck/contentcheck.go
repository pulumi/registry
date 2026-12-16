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

// Package contentcheck reports HTML, links and Hugo shortcodes in package docs
// that fall outside what the registry allows. It parses Markdown the way Hugo
// does (goldmark, with the extensions in config/_default/config.yml), so it
// looks at the same raw HTML, links and headings Hugo will render.
package contentcheck

import (
	"bytes"
	"fmt"
	"regexp"
	"slices"
	"sort"
	"strings"

	"github.com/yuin/goldmark"
	"github.com/yuin/goldmark/ast"
	"github.com/yuin/goldmark/extension"
	"github.com/yuin/goldmark/parser"
	"github.com/yuin/goldmark/text"
	"golang.org/x/net/html"
)

// Kinds of finding.
const (
	KindTag              = "tag"
	KindAttribute        = "attribute"
	KindURL              = "url"
	KindHeadingAttribute = "heading-attribute"
	KindShortcode        = "shortcode"
)

// Finding is one thing in a page that the registry doesn't allow.
type Finding struct {
	Line   int    // 1-based line in the checked text
	Kind   string // one of the Kind constants
	Detail string // the tag, attribute, URL or shortcode, shortened
}

func (f Finding) String() string {
	return fmt.Sprintf("line %d: %s: %s", f.Line, f.Kind, f.Detail)
}

// globalAttributes may appear on any allowed tag.
var globalAttributes = []string{"id", "class", "title", "align", "width", "height"}

// allowedTags maps each allowed HTML tag to the attributes it may carry beyond
// globalAttributes.
var allowedTags = map[string][]string{
	"a":          {"href", "name", "target", "rel"},
	"abbr":       nil,
	"b":          nil,
	"blockquote": nil,
	"br":         nil,
	"caption":    nil,
	"center":     nil,
	"code":       nil,
	"dd":         nil,
	"del":        nil,
	"details":    {"open"},
	"div":        nil,
	"dl":         nil,
	"dt":         nil,
	"em":         nil,
	"h1":         nil,
	"h2":         nil,
	"h3":         nil,
	"h4":         nil,
	"h5":         nil,
	"h6":         nil,
	"hr":         nil,
	"i":          nil,
	"img":        {"src", "alt", "loading"},
	"input":      {"type", "checked", "disabled"},
	"kbd":        nil,
	"li":         nil,
	"ol":         {"start", "type"},
	"p":          nil,
	"pre":        nil,
	"s":          nil,
	"small":      nil,
	"span":       nil,
	"strong":     nil,
	"sub":        nil,
	"summary":    nil,
	"sup":        nil,
	"table":      nil,
	"tbody":      nil,
	"td":         {"colspan", "rowspan"},
	"tfoot":      nil,
	"th":         {"colspan", "rowspan", "scope"},
	"thead":      nil,
	"tr":         nil,
	"u":          nil,
	"ul":         nil,
}

// urlAttributes hold a URL, whose scheme is checked.
var urlAttributes = []string{"href", "src"}

// allowedInputTypes are the input types allowed, for task-list checkboxes.
var allowedInputTypes = []string{"checkbox"}

// allowedSchemes are the URL schemes allowed. A URL with no scheme is relative
// and is allowed too.
var allowedSchemes = []string{"http", "https", "mailto"}

// AllowedShortcodes are the Hugo shortcodes package docs may use.
var AllowedShortcodes = []string{"chooser", "choosable", "notes", "relref"}

// schemaShortcodes are the extra shortcodes a schema description may use. The
// docs generator reads them to find a resource's examples.
var schemaShortcodes = []string{"examples", "example"}

// schemaSpanAttributes are the extra attributes a span in a schema description
// may carry. Bridged providers mark language-specific names with them.
var schemaSpanAttributes = []string{
	"pulumi-lang-dotnet", "pulumi-lang-go", "pulumi-lang-hcl", "pulumi-lang-java",
	"pulumi-lang-nodejs", "pulumi-lang-python", "pulumi-lang-yaml",
}

// headingAttributes are the attributes a Markdown heading's {...} block may set.
var headingAttributes = []string{"id", "class"}

// Check reports what in a Markdown page, front matter included, falls outside
// what the registry allows. Findings are in line order.
func Check(src []byte) []Finding {
	body, offset := splitFrontMatter(src)
	c := &checker{src: src, offset: offset}
	c.shortcodes(body)
	c.markdown(body)
	sort.SliceStable(c.findings, func(i, j int) bool { return c.findings[i].Line < c.findings[j].Line })
	return c.findings
}

// CheckDescription reports what in a schema description falls outside what the
// registry allows. Descriptions are Markdown without front matter.
func CheckDescription(desc string) []Finding {
	if !mayNeedCheck(desc) {
		return nil
	}
	c := &checker{src: []byte(desc), schema: true}
	c.shortcodes(c.src)
	c.markdown(c.src)
	sort.SliceStable(c.findings, func(i, j int) bool { return c.findings[i].Line < c.findings[j].Line })
	return c.findings
}

// mayNeedCheck reports whether s has any of the characters that raw HTML,
// autolinks, links, link definitions, heading attributes or shortcodes need.
// Most schema descriptions have none, and are skipped without parsing.
func mayNeedCheck(s string) bool {
	return strings.ContainsAny(s, "<{") || strings.Contains(s, "](") || strings.Contains(s, "]:")
}

type checker struct {
	src      []byte // the whole page, for line numbers
	offset   int    // where the body starts in src
	schema   bool   // checking a schema description
	findings []Finding
}

func (c *checker) add(bodyPos int, kind, detail string) {
	line := 1 + bytes.Count(c.src[:min(c.offset+bodyPos, len(c.src))], []byte("\n"))
	c.findings = append(c.findings, Finding{Line: line, Kind: kind, Detail: shorten(detail)})
}

// splitFrontMatter returns the page after its YAML front matter and the offset
// the body starts at. A page with no front matter is all body.
func splitFrontMatter(src []byte) ([]byte, int) {
	if !bytes.HasPrefix(src, []byte("---\n")) {
		return src, 0
	}
	pos := 4
	for pos < len(src) {
		end := bytes.IndexByte(src[pos:], '\n')
		line := src[pos:]
		next := len(src)
		if end >= 0 {
			line = src[pos : pos+end]
			next = pos + end + 1
		}
		if string(bytes.TrimRight(line, " \t")) == "---" {
			return src[next:], next
		}
		pos = next
	}
	return src, 0
}

// shortcodeOpen matches a shortcode's opening or closing tag. Hugo reads
// shortcodes anywhere in a page, code blocks included, so the whole body is
// searched.
var shortcodeOpen = regexp.MustCompile(`\{\{[<%]\s*/?\s*([^\s>%}/]+)`)

func (c *checker) shortcodes(body []byte) {
	for _, m := range shortcodeOpen.FindAllSubmatchIndex(body, -1) {
		name := string(body[m[2]:m[3]])
		if bytes.HasPrefix(bytes.TrimLeft(body[m[0]+3:], " \t"), []byte("/*")) {
			continue // a shortcode comment, which Hugo prints as text
		}
		if slices.Contains(AllowedShortcodes, name) ||
			(c.schema && slices.Contains(schemaShortcodes, name)) {
			continue
		}
		c.add(m[0], KindShortcode, name)
	}
}

func newMarkdown() goldmark.Markdown {
	return goldmark.New(
		goldmark.WithExtensions(
			extension.DefinitionList,
			extension.Footnote,
			extension.Strikethrough,
			extension.Table,
			extension.TaskList,
			extension.Typographer,
		),
		goldmark.WithParserOptions(
			parser.WithAutoHeadingID(),
			parser.WithHeadingAttribute(),
		),
	)
}

func (c *checker) markdown(body []byte) {
	doc := newMarkdown().Parser().Parse(text.NewReader(body))
	_ = ast.Walk(doc, func(n ast.Node, entering bool) (ast.WalkStatus, error) {
		if !entering {
			return ast.WalkContinue, nil
		}
		switch n := n.(type) {
		case *ast.HTMLBlock:
			var b bytes.Buffer
			lines := n.Lines()
			for i := 0; i < lines.Len(); i++ {
				seg := lines.At(i)
				b.Write(seg.Value(body))
			}
			if n.HasClosure() {
				b.Write(n.ClosureLine.Value(body))
			}
			if lines.Len() > 0 {
				c.html(b.Bytes(), lines.At(0).Start)
			}
		case *ast.RawHTML:
			var b bytes.Buffer
			for i := 0; i < n.Segments.Len(); i++ {
				seg := n.Segments.At(i)
				b.Write(seg.Value(body))
			}
			if n.Segments.Len() > 0 {
				c.html(b.Bytes(), n.Segments.At(0).Start)
			}
		case *ast.Link:
			c.url(string(n.Destination), nodePos(n), "link")
		case *ast.Image:
			c.url(string(n.Destination), nodePos(n), "image")
		case *ast.AutoLink:
			c.url(string(n.URL(body)), nodePos(n), "link")
		case *ast.Heading:
			for _, a := range n.Attributes() {
				name := strings.ToLower(string(a.Name))
				if !slices.Contains(headingAttributes, name) {
					c.add(nodePos(n), KindHeadingAttribute, name)
				}
			}
		}
		return ast.WalkContinue, nil
	})
}

// nodePos returns where n's text starts in the body: its first block line or
// text segment, or else its nearest enclosing block's first line. It returns
// -1 if none of those exists.
func nodePos(n ast.Node) int {
	if p := firstPos(n); p >= 0 {
		return p
	}
	for p := n.Parent(); p != nil; p = p.Parent() {
		if p.Type() == ast.TypeBlock && p.Lines().Len() > 0 {
			return p.Lines().At(0).Start
		}
	}
	return -1
}

func firstPos(n ast.Node) int {
	if n.Type() == ast.TypeBlock && n.Lines().Len() > 0 {
		return n.Lines().At(0).Start
	}
	for ch := n.FirstChild(); ch != nil; ch = ch.NextSibling() {
		if t, ok := ch.(*ast.Text); ok {
			return t.Segment.Start
		}
		if p := firstPos(ch); p >= 0 {
			return p
		}
	}
	return -1
}

// html checks a piece of raw HTML that starts at pos in the body.
func (c *checker) html(raw []byte, pos int) {
	z := html.NewTokenizer(bytes.NewReader(raw))
	consumed := 0
	for {
		tt := z.Next()
		if tt == html.ErrorToken {
			return
		}
		at := pos + consumed
		consumed += len(z.Raw())
		switch tt {
		case html.ErrorToken, html.TextToken, html.CommentToken:
		case html.DoctypeToken:
			c.add(at, KindTag, "!doctype")
		case html.StartTagToken, html.SelfClosingTagToken, html.EndTagToken:
			tok := z.Token()
			name := strings.ToLower(tok.Data)
			extra, ok := allowedTags[name]
			if !ok {
				if tt == html.EndTagToken {
					c.add(at, KindTag, "/"+name)
				} else {
					c.add(at, KindTag, name)
				}
				continue
			}
			for _, a := range tok.Attr {
				key := strings.ToLower(a.Key)
				if a.Namespace != "" {
					key = strings.ToLower(a.Namespace) + ":" + key
				}
				allowed := slices.Contains(globalAttributes, key) || slices.Contains(extra, key) ||
					(c.schema && name == "span" && slices.Contains(schemaSpanAttributes, key))
				switch {
				case !allowed:
					c.add(at, KindAttribute, name+" "+key)
				case slices.Contains(urlAttributes, key):
					c.url(a.Val, at, name+" "+key)
				case name == "input" && key == "type" &&
					!slices.Contains(allowedInputTypes, strings.ToLower(strings.TrimSpace(a.Val))):
					c.add(at, KindAttribute, "input type="+a.Val)
				}
			}
		}
	}
}

// url checks the scheme of a URL found at pos in the body. where says what
// holds it, such as "link" or "img src".
func (c *checker) url(u string, pos int, where string) {
	if scheme := Scheme(u); scheme != "" && !slices.Contains(allowedSchemes, scheme) {
		c.add(max(pos, 0), KindURL, where+" "+u)
	}
}

// Scheme returns a URL's scheme in lower case, or "" for a relative URL. Like
// a browser, it ignores leading spaces and control characters, and tabs and
// newlines anywhere.
func Scheme(u string) string {
	u = strings.TrimLeftFunc(u, func(r rune) bool { return r <= ' ' })
	u = strings.Map(func(r rune) rune {
		if r == '\t' || r == '\n' || r == '\r' {
			return -1
		}
		return r
	}, u)
	for i, r := range u {
		switch {
		case r == ':':
			if i == 0 {
				return ""
			}
			return strings.ToLower(u[:i])
		case r == '/' || r == '?' || r == '#':
			return ""
		case i == 0 && !isASCIILetter(r):
			return ""
		case !isASCIILetter(r) && (r < '0' || r > '9') && r != '+' && r != '-' && r != '.':
			return ""
		}
	}
	return ""
}

func isASCIILetter(r rune) bool { return ('a' <= r && r <= 'z') || ('A' <= r && r <= 'Z') }

func shorten(s string) string {
	s = strings.Join(strings.Fields(s), " ")
	if len(s) > 120 {
		return s[:117] + "..."
	}
	return s
}
