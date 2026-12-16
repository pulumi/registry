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

package docs

import (
	"encoding/json"
	"log/slog"
	"sort"

	pschema "github.com/pulumi/pulumi/pkg/v3/codegen/schema"

	"github.com/pulumi/registry/tools/resourcedocsgen/pkg/contentcheck"
)

// maxReportedFindings caps how many findings are listed per package.
const maxReportedFindings = 10

// schemaDescriptionFindings runs contentcheck over every description and
// deprecation message in a package's schema. Findings are sorted and
// de-duplicated by kind and detail.
func schemaDescriptionFindings(spec pschema.PackageSpec) ([]contentcheck.Finding, error) {
	b, err := json.Marshal(spec)
	if err != nil {
		return nil, err
	}
	var v any
	if err := json.Unmarshal(b, &v); err != nil {
		return nil, err
	}
	seen := map[[2]string]bool{}
	var findings []contentcheck.Finding
	walkDescriptions(v, "", func(desc string) {
		for _, f := range contentcheck.CheckDescription(desc) {
			k := [2]string{f.Kind, f.Detail}
			if !seen[k] {
				seen[k] = true
				findings = append(findings, f)
			}
		}
	})
	sort.Slice(findings, func(i, j int) bool {
		if findings[i].Kind != findings[j].Kind {
			return findings[i].Kind < findings[j].Kind
		}
		return findings[i].Detail < findings[j].Detail
	})
	return findings, nil
}

func walkDescriptions(v any, key string, f func(string)) {
	switch v := v.(type) {
	case map[string]any:
		for k, x := range v {
			walkDescriptions(x, k, f)
		}
	case []any:
		for _, x := range v {
			walkDescriptions(x, key, f)
		}
	case string:
		if key == "description" || key == "deprecationMessage" {
			f(v)
		}
	}
}

// reportSchemaDescriptions logs a warning listing HTML, link schemes and
// shortcodes in a package's schema descriptions that the registry doesn't
// allow. It only reports.
func reportSchemaDescriptions(pkgName string, spec pschema.PackageSpec) {
	findings, err := schemaDescriptionFindings(spec)
	if err != nil {
		slog.Warn("Couldn't check schema descriptions", "package", pkgName, "err", err)
		return
	}
	if len(findings) == 0 {
		return
	}
	listed := make([]string, 0, min(len(findings), maxReportedFindings))
	for _, f := range findings[:min(len(findings), maxReportedFindings)] {
		listed = append(listed, f.Kind+": "+f.Detail)
	}
	slog.Warn("Schema descriptions use HTML, link schemes or shortcodes the registry doesn't allow",
		"package", pkgName, "distinct", len(findings), "first", listed)
}
