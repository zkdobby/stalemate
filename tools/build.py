#!/usr/bin/env python3
"""Embed src/stalemate.py into the one check file that people copy.

Run it after every change to src/stalemate.py:

    python3 tools/build.py          # write .chainguard/ci/stalemate.yaml
    python3 tools/build.py --check  # fail if the file is out of date
"""
import os
import re
import sys

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src", "stalemate.py")
OUT = os.path.join(ROOT, ".chainguard", "ci", "stalemate.yaml")
REPO = os.environ.get("STALEMATE_REPO", "https://github.com/zkdobby/stalemate")

HEADER = """\
# Stalemate {version} finds Chainguard Checks that can never fail or never run,
# and checks that reach further than they need to. {repo}
#
# Copy this one file into your repository:
#   .chainguard/ci/stalemate.yaml  if you use the .chainguard/ci/ folder or have no checks yet
#   .chainguard/stalemate.yaml     if you have a .chainguard/ci.yaml file
#
# It reads your .chainguard files and the list of files in the repository.
# Then it runs each check again in a scratch copy with one tool made to fail on
# purpose, to prove whether the check can catch that failure.
# It has no network access and needs no settings or secrets.
# To report problems without blocking merges, add `advisory: true` to the check.
# To accept one finding, put `# stalemate: ignore SM101` on its line or the line above.
#
# This file is generated from src/stalemate.py by tools/build.py.
# SPDX-License-Identifier: Apache-2.0
version: 1
environment:
  packages: [python-3.13, py3.13-pyyaml, git, bash, jq]
checks:
  stalemate:
    description: >-
      Reads every .chainguard file, then runs each check again with one
      tool made to fail on purpose. Fails when a check cannot fail (the
      sabotaged tool fails and the check still passes) or can never run (path
      filters or workdirs that match nothing). Also fails when a check reaches
      too far (egress to any host or identities open to every pull request).
    timeout: 10m
    shell: python-3.13
    script: |
"""


def render():
    with open(SRC, encoding="utf-8") as fh:
        source = fh.read()
    if "\t" in "".join(line[: len(line) - len(line.lstrip())] for line in source.splitlines()):
        raise SystemExit("src/stalemate.py indents with tabs; use spaces")
    version = re.search(r'^VERSION = "([^"]+)"', source, re.M).group(1)
    body = "".join(("      " + line) if line.strip() else "\n" for line in source.splitlines(True))
    if not body.endswith("\n"):
        body += "\n"
    text = HEADER.format(version=version, repo=REPO) + body
    parsed = yaml.safe_load(text)
    script = parsed["checks"]["stalemate"]["script"]
    if script.rstrip("\n") != source.rstrip("\n"):
        raise SystemExit("embedding changed the script; check for lines YAML cannot hold")
    if "$" + "{{" in script:
        raise SystemExit("src/stalemate.py contains a binding marker; Checks refuses it inside a script")
    if len(script.encode()) > 120 * 1024:
        raise SystemExit("the script is %d bytes; Linux limits one argument to 128 KiB" % len(script.encode()))
    return text


def main():
    text = render()
    if "--check" in sys.argv:
        current = open(OUT, encoding="utf-8").read() if os.path.exists(OUT) else ""
        if current != text:
            print(".chainguard/ci/stalemate.yaml is out of date. Run python3 tools/build.py.")
            return 1
        print(".chainguard/ci/stalemate.yaml is up to date.")
        return 0
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write(text)
    print("wrote %s (%d bytes)" % (os.path.relpath(OUT, ROOT), len(text.encode())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
