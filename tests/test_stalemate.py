"""Tests for Stalemate. Run with: python3 -m unittest discover -s tests"""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import textwrap
import unittest
from contextlib import redirect_stdout

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
import stalemate  # noqa: E402

WORK = os.path.join(ROOT, "tests", ".work")


def make_repo(name, files, commit=True):
    path = os.path.join(WORK, name)
    shutil.rmtree(path, ignore_errors=True)
    os.makedirs(path)
    for rel, text in files.items():
        # $[[ x ]] stands for a Checks binding, which is written with braces.
        text = re.sub(r"\$\[\[(.*?)\]\]", lambda m: "$" + "{" * 2 + m.group(1) + "}" * 2, text)
        full = os.path.join(path, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as fh:
            fh.write(textwrap.dedent(text).lstrip("\n"))
    subprocess.run(["git", "init", "-q", path], check=True)
    subprocess.run(["git", "-C", path, "add", "-A"], check=True)
    if commit:
        subprocess.run(["git", "-C", path, "-c", "user.name=t", "-c", "user.email=t@example.com",
                        "commit", "-qm", "init"], check=True)
    return path


def lint(files, name=None, prove=False, commit=True):
    path = make_repo(name or "case", files, commit=commit)
    linter = stalemate.Linter(path)
    linter.run(prove=prove)
    return [(f.rule, f.line) for f in linter.findings if not f.ignored and not f.disproved], linter


def rules(files):
    return sorted({r for r, _ in lint(files)[0]})


CI = ".chainguard/ci.yaml"


class PipeRules(unittest.TestCase):
    def test_tee_hides_failure(self):
        found, _ = lint({CI: """
            version: 1
            environment:
              packages: [go]
            checks:
              test:
                script: |
                  echo start
                  go test ./... 2>&1 | tee test.log
            """})
        self.assertEqual(found, [("SM101", 8)])

    def test_pipefail_set(self):
        self.assertEqual(rules({CI: """
            version: 1
            environment: {}
            checks:
              test:
                shell: bash
                script: |
                  set -euo pipefail
                  go test ./... | tee test.log
            """}), [])

    def test_pipefail_in_cmd(self):
        self.assertEqual(rules({CI: """
            version: 1
            environment: {}
            checks:
              test:
                cmd: [bash, -eo, pipefail, -c, "npm test | tail -n 50"]
            """}), [])

    def test_pipestatus_used(self):
        self.assertEqual(rules({CI: """
            version: 1
            environment: {}
            checks:
              test:
                shell: bash
                script: |
                  npm test | tee log
                  exit "${PIPESTATUS[0]}"
            """}), [])

    def test_data_pipes_are_fine(self):
        self.assertEqual(rules({CI: """
            version: 1
            environment: {}
            checks:
              lint:
                script: |
                  git diff --name-only "$CHAINGUARD_BASE_REVISION" HEAD | grep '\\.py$' | xargs -r ruff check
                  git ls-files | wc -l
            """}), [])

    def test_or_true(self):
        found, _ = lint({CI: """
            version: 1
            environment: {}
            checks:
              lint:
                script: ruff check . || true
            """})
        self.assertEqual(found, [("SM102", 5)])

    def test_or_exit_one_is_fine(self):
        self.assertEqual(rules({CI: """
            version: 1
            environment: {}
            checks:
              lint:
                script: |
                  ruff check . || { echo "fix the lint errors"; exit 1; }
                  pytest || exit 1
            """}), [])

    def test_collect_then_decide(self):
        self.assertEqual(rules({CI: """
            version: 1
            environment: {}
            checks:
              scan:
                shell: bash
                script: |
                  semgrep scan --json --output /var/tmp/semgrep.json . || true
                  n=$(jq '.results | length' /var/tmp/semgrep.json)
                  [ "$n" -eq 0 ]
              lint:
                script: |
                  ruff check . > /var/tmp/ruff.txt || true
                  test ! -s /var/tmp/ruff.txt
            """}), [])

    def test_or_true_then_other_tool(self):
        self.assertEqual(rules({CI: """
            version: 1
            environment: {}
            checks:
              test:
                script: |
                  pytest || true
                  ruff check .
            """}), ["SM102"])

    def test_advisory_or_true_is_warning(self):
        _, linter = lint({CI: """
            version: 1
            environment: {}
            checks:
              lint:
                advisory: true
                script: ruff check . || true
            """})
        self.assertEqual([(f.rule, f.level) for f in linter.findings], [("SM102", "warning")])

    def test_sh_c_without_e(self):
        found, _ = lint({CI: """
            version: 1
            environment: {}
            checks:
              lint:
                cmd: [sh, -c, "go vet ./...; go test ./..."]
            """})
        self.assertEqual(found, [("SM103", 5)])

    def test_sh_ec_is_fine(self):
        self.assertEqual(rules({CI: """
            version: 1
            environment: {}
            checks:
              lint:
                cmd: [sh, -ec, "go vet ./...; go test ./..."]
              chained:
                cmd: [sh, -c, "go vet ./... && go test ./..."]
            """}), [])

    def test_set_plus_e(self):
        self.assertEqual(rules({CI: """
            version: 1
            environment: {}
            checks:
              test:
                script: |
                  set +e
                  pytest
                  echo done
            """}), ["SM103"])

    def test_set_plus_e_with_status(self):
        self.assertEqual(rules({CI: """
            version: 1
            environment: {}
            checks:
              test:
                script: |
                  set +e
                  pytest
                  status=$?
                  echo done
                  exit "$status"
            """}), [])

    def test_substitution(self):
        self.assertEqual(rules({CI: """
            version: 1
            environment: {}
            checks:
              build:
                script: |
                  export OUT=$(make build)
                  echo "$(go test ./...)"
                  V=$(make version)
            """}), ["SM104"])

    def test_heredoc_is_skipped(self):
        self.assertEqual(rules({CI: """
            version: 1
            environment: {}
            checks:
              hello:
                script: |
                  cat > /tmp/x.sh <<'EOF'
                  go test ./... | tee log || true
                  EOF
                  sh /tmp/x.sh
            """}), [])

    def test_python_script_is_skipped(self):
        self.assertEqual(rules({CI: """
            version: 1
            environment:
              packages: [python-3.13]
            checks:
              py:
                shell: python-3.13
                script: |
                  import subprocess
                  print("go test | tee || true")
            """}), [])

    def test_cmd_list_variable(self):
        found, _ = lint({CI: """
            version: 1
            environment: {}
            checks:
              build:
                cmd: [go, build, -ldflags, "-X main.v=$VERSION", ./...]
            """})
        self.assertEqual(found, [("SM105", 5)])

    def test_background_server(self):
        self.assertEqual(rules({CI: """
            version: 1
            environment: {}
            checks:
              e2e:
                script: |
                  ./server &
                  ./good > server.log 2>&1 &
                  ./also-good &> other.log &
                  sleep 2 &
                  npm run e2e
            """}), ["SM501"])

    def test_curl_pipe_shell(self):
        self.assertEqual(rules({CI: """
            version: 1
            environment: {}
            checks:
              tools:
                script: curl -fsSL https://example.com/install.sh | sh
                network:
                  egress: [example.com]
            """}), ["SM404"])


class WhenRules(unittest.TestCase):
    FILES = {"src/app.py": "x\n", "docs/index.md": "x\n"}

    def test_leading_slash_and_dot(self):
        files = dict(self.FILES)
        files[CI] = """
            version: 1
            environment: {}
            checks:
              test:
                cmd: pytest
                when:
                  changed: ["./src/**", "/docs/**"]
            """
        self.assertEqual(rules(files), ["SM201", "SM202"])

    def test_no_file_matches_one(self):
        files = dict(self.FILES)
        files[CI] = """
            version: 1
            environment: {}
            checks:
              test:
                cmd: pytest
                when:
                  changed: ["src/**", "lib/**"]
            """
        self.assertEqual(lint(files)[0], [("SM203", 7)])

    def test_no_file_matches_any(self):
        files = dict(self.FILES)
        files[CI] = """
            version: 1
            environment: {}
            checks:
              test:
                cmd: pytest
                when:
                  changed: ["source/**"]
            """
        self.assertEqual(rules(files), ["SM202"])

    def test_portable_patterns_stay_quiet(self):
        files = dict(self.FILES)
        files[CI] = """
            version: 1
            environment: {}
            checks:
              go:
                cmd: go vet ./...
                when:
                  changed: ["**/*.go", "go.mod"]
              sql:
                cmd: ls
                when:
                  changed: ["**/*.sql", "*.sql"]
            """
        self.assertEqual(rules(files), [])

    def test_good_patterns(self):
        files = dict(self.FILES)
        files[CI] = """
            version: 1
            environment: {}
            checks:
              test:
                cmd: pytest
                when:
                  changed: ["src/**", "**/*.md", "src/*.py", "docs/index.md"]
              e2e:
                cmd: pytest
                when:
                  expr: 'changed(["src/**"]) || "docs" in context.github.pull_request.labels'
                advisory: true
            """
        self.assertEqual(rules(files), [])

    def test_glob_semantics(self):
        rx = stalemate.compile_changed
        self.assertTrue(rx("docs/**").match("docs/a/b.md"))
        self.assertTrue(rx("**/*.go").match("main.go"))
        self.assertTrue(rx("**/*.go").match("a/b/main.go"))
        self.assertFalse(rx("*.go").match("a/main.go"))
        self.assertFalse(rx("**.go").match("a/main.go"))
        self.assertTrue(rx("cmd/*/main.go").match("cmd/x/main.go"))
        self.assertIsNone(rx("/docs/**"))
        self.assertIsNone(rx("./docs/**"))

    def test_author_controlled_skip(self):
        _, linter = lint({CI: """
            version: 1
            environment: {}
            checks:
              secrets:
                cmd: gitleaks detect
                when:
                  expr: '!context.github.pull_request.title.contains("[skip]")'
              e2e:
                cmd: make e2e
                when:
                  expr: '!context.github.pull_request.draft'
            """})
        self.assertEqual([(f.rule, f.level) for f in linter.findings], [("SM301", "error")])


class WorkdirRules(unittest.TestCase):
    def test_missing_workdir(self):
        found, linter = lint({"api/main.go": "package main\n", CI: """
            version: 1
            environment: {}
            checks:
              test:
                cmd: go test ./...
                workdir: apii
              ok:
                cmd: go test ./...
                workdir: ./api/
              steps:
                steps:
                  - name: build
                    script: mkdir -p out && touch out/x
                  - name: use
                    workdir: out
                    cmd: ls
            """})
        self.assertEqual(found, [("SM204", 6)])
        self.assertIn("`api`", linter.findings[0].fix)


class NetworkRules(unittest.TestCase):
    def test_any_host(self):
        self.assertEqual(rules({CI: """
            version: 1
            environment: {}
            checks:
              test:
                cmd: npm test
                network:
                  egress: ["*", registry.npmjs.org]
            """}), ["SM401"])

    def test_shared_wildcard(self):
        self.assertEqual(rules({CI: """
            version: 1
            environment: {}
            checks:
              test:
                cmd: npm test
                network:
                  egress: [registry.npmjs.org, "*.githubusercontent.com", "*.npmjs.org"]
            """}), ["SM402"])

    def test_git_input(self):
        self.assertEqual(rules({CI: """
            version: 1
            environment: {}
            checks:
              a:
                cmd: ls fixtures
                inputs:
                  - path: fixtures
                    git:
                      repo: https://github.com/acme/fixtures
                      ref: main
              b:
                cmd: ls fixtures
                inputs:
                  - path: fixtures
                    git:
                      repo: https://github.com/acme/fixtures
                      ref: 0123456789abcdef0123456789abcdef01234567
            """}), ["SM403"])


class InjectionRules(unittest.TestCase):
    def test_eval_title(self):
        found, _ = lint({CI: """
            version: 1
            environment: {}
            checks:
              greet:
                vars:
                  TITLE: "$[[ context.github.pull_request.title ]]"
                script: |
                  eval "echo $TITLE"
            """})
        self.assertEqual(found, [("SM302", 8)])

    def test_quoted_title_is_fine(self):
        self.assertEqual(rules({CI: """
            version: 1
            environment: {}
            checks:
              greet:
                vars:
                  TITLE: "$[[ context.github.pull_request.title ]]"
                  NUM: "$[[ context.github.pull_request.number ]]"
                script: |
                  printf '%s\\n' "$TITLE"
                  echo $NUM
            """}), [])


IDENT = ".chainguard/ci/identities.yaml"


class IdentityRules(unittest.TestCase):
    CHECK = {".chainguard/ci/deploy.yaml": """
        version: 1
        environment: {}
        checks:
          plan:
            cmd: aws sts get-caller-identity
            identity: staging-read
        """}

    def test_no_trust(self):
        files = dict(self.CHECK)
        files[IDENT] = """
            version: 1
            identities:
              staging-read:
                checks: [deploy.checks.plan]
                audiences: [sts.amazonaws.com]
                aws:
                  role_arn: arn:aws:iam::123456789012:role/read
                  region: us-east-1
                  audience: sts.amazonaws.com
                allow:
                  - run: presubmit
                    target_ref: refs/heads/main
            """
        self.assertEqual(lint(files)[0], [("SM303", 3)])

    def test_trust_with_ring(self):
        files = dict(self.CHECK)
        files[IDENT] = """
            version: 1
            trust:
              groups:
                maintainers:
                  github:
                    user: {octocat: 583231}
              subrings:
                trusted:
                  authors: [maintainers]
              github_token: 1.trusted
            identities:
              staging-read:
                ring: 1.trusted
                checks: [deploy.checks.plan]
                audiences: [sts.amazonaws.com]
                aws:
                  role_arn: arn:aws:iam::123456789012:role/read
                  region: us-east-1
                  audience: sts.amazonaws.com
                allow:
                  - run: presubmit
                    target_ref: refs/heads/main
            """
        self.assertEqual(rules(files), [])

    def test_unpinned_login_wildcard_and_deploy(self):
        files = dict(self.CHECK)
        files[IDENT] = """
            version: 1
            trust:
              groups:
                maintainers:
                  github:
                    user: [octocat]
              subrings:
                trusted:
                  authors: [maintainers]
              github_token: 1.trusted
            identities:
              prod-deploy:
                ring: 1.trusted
                checks: ["*.checks.*"]
                audiences: [sts.amazonaws.com]
                aws:
                  role_arn: arn:aws:iam::123456789012:role/deploy
                  region: us-east-1
                  audience: sts.amazonaws.com
                allow:
                  - run: presubmit
                    target_ref: refs/heads/main
            """
        self.assertEqual(rules(files), ["SM304", "SM305", "SM306"])

    def test_postsubmit_only(self):
        files = dict(self.CHECK)
        files[IDENT] = """
            version: 1
            identities:
              prod-deploy:
                checks: [deploy.checks.plan]
                audiences: [sts.amazonaws.com]
                aws:
                  role_arn: arn:aws:iam::123456789012:role/deploy
                  region: us-east-1
                  audience: sts.amazonaws.com
                allow:
                  - run: postsubmit
                    ref: refs/heads/main
            """
        self.assertEqual(rules(files), [])


def results(linter):
    return [(r["check"], r["tool"], r["result"]) for r in linter.prover.results]


class Sabotage(unittest.TestCase):
    def test_tee_is_proven(self):
        found, linter = lint({CI: """
            version: 1
            environment: {}
            checks:
              test:
                script: go test ./... 2>&1 | tee test.log
            """}, prove=True)
        self.assertEqual(found, [("SM101", 5)])
        self.assertTrue(linter.findings[0].proven)
        self.assertEqual(results(linter), [("ci/test", "go test", "lost")])

    def test_good_check_is_caught(self):
        found, linter = lint({CI: """
            version: 1
            environment: {}
            checks:
              test:
                steps:
                  - name: install
                    cmd: npm ci
                  - name: test
                    cmd: npm test
              lint:
                shell: bash
                script: |
                  set -eo pipefail
                  ruff check . | tee lint.log
            """}, prove=True)
        self.assertEqual(found, [])
        self.assertEqual(sorted(results(linter)), [
            ("ci/lint", "ruff", "caught"), ("ci/test", "npm ci", "caught"), ("ci/test", "npm test", "caught")])

    def test_hidden_in_script_file(self):
        found, linter = lint({
            "ci/test.sh": "#!/bin/sh\necho testing\ngo test ./... | tee out.log\n",
            CI: """
            version: 1
            environment: {}
            checks:
              test:
                cmd: [sh, ci/test.sh]
            """}, prove=True)
        self.assertEqual([(f.rule, f.file, f.line, f.proven) for f in linter.findings],
                         [("SM101", "ci/test.sh", 3, True)])
        self.assertIn(("ci/test", "go test", "lost"), results(linter))
        self.assertIn(("ci/test", "ci/test.sh", "caught"), results(linter))

    def test_hidden_where_reading_cannot_see(self):
        # The pipe is built from a variable, so reading the file cannot see the tool.
        found, linter = lint({
            "ci/test.sh": "#!/bin/sh\nrunner=go\n$runner test ./... | tee out.log\n",
            CI: """
            version: 1
            environment: {}
            checks:
              test:
                cmd: [sh, ci/test.sh]
            """}, prove=True)
        self.assertEqual(found, [("SM601", 5)])
        self.assertIn("inside a script file", linter.findings[0].message)

    def test_script_file_without_e(self):
        found, linter = lint({
            "scripts/check.sh": "#!/bin/sh\npytest\necho done\n",
            CI: """
            version: 1
            environment: {}
            checks:
              test:
                script: ./scripts/check.sh
            """})
        self.assertEqual([(f.rule, f.file, f.line) for f in linter.findings], [("SM103", "scripts/check.sh", 2)])

    def test_output_checked_by_grep_drops_static_finding(self):
        found, linter = lint({CI: """
            version: 1
            environment: {}
            checks:
              test:
                script: |
                  go test ./... 2>&1 | tee test.log
                  if grep -q '^FAIL' test.log; then exit 1; fi
            """}, prove=True)
        self.assertEqual(found, [])
        self.assertTrue(any(f.disproved for f in linter.findings))

    def test_decider_reads_output(self):
        found, linter = lint({CI: """
            version: 1
            environment: {}
            checks:
              test:
                script: |
                  go test -json ./... > /var/tmp/stalemate-test-report.json || true
                  python3 tools/parse.py /var/tmp/stalemate-test-report.json
            """}, prove=True)
        self.assertNotIn("SM601", [r for r, _ in found])
        self.assertEqual([r[2] for r in results(linter) if r[1] == "go test"], ["unclear"])

    def test_fails_without_tools_is_not_tested(self):
        found, linter = lint({CI: """
            version: 1
            environment: {}
            checks:
              test:
                script: |
                  some-tool-that-does-not-exist --check
                  [ -f does-not-exist.txt ]
            """}, prove=True)
        self.assertEqual(found, [])
        self.assertEqual(linter.prover.results, [])
        self.assertEqual(len(linter.prover.skipped), 1)

    def test_advisory_is_warning(self):
        found, linter = lint({".chainguard/ci/extra.yaml": """
            version: 1
            environment: {}
            checks:
              lint:
                advisory: true
                script: |
                  if golangci-lint run; then echo ok; else echo "lint found problems"; fi
            """}, prove=True)
        self.assertEqual([(f.rule, f.level) for f in linter.findings], [("SM601", "warning")])

    def test_copy_without_commit(self):
        found, linter = lint({CI: """
            version: 1
            environment: {}
            checks:
              test:
                script: pytest || echo "tests failed"
            """}, prove=True, commit=False)
        self.assertEqual(results(linter), [("ci/test", "pytest", "lost")])

    def test_no_worktree_left_behind(self):
        path = make_repo("wt", {CI: """
            version: 1
            environment: {}
            checks:
              test:
                cmd: go test ./...
            """})
        stalemate.Linter(path).run(prove=True)
        out = subprocess.run(["git", "-C", path, "worktree", "list"], capture_output=True, text=True).stdout
        self.assertEqual(len(out.strip().splitlines()), 1)

    def test_stalemate_skips_itself(self):
        path = make_repo("self", {"README.md": "hi\n"})
        shutil.copytree(os.path.join(ROOT, ".chainguard"), os.path.join(path, ".chainguard"))
        subprocess.run(["git", "-C", path, "add", "-A"], check=True)
        linter = stalemate.Linter(path)
        linter.run(prove=True)
        self.assertEqual((linter.prover.trials, linter.prover.results, linter.prover.skipped), (0, [], []))


class Behaviour(unittest.TestCase):
    def test_no_config_passes(self):
        path = make_repo("empty", {"README.md": "hi\n"})
        out = io.StringIO()
        with redirect_stdout(out):
            code = stalemate.main(["--root", path, "--format", "text"])
        self.assertEqual(code, 0)
        self.assertIn("nothing to check", out.getvalue())

    def test_ignore_comment(self):
        self.assertEqual(rules({CI: """
            version: 1
            environment: {}
            checks:
              lint:
                # stalemate: ignore SM102 the linter is informational here
                script: ruff check . || true
            """}), [])

    def test_ignore_other_rule_does_not_hide(self):
        self.assertEqual(rules({CI: """
            version: 1
            environment: {}
            checks:
              lint:
                script: ruff check . || true  # stalemate: ignore SM101
            """}), ["SM102"])

    def test_checks_format_and_exit(self):
        path = make_repo("fmt", {CI: """
            version: 1
            environment: {}
            checks:
              test:
                script: go test ./... | tee log
            """})
        out = io.StringIO()
        with redirect_stdout(out):
            code = stalemate.main(["--root", path, "--format", "checks"])
        text = out.getvalue()
        self.assertEqual(code, 1)
        self.assertIn("::sandbox-summary::", text)
        self.assertIn("::error file=.chainguard/ci.yaml,line=5,title=SM101 pipe hides failure::", text)

    def test_json_format(self):
        path = make_repo("json", {CI: """
            version: 1
            environment: {}
            checks:
              test:
                script: go test ./... | tee log
            """})
        out = io.StringIO()
        with redirect_stdout(out):
            stalemate.main(["--root", path, "--format", "json"])
        data = json.loads(out.getvalue())
        self.assertEqual(data["errors"], 1)
        self.assertEqual(data["findings"][0]["rule"], "SM101")

    def test_warnings_do_not_fail_by_default(self):
        path = make_repo("warn", {CI: """
            version: 1
            environment: {}
            checks:
              test:
                cmd: npm test
                network:
                  egress: ["*.githubusercontent.com"]
            """})
        with redirect_stdout(io.StringIO()):
            self.assertEqual(stalemate.main(["--root", path, "--format", "text"]), 0)

    def test_directory_layout_env(self):
        found, _ = lint({
            ".chainguard/ci/env/default.yaml": "version: 1\nenvironment:\n  packages: [go]\n",
            ".chainguard/ci/go.yaml": """
                version: 1
                checks:
                  test:
                    script: go test ./... | tee log
                """,
        })
        self.assertEqual(found, [("SM101", 4)])

    @unittest.skipUnless(shutil.which("chainctl"), "chainctl is not installed")
    def test_chainctl_accepts_the_check_file(self):
        r = subprocess.run(["chainctl", "checks", "validate", ROOT], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_built_file_is_current(self):
        code = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "build.py"), "--check"], capture_output=True).returncode
        self.assertEqual(code, 0, "run python3 tools/build.py")


if __name__ == "__main__":
    unittest.main()
