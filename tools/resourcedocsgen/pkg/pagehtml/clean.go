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

// Package pagehtml limits the HTML of a rendered package page's content to
// the elements, attributes and link targets the registry's own generator,
// shortcodes and Markdown renderer produce.
package pagehtml

import (
	"bytes"
	"errors"
	"fmt"
	"html"
	"io"
	"regexp"
	"sort"
	"strings"

	nethtml "golang.org/x/net/html"
	"golang.org/x/net/html/atom"
)

// A Finding is one thing Clean changed. It carries names only, never values
// from the page, so it is safe to print in a job log.
type Finding struct {
	// Kind is "element", "attribute", "class", "link", "style" or "structure".
	Kind string
	// Element is the lower-case tag name, or "(other)" when the name has
	// characters outside a-z, 0-9, "-", "_" and ":".
	Element string
	// Attr is the attribute name, cleaned the same way. Empty for "element".
	Attr string
}

func (f Finding) String() string {
	if f.Kind == "structure" {
		return "unbalanced tags"
	}
	if f.Attr == "" {
		return fmt.Sprintf("%s <%s>", f.Kind, f.Element)
	}
	return fmt.Sprintf("%s <%s %s>", f.Kind, f.Element, f.Attr)
}

// Clean returns content with everything outside the allowlist made inert:
//
//   - An element that isn't allowed is written as visible text.
//
//   - An element whose body a browser doesn't parse as HTML (script, style,
//     textarea and the like) is removed with its body.
//
//   - An attribute that isn't allowed, or whose link or style value isn't, is
//     removed from its element.
//
//   - Comments and doctypes are removed.
//
//   - Content whose tags would close an element around it, or leave one of its
//     own open, is rewritten with every element closed where a browser would
//     close it.
//
// content is a fragment of rendered HTML, such as what Hugo writes for a page's
// .Content. When nothing needs changing, the result equals content byte for byte.
func Clean(content []byte) ([]byte, []Finding, error) {
	out, findings, err := cleanTokens(content)
	if err != nil {
		return nil, nil, err
	}
	if selfContained(out) {
		return out, findings, nil
	}
	findings = append(findings, Finding{Kind: "structure", Element: "content"})
	if rebuilt, ok := rebuild(out); ok {
		again, more, err := cleanTokens(rebuilt)
		if err == nil && len(more) == 0 && selfContained(again) {
			return again, findings, nil
		}
	}
	return []byte(html.EscapeString(string(content))), findings, nil
}

const (
	harnessOpen  = `<div><div>`
	harnessClose = `<div></div></div></div><div>x</div>`
)

// selfContained reports whether content, placed inside an element and
// followed by a sibling, leaves both and what comes after them as a browser
// would build them from the harness alone. It fails when the content closes
// an element around it, or leaves one of its own open.
func selfContained(content []byte) bool {
	page := make([]byte, 0, len(harnessOpen)+len(content)+len(harnessClose))
	page = append(append(append(page, harnessOpen...), content...), harnessClose...)
	roots, err := nethtml.ParseFragment(bytes.NewReader(page), fragmentContext())
	if err != nil || len(roots) != 2 {
		return false
	}
	outer, after := roots[0], roots[1]
	inner := outer.FirstChild
	if !bareDiv(outer) || !bareDiv(after) || inner == nil || inner != outer.LastChild || !bareDiv(inner) {
		return false
	}
	sibling := inner.LastChild
	text := after.FirstChild
	return sibling != nil && bareDiv(sibling) && sibling.FirstChild == nil &&
		text != nil && text == after.LastChild && text.Type == nethtml.TextNode && text.Data == "x"
}

func fragmentContext() *nethtml.Node {
	return &nethtml.Node{Type: nethtml.ElementNode, Data: "div", DataAtom: atom.Div}
}

func bareDiv(n *nethtml.Node) bool {
	return n.Type == nethtml.ElementNode && n.DataAtom == atom.Div && len(n.Attr) == 0
}

// rebuild writes content again from the tree a browser would build from it
// inside an element, so that each of its elements is closed and it closes
// none around it.
func rebuild(content []byte) ([]byte, bool) {
	roots, err := nethtml.ParseFragment(bytes.NewReader(content), fragmentContext())
	if err != nil {
		return nil, false
	}
	var out bytes.Buffer
	for _, n := range roots {
		if err := nethtml.Render(&out, n); err != nil {
			return nil, false
		}
	}
	return out.Bytes(), true
}

// cleanTokens does everything Clean does except rewrite content whose tags
// don't balance.
func cleanTokens(content []byte) ([]byte, []Finding, error) {
	var (
		out      bytes.Buffer
		findings []Finding
		dropping string
	)
	out.Grow(len(content))

	z := nethtml.NewTokenizer(bytes.NewReader(content))
	z.SetMaxBuf(0)
	for {
		tt := z.Next()
		if tt == nethtml.ErrorToken {
			if errors.Is(z.Err(), io.EOF) {
				return out.Bytes(), findings, nil
			}
			return nil, nil, z.Err()
		}
		raw := z.Raw()

		if dropping != "" {
			if tt == nethtml.EndTagToken {
				if name, _ := z.TagName(); string(name) == dropping {
					dropping = ""
				}
			}
			continue
		}

		switch tt {
		case nethtml.TextToken:
			writeText(&out, raw)

		case nethtml.StartTagToken, nethtml.SelfClosingTagToken:
			// Copy raw first: Token() reads attributes from the same buffer.
			rawTag := append([]byte(nil), raw...)
			tok := z.Token()
			name := tok.Data

			if unparsedBody[name] {
				findings = append(findings, Finding{Kind: "element", Element: logName(name)})
				dropping = name
				continue
			}
			if !elementAllowed(name, tok.Attr) {
				findings = append(findings, Finding{Kind: "element", Element: logName(name)})
				out.WriteString(html.EscapeString(string(rawTag)))
				continue
			}

			kept, removed, added := filterAttrs(name, tok.Attr)
			findings = append(findings, removed...)
			unchanged := len(removed) == 0 && !added
			if unchanged && plainTag.Match(rawTag) && len(plainAttr.FindAll(rawTag, -1)) == len(kept) {
				out.Write(rawTag)
				continue
			}
			writeStartTag(&out, name, kept)

		case nethtml.EndTagToken:
			nameBytes, _ := z.TagName()
			name := string(nameBytes)
			switch {
			case unparsedBody[name]:
				// A stray end tag with no start: nothing to show.
			case allowedElements[name]:
				out.WriteString("</" + name + ">")
			default:
				out.WriteString(html.EscapeString(string(raw)))
			}

		case nethtml.CommentToken, nethtml.DoctypeToken, nethtml.ErrorToken:
			// Comments and doctypes are removed. ErrorToken returned above.
		}
	}
}

// writeText writes a text token as the tokenizer read it, except that a "<"
// it took for text is written as an entity. Every "<" in Clean's output
// then starts a tag Clean wrote.
func writeText(out *bytes.Buffer, raw []byte) {
	if bytes.IndexByte(raw, '<') < 0 {
		out.Write(raw)
		return
	}
	out.Write(bytes.ReplaceAll(raw, []byte("<"), []byte("&lt;")))
}

func writeStartTag(out *bytes.Buffer, name string, attrs []nethtml.Attribute) {
	out.WriteByte('<')
	out.WriteString(name)
	for _, a := range attrs {
		out.WriteByte(' ')
		out.WriteString(a.Key)
		out.WriteString(`="`)
		out.WriteString(html.EscapeString(a.Val))
		out.WriteByte('"')
	}
	out.WriteByte('>')
}

const plainAttrPattern = `[ \n\t]+[a-z][a-z0-9-]*(?:=(?:"[^"<>]*"|'[^'<>]*'|` +
	`[^ \n\t\r\f"'=<>` + "`" + `][^ \n\t\r\f"'<>` + "`" + `]*))?`

// plainTag matches a start tag every HTML parser reads the same way. Only a
// tag written like this, with no attribute name used twice, is copied through
// unchanged; any other is rewritten from its parsed name and attributes.
var (
	plainTag  = regexp.MustCompile(`^<[a-z][a-z0-9-]*(?:` + plainAttrPattern + `)*[ \n\t]*/?>$`)
	plainAttr = regexp.MustCompile(plainAttrPattern)
)

// unparsedBody lists the elements whose body the tokenizer hands over as raw
// text. A browser doesn't parse those bodies as HTML either, so none of them
// can be written as visible text safely; they go, body included.
var unparsedBody = map[string]bool{
	"iframe": true, "noembed": true, "noframes": true, "noscript": true,
	"plaintext": true, "script": true, "style": true, "textarea": true,
	"title": true, "xmp": true,
}

var allowedElements = toSet(
	// Markdown and the API docs templates.
	"a", "blockquote", "br", "code", "dd", "del", "div", "dl", "dt", "em",
	"h1", "h2", "h3", "h4", "h5", "h6", "hr", "img", "input", "li", "ol",
	"p", "pre", "section", "span", "strong", "sup", "table", "tbody", "td",
	"th", "thead", "tr", "ul", "wbr",
	// Inline HTML that package pages use, and that carries no behavior.
	"abbr", "b", "caption", "cite", "col", "colgroup", "details", "dfn",
	"figcaption", "figure", "i", "ins", "kbd", "mark", "q", "s", "samp",
	"small", "sub", "summary", "tfoot", "u", "var",
	// The chooser shortcodes, and the generator's language switchers and
	// deprecation tooltips.
	"pulumi-choosable", "pulumi-chooser", "pulumi-examples", "pulumi-tooltip",
	// Icons from the site's own sprite, as the notes shortcode and the
	// blockquote render hook write them.
	"svg", "use",
)

var globalAttrs = toSet(
	"align", "class", "dir", "hidden", "id", "lang", "role", "style",
	"tabindex", "title",
)

var elementAttrs = map[string]map[string]bool{
	"a":                toSet("href", "name", "rel", "target", "data-swiftype-name", "data-swiftype-type"),
	"code":             toSet("data-lang"),
	"col":              toSet("span", "width"),
	"colgroup":         toSet("span"),
	"details":          toSet("open"),
	"img":              toSet("alt", "height", "loading", "src", "width"),
	"input":            toSet("checked", "disabled", "type"),
	"li":               toSet("value"),
	"ol":               toSet("reversed", "start", "type"),
	"pulumi-choosable": toSet("mode", "type", "value", "values"),
	"pulumi-chooser":   toSet("mode", "options", "type"),
	"span":             toSet("slot"),
	"svg":              toSet("fill", "focusable", "height", "viewbox", "width", "xmlns"),
	"table":            toSet("width"),
	"td":               toSet("colspan", "headers", "rowspan", "width"),
	"th":               toSet("colspan", "headers", "rowspan", "scope", "width"),
	"use":              toSet("href"),
}

// elementAllowed reports whether the element may appear at all. An input is
// allowed only as the checkbox a Markdown task list renders.
func elementAllowed(name string, attrs []nethtml.Attribute) bool {
	if !allowedElements[name] {
		return false
	}
	if name == "input" {
		for _, a := range attrs {
			if a.Key == "type" {
				return strings.EqualFold(a.Val, "checkbox")
			}
		}
		return false
	}
	return true
}

// filterAttrs returns the attributes that may stay and a Finding for each
// that may not. added is set when it put an attribute of its own in kept.
func filterAttrs(
	element string, attrs []nethtml.Attribute,
) (kept []nethtml.Attribute, removed []Finding, added bool) {
	seen := make(map[string]bool, len(attrs))
	for _, a := range attrs {
		if a.Namespace != "" || seen[a.Key] {
			removed = append(removed, Finding{Kind: "attribute", Element: logName(element), Attr: logName(a.Key)})
			continue
		}
		seen[a.Key] = true

		kind := attrProblem(element, a)
		if kind != "" {
			removed = append(removed, Finding{Kind: kind, Element: logName(element), Attr: logName(a.Key)})
			continue
		}
		if a.Key == "class" {
			classes, dropped := filterClasses(a.Val)
			if dropped {
				removed = append(removed, Finding{Kind: "class", Element: logName(element), Attr: "class"})
				if classes == "" {
					continue
				}
				a.Val = classes
			}
		}
		kept = append(kept, a)
	}
	if element == "input" && !seen["disabled"] {
		kept = append(kept, nethtml.Attribute{Key: "disabled"})
		added = true
	}
	return kept, removed, added
}

// attrProblem returns "" when the attribute may stay, or the Finding kind
// that explains why it can't.
func attrProblem(element string, a nethtml.Attribute) string {
	if !globalAttrs[a.Key] && !elementAttrs[element][a.Key] && !strings.HasPrefix(a.Key, "aria-") {
		return "attribute"
	}
	switch a.Key {
	case "href":
		if element == "use" {
			if !siteSpritePath(a.Val) {
				return "link"
			}
		} else if !linkAllowed(a.Val, true) {
			return "link"
		}
	case "src":
		if !linkAllowed(a.Val, false) {
			return "link"
		}
	case "style":
		if !styleAllowed(a.Val) {
			return "style"
		}
	}
	return ""
}

// siteClass matches the class names Hugo, the API docs templates and the
// shortcodes package pages use write. The site's stylesheet also has utility
// classes that position, hide and layer an element, which the style rules
// below refuse, so a class is kept only if it is one of these.
var siteClass = regexp.MustCompile(`^(?:[a-z][a-z0-9]{0,2}` + // syntax highlighting tokens
	`|(?:language|property|note|enum|footnote|resource|ph-icon)-[A-Za-z0-9+#._-]*` +
	`|chroma|content|footnotes|glossary|highlight|icon-and-line|inline|line|mt-4` +
	`|no-copy|no-select|nohighlight|note|optional|package-details|ph-icon|required` +
	`|resources-properties)$`)

// filterClasses returns the class names in v that may stay, and whether it
// left any out.
func filterClasses(v string) (kept string, dropped bool) {
	names := strings.Fields(v)
	allowed := names[:0]
	for _, name := range names {
		if siteClass.MatchString(name) {
			allowed = append(allowed, name)
		} else {
			dropped = true
		}
	}
	if !dropped {
		return v, false
	}
	return strings.Join(allowed, " "), true
}

var scheme = regexp.MustCompile(`^[a-zA-Z][a-zA-Z0-9+.\-]*:`)

// linkAllowed reports whether a browser would treat v as an http, https or
// (when mail is set) mailto URL, or as a URL relative to the page. It applies
// the same clean-up a browser does before it looks for a scheme: leading and
// trailing control characters and spaces go, and so do tabs and newlines
// anywhere.
func linkAllowed(v string, mail bool) bool {
	v = strings.TrimFunc(v, func(r rune) bool { return r <= 0x20 })
	v = strings.Map(func(r rune) rune {
		if r == '\t' || r == '\n' || r == '\r' {
			return -1
		}
		return r
	}, v)
	m := scheme.FindString(v)
	if m == "" {
		return true
	}
	switch strings.ToLower(m) {
	case "http:", "https:":
		return true
	case "mailto:":
		return mail
	}
	return false
}

var spritePath = regexp.MustCompile(`^/[A-Za-z0-9_\-./]*\.svg#[A-Za-z0-9_\-]+$`)

// siteSpritePath reports whether v names a symbol in an SVG file on this site.
func siteSpritePath(v string) bool {
	return spritePath.MatchString(v) && !strings.HasPrefix(v, "//")
}

var styleProps = toSet(
	"background-color", "border", "border-bottom", "border-collapse",
	"border-left", "border-right", "border-top", "color", "display", "float",
	"font-size", "font-style", "font-weight", "height", "margin",
	"margin-bottom", "margin-left", "margin-right", "margin-top", "max-height",
	"max-width", "min-height", "min-width", "padding", "padding-bottom",
	"padding-left", "padding-right", "padding-top", "text-align",
	"text-decoration", "vertical-align", "white-space", "width",
)

// A style value is a list of keywords, hex colors and unsigned lengths. A
// negative length moves an element over its neighbors, so there is no sign.
var styleToken = regexp.MustCompile(`^(?:[A-Za-z]+(?:-[A-Za-z]+)*|#[0-9A-Fa-f]{3,8}` +
	`|(?:[0-9]{1,4}(?:\.[0-9]{1,6})?|\.[0-9]{1,6})(?:px)?` +
	`|(?:[0-9]{1,3}(?:\.[0-9]{1,6})?|\.[0-9]{1,6})(?:em|rem|ex|ch|pt|%))$`)

func styleValueAllowed(val string) bool {
	for _, token := range strings.FieldsFunc(val, func(r rune) bool { return r == ' ' || r == ',' }) {
		if !styleToken.MatchString(token) {
			return false
		}
	}
	return true
}

// styleAllowed reports whether every declaration in a style attribute sets a
// layout or text property to a plain value: no functions, URLs or escapes,
// and nothing that takes the element out of the page's flow.
func styleAllowed(v string) bool {
	for _, decl := range strings.Split(v, ";") {
		decl = strings.TrimSpace(decl)
		if decl == "" {
			continue
		}
		prop, val, ok := strings.Cut(decl, ":")
		if !ok {
			return false
		}
		if !styleProps[strings.ToLower(strings.TrimSpace(prop))] || !styleValueAllowed(val) {
			return false
		}
	}
	return true
}

var safeName = regexp.MustCompile(`^[a-z0-9:_\-]{1,40}$`)

func logName(name string) string {
	if safeName.MatchString(name) {
		return name
	}
	return "(other)"
}

func toSet(names ...string) map[string]bool {
	set := make(map[string]bool, len(names))
	for _, n := range names {
		set[n] = true
	}
	return set
}

// Summarize counts findings and returns one line per distinct finding, most
// frequent first.
func Summarize(findings []Finding) []string {
	counts := map[Finding]int{}
	for _, f := range findings {
		counts[f]++
	}
	keys := make([]Finding, 0, len(counts))
	for f := range counts {
		keys = append(keys, f)
	}
	sort.Slice(keys, func(i, j int) bool {
		if counts[keys[i]] != counts[keys[j]] {
			return counts[keys[i]] > counts[keys[j]]
		}
		return keys[i].String() < keys[j].String()
	})
	lines := make([]string, len(keys))
	for i, f := range keys {
		lines[i] = fmt.Sprintf("%d x %s", counts[f], f)
	}
	return lines
}
