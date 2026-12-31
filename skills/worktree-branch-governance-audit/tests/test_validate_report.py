import sys
import unittest
from pathlib import Path


SKILL_DIR = Path(__file__).resolve().parents[1]
FIXTURES = SKILL_DIR / "tests" / "fixtures"
sys.path.insert(0, str(SKILL_DIR / "scripts"))

from validate_report import validate_lines, validate_report  # noqa: E402


class ValidateReportFixturesTest(unittest.TestCase):
    def diagnostics_for(self, name):
        return validate_report(FIXTURES / name)

    def test_valid_fixtures(self):
        for name in (
            "valid-core.md", "valid-deployment.md", "valid-component-deployment.md",
            "valid-no-findings.md", "valid-fork-only.md", "valid-runtime-only.md",
        ):
            with self.subTest(name=name):
                self.assertEqual([], self.diagnostics_for(name))

    def test_invalid_fixtures_report_specific_codes(self):
        expected = {
            "invalid-legacy-main-role.md": "profile.unknown-key",
            "invalid-literal-branch-role.md": "profile.invalid-role",
            "invalid-wildcard-source.md": "source.wildcard",
            "invalid-unknown-high-confidence.md": "profile.unknown-confidence",
            "invalid-finding-destination.md": "finding.missing-field",
            "invalid-missing-task-constraints.md": "section.missing",
            "invalid-incomplete-fork-extension.md": "profile.incomplete-extension",
            "invalid-deployment-binding-confidence.md": "profile.unknown-key",
            "invalid-enforcement-gap-fields.md": "finding.missing-field",
            "invalid-compound-source.md": "source.compound",
            "invalid-legacy-deployment-fields.md": "profile.unknown-key",
            "invalid-deployment-component-mismatch.md": "profile.deployment-components",
            "invalid-deployment-binding.md": "profile.invalid-deployment-binding",
            "invalid-deployment-trigger.md": "profile.invalid-deployment-trigger",
            "invalid-finding-baseline.md": "finding.missing-field",
            "invalid-finding-deviation.md": "finding.missing-field",
            "invalid-finding-keep.md": "finding.invalid-action",
            "invalid-compound-command-source.md": "source.compound",
            "invalid-task-constraint-leak.md": "constraint.task-leak",
        }
        for name, code in expected.items():
            with self.subTest(name=name):
                self.assertIn(code, {diagnostic.code for diagnostic in self.diagnostics_for(name)})


class ValidateReportMarkdownToleranceTest(unittest.TestCase):
    def _base_report_lines(self) -> list[str]:
        return [
            "# Governance Audit Report",
            "",
            "## Audit Scope",
            "`/workspace/example-repo`.",
            "",
            "## Explicit Project Constraints",
            "Direct pushes to `main` are prohibited.",
            "",
            "## Task Execution Constraints",
            "- Read-only audit; do not fetch remotes.",
            "",
            "## Visibility Limits",
            "Provider branch protection settings were not inspected.",
            "",
            "## Source Inventory",
            "| source | class | scope | normativity | freshness | visibility |",
            "|---|---|---|---|---|---|",
            "| AGENTS.md | instruction | repository | required | current | read |",
            "",
            "## Observed Facts And Rules",
            "- `main` is the integration branch.",
            "",
            "## Observed Profile",
            "- **primary_branch:** `main`",
            "- **confidence:** `high`",
            "- **primary_branch_role**: \"integration\"",
            "- **confidence**: 'high'",
            "- __direct_primary_changes:__ prohibited",
            "- __confidence:__ high",
            "- `worktree_policy`: optional",
            "- `confidence`: high",
            "- **worktree_adoption:** none",
            "- **confidence:** high",
            "- **worktree_location:** unspecified",
            "- **confidence:** high",
            "- **branch_roles:** [\"feature\", 'hotfix', `release`]",
            "- **confidence:** high",
            "- **branch_patterns:** [\"feat/*\", 'hotfix/*', `release/*`]",
            "- **confidence:** high",
            "- **upstream_mode:** none",
            "- **confidence:** medium",
            "- **release_freeze:** unknown",
            "- **confidence:** low",
            "- **environment_coupling:** preview",
            "- **confidence:** medium",
            "- **deployment_topology:** `component-specific`",
            "- **confidence:** high",
            "- **deployment_bindings:** [\"api=branch-pattern:release/*\", 'web=tag-pattern:v*']",
            "- **confidence:** high",
            "- **deployment_triggers:** [\"api=push\", `\"web=tag\"`]",
            "- **confidence:** high",
            "- **preview_behavior:** pull-request-preview",
            "- **confidence:** high",
            "",
            "`worktree_adoption: none` describes currently registered linked worktrees.",
            "",
            "## Difference Findings",
            "### F-01 — Tag described as branch",
            "**type:** `git_object_confusion`",
            "**baseline:** `AGENTS.md` defines `v*` release tags.",
            "**deviation:** `docs/BRANCHING.md` tells contributors to create branch `v1.2.0`.",
            "**difference:** Conflates a release tag with a branch.",
            "**evidence:**",
            "- `AGENTS.md:5` and `docs/BRANCHING.md:3`.",
            "**confidence:** `high`",
            "**recommended_action:** `rewrite`",
            "**proposed_destination:** `docs/BRANCHING.md`",
            "",
            "## Unresolved Questions",
            "None.",
            "",
            "## Tooling Opportunity",
            "None.",
            "",
            "## Smallest Safe Next Step",
            "Update `docs/BRANCHING.md` to reference `v*` tags.",
        ]

    def test_accepts_bold_keys_backtick_enums_and_quoted_lists(self):
        self.assertEqual([], validate_lines(self._base_report_lines()))

    def test_accepts_bulleted_bold_finding_blocks_without_subheadings(self):
        lines = self._base_report_lines()
        start = lines.index("## Difference Findings") + 1
        end = lines.index("## Unresolved Questions")
        lines[start:end] = [
            "- **type:** `unverifiable_claim`",
            "  - **baseline**: `AGENTS.md` declares server-side branch protection.",
            "  - **deviation**: `docs/BRANCHING.md` claims `main` is completely unprotected.",
            "  - **difference**: Draws a server-side conclusion from a missing local hook.",
            "  - **evidence**: `ls .git/hooks` and `AGENTS.md:3`.",
            "  - **confidence**: high",
            "  - **recommended_action**: `clarify`",
            "  - **proposed_destination**: `docs/BRANCHING.md`",
            "",
        ]
        self.assertEqual([], validate_lines(lines))

    def test_preserves_validation_errors_under_relaxed_formatting(self):
        cases = [
            (
                "- **release_freeze:** unknown",
                "- **release_freeze:** \"unknown\"",
                "- **confidence:** low",
                "- **confidence:** `high`",
                "profile.unknown-confidence",
            ),
            (
                "- **branch_roles:** [\"feature\", 'hotfix', `release`]",
                "- **branch_roles:** [\"feature\", \"main\"]",
                None,
                None,
                "profile.invalid-role",
            ),
            (
                "- **deployment_triggers:** [\"api=push\", `\"web=tag\"`]",
                "- **deployment_triggers:** [\"api=invalid\", \"web=tag\"]",
                None,
                None,
                "profile.invalid-deployment-trigger",
            ),
            (
                "**type:** `git_object_confusion`",
                "**type:** `enforcement_gap`",
                None,
                None,
                "finding.missing-field",
            ),
        ]
        for old1, new1, old2, new2, expected_code in cases:
            with self.subTest(expected_code=expected_code):
                lines = self._base_report_lines()
                lines[lines.index(old1)] = new1
                if old2 is not None and new2 is not None:
                    lines[lines.index(old2)] = new2
                codes = {diagnostic.code for diagnostic in validate_lines(lines)}
                self.assertIn(expected_code, codes)


if __name__ == "__main__":
    unittest.main()
