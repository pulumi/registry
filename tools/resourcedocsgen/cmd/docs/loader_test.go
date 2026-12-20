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

package docs

import (
	"context"
	"encoding/json"
	"errors"
	"slices"
	"testing"

	"github.com/blang/semver"
	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"

	pschema "github.com/pulumi/pulumi/pkg/v3/codegen/schema"
)

type recordingLoader struct {
	packages  map[string]*pschema.Package
	requested []string
}

func (l *recordingLoader) LoadPackage(pkg string, version *semver.Version) (*pschema.Package, error) {
	return l.LoadPackageV2(context.Background(), &pschema.PackageDescriptor{Name: pkg, Version: version})
}

func (l *recordingLoader) LoadPackageV2(
	_ context.Context, descriptor *pschema.PackageDescriptor,
) (*pschema.Package, error) {
	if !slices.Contains(l.requested, descriptor.PackageName()) {
		l.requested = append(l.requested, descriptor.PackageName())
	}
	if pkg, ok := l.packages[descriptor.PackageName()]; ok {
		return pkg, nil
	}
	return nil, errors.New("package not found")
}

func (l *recordingLoader) LoadPackageReference(
	pkg string, version *semver.Version,
) (pschema.PackageReference, error) {
	return l.LoadPackageReferenceV2(context.Background(), &pschema.PackageDescriptor{Name: pkg, Version: version})
}

func (l *recordingLoader) LoadPackageReferenceV2(
	ctx context.Context, descriptor *pschema.PackageDescriptor,
) (pschema.PackageReference, error) {
	pkg, err := l.LoadPackageV2(ctx, descriptor)
	if err != nil {
		return nil, err
	}
	return pkg.Reference(), nil
}

func parseSpec(t *testing.T, schemaJSON string) pschema.PackageSpec {
	t.Helper()
	var spec pschema.PackageSpec
	require.NoError(t, json.Unmarshal([]byte(schemaJSON), &spec))
	return spec
}

func newRecordingLoader(t *testing.T) *recordingLoader {
	t.Helper()
	loader := &recordingLoader{packages: map[string]*pschema.Package{}}
	for _, name := range []string{"aws", "other", "parameterized"} {
		pkg, err := bindSpec(parseSpec(t, `{
			"name": "`+name+`",
			"version": "1.0.0",
			"types": {
				"`+name+`:index:Settings": {"type": "object", "properties": {"size": {"type": "string"}}}
			}
		}`), loader)
		require.NoError(t, err)
		loader.packages[name] = pkg
	}
	require.Empty(t, loader.requested)
	return loader
}

func TestNewSchemaLoaderReturnsFirstPartyLoader(t *testing.T) {
	t.Parallel()

	loader, closeLoader, err := newSchemaLoader(context.Background(), "example")
	require.NoError(t, err)
	t.Cleanup(func() { assert.NoError(t, closeLoader()) })
	assert.IsType(t, &firstPartyLoader{}, loader)
}

func TestFirstPartyLoaderBinding(t *testing.T) {
	t.Parallel()

	const typeRefToOther = `"types": {"example:index:Config": {"type": "object", "properties": {
		"settings": {"$ref": "/other/v1.0.0/schema.json#/types/other:index:Settings"}}}}`
	const typeRefToAWS = `"types": {"example:index:Config": {"type": "object", "properties": {
		"settings": {"$ref": "/aws/v1.0.0/schema.json#/types/aws:index:Settings"}}}}`

	tests := []struct {
		name         string
		schemaFields string
		referenced   []string
		refused      bool
	}{
		{
			name: "type ref to dependency with download URL",
			schemaFields: `"dependencies": [
				{"name": "other", "version": "1.0.0", "downloadURL": "https://example.com/plugins"}
			], ` + typeRefToOther,
			referenced: []string{"other"},
			refused:    true,
		},
		{
			name: "description ref to dependency with download URL",
			schemaFields: `"dependencies": [
				{"name": "other", "version": "1.0.0", "downloadURL": "https://example.com/plugins"}
			], "description": "See {{% ref /other/v1.0.0/schema.json#/types/other:index:Settings %}}."`,
			referenced: []string{"other"},
			refused:    true,
		},
		{
			name: "first-party name with download URL",
			schemaFields: `"dependencies": [
				{"name": "aws", "version": "1.0.0", "downloadURL": "https://example.com/plugins"}
			], ` + typeRefToAWS,
			referenced: []string{"aws"},
			refused:    true,
		},
		{
			name: "parameterized first-party dependency",
			schemaFields: `"dependencies": [{"name": "aws", "version": "1.0.0", "parameterization":
				{"name": "parameterized", "version": "1.0.0", "value": "e30="}
			}], "types": {"example:index:Config": {"type": "object", "properties": {"settings":
				{"$ref": "/parameterized/v1.0.0/schema.json#/types/parameterized:index:Settings"}}}}`,
			referenced: []string{"parameterized"},
			refused:    true,
		},
		{
			name:         "type ref to unknown package",
			schemaFields: typeRefToOther,
			referenced:   []string{"other"},
			refused:      true,
		},
		{
			name:         "type ref to first-party package",
			schemaFields: typeRefToAWS,
			referenced:   []string{"aws"},
		},
		{
			name: "unused dependency with download URL",
			schemaFields: `"dependencies": [
				{"name": "other", "version": "1.0.0", "downloadURL": "https://example.com/plugins"}
			]`,
		},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			t.Parallel()
			spec := parseSpec(t, `{"name": "example", "version": "0.1.0", `+tt.schemaFields+`}`)

			direct := newRecordingLoader(t)
			_, err := bindSpec(spec, direct)
			require.NoError(t, err)
			require.Equal(t, tt.referenced, direct.requested)

			inner := newRecordingLoader(t)
			_, err = bindSpec(spec, &firstPartyLoader{inner: inner, referencedBy: "example"})
			if tt.refused {
				require.Error(t, err)
				assert.Empty(t, inner.requested)
				return
			}
			require.NoError(t, err)
			assert.Equal(t, tt.referenced, inner.requested)
		})
	}
}

func TestFirstPartyLoaderMethods(t *testing.T) {
	t.Parallel()

	version := semver.MustParse("1.0.0")
	methods := map[string]func(loader pschema.ReferenceLoader, name string) error{
		"LoadPackage": func(loader pschema.ReferenceLoader, name string) error {
			_, err := loader.LoadPackage(name, &version) //nolint:staticcheck
			return err
		},
		"LoadPackageV2": func(loader pschema.ReferenceLoader, name string) error {
			_, err := loader.LoadPackageV2(context.Background(),
				&pschema.PackageDescriptor{Name: name, Version: &version})
			return err
		},
		"LoadPackageReference": func(loader pschema.ReferenceLoader, name string) error {
			_, err := loader.LoadPackageReference(name, &version) //nolint:staticcheck
			return err
		},
		"LoadPackageReferenceV2": func(loader pschema.ReferenceLoader, name string) error {
			_, err := loader.LoadPackageReferenceV2(context.Background(),
				&pschema.PackageDescriptor{Name: name, Version: &version})
			return err
		},
	}

	for name, load := range methods {
		t.Run(name, func(t *testing.T) {
			t.Parallel()
			inner := newRecordingLoader(t)
			loader := &firstPartyLoader{inner: inner, referencedBy: "example"}

			err := load(loader, "other")
			require.ErrorContains(t, err, "referenced by example")
			require.ErrorContains(t, err, "is not in firstPartyPackages")
			assert.Empty(t, inner.requested)

			require.NoError(t, load(loader, "aws"))
			assert.Equal(t, []string{"aws"}, inner.requested)
		})
	}
}
