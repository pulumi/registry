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
	"encoding/json"
	"io"
	"net/http"
	"strings"
	"testing"

	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
)

type stubDoer map[string]string

func (s stubDoer) Do(req *http.Request) (*http.Response, error) {
	body, ok := s[req.URL.String()]
	if !ok {
		return &http.Response{
			StatusCode: http.StatusNotFound,
			Status:     "404 Not Found",
			Body:       io.NopCloser(strings.NewReader("")),
		}, nil
	}
	return &http.Response{
		StatusCode: http.StatusOK,
		Status:     "200 OK",
		Body:       io.NopCloser(strings.NewReader(body)),
	}, nil
}

func TestGetLatestVersion(t *testing.T) {
	t.Parallel()

	tests := []struct {
		name    string
		release string
		want    string
	}{
		{
			name:    "title matches tag",
			release: `{"tag_name": "v1.2.3", "name": "v1.2.3"}`,
			want:    "v1.2.3",
		},
		{
			// https://github.com/sgomezsal/nixos-vps/releases/tag/v0.2.0
			name:    "title differs from tag",
			release: `{"tag_name": "v0.2.0", "name": "nixos-vps 0.2.0"}`,
			want:    "v0.2.0",
		},
		{
			name:    "untitled release",
			release: `{"tag_name": "v0.3.0", "name": null}`,
			want:    "v0.3.0",
		},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			t.Parallel()
			client := stubDoer{"https://api.github.com/repos/example/pulumi-example/releases/latest": tt.release}

			got, err := getLatestVersion(client, "example/pulumi-example")
			require.NoError(t, err)
			assert.Equal(t, tt.want, got)
		})
	}
}

func TestGetLatestVersionMissingTag(t *testing.T) {
	t.Parallel()
	client := stubDoer{"https://api.github.com/repos/example/pulumi-example/releases/latest": `{"name": "v1.0.0"}`}

	_, err := getLatestVersion(client, "example/pulumi-example")
	assert.ErrorContains(t, err, "tag_name")
}

func TestGetLatestVersionRejectsInvalidTag(t *testing.T) {
	t.Parallel()

	tags := []string{
		"latest",
		"v1.0",
		"release/v1.2.3",
		"v1.2.3 beta",
		"v1.2.3_beta",
	}

	for _, tag := range tags {
		t.Run(tag, func(t *testing.T) {
			t.Parallel()
			release, err := json.Marshal(map[string]string{"tag_name": tag})
			require.NoError(t, err)
			client := stubDoer{"https://api.github.com/repos/example/pulumi-example/releases/latest": string(release)}

			_, err = getLatestVersion(client, "example/pulumi-example")
			assert.ErrorContains(t, err, "is not valid semver")
		})
	}
}
