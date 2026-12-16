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
	"fmt"
	"os"

	"github.com/spf13/cobra"

	"github.com/pulumi/registry/tools/resourcedocsgen/pkg/contentcheck"
)

// CheckDocsCmd reports HTML, link schemes and shortcodes in package docs pages
// that the registry doesn't allow. It only reports: it changes no file, and it
// exits 0 unless --strict is set and something was found.
func CheckDocsCmd() *cobra.Command {
	var strict, githubAnnotations bool
	cmd := &cobra.Command{
		Use:   "check-docs file...",
		Short: "Report HTML, link schemes and shortcodes in docs pages that the registry doesn't allow",
		Long: "Read each Markdown docs page and report raw HTML tags and attributes, URL schemes, " +
			"heading attributes and Hugo shortcodes outside the registry's allowlist. " +
			"Reports only; exits non-zero only with --strict when something was found.",
		Args: cobra.MinimumNArgs(1),
		RunE: func(cmd *cobra.Command, args []string) error {
			total, files := 0, 0
			for _, path := range args {
				b, err := os.ReadFile(path)
				if err != nil {
					return err
				}
				findings := contentcheck.Check(b)
				if len(findings) > 0 {
					files++
				}
				for _, f := range findings {
					total++
					if githubAnnotations {
						fmt.Fprintf(cmd.OutOrStdout(), "::warning file=%s,line=%d::%s: %s\n", path, f.Line, f.Kind, f.Detail)
					} else {
						fmt.Fprintf(cmd.OutOrStdout(), "%s:%d: %s: %s\n", path, f.Line, f.Kind, f.Detail)
					}
				}
			}
			fmt.Fprintf(cmd.ErrOrStderr(), "check-docs: %d finding(s) in %d of %d file(s)\n", total, files, len(args))
			if strict && total > 0 {
				return fmt.Errorf("%d finding(s)", total)
			}
			return nil
		},
	}
	cmd.Flags().BoolVar(&strict, "strict", false, "Exit non-zero when anything is found")
	cmd.Flags().BoolVar(&githubAnnotations, "github-annotations", false, "Print findings as GitHub Actions warnings")
	return cmd
}
