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
	"errors"
	"fmt"
	"log/slog"

	"github.com/blang/semver"

	pschema "github.com/pulumi/pulumi/pkg/v3/codegen/schema"
)

var firstPartyPackages = map[string]bool{
	"aws":          true,
	"azure-native": true,
	"docker":       true,
	"kubernetes":   true,
	"tls":          true,
}

type firstPartyLoader struct {
	inner        pschema.ReferenceLoader
	referencedBy string
}

var _ pschema.ReferenceLoader = (*firstPartyLoader)(nil)

func (l *firstPartyLoader) LoadPackage(pkg string, version *semver.Version) (*pschema.Package, error) {
	return l.LoadPackageV2(context.TODO(), &pschema.PackageDescriptor{Name: pkg, Version: version})
}

func (l *firstPartyLoader) LoadPackageV2(
	ctx context.Context, descriptor *pschema.PackageDescriptor,
) (*pschema.Package, error) {
	if err := l.checkFirstParty(descriptor); err != nil {
		return nil, err
	}
	return l.inner.LoadPackageV2(ctx, descriptor)
}

func (l *firstPartyLoader) LoadPackageReference(
	pkg string, version *semver.Version,
) (pschema.PackageReference, error) {
	return l.LoadPackageReferenceV2(context.TODO(), &pschema.PackageDescriptor{Name: pkg, Version: version})
}

func (l *firstPartyLoader) LoadPackageReferenceV2(
	ctx context.Context, descriptor *pschema.PackageDescriptor,
) (pschema.PackageReference, error) {
	if err := l.checkFirstParty(descriptor); err != nil {
		return nil, err
	}
	return l.inner.LoadPackageReferenceV2(ctx, descriptor)
}

func (l *firstPartyLoader) checkFirstParty(descriptor *pschema.PackageDescriptor) error {
	var reason error
	switch {
	case descriptor.DownloadURL != "":
		reason = fmt.Errorf("custom download URL %q is not supported", descriptor.DownloadURL)
	case descriptor.Parameterization != nil:
		reason = errors.New("parameterized packages are not supported")
	case !firstPartyPackages[descriptor.Name]:
		reason = fmt.Errorf("%q is not in firstPartyPackages in tools/resourcedocsgen/cmd/docs/loader.go; "+
			"add it there if Pulumi publishes it", descriptor.Name)
	default:
		return nil
	}

	// The schema binder drops the cause of some load errors, so log it here.
	slog.Error("Not loading referenced package",
		"package", descriptor.String(), "referencedBy", l.referencedBy, "reason", reason)
	return fmt.Errorf("not loading package %s referenced by %s: %w", descriptor, l.referencedBy, reason)
}
