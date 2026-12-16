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
	"fmt"
	"log/slog"
	"slices"
	"strings"
	"unicode"

	"gopkg.in/yaml.v3"
)

// fetchedFrontMatterKeys are the front matter keys kept from a landing page
// fetched from a package's repository. Hugo lowercases front matter keys, so
// they are matched without regard to case.
var fetchedFrontMatterKeys = []string{"title", "meta_desc", "description", "layout"}

// fetchedPageLayouts are the layouts a fetched landing page may ask for.
var fetchedPageLayouts = map[string]bool{
	"package":      true,
	"overview":     true,
	"installation": true,
}

// filterFrontMatter keeps only fetchedFrontMatterKeys in the YAML front matter
// of a fetched docs page, logs a warning for each key it drops, and writes new
// front matter holding only the kept values, each as a double-quoted string.
// The result always starts with "---\n". source names the page in errors and
// warnings. A page that doesn't start with front matter, or whose front matter
// isn't a readable YAML mapping, is an error.
func filterFrontMatter(content []byte, source string) ([]byte, error) {
	raw, body, err := splitFrontMatter(content, source)
	if err != nil {
		return nil, err
	}

	type kept struct {
		name  string
		value *yaml.Node
	}
	var values []kept
	var doc yaml.Node
	if err := yaml.Unmarshal(raw, &doc); err != nil {
		return nil, fmt.Errorf("reading front matter in %s: %w", source, err)
	}
	// Empty front matter, or front matter with only comments, parses to nothing.
	if doc.Kind != 0 {
		if doc.Kind != yaml.DocumentNode || len(doc.Content) != 1 || doc.Content[0].Kind != yaml.MappingNode {
			return nil, fmt.Errorf("front matter in %s is not a YAML mapping", source)
		}
		pairs := doc.Content[0].Content
		seen := map[string]bool{}
		for i := 0; i+1 < len(pairs); i += 2 {
			key, value := pairs[i], pairs[i+1]
			name := asciiLower(key.Value)
			if seen[name] {
				return nil, fmt.Errorf("front matter in %s sets %q more than once", source, name)
			}
			seen[name] = true
			if reason := dropReason(key, value); reason != "" {
				slog.Warn("Dropping front matter key from fetched docs page",
					"source", source, "key", key.Value, "reason", reason)
				continue
			}
			values = append(values, kept{name, value})
		}
	}

	var out strings.Builder
	out.WriteString("---\n")
	for _, v := range values {
		fmt.Fprintf(&out, "%s: %s\n", v.name, yamlString(v.value.Value, v.value.Style))
	}
	out.WriteString("---\n")
	return append([]byte(out.String()), body...), nil
}

// splitFrontMatter returns the YAML between a page's opening "---" line and
// its closing line, and the body after the closing line. Like Hugo, it treats
// the first later line that starts with "---" as the closing line.
func splitFrontMatter(content []byte, source string) (raw, body []byte, err error) {
	rest, ok := bytes.CutPrefix(bytes.TrimLeft(content, "\n\t\r "), []byte("---\n"))
	if !ok {
		return nil, nil, fmt.Errorf(`expected file %s to start with YAML front-matter ("---\n"), found leading %q`,
			source, strings.Split(string(content), "\n")[0])
	}

	for offset := 0; offset <= len(rest); {
		line, next, found := bytes.Cut(rest[offset:], []byte("\n"))
		if bytes.HasPrefix(line, []byte("---")) {
			if !found {
				next = nil
			}
			return rest[:offset], next, nil
		}
		if !found {
			break
		}
		offset += len(line) + 1
	}
	return nil, nil, fmt.Errorf("front matter in %s has no closing \"---\" line", source)
}

// dropReason returns why a front matter pair is dropped, or "" to keep it.
func dropReason(key, value *yaml.Node) string {
	if key.Kind != yaml.ScalarNode || key.Tag != "!!str" || !allowedFrontMatterKey(key.Value) {
		return "not an allowed key"
	}
	if value.Kind != yaml.ScalarNode {
		return "value is not a string"
	}
	switch value.Tag {
	case "!!str", "!!int", "!!float":
	default:
		return "value is not a string"
	}
	if asciiLower(key.Value) == "layout" && !fetchedPageLayouts[value.Value] {
		return "not an allowed layout"
	}
	return ""
}

func allowedFrontMatterKey(key string) bool {
	return slices.Contains(fetchedFrontMatterKeys, asciiLower(key))
}

// asciiLower lowercases only A-Z, so a key matches an allowed name only if it
// is that name in ASCII letters of any case.
func asciiLower(s string) string {
	return strings.Map(func(r rune) rune {
		if r >= 'A' && r <= 'Z' {
			return r + ('a' - 'A')
		}
		return r
	}, s)
}

// yamlString writes s as a one-line YAML string. A value of printable
// characters is written by yaml.v3 in the quoting style it had, or plain, so
// most pages come out unchanged. Anything else is double-quoted with every
// character that isn't printable escaped, because yaml.v3 writes values with
// line breaks as block scalars, and can leave a block scalar without its final
// line break.
func yamlString(s string, style yaml.Style) string {
	if strings.IndexFunc(s, func(r rune) bool { return r == unicode.ReplacementChar || !unicode.IsPrint(r) }) < 0 {
		style &= yaml.DoubleQuotedStyle | yaml.SingleQuotedStyle
		b, err := yaml.Marshal(&yaml.Node{Kind: yaml.ScalarNode, Tag: "!!str", Value: s, Style: style})
		if err == nil && bytes.Count(b, []byte("\n")) == 1 {
			return strings.TrimSuffix(string(b), "\n")
		}
	}
	return quoteYAML(s)
}

// quoteYAML writes s as a YAML double-quoted scalar on one line, escaping
// quotes, backslashes and every character that isn't printable.
func quoteYAML(s string) string {
	var b strings.Builder
	b.WriteByte('"')
	for _, r := range s {
		switch {
		case r == '"' || r == '\\':
			b.WriteByte('\\')
			b.WriteRune(r)
		case r == unicode.ReplacementChar || !unicode.IsPrint(r):
			if r > 0xFFFF {
				fmt.Fprintf(&b, `\U%08X`, r)
			} else {
				fmt.Fprintf(&b, `\u%04X`, r)
			}
		default:
			b.WriteRune(r)
		}
	}
	b.WriteByte('"')
	return b.String()
}
