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
	"bytes"
	"fmt"
	"regexp"
)

// StartAttr and EndAttr are the attributes of the two empty elements the
// registry layouts write around a page's content. Their value is the build's
// boundary.
const (
	StartAttr = "data-content-start"
	EndAttr   = "data-content-end"
)

var boundaryFormat = regexp.MustCompile(`^[0-9a-f]{32,128}$`)

// CheckBoundary reports whether boundary is usable: long enough that page
// content can't guess it, and made of characters that need no quoting.
func CheckBoundary(boundary string) error {
	if !boundaryFormat.MatchString(boundary) {
		return fmt.Errorf("the content boundary must be 32 to 128 lower-case hex characters")
	}
	return nil
}

// PageResult describes what CleanPage found in one page.
type PageResult struct {
	// Regions is the number of marked content regions.
	Regions int
	// Unterminated is set when a region's end marker is missing, in which case
	// the region runs to the end of the page.
	Unterminated bool
	Findings     []Finding
}

// CleanPage runs Clean over each content region of a rendered page and
// leaves the rest of the page alone. A region is whatever lies between the
// element carrying StartAttr and the element carrying EndAttr, both with
// boundary as the value. When nothing needs changing, the result equals page
// byte for byte.
func CleanPage(page []byte, boundary string) ([]byte, PageResult, error) {
	var (
		out    bytes.Buffer
		result PageResult
		rest   = page
	)
	for {
		start, ok := afterStartMarker(rest, boundary)
		if !ok {
			out.Write(rest)
			return out.Bytes(), result, nil
		}
		result.Regions++
		out.Write(rest[:start])

		end, ok := beforeEndMarker(rest[start:], boundary)
		if !ok {
			result.Unterminated = true
			end = len(rest) - start
		}
		cleaned, findings, err := Clean(rest[start : start+end])
		if err != nil {
			return nil, result, err
		}
		result.Findings = append(result.Findings, findings...)
		out.Write(cleaned)
		rest = rest[start+end:]
	}
}

// markerValue finds attr=boundary, quoted or not, and returns where it starts
// and ends.
func markerValue(page []byte, attr, boundary string) (from, to int, ok bool) {
	for _, needle := range []string{attr + `="` + boundary + `"`, attr + "=" + boundary} {
		if i := bytes.Index(page, []byte(needle)); i >= 0 {
			return i, i + len(needle), true
		}
	}
	return 0, 0, false
}

// afterStartMarker returns the offset just past the start marker element.
func afterStartMarker(page []byte, boundary string) (int, bool) {
	_, to, ok := markerValue(page, StartAttr, boundary)
	if !ok {
		return 0, false
	}
	const closing = "</div>"
	i := bytes.Index(page[to:], []byte(closing))
	if i < 0 {
		return 0, false
	}
	return to + i + len(closing), true
}

// beforeEndMarker returns the offset where the end marker element starts.
func beforeEndMarker(region []byte, boundary string) (int, bool) {
	from, _, ok := markerValue(region, EndAttr, boundary)
	if !ok {
		return 0, false
	}
	i := bytes.LastIndex(region[:from], []byte("<div"))
	if i < 0 {
		return 0, false
	}
	return i, true
}
