// Copyright 2024, Pulumi Corporation.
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

package pkg

import (
	"fmt"
	"os"
	"path"
	"regexp"
	"strings"
	"unicode"

	"github.com/pkg/errors"

	"github.com/pulumi/pulumi/sdk/v3/go/common/util/contract"
)

// hugoShortcodeDelim matches Hugo's shortcode delimiters `{{%` and `{{<`.
var hugoShortcodeDelim = regexp.MustCompile(`\{\{([%<])`)

// wrappingShortcode matches a line that is a registry fence-wrapping block
// shortcode (chooser / choosable / example(s), opening or closing). These wrap
// code examples from the OUTSIDE and never appear inside one, so they must never
// be neutralized: a malformed upstream doc (e.g. a stray, unpaired code fence in
// registry.opentofu.org-mirrored docs) can desync the fence tracker, and
// neutralizing a real delimiter there aborts the Hugo build. Anchored to the start
// of the trimmed line so a delimiter mid-line in example code is still neutralized.
var wrappingShortcode = regexp.MustCompile(
	`^\s*\{\{[%<]\s*/?(choosable-inline|choosable|chooser|examples|example)\b`)

// htmlCodeSpan matches an HTML code span on a single line, capturing its contents.
var htmlCodeSpan = regexp.MustCompile(`(<code(?:\s[^>]*)?>)(.*?)(</code>)`)

// neutralizeHugoShortcodes disarms Hugo shortcode delimiters inside fenced code
// blocks and HTML <code> spans, where Hugo would resolve them before Markdown
// rendering. Markdown backtick code spans and indented code blocks are outside the
// current generator surface.
//
// Registry fence-wrapping shortcodes (chooser/choosable/example(s)) are never
// neutralized: a line that is one of them is, by definition, outside a code
// example, so encountering one re-syncs the fence tracker. This keeps a
// malformed upstream fence from corrupting real shortcodes further down the page
// while still disarming genuine code-example delimiters that follow.
func neutralizeHugoShortcodes(contents []byte) []byte {
	lines := strings.Split(string(contents), "\n")
	inFence := false
	var fenceChar byte
	var fenceLen int
	for i, line := range lines {
		if wrappingShortcode.MatchString(line) {
			inFence = false
			continue
		}
		if c, n, rest := fenceRun(line); n > 0 {
			switch {
			case !inFence:
				inFence, fenceChar, fenceLen = true, c, n
				continue
			case c == fenceChar && n >= fenceLen && strings.TrimSpace(rest) == "":
				inFence = false
				continue
			}
		}
		if inFence {
			lines[i] = hugoShortcodeDelim.ReplaceAllString(line, "{{ $1")
		} else if strings.Contains(line, "{{") {
			lines[i] = htmlCodeSpan.ReplaceAllStringFunc(line, neutralizeHTMLCodeSpan)
		}
	}
	return []byte(strings.Join(lines, "\n"))
}

// neutralizeHTMLCodeSpan disarms "{{" inside a <code> span when it is followed by
// "<" or "%", including a "{{" at the end of the span, which forms "{{</code>" with
// the closing tag. The first brace becomes an HTML entity so the page still shows
// exactly "{{", which inserting a space (as in fenced code) would not.
func neutralizeHTMLCodeSpan(span string) string {
	m := htmlCodeSpan.FindStringSubmatch(span)
	open, body, closing := m[1], m[2], m[3]
	tail := body + "<"
	var b strings.Builder
	for i := 0; i < len(body); i++ {
		if body[i] == '{' && tail[i+1] == '{' && (tail[i+2] == '<' || tail[i+2] == '%') {
			b.WriteString("&#123;{")
			i++
			continue
		}
		b.WriteByte(body[i])
	}
	return open + b.String() + closing
}

// fenceRun returns the fence char, run length, and trailing text if the line
// starts with a CommonMark fence marker.
func fenceRun(line string) (byte, int, string) {
	indent := 0
	for indent < len(line) && line[indent] == ' ' {
		indent++
	}
	if indent > 3 {
		return 0, 0, ""
	}
	line = line[indent:]
	if len(line) < 3 || (line[0] != '`' && line[0] != '~') {
		return 0, 0, ""
	}
	c := line[0]
	n := 0
	for n < len(line) && line[n] == c {
		n++
	}
	if n < 3 {
		return 0, 0, ""
	}
	return c, n, line[n:]
}

// CheckRelPath returns an error unless relPath is a relative, slash-separated
// path in which every segment contains a letter or digit. Generated paths are
// built from names in package schemas, so they are checked before writing.
func CheckRelPath(relPath string) error {
	if relPath == "" {
		return errors.New("empty output path")
	}
	if strings.Contains(relPath, "\\") {
		return fmt.Errorf("output path %q contains a backslash", relPath)
	}
	for _, seg := range strings.Split(relPath, "/") {
		if !strings.ContainsFunc(seg, func(r rune) bool { return unicode.IsLetter(r) || unicode.IsDigit(r) }) {
			return fmt.Errorf("output path %q has a segment %q without a letter or digit", relPath, seg)
		}
	}
	return nil
}

// EmitFile writes the file with the provided contents in the output
// directory outDir. relPath must pass CheckRelPath.
func EmitFile(outDir, relPath string, contents []byte) error {
	// Do not emit a file if there are no contents to write.
	if contents == nil {
		return nil
	}
	if err := CheckRelPath(relPath); err != nil {
		return err
	}
	if strings.HasSuffix(relPath, ".md") {
		contents = neutralizeHugoShortcodes(contents)
	}
	p := path.Join(outDir, relPath)
	if err := os.MkdirAll(path.Dir(p), 0o700); err != nil {
		return errors.Wrap(err, "creating directory")
	}

	f, err := os.Create(p)
	if err != nil {
		return errors.Wrap(err, "creating file")
	}
	defer contract.IgnoreClose(f)

	_, err = f.Write(contents)
	return err
}
