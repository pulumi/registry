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

package templates

import (
	"testing"

	"github.com/stretchr/testify/assert"
	"gopkg.in/yaml.v3"
)

func TestYAMLString(t *testing.T) {
	t.Parallel()

	for input, want := range map[string]string{
		"AWS":            `"AWS"`,
		`Say "hi" & <b>`: `"Say \"hi\" & <b>"`,
		`back\slash`:     `"back\\slash"`,
		"a\nb\tc":        `"a\u000Ab\u0009c"`,
		"a b c\u0085":    `"a\u2028b\u2029c\u0085"`,
		"Café 東京":        `"Café 東京"`,
		"":               `""`,
	} {
		got := yamlString(input)
		assert.Equal(t, want, got, "input %q", input)

		var decoded string
		if assert.NoError(t, yaml.Unmarshal([]byte("v: "+got), &struct{ V *string }{&decoded})) {
			assert.Equal(t, input, decoded)
		}
	}
}
