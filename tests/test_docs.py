"""The docs say what the code is: every link and anchor resolves, every `duet` command
the docs name exists and every command is documented, and the spec's table of built
routes is the server's routes, no more and no fewer."""

import re
import subprocess
from pathlib import Path

import pytest

from duet.studio.api import create_app
from duet.studio.cli import build_parser

ROOT = Path(__file__).resolve().parents[1]
DOCS = [
    ROOT / name
    for name in subprocess.run(
        ["git", "ls-files", "*.md"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.split()
]
SPEC = ROOT / "docs" / "backend-functional-spec.md"
FENCE = re.compile(r"^(```|~~~).*?^\1", re.M | re.S)
INLINE_CODE = re.compile(r"`[^`\n]+`")
LINK = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)\)")
HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*#*$", re.M)
EXPLICIT_ANCHOR = re.compile(r'<a\s+(?:id|name)="([^"]+)"')
METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")


def prose(text: str) -> str:
    """The text without code, where a link is not a link."""
    return INLINE_CODE.sub("", FENCE.sub("", text))


def code(text: str) -> str:
    """Only the code: fenced blocks and inline spans."""
    return "\n".join(m.group(0) for m in (*FENCE.finditer(text), *INLINE_CODE.finditer(text)))


def anchors(path: Path) -> set[str]:
    """GitHub's anchors for a file's headings (a repeated one gets -1, -2, ...)."""
    text = FENCE.sub("", path.read_text())
    seen: dict[str, int] = {}
    found = set(EXPLICIT_ANCHOR.findall(text))
    for heading in HEADING.findall(text):
        plain = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading).replace("`", "")
        slug = re.sub(r"[^\w\- ]", "", plain.lower()).replace(" ", "-")
        count = seen.get(slug, 0)
        seen[slug] = count + 1
        found.add(slug if count == 0 else f"{slug}-{count}")
    return found


def broken_links(doc: Path) -> list[str]:
    broken = []
    for target in LINK.findall(prose(doc.read_text())):
        if re.match(r"[a-z]+:", target):  # https:, mailto:: not ours to check
            continue
        file, _, anchor = target.partition("#")
        dest = (doc.parent / file).resolve() if file else doc
        if not dest.exists():
            broken.append(f"{target}: no such file")
        elif anchor and dest.suffix == ".md" and anchor not in anchors(dest):
            broken.append(f"{target}: no such heading")
    return broken


@pytest.mark.parametrize("doc", DOCS, ids=lambda p: str(p.relative_to(ROOT)))
def test_every_link_and_anchor_resolves(doc):
    assert broken_links(doc) == []


def test_the_duet_commands_in_the_docs_are_the_cli():
    parser = build_parser()
    commands = set(parser._subparsers._group_actions[0].choices)  # argparse keeps them there
    named = {
        word
        for doc in DOCS
        for word in re.findall(r"(?:^|[\s`(])duet ([a-z][a-z-]*)", code(doc.read_text()), re.M)
    }
    assert named - commands == set(), "the docs name commands that don't exist"
    assert commands - named == set(), "commands no doc shows"


def built_routes() -> set[tuple[str, str]]:
    """The spec's §6.1 "Built" table: `GET /path` cells, where `· DELETE` adds a method
    on the same path and `· /view` a path under it."""
    text = SPEC.read_text()
    table = text.split("### 6.1 REST", 1)[1].split("Not built yet:", 1)[0]
    routes = set()
    for row in re.findall(r"^\| (`.+?) \|", table, re.M):
        method = path = None
        for cell in re.findall(r"`([^`]+)`", row):
            if cell in METHODS:
                method = cell
            elif cell.startswith("/"):
                path = path + cell
            else:
                method, path = cell.split(" ", 1)
                path = path.split("?", 1)[0]
            routes.add((method, path))
    return routes


def test_the_specs_built_routes_are_the_servers():
    served = {
        (method.upper(), path)
        for path, operations in create_app().openapi()["paths"].items()
        for method in operations
    }
    same_names = lambda routes: {(m, re.sub(r"\{[^}]+\}", "{}", p)) for m, p in routes}  # noqa: E731
    assert same_names(built_routes()) == same_names(served)


def test_the_rig_guide_updates_the_firmware_as_the_setup_page_does():
    """The Setup page's firmware commands (duet.studio.api.routes.setup) are the rig
    guide's, for boards platformio.ini builds."""
    from duet.studio.api import firmware_update as update

    guide = (ROOT / "docs" / "rig-guide.md").read_text()
    section = guide.split("### Update the firmware\n", 1)[1].split("\n#", 1)[0].lower()
    environments = re.findall(
        r"^\[env:([\w-]+)\]", (ROOT / "firmware" / "platformio.ini").read_text(), re.M
    )
    steps = (update.INSTALL, update.LATEST, update.UPLOADED, update.ONLINE, update.MAC_PORTS)
    assert all(f"`{said}`".lower() in section for said in steps)
    # the line the rig says, as the firmware prints it: its name, IP address and port
    assert '"duet: %s on ws://%s:%u, ' in (ROOT / "firmware" / "src" / "main.cpp").read_text()
    assert f"/v1/setup#{update.SECTION_ID}" in section
    for name, env in update.BOARDS.items():
        assert env in environments
        assert f"{name.lower()}: `{update.upload(env)}`" in section
    for command in (update.MAC_LATEST, update.MAC_UPLOAD, update.MAC_UPLOAD_TO_PORT):
        assert f"```bash\n{command}\n```".lower() in section
