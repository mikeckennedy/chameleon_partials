#!/usr/bin/env python3
"""Build the docs and mirror the static site into the committed repo-root docs/ folder.

The docs sources (great-docs.yml, user_guide/, skills/) live in ``docs-source/``. Great Docs
renders the site to ``docs-source/_site/``, an ephemeral, git-ignored build directory that is
regenerated on every build. For git-push static hosting we keep a committed copy of the site
at the repo root in ``docs/`` (which nginx serves at the subpath). This script runs the build,
mirrors ``_site/`` into ``docs/`` (full replace), and then fails if any agent-facing file is
missing from the output (see ``_check_required``): great-docs reports a successful build even
when it could not import the package to write ``llms-full.txt``.

Run it with a GitHub token. Without one the anonymous API rate limit can silently cost the site
its changelog page or version badge::

    GH_TOKEN=$(gh auth token) python3 scripts/build_docs.py
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
PROJECT_ROOT = _SCRIPTS.parent  # dir holding pyproject.toml (also the git root)
SITE = PROJECT_ROOT / 'docs-source' / '_site'
DEST = PROJECT_ROOT / 'docs'


# Files that must exist in every build. great-docs only writes llms-full.txt (and the
# one-line summaries in llms.txt) when it can import the package; if the import fails it
# prints "Could not import ..." and still reports success, so check the output directly.
REQUIRED = (
    'llms.txt',
    'llms-full.txt',
    'skill.md',
    '.well-known/skills/default/SKILL.md',
    '.well-known/agent-skills/index.json',
    'changelog.html',  # missing when the GitHub API rate limit is hit; see the docstring
)


def _check_required(dest: Path) -> bool:
    """Return False (after printing what is missing) when an agent-facing file was not built."""
    missing = [rel for rel in REQUIRED if not (dest / rel).is_file()]
    index = dest / '.well-known/agent-skills/index.json'
    if index.is_file():
        try:
            for skill in json.loads(index.read_text(encoding='utf-8')).get('skills', []):
                for rel in skill.get('files', []):
                    path = f'.well-known/agent-skills/{skill.get("name", "")}/{rel}'
                    if not (dest / path).is_file():
                        missing.append(path)
        except ValueError as exc:
            missing.append(f'.well-known/agent-skills/index.json (unreadable: {exc})')
    for rel in missing:
        print(f'missing from the built site: {rel}', file=sys.stderr)
    return not missing


def append_user_guide(site: Path) -> int:
    """Add the user guide, the skill and llms-full.txt to llms.txt; return the number of guide pages.

    Great Docs 0.18.0 lists only the API reference there; the release after it should list the guide too.
    The pages, their order and their titles come from the sidebar it generated. Finding none is an error:
    the sidebar's format has changed.
    """
    llms = site / 'llms.txt'
    text = llms.read_text(encoding='utf-8')
    if '### User Guide' in text:
        print('llms.txt: Great Docs lists the user guide itself now, so append_user_guide() can go')
        return 0
    config = (PROJECT_ROOT / 'docs-source' / 'great-docs.yml').read_text(encoding='utf-8')
    site_url = re.search(r'(?m)^site_url:\s*["\']?([^"\'\s]+)', config)
    if site_url is None:
        raise SystemExit('llms.txt: great-docs.yml has no site_url, so there is no address to link the guide to')
    base = site_url[1]
    quarto = (PROJECT_ROOT / 'docs-source' / '_quarto' / 'default' / '_quarto.yml').read_text(encoding='utf-8')
    guide = re.search(r'(?ms)^ *- id: user-guide\n(.*?)(?=^ *- id: |\Z)', quarto)

    pages = 0
    loose: list[str] = []  # pages outside any section, such as the guide's index
    sections: list[str] = []
    section_indent = None
    entry = re.compile(r'^( *)- (?:section: (.+)|text: (.+)\n +href: (user-guide/\S+)\.qmd)$', re.MULTILINE)
    for m in entry.finditer(guide.group(1) if guide else ''):
        indent = len(m[1])
        title = (m[2] or m[3]).strip('"\'')
        if m[2]:
            section_indent = indent
            sections += ['', f'#### {title}', '']
            continue
        inside = section_indent is not None and indent > section_indent
        (sections if inside else loose).append(f'- [{title}]({base}{m[4]}.html)')
        pages += 1
    if pages == 0:
        raise SystemExit('llms.txt: no user guide pages found in the generated _quarto.yml; its format has changed')

    lines = ['### User Guide', *([''] if loose else []), *loose, *sections, '', '### Agent Skill and Full Context', '']
    lines.append(f'- [Agent Skill (SKILL.md)]({base}skill.md): how to use the package, in one page for AI agents')
    lines.append(
        f'- [Full Documentation (llms-full.txt)]({base}llms-full.txt): the API reference and guide in one file'
    )
    llms.write_text(text.rstrip() + '\n\n' + '\n'.join(lines) + '\n', encoding='utf-8')
    return pages


def main() -> int:
    # Always the latest Great Docs, never a copy from the project venv. --with-editable installs the
    # package beside it so it can be imported; without that llms-full.txt is silently skipped.
    cmd = [
        'uvx',
        '--python',
        '3.14',
        '--from',
        'great-docs@latest',
        '--with-editable',
        str(PROJECT_ROOT),
        'great-docs',
        'build',
        '--config',
        'docs-source/great-docs.yml',
    ]
    if subprocess.run(cmd, cwd=PROJECT_ROOT).returncode != 0:
        return 1

    if not SITE.is_dir():
        print(f'build output missing: {SITE}', file=sys.stderr)
        return 1

    print(f'llms.txt: added {append_user_guide(SITE)} user guide pages')

    if DEST.exists():
        shutil.rmtree(DEST)
    shutil.copytree(SITE, DEST)
    if not _check_required(DEST):
        return 1
    print(f'Mirrored -> {DEST} ({sum(1 for p in DEST.rglob("*") if p.is_file())} files)')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
