// Copyright 2024, Pulumi Corporation.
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

// Package templates encapsulates **all** templates used by docs generation.
//
// All functions in this package are safe to call concurrently.
package templates

import (
	"bytes"
	"embed"
	"fmt"
	"html/template"
	"io"
	"log"
	"strings"
	texttemplate "text/template"
	"unicode"
	"unicode/utf8"

	"github.com/pulumi/registry/tools/resourcedocsgen/pkg/util/language"
)

var md = newMarkdown()

//go:embed *.tmpl
var packagedTemplates embed.FS

type Template = func(io.Writer, any) error

func Index(wr io.Writer, a any) error { return templates.ExecuteTemplate(wr, "index.tmpl", a) }

func Resource(wr io.Writer, a any) error { return templates.ExecuteTemplate(wr, "resource.tmpl", a) }

func Function(wr io.Writer, a any) error { return templates.ExecuteTemplate(wr, "function.tmpl", a) }

// CLIResource renders a terminal-friendly resource page (plain markdown, single language).
func CLIResource(wr io.Writer, a any) error {
	return cliTemplates.ExecuteTemplate(wr, "cli_resource.tmpl", a)
}

// CLIFunction renders a terminal-friendly function page (plain markdown, single language).
func CLIFunction(wr io.Writer, a any) error {
	return cliTemplates.ExecuteTemplate(wr, "cli_function.tmpl", a)
}

func ParamSeparator(wr io.Writer, a any) error {
	return templates.ExecuteTemplate(wr, "param_separator", a)
}

func PyParamSeparator(wr io.Writer, a any) error {
	return templates.ExecuteTemplate(wr, "py_param_separator", a)
}

func TsFormalParam(wr io.Writer, a any) error {
	return templates.ExecuteTemplate(wr, "ts_formal_param", a)
}

func GoFormalParam(wr io.Writer, a any) error {
	return templates.ExecuteTemplate(wr, "go_formal_param", a)
}

func CSharpFormalParam(wr io.Writer, a any) error {
	return templates.ExecuteTemplate(wr, "csharp_formal_param", a)
}

func JavaFormalParam(wr io.Writer, a any) error {
	return templates.ExecuteTemplate(wr, "java_formal_param", a)
}

func PyFormalParam(wr io.Writer, a any) error {
	return templates.ExecuteTemplate(wr, "py_formal_param", a)
}

var (
	templates    *template.Template
	cliTemplates *texttemplate.Template
)

func init() {
	tmpl, err := template.New("").Funcs(template.FuncMap{
		"lCSharp": func() language.Language { return language.CSharp },
		"lGo":     func() language.Language { return language.Go },
		"lJava":   func() language.Language { return language.Java },
		"lNodejs": func() language.Language { return language.NodeJS },
		"lPython": func() language.Language { return language.Python },
		"lYAML":   func() language.Language { return language.YAML },
		"lHCL":    func() language.Language { return language.HCL },

		"codeChooserFromLang": func(m map[language.Language]string) map[string]string {
			dst := make(map[string]string, len(m))
			for l, v := range m {
				switch l {
				case language.NodeJS:
					dst["typescript"] = v
				default:
					dst[l.String()] = v
				}
			}
			return dst
		},

		"yamlString": func(s string) template.HTML {
			//nolint:gosec
			return template.HTML(yamlString(s))
		},
		"htmlSafe": func(html string) template.HTML {
			// Markdown fragments in the templates need to be rendered as-is, so that html/template package doesn't try to
			// inject data into it, which will most certainly fail.
			//nolint:gosec
			return template.HTML(html)
		},
		"markdownifyBlock": func(html string) template.HTML {
			// Convert a string of Markdown into HTML, keeping the <p> tags, for descriptions that stand on their own
			// under a heading. Link styles only apply inside a block like <p>, <li>, or <dd>.
			var buf bytes.Buffer
			if err := md.Convert([]byte(html), &buf); err != nil {
				log.Fatalf("rendering Markdown: %v", err)
			}
			//nolint:gosec
			return template.HTML(strings.TrimSpace(buf.String()))
		},
		"markdownify": func(html string) template.HTML {
			// Convert a string of Markdown into HTML.
			var buf bytes.Buffer
			if err := md.Convert([]byte(html), &buf); err != nil {
				log.Fatalf("rendering Markdown: %v", err)
			}
			rendered := buf.String()

			// Trim surrounding <p></p> tags.
			result := strings.TrimSpace(rendered)
			result = strings.TrimPrefix(result, "<p>")
			result = strings.TrimSuffix(result, "</p>")

			// If there are still <p> tags, there are multiple paragraphs, in which case use the original rendered string
			// (untrimmed).
			if strings.Contains(result, "<p>") {
				result = rendered
			}

			//nolint:gosec
			return template.HTML(result)
		},
	}).ParseFS(packagedTemplates, "*")
	if err != nil {
		log.Fatalf("initializing templates: %v", err)
	}
	templates = tmpl

	// CLI templates use text/template (no HTML escaping) for terminal-friendly markdown output.
	cliTmpl, err := texttemplate.New("").ParseFS(packagedTemplates, "cli_*.tmpl")
	if err != nil {
		log.Fatalf("initializing CLI templates: %v", err)
	}
	cliTemplates = cliTmpl
}

// yamlString writes s as a YAML double-quoted string on one line, for values in
// generated front matter. It escapes quotes, backslashes and every character
// that isn't printable, so a value can't end the string or start a new key. It
// doesn't HTML-escape: the theme does that when it renders the value.
func yamlString(s string) string {
	var b strings.Builder
	b.WriteByte('"')
	for _, r := range s {
		switch {
		case r == '"' || r == '\\':
			b.WriteByte('\\')
			b.WriteRune(r)
		case r == utf8.RuneError || !unicode.IsPrint(r):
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
