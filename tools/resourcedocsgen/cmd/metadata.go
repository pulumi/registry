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

package cmd

import (
	"bytes"
	"encoding/json"
	stderrors "errors"
	"fmt"
	"io"
	"io/fs"
	"log/slog"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"time"

	"github.com/blang/semver"
	"github.com/ghodss/yaml"
	"github.com/pkg/errors"
	"github.com/pulumi/pulumi/pkg/v3/codegen"
	"github.com/pulumi/pulumi/pkg/v3/codegen/schema"
	"github.com/pulumi/pulumi/sdk/v3/go/common/util/contract"
	"github.com/pulumi/registry/tools/resourcedocsgen/pkg"
	"github.com/spf13/cobra"
	"golang.org/x/text/cases"
	"golang.org/x/text/language"
)

const defaultPackageCategory = pkg.PackageCategoryCloud

var featuredPackages = []string{
	"aws",
	"azure-native",
	"gcp",
	"kubernetes",
	"cloudflare",
	"terraform-provider",
	"pulumiservice",
	"delivery",
}

func PackageMetadataCmd(client HTTPDoer) *cobra.Command {
	cmd := &cobra.Command{
		Use:   "metadata <args>",
		Short: "Generate package metadata from Pulumi schema",
	}

	metadataDir := cmd.PersistentFlags().String("metadataDir", "themes/default/data/registry/packages",
		"The location to save the metadata - this will default to the folder "+
			"structure that the registry expects (themes/default/data/registry/packages)")
	packageDocsDir := cmd.PersistentFlags().String("packageDocsDir", "",
		"The location to save the package docs - this will default to the folder "+
			"structure that the registry expects (themes/default/content/registry/packages/<provider-name>)")

	cmd.AddCommand(
		packageMetadataFromGitHubCmd(client, metadataDir, packageDocsDir),
		packageMetadataFromURLsCmd(client, metadataDir, packageDocsDir),
	)

	return cmd
}

func packageMetadataFromURLsCmd(client HTTPDoer, metadataDir, packageDocsDir *string) *cobra.Command {
	cmd := &cobra.Command{
		Use:          "from-urls <args>",
		Short:        "Generate package metadata from a Pulumi schema",
		SilenceUsage: true,
	}

	// Required Flags

	providerName := cmd.Flags().String("providerName", "", "The name of the provider e.g. aws, aws-native. "+
		"Required when there is no schemaFile flag specified.")
	schemaFileURL := cmd.Flags().String("schemaFileURL", "", `The URL from which the schema can be retrieved.`)
	indexFileURL := cmd.Flags().String("indexFileURL", "",
		`The URL from which the docs/_index.md file can be retrieved.`)

	contract.AssertNoErrorf(stderrors.Join(
		cmd.MarkFlagRequired("providerName"),
		cmd.MarkFlagRequired("schemaFileURL"),
		cmd.MarkFlagRequired("indexFileURL"),
	), "impossible")

	// Optional Flags
	installationConfigurationURL := cmd.Flags().String("installationConfigurationFileURL", "",
		`The URL from which the docs/installation-configuration.md file can be retrieved.`)

	cmd.PreRunE = func(cmd *cobra.Command, args []string) error {
		var errs []error
		if *indexFileURL == "" {
			errs = append(errs, stderrors.New(`missing URL for required file "_index.md"`))
		}

		return stderrors.Join(errs...)
	}

	cmd.RunE = func(cmd *cobra.Command, args []string) error {
		// By the time this function runs, input *string values have been set by
		// cobra.
		//
		// They are guaranteed to be non-nil.

		providerName := *providerName
		schemaFileURL := *schemaFileURL
		indexFileURL := *indexFileURL
		installationConfigurationURL := *installationConfigurationURL
		metadataDir := *metadataDir
		packageDocsDir := *packageDocsDir

		// Get the schema.

		mainSpec, err := readRemoteSchemaFile(client, schemaFileURL, "")
		if err != nil {
			return errors.WithMessage(err, "unable to read remote schema file")
		}

		if err := validateNameAndVersion(mainSpec, providerName); err != nil {
			return err
		}

		if skip, err := skipDelistedPackage(cmd, metadataDir, mainSpec.Name, mainSpec.Version); err != nil || skip {
			return err
		}

		err = writePackageMetadata(mainSpec, schemaFileURL, "", metadataDir, time.Now(), nil)
		if err != nil {
			return err
		}

		// Write docs files

		if packageDocsDir == "" {
			// if the user hasn't specified a packageDocsDir, we will default
			// to the path within the registry folder.
			packageDocsDir = "themes/default/content/registry/packages/" + mainSpec.Name
		}

		var errs []error
		index, err := readDocsFile(client, indexFileURL)
		if err != nil {
			errs = append(errs, err)
		} else {
			errs = append(errs, pkg.EmitFile(packageDocsDir, "_index.md", index))
		}

		if installationConfigurationURL != "" {
			installationConfiguration, err := readDocsFile(client, installationConfigurationURL)
			if err != nil {
				errs = append(errs, err)
			} else {
				errs = append(errs, pkg.EmitFile(packageDocsDir, "installation-configuration.md", installationConfiguration))
			}
		}

		return stderrors.Join(errs...)
	}

	return cmd
}

func packageMetadataFromGitHubCmd(client HTTPDoer, metadataDir, packageDocsDir *string) *cobra.Command {
	cmd := &cobra.Command{
		Use:          "from-github <args>",
		Short:        "Generate package metadata from Pulumi schema",
		SilenceUsage: true,
	}

	// Required Flags

	var repoSlug repoSlug
	var version string
	cmd.Flags().Var(&repoSlug, "repoSlug", "The repository slug e.g. pulumi/pulumi-provider")
	cmd.Flags().StringVar(&version, "version", "", "The version of the package")

	contract.AssertNoErrorf(stderrors.Join(
		cmd.MarkFlagRequired("repoSlug"),
		cmd.MarkFlagRequired("version"),
	), "impossible")

	// Optional Flags

	var providerName string
	var schemaFile string
	var publisher string

	cmd.Flags().StringVar(&providerName, "providerName", "", "The name of the provider e.g. aws, aws-native. "+
		"Required when there is no schemaFile flag specified.")
	cmd.Flags().StringVarP(&schemaFile, "schemaFile", "s", "",
		"Relative path to the schema.json file from the root of the repository. If no schemaFile is specified,"+
			" then providerName is required so the schemaFile path can "+
			"be inferred to be provider/cmd/pulumi-resource-<providerName>/schema.json")
	cmd.Flags().StringVar(&publisher, "publisher", "", "The publisher's display name to be shown in the package. "+
		"This will default to Pulumi")

	// Apply default values that depend on other inputs.
	cmd.PreRun = func(cmd *cobra.Command, args []string) {
		if providerName == "" {
			providerName = strings.ReplaceAll(repoSlug.name, "pulumi-", "")
		}
		if schemaFile == "" {
			schemaFile = fmt.Sprintf("provider/cmd/pulumi-resource-%s/schema.json", providerName)
		}
	}

	cmd.RunE = func(cmd *cobra.Command, args []string) error {
		metadataDir := *metadataDir
		packageDocsDir := *packageDocsDir

		if err := validateVersion(version); err != nil {
			return err
		}

		publishedDate := time.Now()
		// try and get the version release data using the github releases API
		if pd, ok, err := inferPublishDate(client, repoSlug, version); err != nil {
			return errors.WithMessage(err, "failed to infer publish date")
		} else if ok {
			publishedDate = pd
		}

		sourceCommit, err := resolveCommitSHA(client, repoSlug, version)
		if err != nil {
			return errors.WithMessage(err, "failed to resolve the source commit")
		}

		schemaURL := rawGitHubURL(repoSlug, sourceCommit, schemaFile)

		mainSpec, err := readRemoteSchemaFile(client, schemaURL, repoSlug.owner)
		if err != nil {
			return errors.WithMessage(err, "unable to read remote schema file")
		}

		contract.Assertf(version != "", "version is a required field")
		mainSpec.Version = version

		if err := validateNameAndVersion(mainSpec, providerName); err != nil {
			return err
		}

		if skip, err := skipDelistedPackage(cmd, metadataDir, mainSpec.Name, version); err != nil || skip {
			return err
		}

		mainSpec.Repository = "https://github.com/" + repoSlug.String()

		// If the schema for this package does not have the displayName, and it
		// does have a pre-baked title, use that title.
		if mainSpec.DisplayName == "" {
			// Eventually all of Pulumi's own packages should have the
			// displayName set in their schema but for the time being until
			// they are updated with that info, let's lookup the proper title
			// from the lookup map.
			mainSpec.DisplayName = pkg.TitleLookup[mainSpec.Name]
		}

		// Apply the publisher CLI option to the schema, if specified.
		if publisher != "" {
			mainSpec.Publisher = publisher
		}

		err = writePackageMetadata(mainSpec, schemaURL, sourceCommit, metadataDir, publishedDate, &repoSlug)
		if err != nil {
			return errors.Wrap(err, "generating package metadata")
		}

		if packageDocsDir == "" {
			// if the user hasn't specified a packageDocsDir, we will default to
			// the path within the registry folder.
			packageDocsDir = "themes/default/content/registry/packages/" + mainSpec.Name
		}

		// _index.md is the only page a package is required to have;
		// installation-configuration.md is an optional split of its
		// installation and configuration content. Both are fetched
		// unconditionally; readRemoteFile skips an optional page the provider
		// does not publish, while a missing _index.md is fatal for a non-pulumi
		// repo. The _index.md requirement is also enforced against the
		// committed content by scripts/ci/validate-packages.sh.
		remoteFiles := []struct {
			name     string
			required bool
		}{
			{"_index.md", true},
			{"installation-configuration.md", false},
		}

		for _, remoteFile := range remoteFiles {
			url := rawGitHubURL(repoSlug, mainSpec.Version, "docs/"+remoteFile.name)
			fetchedURL := rawGitHubURL(repoSlug, sourceCommit, "docs/"+remoteFile.name)
			content, err := readRemoteFile(client, fetchedURL, repoSlug.owner, remoteFile.required)
			if err != nil {
				return err
			}
			if len(content) == 0 {
				continue
			}

			content, err = filterFrontMatter(normalizeDocs(content), fetchedURL)
			if err != nil {
				return err
			}

			frontmatter := []byte(`---
# WARNING: this file was fetched from ` + fetchedURL + `
# Do not edit by hand unless you're certain you know what you are doing!
`)
			editURL := computeEditURLFromGitHubUserContentURL(url)
			if editURL == "" {
				return fmt.Errorf("expected URL %q to be a valid GitHub user content URL", url)
			}
			frontmatter = append(frontmatter, []byte(`edit_url: `+editURL+"\n")...)

			content = append(frontmatter, bytes.TrimPrefix(content, []byte("---\n"))...)

			if err := pkg.EmitFile(packageDocsDir, remoteFile.name, content); err != nil {
				return errors.Wrapf(err, "writing %s file", remoteFile.name)
			}
		}

		return nil
	}

	return cmd
}

var packageNamePattern = regexp.MustCompile(`^[a-z0-9]+(-[a-z0-9]+)*$`)

// Callers must run validateNameAndVersion before writing metadata.
func validateNameAndVersion(spec *schema.PackageSpec, providerName string) error {
	contract.Assertf(providerName != "", "providerName is required, and should never be empty")

	var errs []error
	if !packageNamePattern.MatchString(spec.Name) {
		errs = append(errs, fmt.Errorf(
			"package name %q must be lowercase letters, digits and single hyphens", spec.Name))
	}
	if spec.Name != providerName && !legacyNameRuleException(spec.Name, providerName) {
		errs = append(errs, fmt.Errorf(
			"--providerName doesn't match the schema name: %q != %q", providerName, spec.Name))
	}
	if spec.Version == "" {
		errs = append(errs, fmt.Errorf("schema for %q has no version", spec.Name))
	} else {
		errs = append(errs, validateVersion(spec.Version))
	}
	return stderrors.Join(errs...)
}

func validateVersion(version string) error {
	if _, err := semver.Parse(strings.TrimPrefix(version, "v")); err != nil {
		return fmt.Errorf("version %q is not valid semver: %w", version, err)
	}
	return nil
}

func writePackageMetadata(
	spec *schema.PackageSpec, schemaURL, sourceCommit, metadataDir string, updatedOn time.Time, repoSlug *repoSlug,
) error {
	// Validate the rest of the schema for usage. Callers have already run
	// validateNameAndVersion.
	//
	// A schema is valid if:
	// - spec.Keywords is valid
	// - spec.Publisher is non-empty

	var validationErrors []error

	category, err := getPackageCategory(spec)
	if err != nil {
		validationErrors = append(validationErrors, errors.Wrap(err, "getting category"))
	}

	if spec.Publisher == "" {
		if repoSlug != nil && legacyPublisherRuleException(*repoSlug) {
			spec.Publisher = getLegacyPublisher(*repoSlug)
		} else {
			validationErrors = append(validationErrors, stderrors.New("publisher is a required field on the schema"))
		}
	}

	// Check if the schema failed to validate.
	if err := stderrors.Join(validationErrors...); err != nil {
		return err
	}

	// The schema is now considered *valid* to publish.

	title := spec.Name
	if spec.DisplayName != "" {
		title = spec.DisplayName
	}

	component := isComponent(spec.Keywords)
	return emitPackageMetadata(pkg.PackageMeta{
		Name:        spec.Name,
		Description: spec.Description,
		LogoURL:     spec.LogoURL,
		Publisher:   spec.Publisher,
		Title:       title,

		RepoURL:       spec.Repository,
		SchemaFileURL: schemaURL,
		SourceCommit:  sourceCommit,
		PackageStatus: getPackageStatus(spec.Version),
		UpdatedOn:     updatedOn.Unix(),
		Version:       spec.Version,

		Category:  category,
		Component: component,
		Featured:  isFeaturedPackage(spec.Name),
		Keywords:  searchKeywords(spec.Keywords),
	}, metadataDir)
}

// searchKeywords returns the schema keywords that are search terms. The "pulumi"
// keyword and tags such as "category/network" or "kind/native" are not.
func searchKeywords(keywords []string) []string {
	var result []string
	for _, k := range keywords {
		if strings.EqualFold(k, "pulumi") ||
			strings.HasPrefix(k, "category/") ||
			strings.HasPrefix(k, "kind/") {
			continue
		}
		result = append(result, k)
	}
	return result
}

// legacyNameRuleException prevents the registry from rejecting previously acceptable
// names, even if they don't agree.
//
// New providers should not be added to the legacyNameRuleException list. Instead, they
// should comply with the registry's preferred naming scheme.
func legacyNameRuleException(schemaName, providerName string) bool {
	// The only exception we have is runpod:
	//
	// The repo name is "runpod/pulumi-runpod-native" but the name of the provider is
	// "runpod" (not the inferred "runpod-native").
	return schemaName == "runpod" && providerName == "runpod-native"
}

// legacyPublisherExceptions is a set of repository slugs that are exceptions to the
// rule of requiring a publisher field in the schema.
var legacyPublisherExceptions = codegen.NewStringSet(
	"genesiscloud/pulumi-genesiscloud",
	"nuage-studio/pulumi-nuage",
	"wttech/pulumi-aem",
	"pulumi/pulumi-tls-self-signed-cert",
)

// legacyPublisherRuleException checks if the repository slug is an exception to the
// standard publisher naming rules. This allows certain repositories to maintain
// backward compatibility with the previous behavior of not requiring a publisher field
// in the schema.
//
// For existing providers, we allow the publisher field to be empty and derive it from
// the repository owner. New providers should not be added to this exception list and
// should explicitly specify their publisher in the schema.
func legacyPublisherRuleException(repoSlug repoSlug) bool {
	return legacyPublisherExceptions.Has(repoSlug.String())
}

// getLegacyPublisher returns the publisher name for repositories that are exceptions
// to the standard publisher naming rules. It converts the repository owner to title case
// to derive a publisher name when one is not explicitly specified in the schema.
// This maintains backward compatibility with previously established publisher names.
func getLegacyPublisher(repoSlug repoSlug) string {
	contract.Assertf(repoSlug.owner != "", "repoSlug.owner is non-empty by construction")
	return cases.Title(language.Und, cases.NoLower).String(repoSlug.owner)
}

// readRemoteFile fetches url. A 404 on a file that is not required returns
// (nil, nil) so the caller can skip it; see the repoOwner note on the status
// check below for the separate, pulumi-only tolerance of a missing required
// file.
func readRemoteFile(client HTTPDoer, url, repoOwner string, required bool) ([]byte, error) {
	req, err := http.NewRequest("GET", url, nil)
	if err != nil {
		return nil, errors.Wrapf(err, "creating request for %q", url)
	}

	// Mirror-hosted docs are occasionally re-rendered upstream; without this we can
	// fetch a stale (e.g. corrupted) edge object even after the origin is fixed.
	req.Header.Set("Cache-Control", "no-cache")
	req.Header.Set("Pragma", "no-cache")

	pkg.AddGitHubAuthHeaders(req)

	resp, err := client.Do(req)
	if err != nil {
		return nil, fmt.Errorf("downloading remote file from %s: %w", url, err)
	}

	defer resp.Body.Close()
	if resp.StatusCode < 200 || resp.StatusCode > 299 {
		// An optional page the provider simply doesn't publish is not an error,
		// whoever owns the repo. installation-configuration.md is the case that
		// matters: a package may keep its installation and configuration content
		// in _index.md instead, and most do.
		//
		// Some pulumi repos intentionally have no docs/ pages: their landing pages
		// live only in the registry and are edited there. Returning nil writes
		// nothing, so the committed pages stay in place. The list of these
		// packages, and why, is in docs/architecture.md ("Overview pages kept in
		// this repository").
		if (!required || repoOwner == "pulumi") && resp.StatusCode == 404 {
			return nil, nil
		}
		// For third-level providers, send an error if files could not be found.
		return nil, fmt.Errorf("finding remote file at %s: %s", url, resp.Status)
	}

	contents, err := io.ReadAll(resp.Body)
	if err != nil {
		return nil, errors.Wrap(err, "reading contents of remote file")
	}

	return contents, nil
}

func getPackageCategory(mainSpec *schema.PackageSpec) (pkg.PackageCategory, error) {
	var category pkg.PackageCategory
	var err error

	if c, ok := pkg.CategoryLookup[mainSpec.Name]; ok {
		slog.Debug("Using the category for this package from the lookup map")
		// TODO: This condition can be removed when all packages under the `pulumi` org
		// have a proper category tag in their schema.
		category = c
	}

	if category != "" {
		return category, nil
	}

	slog.Debug("Looking-up category from the keywords in the schema")
	category, err = getCategoryFromKeywords(mainSpec.Keywords)
	if err != nil {
		return "", errors.Wrap(err, "getting the category from keywords")
	}

	return category, nil
}

// getCategoryFromKeywords searches for a tag in the provided keywords slice
// with a prefix of category/. Returns the converted category type if such a tag
// is found. Otherwise, returns PackageCategoryCloud always as the default.
func getCategoryFromKeywords(keywords []string) (pkg.PackageCategory, error) {
	categoryTag := getTagWithPrefixFromKeywords(keywords, "category/")
	if categoryTag == nil {
		return defaultPackageCategory, nil
	}

	categoryName := strings.ReplaceAll(*categoryTag, "category/", "")
	category, ok := pkg.CategoryNameMap[categoryName]
	if !ok {
		return defaultPackageCategory, fmt.Errorf("invalid category tag %s", *categoryTag)
	}

	return category, nil
}

func isComponent(keywords []string) bool {
	return getTagFromKeywords(keywords, "kind/component") != nil
}

func isFeaturedPackage(pkgName string) bool {
	return slices.Contains(featuredPackages, pkgName)
}

func getTagWithPrefixFromKeywords(keywords []string, tagPrefix string) *string {
	for _, k := range keywords {
		if strings.HasPrefix(k, tagPrefix) {
			return &k
		}
	}

	slog.Debug("Tag prefix not found in the package's keywords", "prefix", tagPrefix)
	return nil
}

func getTagFromKeywords(keywords []string, tag string) *string {
	for _, k := range keywords {
		if k == tag {
			return &k
		}
	}

	slog.Debug("Tag not found in the package's keywords", "tag", tag)
	return nil
}

func getGitHubTags(client HTTPDoer, repoSlug string) ([]pkg.GitHubTag, error) {
	path := fmt.Sprintf("/repos/%s/tags", repoSlug)
	tagsResp, err := pkg.GetGitHubAPI(client, path)
	if err != nil {
		return nil, fmt.Errorf("getting tags info for %s: %w", repoSlug, err)
	}
	defer tagsResp.Body.Close()

	if tagsResp.StatusCode != 200 {
		respBody, err := io.ReadAll(tagsResp.Body)
		if err != nil {
			return nil, errors.Wrap(err, fmt.Sprintf("getting tags info for %s: %s", repoSlug, tagsResp.Status))
		}

		return nil, fmt.Errorf("getting tags info for %s: %s", repoSlug, string(respBody))
	}

	var tags []pkg.GitHubTag
	err = json.NewDecoder(tagsResp.Body).Decode(&tags)
	if err != nil {
		return nil, fmt.Errorf("constructing tags information for %s: %w", repoSlug, err)
	}

	return tags, nil
}

type repoSlug struct{ name, owner string }

func (s repoSlug) String() string { return s.owner + "/" + s.name }

func (s *repoSlug) Set(input string) error {
	if strings.Contains(input, "https") || strings.Contains(input, "github.com") {
		return fmt.Errorf("expected repoSlug to be in the format of `{owner}/{repo}`"+
			" but got %q", input)
	}

	githubSlugParts := strings.Split(input, "/")

	if len(githubSlugParts) != 2 {
		return fmt.Errorf("expected repoSlug to be in the format of `{owner}/{repo}`"+
			" but got %q", input)
	}

	owner := strings.TrimSpace(githubSlugParts[0])
	name := strings.TrimSpace(githubSlugParts[1])

	switch {
	case owner == "" && name == "":
		return fmt.Errorf("expected non-empty {owner} and non-empty {name} in {owner}/{name}, but got %q", input)
	case owner == "":
		return fmt.Errorf("expected non-empty {owner} in {owner}/%s, but got %q", name, input)
	case name == "":
		return fmt.Errorf("expected non-empty {name} in %s/{name}, but got %q", owner, input)
	}

	s.owner = owner
	s.name = name
	return nil
}

func (s repoSlug) Type() string { return "repo slug" }

func readRemoteSchemaFile(client HTTPDoer, schemaFileURL, repoOwner string) (*schema.PackageSpec, error) {
	schemaBytes, err := readRemoteFile(client, schemaFileURL, repoOwner, true)
	if err != nil {
		return nil, err
	}

	if schemaBytes == nil {
		return nil, fmt.Errorf("unable to get contents of schema file at %q", schemaFileURL)
	}

	// The source schema can be in YAML format. If that's the case
	// convert it to JSON first.
	if strings.HasSuffix(schemaFileURL, ".yaml") {
		schemaBytes, err = yaml.YAMLToJSON(schemaBytes)
		if err != nil {
			return nil, errors.Wrap(err, "reading YAML schema")
		}
	}

	spec := &schema.PackageSpec{}
	if err := json.Unmarshal(schemaBytes, spec); err != nil {
		return nil, errors.Wrap(err, "unmarshalling schema into a PackageSpec")
	}
	return spec, nil
}

func rawGitHubURL(repo repoSlug, ref, path string) string {
	return fmt.Sprintf("https://raw.githubusercontent.com/%s/%s/%s", repo, ref, path)
}

func resolveCommitSHA(client HTTPDoer, repo repoSlug, ref string) (string, error) {
	resp, err := pkg.GetGitHubAPIAccepting(client, fmt.Sprintf("/repos/%s/commits/%s", repo, ref),
		"application/vnd.github.sha")
	if err != nil {
		return "", fmt.Errorf("resolving %s of %s: %w", ref, repo, err)
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK {
		body, _ := io.ReadAll(resp.Body)
		return "", fmt.Errorf("resolving %s of %s: %s: %s", ref, repo, resp.Status, string(body))
	}

	body, err := io.ReadAll(resp.Body)
	if err != nil {
		return "", fmt.Errorf("reading commit of %s at %s: %w", repo, ref, err)
	}
	sha := strings.TrimSpace(string(body))
	if !commitSHAPattern.MatchString(sha) {
		return "", fmt.Errorf("unexpected commit SHA %q for %s at %s", sha, repo, ref)
	}
	return sha, nil
}

var commitSHAPattern = regexp.MustCompile(`^[0-9a-f]{40}$`)

func inferPublishDate(client HTTPDoer, repo repoSlug, version string) (time.Time, bool, error) {
	// try and get the version release data using the github releases API
	tags, err := getGitHubTags(client, repo.String())
	if err != nil {
		return time.Time{}, false, errors.Wrap(err, "github tags")
	}

	var commitDetails string
	for _, tag := range tags {
		if tag.Name == version {
			commitDetails = tag.Commit.URL
			break
		}
	}

	if commitDetails == "" {
		return time.Time{}, false, nil
	}

	var commit pkg.GitHubCommit
	req, err := http.NewRequest("GET", commitDetails, nil)
	if err != nil {
		return time.Time{}, false, errors.Wrapf(err, "creating request for %q", commitDetails)
	}

	pkg.AddGitHubAuthHeaders(req)
	commitResp, err := client.Do(req)
	if err != nil {
		return time.Time{}, false, fmt.Errorf("getting release info for %s: %w", repo, err)
	}

	defer commitResp.Body.Close()
	err = json.NewDecoder(commitResp.Body).Decode(&commit)
	if err != nil {
		return time.Time{}, false, fmt.Errorf("constructing commit information for %s: %w", repo, err)
	}

	return commit.Commit.Author.Date, true, nil
}

func computeEditURLFromGitHubUserContentURL(url string) string {
	parts := strings.Split(url, "/")
	if len(parts) < 6 {
		return ""
	}
	return "https://github.com/" + parts[3] + "/" + parts[4] + "/blob/" + strings.Join(parts[5:], "/")
}

// readDocsFile is a specialized version of [readRemoteFile] for docs files.
//
// Docs files are expected to be markdown and have a YAML frontmatter.
func readDocsFile(client HTTPDoer, url string) ([]byte, error) {
	content, err := readRemoteFile(client, url, "", true)
	if err != nil {
		return nil, err
	}

	content, err = filterFrontMatter(normalizeDocs(content), url)
	if err != nil {
		return nil, err
	}

	rest := bytes.TrimPrefix(content, []byte("---\n"))

	if strings.HasPrefix(url, "https://raw.githubusercontent.com/") {
		editURL := computeEditURLFromGitHubUserContentURL(url)
		if editURL == "" {
			return nil, fmt.Errorf("expected URL %s to be a valid GitHub user content URL", url)
		}
		rest = append([]byte(`edit_url: `+editURL+"\n"), rest...)
	}

	return append([]byte(`---
# WARNING: this file was fetched from `+url+`
# Do not edit by hand unless you're certain you know what you are doing!
`), rest...), nil
}

// skipDelistedPackage reports whether the package's existing metadata file marks
// it `deprecated: true`, and warns if so. A delisted package should never receive
// updates, so a new release of one is unexpected. It isn't worth failing the
// workflow over, but regenerating the metadata would drop the deprecation fields
// and relist the package, so the metadata and docs are left as they are.
func skipDelistedPackage(cmd *cobra.Command, metadataDir, name, version string) (bool, error) {
	path := filepath.Join(metadataDir, name+".yaml")
	b, err := os.ReadFile(path)
	if stderrors.Is(err, fs.ErrNotExist) {
		return false, nil
	} else if err != nil {
		return false, errors.Wrapf(err, "reading existing metadata file %s", path)
	}

	var existing struct {
		Deprecated bool `json:"deprecated"`
	}
	if err := yaml.Unmarshal(b, &existing); err != nil {
		return false, errors.Wrapf(err, "parsing existing metadata file %s", path)
	}
	if !existing.Deprecated {
		return false, nil
	}

	msg := fmt.Sprintf("%s is delisted (deprecated: true in %s), so %s was not published. "+
		"Delisted packages should not receive updates.", name, path, version)
	slog.Warn(msg)
	if os.Getenv("GITHUB_ACTIONS") == "true" {
		fmt.Fprintf(cmd.OutOrStdout(), "::warning title=Delisted package::%s\n", msg)
	}
	return true, nil
}

func emitPackageMetadata(pm pkg.PackageMeta, metadataDir string) error {
	packageMetaBytes, err := yaml.Marshal(pm)
	if err != nil {
		return errors.Wrap(err, "generating package metadata")
	}

	if err := pkg.EmitFile(metadataDir, pm.Name+".yaml", append([]byte(
		`# WARNING: this file was generated by resourcedocsgen
# Do not edit by hand unless you're certain you know what you are doing!
`), packageMetaBytes...)); err != nil {
		return errors.Wrap(err, "writing metadata file")
	}
	return nil
}

func getPackageStatus(version string) pkg.PackageStatus {
	if strings.HasPrefix(version, "v0.") || strings.HasPrefix(version, "0.") {
		return pkg.PackageStatusPublicPreview
	}
	return pkg.PackageStatusGA
}
