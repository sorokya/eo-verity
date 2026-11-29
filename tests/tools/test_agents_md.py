"""AGENTS.md, CLAUDE.md, README.md, docs/OPERATING.md and docs/MIGRATING_FROM_EOSERV.md name only what a clone has:
every path they cite exists, every link and section they name resolves, and nothing points outside."""

from __future__ import annotations

import glob
import os
import re
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DOCS = ("AGENTS.md", "CLAUDE.md")
# Made by a build or a run, so never in a clone.
GENERATED = ("build/", "out/", "assets/", "assets-0.3.29k/", "node_modules/")
# The layout of an input the user supplies (the 0.0.28 archive's folders), named so they can lay it out.
INPUT_LAYOUT = ("GameClient/src", "GameServer/src")
SKIP_DIRS = {".git", "build", "out", "node_modules", "assets", "assets-0.3.29k", "__pycache__"}
EXTENSIONS = (".md", ".py", ".mjs", ".js", ".cpp", ".h", ".json", ".ini", ".ledger", ".steps", ".txt", ".sql")
# What a file a clone can read must never send an agent to: a machine's own folders, private places, other hosts.
FORBIDDEN = re.compile(r"[A-Za-z]:[/\\]|(?<![\w.])/(home|Users|tmp|mnt)/|Downloads|Desktop|scratchpad|https?://",
                       re.IGNORECASE)


def text(name: str) -> str:
    with open(os.path.join(REPO, name), encoding="utf-8") as handle:
        return handle.read()


def expand(token: str) -> list[str]:
    match = re.search(r"\{([^{}]*)\}", token)
    if not match:
        return [token]
    return [p for part in match.group(1).split(",") for p in expand(token[:match.start()] + part + token[match.end():])]


def cited_paths(doc: str) -> set[str]:
    fences = re.findall(r"^```[^\n]*\n(.*?)^```", doc, re.MULTILINE | re.DOTALL)
    prose = re.sub(r"^```[^\n]*\n.*?^```", "", doc, flags=re.MULTILINE | re.DOTALL)
    spans = fences + re.findall(r"`([^`\n]+)`", prose) + re.findall(r"\]\(([^)]+)\)", prose)
    paths = set()
    for span in spans:
        for word in span.split():
            word = word.strip(",;:()")
            if not word or word[0] in "-<|@$" or any(c in word for c in "<>|=") or word.startswith("@"):
                continue
            if "/" in word or word.endswith(EXTENSIONS):
                paths.update(expand(word))
    return paths


def repo_files_named(name: str) -> bool:
    for folder, dirs, files in os.walk(REPO):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        if name in files:
            return True
    return False


def exists(path: str) -> bool:
    if path.startswith(GENERATED) or path in INPUT_LAYOUT:
        return True
    full = os.path.join(REPO, path)
    if "*" in path:
        return bool(glob.glob(full))
    if "/" not in path.rstrip("/"):
        return os.path.exists(full) or repo_files_named(path)
    return os.path.exists(full)


class AgentsDoc(unittest.TestCase):
    def test_every_cited_path_exists(self):
        for name in DOCS:
            missing = sorted(p for p in cited_paths(text(name)) if not exists(p))
            self.assertEqual(missing, [], f"{name} cites what this checkout does not have")

    def test_it_cites_enough_to_be_checked(self):
        self.assertGreater(len(cited_paths(text("AGENTS.md"))), 50)

    def test_nothing_points_outside_the_repository(self):
        for name in DOCS:
            for number, line in enumerate(text(name).splitlines(), 1):
                self.assertIsNone(FORBIDDEN.search(line), f"{name}:{number}: {line}")

    def test_claude_md_points_at_agents_md(self):
        self.assertIn("@AGENTS.md", text("CLAUDE.md"))

    def test_the_checker_finds_a_missing_path(self):
        self.assertEqual(cited_paths("`tools/x.py` and `docs/{a,b}.md` and `--flag` and `A=<file>`"),
                         {"tools/x.py", "docs/a.md", "docs/b.md"})
        self.assertFalse(exists("tools/no-such-tool.py"))
        self.assertTrue(exists("build/anything"))


# The public front page and the operator's guide: what a first-time visitor follows.
PUBLIC_DOCS = ("README.md", "docs/OPERATING.md", "docs/MIGRATING_FROM_EOSERV.md")
# The repository's own top-level folders: a cited word that starts with one is a path in this repository.
TOP_FOLDERS = ("client/", "server/", "platform/", "compat/", "presets/", "tests/", "tools/", "docs/", "cmake/")
# A machine's own folders or a private place (example URLs, such as an nginx setup's, are fine here).
MACHINE = re.compile(r"(?<![A-Za-z])[A-Za-z]:[/\\]|(?<![\w.])/(home|Users|tmp|mnt)/|\b(Downloads|Desktop)\b|scratchpad")
# GitHub's own pages of this repository, linked from the front page as GitHub resolves them (not files in a clone).
GITHUB_PAGES = {("README.md", "../../releases")}


def github_anchor(heading: str) -> str:
    """The anchor GitHub gives a heading: lower case, punctuation dropped, spaces as hyphens."""
    return re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")


def anchors(doc: str) -> set[str]:
    prose = re.sub(r"^```[^\n]*\n.*?^```", "", doc, flags=re.MULTILINE | re.DOTALL)
    return {github_anchor(m) for m in re.findall(r"^#{1,6} +(.+?) *$", prose, re.MULTILINE)}


def links(doc: str) -> list[tuple[str, str]]:
    """Each relative Markdown link's (path, anchor); a link within the page has an empty path."""
    prose = re.sub(r"^```[^\n]*\n.*?^```", "", doc, flags=re.MULTILINE | re.DOTALL)
    out = []
    for target in re.findall(r"\]\(([^)\s]+)\)", prose):
        if not re.match(r"[a-z]+:", target):
            path, _, anchor = target.partition("#")
            out.append((path, anchor))
    return out


def names_section(doc: str, section: str) -> bool:
    """A document names a section as a heading, a bold label (`**Name.**`) or a table row's first cell."""
    for line in doc.splitlines():
        heading = re.match(r"#{1,6} +(.+?) *$", line)
        if heading and heading.group(1).replace("`", "") == section:
            return True
        if line.lstrip("- ").startswith(f"**{section}") or line.startswith(f"| {section}"):
            return True
    return False


def tracked_text_files() -> list[str]:
    out = []
    for folder, dirs, files in os.walk(REPO):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        out += [os.path.relpath(os.path.join(folder, n), REPO).replace(os.sep, "/") for n in files
                if n.endswith((".md", ".py", ".mjs", ".js", ".cpp", ".h"))]
    return out


class PublicDocs(unittest.TestCase):
    def test_every_link_and_anchor_resolves(self):
        for name in PUBLIC_DOCS:
            base = os.path.dirname(os.path.join(REPO, name))
            for path, anchor in links(text(name)):
                if (name, path) in GITHUB_PAGES:
                    continue
                target = os.path.normpath(os.path.join(base, path)) if path else os.path.join(REPO, name)
                self.assertTrue(os.path.exists(target), f"{name}: link to {path} goes nowhere")
                if anchor:
                    with open(target, encoding="utf-8") as handle:
                        self.assertIn(anchor, anchors(handle.read()), f"{name}: {path}#{anchor} has no such heading")

    def test_every_repository_path_exists(self):
        for name in PUBLIC_DOCS:
            # Links resolve from the page's own folder (test_every_link_and_anchor_resolves); the rest from the root.
            unlinked = re.sub(r"\]\([^)]*\)", "]", text(name))
            cited = {p for p in cited_paths(unlinked) if p.startswith(TOP_FOLDERS)}
            self.assertEqual(sorted(p for p in cited if not exists(p)), [], f"{name} cites what this checkout lacks")

    def test_no_machine_paths(self):
        for name in PUBLIC_DOCS:
            for number, line in enumerate(text(name).splitlines(), 1):
                self.assertIsNone(MACHINE.search(line), f"{name}:{number}: {line}")

    def test_every_named_section_exists(self):
        # `docs/OPERATING.md, "Run"` in any file: that file exists and has that heading or label.
        reference = re.compile(r"(?<![\w/.-])((?:[\w-]+/)*[\w-]+\.md),? \"([^\"\n]+)\"")
        wrong = []
        for name in tracked_text_files():
            with open(os.path.join(REPO, name), encoding="utf-8", errors="replace") as handle:
                body = handle.read()
            for cited, section in reference.findall(body.replace("\n// ", " ").replace("\n#", " ")):
                candidates = [os.path.join(REPO, cited), os.path.join(REPO, os.path.dirname(name), cited)]
                found = next((c for c in candidates if os.path.isfile(c)), None)
                if found is None:
                    if "/" in cited:
                        wrong.append(f"{name}: {cited} does not exist")
                    continue
                with open(found, encoding="utf-8") as handle:
                    if not names_section(handle.read(), section):
                        wrong.append(f"{name}: {cited} has no \"{section}\"")
        self.assertEqual(wrong, [])

    def test_a_section_is_a_heading_a_label_or_a_row(self):
        doc = "# Top\n## `[game] clients`\n**Behind a proxy.** text\n| The operator build | x |\nRun it.\n"
        for section in ("Top", "[game] clients", "Behind a proxy", "The operator build"):
            self.assertTrue(names_section(doc, section), section)
        self.assertFalse(names_section(doc, "Run"))

    def test_the_anchor_rule(self):
        self.assertEqual(github_anchor("`[game] clients`"), "game-clients")
        self.assertEqual(github_anchor("0.3.29K: the steps"), "0329k-the-steps")
        self.assertEqual(links("[a](docs/X.md#run) [b](#top) [c](https://example.org)"),
                         [("docs/X.md", "run"), ("", "top")])


# How the work was once split is not part of the project: no file names a lane, a lane's branch or a coordinator.
# (Argon2id's "lanes" are its own term and stay.)
COORDINATION = re.compile(r"lane/|\b(client|server|oracle) lanes?\b|\blanes? [0-9]|\bcoordinator", re.IGNORECASE)
TEXT_SUFFIXES = EXTENSIONS + (".cmake", ".hpp", ".tsx", ".ts", ".html", ".css", ".yml", ".yaml", ".sh", ".toml")
TEXT_NAMES = ("CMakeLists.txt", "Dockerfile", "VERSION", "LICENSE")


class NoCoordinationNames(unittest.TestCase):
    def test_no_file_names_how_the_work_was_split(self):
        found = []
        for folder, dirs, files in os.walk(REPO):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
            for name in files:
                if not (name.endswith(TEXT_SUFFIXES) or name in TEXT_NAMES) or name == os.path.basename(__file__):
                    continue
                path = os.path.join(folder, name)
                with open(path, encoding="utf-8", errors="replace") as handle:
                    for number, line in enumerate(handle, 1):
                        if COORDINATION.search(line):
                            found.append(f"{os.path.relpath(path, REPO)}:{number}: {line.strip()[:100]}")
        self.assertEqual(found, [])

    def test_the_pattern_spares_argon2_lanes(self):
        self.assertIsNone(COORDINATION.search("libsodium's Argon2id uses one lane; lanes (must be 1)"))
        for text in ("lane/client", "the server lane's", "lane 2's file", "the coordinator's decision"):
            self.assertIsNotNone(COORDINATION.search(text), text)


if __name__ == "__main__":
    unittest.main()
