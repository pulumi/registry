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

package cmd

import (
	"bytes"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"net/url"
	"os"
	"path/filepath"
	"runtime"
	"sort"
	"strings"
	"sync"

	"github.com/spf13/cobra"
	"gopkg.in/yaml.v3"

	"github.com/pulumi/registry/tools/resourcedocsgen/pkg/pagehtml"
)

// boundaryEnv is the variable the content partial reads the boundary from
// too. Its name keeps it out of Hugo's configuration, which page content can
// read.
const boundaryEnv = "PACKAGE_CONTENT_BOUNDARY"

const (
	enforceCommunity = "community"
	enforceAll       = "all"
	enforceNone      = "none"
)

// maxFindingLines caps how many distinct findings are printed per package.
const maxFindingLines = 8

// CleanSiteCmd limits the content of rendered package pages to allowlisted
// HTML. It runs on Hugo's output, so it sees exactly what a browser will,
// whichever source the content came from.
func CleanSiteCmd() *cobra.Command {
	var siteDir, metadataDir, boundary, enforce string
	cmd := &cobra.Command{
		Use:   "clean-site",
		Short: "Limit rendered package pages to allowlisted HTML",
		Long: "Walk the package pages Hugo rendered and, in the content region the registry layouts mark, " +
			"keep only the HTML elements, attributes and link targets on the allowlist in pkg/pagehtml. " +
			"Anything else is written as text or removed. With --enforce community, pages of packages " +
			"Pulumi doesn't publish are rewritten and the others are only reported. " +
			"The site must have been built with " + boundaryEnv + " set to the same value as --boundary.",
		Args: cobra.NoArgs,
		RunE: func(cmd *cobra.Command, _ []string) error {
			if boundary == "" {
				boundary = os.Getenv(boundaryEnv)
			}
			if err := pagehtml.CheckBoundary(boundary); err != nil {
				return fmt.Errorf("%w (pass --boundary or set %s)", err, boundaryEnv)
			}
			switch enforce {
			case enforceCommunity, enforceAll, enforceNone:
			default:
				return fmt.Errorf("--enforce must be %s, %s or %s",
					enforceCommunity, enforceAll, enforceNone)
			}
			firstParty, err := pulumiPublishedPackages(metadataDir)
			if err != nil {
				return err
			}
			report, err := cleanSite(siteDir, boundary, func(pkg string) bool {
				return enforce == enforceAll || (enforce == enforceCommunity && !firstParty[pkg])
			})
			if err != nil {
				return err
			}
			report.print(cmd.OutOrStdout())
			if report.regions == 0 {
				return fmt.Errorf("no page under %s has a content region for this boundary: "+
					"was the site built with %s set?", siteDir, boundaryEnv)
			}
			return nil
		},
	}
	cmd.Flags().StringVar(&siteDir, "siteDir", "public/registry/packages",
		"The directory of rendered package pages, one subdirectory per package")
	cmd.Flags().StringVar(&metadataDir, "metadataDir", "themes/default/data/registry/packages",
		"The directory of package metadata YAML files, read to tell which packages Pulumi publishes")
	cmd.Flags().StringVar(&boundary, "boundary", "",
		"The boundary the site was built with. Defaults to $"+boundaryEnv)
	cmd.Flags().StringVar(&enforce, "enforce", enforceCommunity,
		"Which packages' pages to rewrite: community, all or none. The rest are only reported")
	return cmd
}

// pulumiPublishedPackages returns the names of the packages whose metadata
// names Pulumi as publisher and a repository in the pulumi GitHub organization.
func pulumiPublishedPackages(metadataDir string) (map[string]bool, error) {
	files, err := filepath.Glob(filepath.Join(metadataDir, "*.yaml"))
	if err != nil {
		return nil, err
	}
	if len(files) == 0 {
		return nil, fmt.Errorf("no package metadata found in %s", metadataDir)
	}
	published := map[string]bool{}
	for _, file := range files {
		data, err := os.ReadFile(file)
		if err != nil {
			return nil, err
		}
		var meta struct {
			Publisher string `yaml:"publisher"`
			RepoURL   string `yaml:"repo_url"`
		}
		if err := yaml.Unmarshal(data, &meta); err != nil {
			return nil, fmt.Errorf("reading %s: %w", file, err)
		}
		if strings.EqualFold(meta.Publisher, "Pulumi") && inPulumiOrg(meta.RepoURL) {
			published[strings.TrimSuffix(filepath.Base(file), ".yaml")] = true
		}
	}
	return published, nil
}

func inPulumiOrg(repoURL string) bool {
	u, err := url.Parse(repoURL)
	if err != nil || u.Scheme != "https" || !strings.EqualFold(u.Host, "github.com") {
		return false
	}
	return strings.HasPrefix(strings.ToLower(u.Path), "/pulumi/")
}

type packageReport struct {
	enforced bool
	pages    int
	findings map[pagehtml.Finding]int
}

type siteReport struct {
	pages, regions, rewritten int
	unterminated              []string
	packages                  map[string]*packageReport
}

func (r *siteReport) print(w io.Writer) {
	fmt.Fprintf(w, "Checked %d pages with %d content regions; rewrote %d.\n", r.pages, r.regions, r.rewritten)
	for _, page := range r.unterminated {
		fmt.Fprintf(w, "No end marker, so checked to the end of the page: %q\n", page)
	}
	names := make([]string, 0, len(r.packages))
	for name := range r.packages {
		names = append(names, name)
	}
	sort.Strings(names)
	for _, name := range names {
		p := r.packages[name]
		action := "reported only"
		if p.enforced {
			action = "rewritten"
		}
		var all []pagehtml.Finding
		for f, n := range p.findings {
			for range n {
				all = append(all, f)
			}
		}
		lines := pagehtml.Summarize(all)
		fmt.Fprintf(w, "%q: %d changes on %d pages (%s)\n", name, len(all), p.pages, action)
		for i, line := range lines {
			if i == maxFindingLines {
				fmt.Fprintf(w, "    and %d more kinds\n", len(lines)-i)
				break
			}
			fmt.Fprintf(w, "    %s\n", line)
		}
	}
}

// cleanSite checks every .html file under siteDir. enforced says, by package
// name, whether a changed page is written back.
func cleanSite(siteDir, boundary string, enforced func(pkg string) bool) (*siteReport, error) {
	report := &siteReport{packages: map[string]*packageReport{}}
	var (
		mu       sync.Mutex
		wg       sync.WaitGroup
		firstErr error
		paths    = make(chan string, 256)
	)
	fail := func(err error) {
		mu.Lock()
		defer mu.Unlock()
		if firstErr == nil {
			firstErr = err
		}
	}

	for range runtime.NumCPU() {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for path := range paths {
				rel, err := filepath.Rel(siteDir, path)
				if err != nil {
					fail(err)
					continue
				}
				pkg := packageOfPage(rel)
				enforce := enforced(pkg)

				page, err := os.ReadFile(path)
				if err != nil {
					fail(err)
					continue
				}
				cleaned, result, err := pagehtml.CleanPage(page, boundary)
				if err != nil {
					fail(fmt.Errorf("%s: %w", path, err))
					continue
				}
				rewrite := enforce && !bytes.Equal(cleaned, page)
				if rewrite {
					if err := replaceFile(path, cleaned); err != nil {
						fail(err)
						continue
					}
				}

				mu.Lock()
				report.pages++
				report.regions += result.Regions
				if rewrite {
					report.rewritten++
				}
				if result.Unterminated {
					report.unterminated = append(report.unterminated, rel)
				}
				if len(result.Findings) > 0 {
					p := report.packages[pkg]
					if p == nil {
						p = &packageReport{enforced: enforce, findings: map[pagehtml.Finding]int{}}
						report.packages[pkg] = p
					}
					p.pages++
					for _, f := range result.Findings {
						p.findings[f]++
					}
				}
				mu.Unlock()
			}
		}()
	}

	walkErr := filepath.WalkDir(siteDir, func(path string, d fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if d.Type().IsRegular() && strings.HasSuffix(path, ".html") {
			paths <- path
		}
		return nil
	})
	close(paths)
	wg.Wait()

	sort.Strings(report.unterminated)
	return report, errors.Join(walkErr, firstErr)
}

// packageOfPage returns the package a page belongs to: the first directory of
// its path under the site directory, without a version suffix ("aws@6.0.0").
func packageOfPage(rel string) string {
	first, _, _ := strings.Cut(filepath.ToSlash(rel), "/")
	name, _, _ := strings.Cut(first, "@")
	return name
}

func replaceFile(path string, content []byte) error {
	tmp, err := os.CreateTemp(filepath.Dir(path), ".clean-*")
	if err != nil {
		return err
	}
	defer os.Remove(tmp.Name())
	if _, err := tmp.Write(content); err != nil {
		tmp.Close()
		return err
	}
	if err := tmp.Close(); err != nil {
		return err
	}
	if err := os.Chmod(tmp.Name(), 0o644); err != nil {
		return err
	}
	return os.Rename(tmp.Name(), path)
}
