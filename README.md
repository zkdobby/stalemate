<div align="center">

<img src="https://capsule-render.vercel.app/api?type=waving&color=0:4C1D95,100:F59E0B&height=220&section=header&text=Stalemate&fontSize=64&fontColor=ffffff&animation=fadeIn&desc=A%20Check%20for%20your%20Checks&descAlignY=62&descSize=20" alt="Stalemate banner" width="100%"/>

<a href="https://www.wemakedevs.org/hackathons/checkmate"><img src="https://img.shields.io/badge/Checkmate-Build_Your_Own_Check-4C1D95?style=for-the-badge" alt="Checkmate hackathon"/></a>
<img src="https://img.shields.io/badge/Setup-copy_one_file-F59E0B?style=for-the-badge" alt="Setup: copy one file"/>
<img src="https://img.shields.io/badge/Network-none-0F172A?style=for-the-badge" alt="Network: none"/>
<img src="https://img.shields.io/badge/License-Apache_2.0-555555?style=for-the-badge" alt="License: Apache 2.0"/>

<h3>$\color{#4C1D95}{\textsf{Fails the pull request when one of your Chainguard Checks can never fail or never run.}}$</h3>

</div>

Stalemate is for anyone who runs Chainguard Checks. It matters most for teams whose checks are written or edited by coding agents.

## The problem

A green check only says that the last command exited with 0. When a test runner's output goes through `tee` or `tail`, the shell reports the status of `tee`. The Chainguard Checks docs point out that neither `sh -e` nor `bash -e` sets `pipefail`. Coding agents make this change to keep logs short. One write-up shows a coding agent piping `npm test` into `tail` so that [75 failed checks exited 0](https://dev.to/ji_ai/claude-code-pipes-npm-test-to-tail-75-failed-checks-exited-0-3198). The same mistake kept a [required test job green on every commit](https://github.com/bobmatnyc/trusty-tools/issues/4614) and [hid failing tests in Cilium](https://github.com/cilium/cilium/issues/1626).

Other mistakes are quieter. A `when.changed` pattern that starts with `/` never matches. A `workdir` that does not exist is created empty, so the check runs in a folder with nothing to test. `chainctl checks validate` accepts all of these, because each one is valid configuration.

## What it does

Stalemate is one Chainguard Check. On every pull request it does two things:

1. It reads every file in `.chainguard/` and the shell scripts those checks run. Then it applies 21 rules. Each finding is an annotation on the exact line, with the fix written out.
2. It runs the **sabotage test**. Stalemate runs each of your checks again in a scratch copy of the repository. In each run one test tool is made to fail on purpose. If the check still passes, it cannot catch that tool's failure. Stalemate then fails the pull request and shows the proof.

| | Feature | What it means for you |
|:-:|---|---|
| <img src="https://img.shields.io/badge/1-4C1D95?style=flat-square" alt="1"/> | **Proof instead of a guess** | The sabotage test shows the check passing while `go test` or `pytest` fails. A finding that the test disproves is dropped, so false alarms do not block you. |
| <img src="https://img.shields.io/badge/2-F59E0B?style=flat-square" alt="2"/> | **File, line and fix** | Every finding points at the YAML line or the script line, says what goes wrong and gives the fix. A person or a coding agent can apply it without asking. |
| <img src="https://img.shields.io/badge/3-0F172A?style=flat-square" alt="3"/> | **One file, no network** | Copy one file. It needs no settings, no secrets and no network access. In a repository without `.chainguard/` it passes at once. |

### What a finding looks like

A coding agent moved the tests into `scripts/test.sh` and piped the output through `tail` to keep the log short. The test check stayed green while a test failed. Stalemate's output on that pull request:

```text
scripts/test.sh:3: error SM101 [pipe hides failure] ci/test
  `go test -v ./... 2>&1` sends its output through `tail -n 40`. The shell reports the status of `tail`, so a failure of `go test` never fails this check.
  Proof: Stalemate ran the check with `go test` made to fail. The check still passed.
  Fix: Add `set -eo pipefail` just below the first line of this file, so the pipeline fails when `go test` fails. Use `#!/bin/bash` if the file runs with sh.

Sabotage test: 5 runs in 0.1 seconds. Each run made one tool fail on purpose.
  ci/test with `go test` failing: Still passed. A failure of this tool is lost.
  ci/test with `scripts/test.sh` failing: Failed, as it should.
  ci/vet with `go vet` failing: Failed, as it should.
```

On GitHub the same findings appear as annotations on the changed lines, with a summary table in the check's output.

### How it works

```mermaid
flowchart LR
    PR([Pull request]):::user --> R[Read .chainguard files<br/>and the scripts they run]:::core
    R --> L[21 rules]:::core
    R --> C[Scratch copy with<br/>stand-in tools]:::sponsor
    C --> B[Run each check once<br/>with every tool passing]:::sponsor
    B --> S[Run it again with<br/>one tool failing]:::sponsor
    L --> A([Annotations and<br/>summary on the PR]):::user
    S --> A
    classDef user fill:#4C1D95,stroke:#4C1D95,color:#ffffff
    classDef core fill:#F59E0B,stroke:#F59E0B,color:#0F172A
    classDef sponsor fill:#0F172A,stroke:#0F172A,color:#ffffff
```

1. Chainguard Checks starts Stalemate in its own microVM on each pull request. Stalemate reads the check files in `.chainguard/` and the list of tracked files.
2. It applies the rules to each check, including the shell scripts that a check runs with `cmd: [bash, scripts/test.sh]` or `./run.sh`.
3. It makes a scratch copy of the repository with `git worktree` and a folder of stand-ins for common test, build and lint tools such as `go`, `npm`, `pytest`, `make` and `ruff`.
4. It runs each of your checks the way Chainguard Checks does (`sh -e -c` for a script, the program itself for `cmd`) with every stand-in succeeding. The stand-ins record which tools the check called, including calls from script files.
5. For each tool it found, it runs the check again with that one tool failing and printing failure text such as `FAIL`. If the check still passes, the failure is lost. Stalemate confirms the matching finding or reports a new one.
6. It prints the findings as annotations and a Markdown summary, then exits 1 if anything is an error.

## How to add it

**Requirements:** Chainguard Checks turned on for the repository (`chainctl develop init`) with the Chainguard App installed on it. Stalemate itself needs nothing else.

If your checks are in `.chainguard/ci/` or you have no checks yet:

```bash
mkdir -p .chainguard/ci
curl -fsSL https://raw.githubusercontent.com/zkdobby/stalemate/main/.chainguard/ci/stalemate.yaml \
  -o .chainguard/ci/stalemate.yaml
```

If you have a `.chainguard/ci.yaml` file, put it next to that file instead:

```bash
curl -fsSL https://raw.githubusercontent.com/zkdobby/stalemate/main/.chainguard/ci/stalemate.yaml \
  -o .chainguard/stalemate.yaml
```

Run `chainctl checks validate .`, commit the file and open a pull request. It appears as `presubmit / stalemate / stalemate`. To block merges when it fails, make `Chainguard Checks (presubmit)` a required status check on your default branch.

## What to change

Nothing is required. Stalemate finds your checks by itself, whichever layout you use. These settings go under `stalemate:` in the copied file:

| Setting | Effect |
|---|---|
| `advisory: true` | Report findings without blocking the merge. |
| `vars: {STALEMATE_PROVE: "off"}` | Only read the configuration. Skip the sabotage test. |
| `vars: {STALEMATE_FAIL_ON: warning}` | Fail on warnings too, not only on errors. |
| `vars: {STALEMATE_PROVE_BUDGET: "240"}` | Seconds the sabotage test may use in total. Each run may take 20 seconds (`STALEMATE_TRIAL_TIMEOUT`). |

To accept one finding, put `# stalemate: ignore SM102` on its line or the line above, followed by your reason.

A pull request can edit `.chainguard/stalemate.yaml` like any other file. Add `.chainguard/` to your `CODEOWNERS` file if a person should approve changes to your checks.

## What it can reach

| | |
|---|---|
| Network | None. The file has no `network` key. |
| Credentials | None. It uses no identity and no stored secret. |
| Packages | `python-3.13`, `py3.13-pyyaml`, `git`, `bash` and `jq` from Wolfi. |
| Files it reads | `.chainguard/`, the output of `git ls-files` and the shell scripts your checks run. |
| What it runs | Your checks' commands, in a scratch copy inside Stalemate's own VM, with test and build tools replaced by stand-ins. Programs that are installed, such as the BusyBox tools, `git`, `jq` and `bash`, run as they are. |

## How I built it

I built Stalemate with Kiro, a coding agent. It does not start from one of the example Checks. The rules come from the behaviour that the [configuration reference](https://www.chainguard.dev/docs/chainguard/checks/configuration) and the [identity guide](https://www.chainguard.dev/docs/chainguard/checks/identity-and-trust) describe. The layout of the check file follows the plug-and-play style of [erikaheidi/checks-examples](https://github.com/erikaheidi/checks-examples): one file, no network access and a quiet pass when there is nothing to look at.

## Rules

| Rule | Level | What it finds |
|---|---|---|
| SM101 | error | A test or build tool piped into another command without `pipefail`, so its failure is lost. |
| SM102 | error | `\|\| true` or `\|\| echo` after a tool, unless a later command reads the report the tool wrote. |
| SM103 | error | `sh -c` without `-e`, `set +e` or a script file without `-e`, where a failing tool is followed by more commands. |
| SM104 | warning | `export X=$(make build)` and similar, which report the status of `export`. |
| SM105 | error | `$VAR` in a `cmd` list, which runs without a shell and never expands it. |
| SM201 | error | A `when.changed` pattern that starts with `/` or `./`. Patterns with braces or `!` too, which Checks does not expand. |
| SM202 | error | A check whose path filters match no file at all, so it never runs. |
| SM203 | warning | One path filter that matches no file, for example after a folder was renamed. |
| SM204 | error | A `workdir` that is not a folder in the repository. |
| SM301 | warning | A blocking check skipped by the pull request's title, body, branch or labels. It is an error for security checks. |
| SM302 | error | Pull request text from `vars` passed to `eval` or `sh -c`. |
| SM303 | error | A cloud identity that every pull request can get, forks included, because there is no `trust` section. |
| SM304 | warning | An identity selector such as `*.checks.*`, which a new check in a pull request can match. |
| SM305 | warning | A trusted GitHub login listed without its numeric ID. |
| SM306 | warning | An identity that looks like it can deploy or write, open to pull requests. |
| SM401 | error | `egress: ["*"]`. |
| SM402 | warning | A wildcard on shared hosting, such as `*.githubusercontent.com`. |
| SM403 | warning | A git input that follows a branch instead of a commit SHA. |
| SM404 | warning | `curl ... \| sh` and other downloads that run unchecked. |
| SM501 | warning | A background process that keeps the check's output open until it times out. |
| SM601 | error | The sabotage test proved that a tool's failure does not fail the check, where reading alone found nothing. |

## Where it stops

- The sabotage test skips three kinds of check: checks that run in a container `image`, checks written in Python or Node and checks that fail even when every tool succeeds. Those checks need real tools, files or a database, so a sabotaged tool would prove nothing. The summary lists each skipped check with the reason.
- If a later command reads the sabotaged tool's output through a stand-in, such as `go test -json > out.json` followed by `python3 parse.py out.json`, the result is "unclear" and nothing is reported.
- It follows script files named in your commands. It does not follow scripts built at run time.
- It checks that a failure reaches the check. It does not judge whether your tests are good.

## Run it on your machine

Reading only, with Python 3.10 or later and PyYAML:

```bash
python3 src/stalemate.py --root /path/to/your/repo
```

The sabotage test runs your checks' commands with stand-ins, so run it in a container rather than on your own machine:

```bash
docker run --rm -v "$PWD:/src:ro" cgr.dev/chainguard/wolfi-base sh -c '
  apk add -q python-3.13 py3.13-pyyaml git bash jq && git config --global --add safe.directory "*" &&
  git clone -q /src /work && cd /work && python3 /work/src/stalemate.py --prove'
```

Replace `/work/src/stalemate.py` with the path to a copy of `src/stalemate.py` when you test another repository.

## Project structure

```text
.chainguard/ci/stalemate.yaml   the one file people copy (generated)
src/stalemate.py                the rules and the sabotage test
tools/build.py                  embeds src/stalemate.py into the check file
tests/                          unit tests with small sample repositories
```

After you change `src/stalemate.py`, run `python3 tools/build.py` to rebuild the check file.

## What comes next

- Run each sabotage test in its own microVM with `foreach` and a planner, so large repositories finish sooner.
- Write failing output in the formats that tools save to files (JUnit XML, `go test -json`), so checks that collect a report and decide later can be tested too.

## License

Apache License 2.0. See [LICENSE](LICENSE).

## Acknowledgments

Made for [Checkmate: The Chainguard Checks Hackathon](https://www.wemakedevs.org/hackathons/checkmate) by WeMakeDevs. Thanks to Chainguard for Chainguard Checks and for the [configuration reference](https://www.chainguard.dev/docs/chainguard/checks/configuration) and [identity guide](https://www.chainguard.dev/docs/chainguard/checks/identity-and-trust), which describe most of the behaviour these rules check for.

<img src="https://capsule-render.vercel.app/api?type=waving&color=0:F59E0B,100:4C1D95&height=110&section=footer" alt="" width="100%"/>
