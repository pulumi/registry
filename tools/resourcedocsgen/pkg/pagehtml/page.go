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
	// Regions is 1 when the page has a marked content region, else 0.
	Regions int
	// Unterminated is set when the region's end marker is missing, in which
	// case the region runs to the end of the page.
	Unterminated bool
	Findings     []Finding
}

// CleanPage runs Clean over the content region of a rendered page and leaves
// the rest of the page alone. The region runs from the first element carrying
// StartAttr to the last element carrying EndAttr, both with boundary as the
// value, so a marker written inside the content is cleaned with the rest of
// it. When nothing needs changing, the result equals page byte for byte.
func CleanPage(page []byte, boundary string) ([]byte, PageResult, error) {
	var result PageResult
	start, ok := afterStartMarker(page, boundary)
	if !ok {
		return page, result, nil
	}
	result.Regions = 1

	end, ok := beforeEndMarker(page[start:], boundary)
	if !ok {
		result.Unterminated = true
		end = len(page) - start
	}
	cleaned, findings, err := Clean(page[start : start+end])
	if err != nil {
		return nil, result, err
	}
	result.Findings = findings

	var out bytes.Buffer
	out.Write(page[:start])
	out.Write(cleaned)
	out.Write(page[start+end:])
	return out.Bytes(), result, nil
}

// markerValue finds attr=boundary, quoted or not, and returns where its
// first (or, with last set, its last) occurrence starts and ends.
func markerValue(page []byte, attr, boundary string, last bool) (from, to int, ok bool) {
	find := bytes.Index
	if last {
		find = bytes.LastIndex
	}
	for _, needle := range []string{attr + `="` + boundary + `"`, attr + "=" + boundary} {
		i := find(page, []byte(needle))
		if i < 0 {
			continue
		}
		if !ok || (last && i > from) || (!last && i < from) {
			from, to, ok = i, i+len(needle), true
		}
	}
	return from, to, ok
}

// afterStartMarker returns the offset just past the first start marker element.
func afterStartMarker(page []byte, boundary string) (int, bool) {
	_, to, ok := markerValue(page, StartAttr, boundary, false)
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

// beforeEndMarker returns the offset where the last end marker element starts.
func beforeEndMarker(region []byte, boundary string) (int, bool) {
	from, _, ok := markerValue(region, EndAttr, boundary, true)
	if !ok {
		return 0, false
	}
	i := bytes.LastIndex(region[:from], []byte("<div"))
	if i < 0 {
		return 0, false
	}
	return i, true
}
