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

package docs

import (
	"encoding/json"
	"fmt"
	"io"
	"log/slog"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"runtime"
	"runtime/debug"
	"sort"
	"strings"
	"sync"

	"github.com/blang/semver"
	"github.com/spf13/cobra"

	"github.com/ghodss/yaml"

	"github.com/pkg/errors"

	pschema "github.com/pulumi/pulumi/pkg/v3/codegen/schema"
	"github.com/pulumi/pulumi/sdk/v3/go/common/util/contract"
	"github.com/pulumi/registry/tools/resourcedocsgen/pkg"
	"github.com/pulumi/registry/tools/resourcedocsgen/pkg/docs"
	"github.com/pulumi/registry/tools/resourcedocsgen/pkg/publishers"
	concpool "github.com/sourcegraph/conc/pool"
)

func getRepoSlug(repoURL string) (string, error) {
	u, err := url.Parse(repoURL)
	if err != nil {
		return "", errors.Wrapf(err, "parsing repo url %s", repoURL)
	}

	return u.Path, nil
}

func writeSchemaFile(baseSchemasOutDir, packageName string, schemaBytes []byte) error {
	// Create the package-specific directory if it doesn't exist
	packageDir := filepath.Join(baseSchemasOutDir, packageName)
	if err := os.MkdirAll(packageDir, 0o755); err != nil {
		return errors.Wrapf(err, "creating directory %s", packageDir)
	}

	// Write the schema.json file
	schemaFilePath := filepath.Join(packageDir, "schema.json")
	slog.Info("Writing schema file", "path", schemaFilePath)
	if err := os.WriteFile(schemaFilePath, schemaBytes, 0o600); err != nil {
		return errors.Wrapf(err, "writing schema file to %s", schemaFilePath)
	}

	return nil
}

func genResourceDocsForPackageFromRegistryMetadata(
	client HTTPDoer, metadata pkg.PackageMeta, yamlBytes []byte,
	docsOutDir, packageTreeJSONOutDir, schemasOutDir, cliDocsOutDir string,
) error {
	schemaFileURL, err := getSchemaFileURL(metadata)
	if err != nil {
		return fmt.Errorf("failed to get schema_file_url: %w", err)
	}

	// Skip unchanged packages: if the YAML metadata and tool version match
	// what was used to generate the existing output, reuse it.
	//
	// That's only enough when the schema URL is pinned to a version. Otherwise
	// the schema can change behind an unchanged URL (a branch, say), so fetch it
	// first and fold its contents into the key.
	cacheKey := buildCacheKey(yamlBytes)
	pinned := isPinnedSchemaURL(schemaFileURL, metadata.Version)
	var schemaBytes []byte
	if !pinned {
		if schemaBytes, err = fetchSchema(client, metadata, schemaFileURL); err != nil {
			return err
		}
		cacheKey = withSchemaHash(cacheKey, schemaBytes)
	}
	if isFresh(docsOutDir, packageTreeJSONOutDir, schemasOutDir, metadata.Name, cacheKey) {
		slog.Info("Skipping (output is fresh)", "package", metadata.Name)
		return nil
	}

	if pinned {
		slog.Info("Generating docs", "package", metadata.Name)
		if schemaBytes, err = fetchSchema(client, metadata, schemaFileURL); err != nil {
			return err
		}
	} else {
		slog.Info("Generating docs (schema URL isn't pinned to a version, and the schema or metadata changed)",
			"package", metadata.Name, "schemaFileURL", schemaFileURL)
	}

	yamlFormat := strings.HasSuffix(schemaFileURL, ".yaml")
	if err := generateDocsFromSchema(
		metadata, schemaBytes, yamlFormat, docsOutDir, packageTreeJSONOutDir, schemasOutDir, cliDocsOutDir,
	); err != nil {
		return err
	}

	if err := writeSentinel(docsOutDir, cacheKey); err != nil {
		slog.Warn("Failed to write sentinel", "package", metadata.Name, "err", err)
	}

	return nil
}

// generateDocsFromSchema renders a package's docs from its schema and writes them,
// then writes the schema file.
func generateDocsFromSchema(
	metadata pkg.PackageMeta, schemaBytes []byte, yamlFormat bool,
	docsOutDir, packageTreeJSONOutDir, schemasOutDir, cliDocsOutDir string,
) error {
	var mainSpec pschema.PackageSpec

	switch {
	// The source schema can be in YAML format.
	case yamlFormat:
		if err := yaml.Unmarshal(schemaBytes, &mainSpec); err != nil {
			return errors.Wrap(err, "unmarshalling YAML schema into PackageSpec")
		}
	// If we don't have another format, assume JSON.
	default:
		if err := json.Unmarshal(schemaBytes, &mainSpec); err != nil {
			return errors.Wrap(err, "unmarshalling JSON schema into PackageSpec")
		}
	}

	_, genctx, err := getPulumiPackageFromSchema(mainSpec)
	if err != nil {
		return errors.Wrap(err, "generating package from schema file")
	}

	// Generate everything before writing anything, so a package that fails here keeps
	// whatever output it already had, and its nav file never points at deleted pages.
	out, err := renderPackageDocs(genctx, cliDocsOutDir != "")
	if err != nil {
		return err
	}

	cliOutDir := ""
	if cliDocsOutDir != "" {
		cliOutDir = filepath.Join(cliDocsOutDir, metadata.Name, "api-docs")
	}
	// Name the navigation file after the listed package, not the schema's own
	// name: every package writes to the same folder.
	if err := out.write(docsOutDir, cliOutDir, packageTreeJSONOutDir, metadata.Name); err != nil {
		return err
	}

	if schemasOutDir != "" {
		if err := writeSchemaFile(schemasOutDir, metadata.Name, schemaBytes); err != nil {
			return fmt.Errorf("writing schema file for %q: %w", metadata.Name, err)
		}
	}

	return nil
}

var listedVersionLine = regexp.MustCompile(`(?m)^version:[ \t]*(["']?)(v?)[^"'\r\n]*["']?[ \t]*$`)

// setListedVersion rewrites the top-level version in a package listing, keeping the
// rest of the file and the old value's quoting and "v" prefix.
func setListedVersion(metadataFilePath, version string) error {
	v, err := semver.ParseTolerant(version)
	if err != nil || (v.Major == 0 && v.Minor == 0 && v.Patch == 0) {
		return fmt.Errorf("the deployed schema's version %q isn't a release", version)
	}
	b, err := os.ReadFile(metadataFilePath)
	if err != nil {
		return err
	}
	m := listedVersionLine.FindSubmatch(b)
	if m == nil {
		return errors.New("no top-level version line")
	}
	quote, prefix := string(m[1]), string(m[2])
	line := []byte("version: " + quote + prefix + strings.TrimPrefix(version, "v") + quote)
	return os.WriteFile(metadataFilePath, listedVersionLine.ReplaceAllLiteral(b, line), 0o600)
}

// fetchSchema reads the package's schema from the registry API, falling back to
// schemaFileURL when the registry doesn't have it.
func fetchSchema(client HTTPDoer, metadata pkg.PackageMeta, schemaFileURL string) ([]byte, error) {
	slog.Info("Reading remote schema file from registry")
	schemaBytes, err := getSchemaFromRegistry(client, metadata, schemaFileURL)
	if err == nil {
		return schemaBytes, nil
	}
	if errors.Is(err, ErrPackageNotFound) {
		slog.Info(err.Error())
	} else {
		slog.Warn("Error getting schema from registry", "err", err)
	}

	slog.Info("Falling back to reading remote schema file from VCS")
	schemaBytes, err = getSchemaFromVCS(client, metadata, schemaFileURL)
	if err != nil {
		return nil, fmt.Errorf("getting schema from VCS for %q: %w", metadata.Name, err)
	}
	return schemaBytes, nil
}

var ErrPackageNotFound = errors.New("package not found")

type HTTPDoer interface {
	Do(req *http.Request) (*http.Response, error)
}

func getSchemaFromRegistry(client HTTPDoer, metadata pkg.PackageMeta, schemaURL string) ([]byte, error) {
	backendURL := os.Getenv("PULUMI_BACKEND_URL")
	if backendURL == "" {
		backendURL = "https://api.pulumi.com/api"
	}

	// Check if the schema URL is from OpenTofu registry
	source := "pulumi"
	if schemaURL != "" {
		parsedURL, err := url.Parse(schemaURL)
		if err != nil {
			return nil, errors.Wrapf(err, "parsing schema URL %s", schemaURL)
		}
		if strings.HasPrefix(parsedURL.Path, "/schemas/registry.opentofu.org/") {
			source = "opentofu"
		}
	}

	publisher := publishers.GetPublisherName(metadata.Publisher)
	if publisher == "" {
		return nil, errors.Errorf("publisher %q not found, please add it to publisher-names.json", metadata.Publisher)
	}

	version, err := semver.Parse(strings.TrimPrefix(metadata.Version, "v"))
	if err != nil {
		return nil, errors.Wrapf(err, "parsing version %q", metadata.Version)
	}

	apiURL := fmt.Sprintf("%s/registry/packages/%s/%s/%s/versions/%s",
		backendURL, source, publisher, metadata.Name, version)

	metadataReq, err := http.NewRequest("GET", apiURL, nil)
	if err != nil {
		return nil, errors.Wrapf(err, "creating request for %q", apiURL)
	}

	metadataResp, err := client.Do(metadataReq)
	if err != nil {
		return nil, errors.Wrapf(err, "retrieving package metadata for %q", apiURL)
	}

	defer contract.IgnoreClose(metadataResp.Body)

	if metadataResp.StatusCode == 404 {
		return nil, fmt.Errorf("%w in registry: %q", ErrPackageNotFound, apiURL)
	}
	if metadataResp.StatusCode >= 400 {
		return nil, errors.Errorf("failed to retrieve package metadata for %q: %s", apiURL, metadataResp.Status)
	}

	var response struct {
		SchemaURL string `json:"schemaURL"`
	}

	if err := json.NewDecoder(metadataResp.Body).Decode(&response); err != nil {
		return nil, errors.Wrap(err, "unmarshalling response body")
	}

	schemaReq, err := http.NewRequest("GET", response.SchemaURL, nil)
	if err != nil {
		return nil, errors.Wrapf(err, "creating request for %q", response.SchemaURL)
	}

	schemaResp, err := client.Do(schemaReq)
	if err != nil {
		return nil, errors.Wrapf(err, "retrieving schema file from %q", response.SchemaURL)
	}
	defer contract.IgnoreClose(schemaResp.Body)

	if schemaResp.StatusCode >= 400 {
		return nil, errors.Errorf("failed to retrieve schema file from %q: %s", response.SchemaURL, schemaResp.Status)
	}

	return io.ReadAll(schemaResp.Body)
}

func getSchemaFromVCS(client HTTPDoer, metadata pkg.PackageMeta, schemaFileURL string) ([]byte, error) {
	req, err := http.NewRequest("GET", schemaFileURL, nil)
	if err != nil {
		return nil, errors.Wrapf(err, "creating request for %q", schemaFileURL)
	}

	pkg.AddGitHubAuthHeaders(req)
	resp, err := client.Do(req)
	if err != nil {
		return nil, errors.Wrapf(err, "reading schema file from VCS %s", schemaFileURL)
	}

	defer contract.IgnoreClose(resp.Body)

	if resp.StatusCode >= 400 {
		bodyBytes, err := io.ReadAll(resp.Body)
		// ignore error, we'll just return the status code in that case
		if err != nil {
			return nil, fmt.Errorf("failed to get schema file from VCS %s: %s", schemaFileURL, resp.Status)
		}
		return nil, fmt.Errorf("failed to get schema file from VCS %s: %s\n%s", schemaFileURL, resp.Status, string(bodyBytes))
	}

	schemaBytes, err := io.ReadAll(resp.Body)
	if err != nil {
		return nil, errors.Wrapf(err, "reading response body from %s", schemaFileURL)
	}

	return schemaBytes, nil
}

func getSchemaFileURL(metadata pkg.PackageMeta) (string, error) {
	if metadata.SchemaFileURL != "" {
		return metadata.SchemaFileURL, nil
	}

	// We don't have an explicit SchemaFileURL, so migrate from SchemaFilePath.

	if metadata.RepoURL == "" {
		return "", errors.Errorf("metadata for package %q does not contain the repo_url", metadata.Name)
	}

	schemaFilePath := fmt.Sprintf(defaultSchemaFilePathFormat, metadata.Name)
	if p := metadata.SchemaFilePath; p != "" { //nolint:staticcheck
		schemaFilePath = p
	}

	// Make sure the schema file path does not have a leading slash.
	// We'll add in the URL format below. It's easier to read that way.
	schemaFilePath = strings.TrimPrefix(schemaFilePath, "/")

	repoSlug, err := getRepoSlug(metadata.RepoURL)
	if err != nil {
		return "", errors.WithMessage(err, "could not get repo slug")
	}

	return fmt.Sprintf("https://raw.githubusercontent.com/%s/%s/%s", repoSlug, metadata.Version, schemaFilePath), nil
}

func getRegistryPackagesPath(repoPath string) string {
	return filepath.Join(repoPath, "themes", "default", "data", "registry", "packages")
}

func genResourceDocsForAllRegistryPackages(
	client HTTPDoer,
	registryRepoPath, baseDocsOutDir, basePackageTreeJSONOutDir, baseSchemasOutDir, baseLLMDocsOutDir string,
	failOnSkip bool, deployedSchemaURL string,
) error {
	registryPackagesPath := getRegistryPackagesPath(registryRepoPath)
	metadataFiles, err := os.ReadDir(registryPackagesPath)
	if err != nil {
		return errors.Wrap(err, "reading the registry packages dir")
	}

	var skippedMu sync.Mutex
	var skipped []string

	pool := concpool.New().WithErrors().WithMaxGoroutines(runtime.NumCPU())
	for _, f := range metadataFiles {
		f := f
		pool.Go(func() error {
			slog.Info("=== starting ===", "file", f.Name())
			slog.Info("Processing metadata file")
			metadataFilePath := filepath.Join(registryPackagesPath, f.Name())

			b, err := os.ReadFile(metadataFilePath)
			if err != nil {
				return errors.Wrapf(err, "reading the metadata file %s", metadataFilePath)
			}

			var metadata pkg.PackageMeta
			if err := yaml.Unmarshal(b, &metadata); err != nil {
				return errors.Wrapf(err, "unmarshalling the metadata file %s", metadataFilePath)
			}

			docsOutDir := filepath.Join(baseDocsOutDir, metadata.Name, "api-docs")
			err = genPackageDocsGuarded(
				client, metadata, b, docsOutDir, basePackageTreeJSONOutDir, baseSchemasOutDir, baseLLMDocsOutDir,
			)
			var bad *badPackageError
			if errors.As(err, &bad) {
				// One package's schema must not stop the docs build for every other package.
				slog.Error("Skipping package: its schema can't be documented",
					"package", metadata.Name, "file", f.Name(), "err", bad.err)
				entry := metadata.Name
				if deployedSchemaURL != "" {
					version, kerr := keepDeployedDocs(client, metadata, deployedSchemaURL,
						docsOutDir, basePackageTreeJSONOutDir, baseSchemasOutDir, baseLLMDocsOutDir)
					if kerr == nil {
						slog.Warn("Kept the package's deployed docs", "package", metadata.Name, "version", version)
						entry += " (kept its deployed docs)"
						// The page reads its version from the listing, so match it to the docs it shows.
						if err := setListedVersion(metadataFilePath, version); err != nil {
							slog.Error("Couldn't set the listed version to the deployed one",
								"package", metadata.Name, "file", metadataFilePath, "err", err)
						}
					} else {
						slog.Error("Couldn't keep the package's deployed docs", "package", metadata.Name, "err", kerr)
						entry += " (no docs this build)"
					}
				}
				skippedMu.Lock()
				skipped = append(skipped, entry)
				skippedMu.Unlock()
				return nil
			}
			if err != nil {
				return errors.Wrapf(err, "generating resource docs using metadata file info %s", f.Name())
			}

			slog.Info("=== completed ===", "file", f.Name())
			return nil
		})
	}

	err = pool.Wait()
	reportSkippedPackages(os.Stdout, skipped)
	if err != nil {
		return err
	}
	if failOnSkip && len(skipped) > 0 {
		return errors.Errorf("skipped %d packages, and --failOnSkip is set", len(skipped))
	}
	if limit := maxSkippedPackages(len(metadataFiles)); len(skipped) > limit {
		// Many skips point at a generator bug rather than at bad schemas, so fail the build.
		return errors.Errorf("skipped %d packages, more than the %d allowed out of %d",
			len(skipped), limit, len(metadataFiles))
	}
	return nil
}

// maxSkippedPackages is how many packages an all-packages run may skip and still succeed:
// 2% of them, and never fewer than 3.
func maxSkippedPackages(total int) int {
	return max(3, total/50)
}

// badPackageError is a failure caused by the package's own schema rather than by
// the build: a panic in the generator, or a schema that maps two items to one page.
type badPackageError struct{ err error }

func (e *badPackageError) Error() string { return e.err.Error() }
func (e *badPackageError) Unwrap() error { return e.err }

// genPackageDocsGuarded generates one package's docs, turning a generator panic or a
// duplicate page into a badPackageError.
func genPackageDocsGuarded(
	client HTTPDoer, metadata pkg.PackageMeta, yamlBytes []byte,
	docsOutDir, packageTreeJSONOutDir, schemasOutDir, cliDocsOutDir string,
) (err error) {
	defer func() {
		if r := recover(); r != nil {
			err = &badPackageError{fmt.Errorf("panic generating docs for %q: %v\n%s", metadata.Name, r, debug.Stack())}
		}
	}()
	err = genResourceDocsForPackageFromRegistryMetadata(
		client, metadata, yamlBytes, docsOutDir, packageTreeJSONOutDir, schemasOutDir, cliDocsOutDir,
	)
	if errors.Is(err, docs.ErrDuplicateFile) {
		return &badPackageError{err}
	}
	return err
}

// maxDeployedSchemaBytes bounds the read of a deployed schema; the largest are tens of megabytes.
const maxDeployedSchemaBytes = 512 << 20

// keepDeployedDocs regenerates a skipped package's docs from the schema the live site
// serves for it, so a bad new schema leaves the last deployed docs in place. It writes
// no cache sentinel, so the next build tries the listed schema again.
func keepDeployedDocs(
	client HTTPDoer, metadata pkg.PackageMeta, deployedSchemaURL string,
	docsOutDir, packageTreeJSONOutDir, schemasOutDir, cliDocsOutDir string,
) (version string, err error) {
	defer func() {
		if r := recover(); r != nil {
			err = fmt.Errorf("panic generating docs for %q from its deployed schema: %v", metadata.Name, r)
		}
	}()
	schemaURL := strings.ReplaceAll(deployedSchemaURL, "{name}", url.PathEscape(metadata.Name))
	req, err := http.NewRequest(http.MethodGet, schemaURL, nil)
	if err != nil {
		return "", err
	}
	resp, err := client.Do(req)
	if err != nil {
		return "", fmt.Errorf("fetching %s: %w", schemaURL, err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return "", fmt.Errorf("fetching %s: %s", schemaURL, resp.Status)
	}
	schemaBytes, err := io.ReadAll(io.LimitReader(resp.Body, maxDeployedSchemaBytes+1))
	if err != nil {
		return "", fmt.Errorf("reading %s: %w", schemaURL, err)
	}
	if len(schemaBytes) > maxDeployedSchemaBytes {
		return "", fmt.Errorf("%s is larger than %d bytes", schemaURL, maxDeployedSchemaBytes)
	}
	// The site serves the schema as it was listed, which can be YAML.
	yamlFormat := !json.Valid(schemaBytes)
	var spec struct {
		Version string `json:"version"`
	}
	if err := yaml.Unmarshal(schemaBytes, &spec); err != nil {
		return "", fmt.Errorf("reading the version of %s: %w", schemaURL, err)
	}
	if err := generateDocsFromSchema(
		metadata, schemaBytes, yamlFormat, docsOutDir, packageTreeJSONOutDir, schemasOutDir, cliDocsOutDir,
	); err != nil {
		return "", err
	}
	return spec.Version, nil
}

// reportSkippedPackages lists the packages the build skipped, as a GitHub Actions
// error annotation when running in Actions so the run summary shows them.
func reportSkippedPackages(w io.Writer, skipped []string) {
	if len(skipped) == 0 {
		return
	}
	sort.Strings(skipped)
	msg := fmt.Sprintf("Skipped %d package(s) whose schema couldn't be documented: %s",
		len(skipped), strings.Join(skipped, ", "))
	if os.Getenv("GITHUB_ACTIONS") == "true" {
		fmt.Fprintf(w, "::error title=resourcedocsgen skipped packages::%s\n", msg)
		return
	}
	fmt.Fprintln(w, msg)
}

func resourceDocsFromRegistryCmd(client HTTPDoer) *cobra.Command {
	var baseDocsOutDir string
	var basePackageTreeJSONOutDir string
	var baseSchemasOutDir string
	var baseLLMDocsOutDir string
	var registryDir string
	var failOnSkip bool
	var deployedSchemaURL string

	cmd := &cobra.Command{
		Use:   "registry [pkgName]",
		Short: "Generate resource docs for a package from the registry",
		Long: "Generate resource docs for all packages in the registry or specific packages. " +
			"Pass a package name in the registry as an optional arg to generate docs only for that package.",
		RunE: func(cmd *cobra.Command, args []string) error {
			registryDir, err := filepath.Abs(registryDir)
			if err != nil {
				return errors.Wrap(err, "finding the cwd")
			}

			if len(args) > 0 {
				slog.Info("Generating docs for a single package", "package", args[0])
				registryPackagesPath := getRegistryPackagesPath(registryDir)
				pkgName := args[0]
				metadataFilePath := filepath.Join(registryPackagesPath, pkgName+".yaml")
				b, err := os.ReadFile(metadataFilePath)
				if err != nil {
					return errors.Wrapf(err, "reading the metadata file %s", metadataFilePath)
				}

				var metadata pkg.PackageMeta
				if err := yaml.Unmarshal(b, &metadata); err != nil {
					return errors.Wrapf(err, "unmarshalling the metadata file %s", metadataFilePath)
				}

				docsOutDir := filepath.Join(baseDocsOutDir, metadata.Name, "api-docs")

				err = genPackageDocsGuarded(
					client, metadata, b, docsOutDir, basePackageTreeJSONOutDir, baseSchemasOutDir, baseLLMDocsOutDir,
				)
				if err != nil {
					return errors.Wrapf(err, "generating docs for package %q from registry metadata", pkgName)
				}
			} else {
				slog.Info("Generating docs for all packages in the registry...")
				err := genResourceDocsForAllRegistryPackages(
					client, registryDir, baseDocsOutDir, basePackageTreeJSONOutDir, baseSchemasOutDir, baseLLMDocsOutDir,
					failOnSkip, deployedSchemaURL,
				)
				if err != nil {
					return errors.Wrap(err, "generating docs for all packages from registry metadata")
				}
			}

			slog.Info("Done!")
			return nil
		},
	}

	cmd.Flags().StringVar(&baseDocsOutDir, "baseDocsOutDir",
		"../../content/registry/packages",
		"The directory path to where the docs will be written to")
	cmd.Flags().StringVar(&basePackageTreeJSONOutDir, "basePackageTreeJSONOutDir",
		"../../static/registry/packages/navs",
		"The directory path to write the package tree JSON file to")
	cmd.Flags().StringVar(&baseSchemasOutDir, "baseSchemasOutDir",
		"",
		"The directory path to write the schema.json files to (optional)")
	cmd.Flags().StringVar(&baseLLMDocsOutDir, "baseLLMDocsOutDir",
		"",
		"The directory path to write LLM-friendly markdown docs bundles (optional)")
	cmd.Flags().BoolVar(&failOnSkip, "failOnSkip", false,
		"Fail the all-packages run if any package is skipped, as pull request builds do")
	cmd.Flags().StringVar(&deployedSchemaURL, "deployedSchemaURL", "",
		"URL of the live site's schema for a package, with {name} for the package name. "+
			"When set, a skipped package's docs are regenerated from this schema in the all-packages run")
	cmd.Flags().StringVar(&registryDir, "registryDir",
		".",
		"The root of the pulumi/registry directory")

	return cmd
}
