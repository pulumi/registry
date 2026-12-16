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
	"strings"

	"gopkg.in/yaml.v3"
)

// fetchedFrontMatterKeys are the front matter keys kept from a landing page
// fetched from a package's repository. Everything else is dropped.
var fetchedFrontMatterKeys = map[string]bool{
	"title":       true,
	"meta_desc":   true,
	"description": true,
	"layout":      true,
}

// fetchedPageLayouts are the layouts a fetched landing page may ask for.
var fetchedPageLayouts = map[string]bool{
	"package":      true,
	"overview":     true,
	"installation": true,
}

// filterFrontMatter keeps only fetchedFrontMatterKeys in the YAML front matter
// of a fetched docs page, logs a warning for each key it drops, and rebuilds the
// front matter from what it parsed. source names the page in errors and
// warnings. A page that doesn't start with front matter, or whose front matter
// isn't a readable YAML mapping, is an error.
func filterFrontMatter(content []byte, source string) ([]byte, error) {
	rest, ok := bytes.CutPrefix(bytes.TrimLeft(content, "\n\t\r "), []byte("---\n"))
	if !ok {
		return nil, fmt.Errorf(`expected file %s to start with YAML front-matter ("---\n"), found leading %q`,
			source, strings.Split(string(content), "\n")[0])
	}

	var raw, body []byte
	switch {
	case bytes.HasPrefix(rest, []byte("---\n")) || bytes.Equal(rest, []byte("---")):
		raw, body = nil, bytes.TrimPrefix(bytes.TrimPrefix(rest, []byte("---")), []byte("\n"))
	default:
		end := bytes.Index(rest, []byte("\n---\n"))
		if end < 0 {
			if !bytes.HasSuffix(rest, []byte("\n---")) {
				return nil, fmt.Errorf("front matter in %s has no closing \"---\" line", source)
			}
			end = len(rest) - len("\n---")
		}
		raw = rest[:end]
		body = rest[min(end+len("\n---\n"), len(rest)):]
	}

	kept := &yaml.Node{Kind: yaml.MappingNode}
	if len(bytes.TrimSpace(raw)) > 0 {
		var doc yaml.Node
		if err := yaml.Unmarshal(raw, &doc); err != nil {
			return nil, fmt.Errorf("reading front matter in %s: %w", source, err)
		}
		if doc.Kind != yaml.DocumentNode || len(doc.Content) != 1 || doc.Content[0].Kind != yaml.MappingNode {
			return nil, fmt.Errorf("front matter in %s is not a YAML mapping", source)
		}
		pairs := doc.Content[0].Content
		seen := map[string]bool{}
		for i := 0; i+1 < len(pairs); i += 2 {
			key, value := pairs[i], pairs[i+1]
			if seen[key.Value] {
				return nil, fmt.Errorf("front matter in %s sets %q more than once", source, key.Value)
			}
			seen[key.Value] = true
			if reason := dropReason(key, value); reason != "" {
				slog.Warn("Dropping front matter key from fetched docs page",
					"source", source, "key", key.Value, "reason", reason)
				continue
			}
			for _, n := range []*yaml.Node{key, value} {
				n.HeadComment, n.LineComment, n.FootComment = "", "", ""
			}
			kept.Content = append(kept.Content, key, value)
		}
	}

	out := []byte("---\n")
	if len(kept.Content) > 0 {
		b, err := yaml.Marshal(kept)
		if err != nil {
			return nil, fmt.Errorf("writing front matter for %s: %w", source, err)
		}
		out = append(out, b...)
	}
	out = append(out, "---\n"...)
	return append(out, body...), nil
}

// dropReason returns why a front matter pair is dropped, or "" to keep it.
func dropReason(key, value *yaml.Node) string {
	if key.Kind != yaml.ScalarNode || !fetchedFrontMatterKeys[key.Value] {
		return "not an allowed key"
	}
	if value.Kind != yaml.ScalarNode || value.Tag != "!!str" {
		return "value is not a string"
	}
	if key.Value == "layout" && !fetchedPageLayouts[value.Value] {
		return "not an allowed layout"
	}
	return ""
}
