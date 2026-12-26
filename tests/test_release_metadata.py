"""Keep release tags and package version fields aligned with Release CI."""

from __future__ import annotations

import pathlib
import re
import subprocess
import tomllib

import pytest

import nkcolor_webui


REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
PYPROJECT_PATH = REPO_ROOT / "pyproject.toml"
RELEASE_WORKFLOW_PATH = REPO_ROOT / ".github" / "workflows" / "release.yml"
VERSION_LINE_RE = re.compile(r'^version\s*=\s*"([^"]+)"', re.MULTILINE)
SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
RELEASE_TAG_RE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")


def _read_pyproject_version() -> tuple[str, str]:
    text = PYPROJECT_PATH.read_text(encoding="utf-8")
    parsed = tomllib.loads(text)["project"]["version"]
    match = VERSION_LINE_RE.search(text)
    assert match is not None, "pyproject.toml is missing a top-level version field"
    return parsed, match.group(1)


def _git_tags(*args: str) -> list[str]:
    if not (REPO_ROOT / ".git").exists():
        pytest.skip("git metadata is unavailable")
    result = subprocess.run(
        ["git", *args],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        pytest.skip(f"git command failed: {result.stderr.strip()}")
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def test_pyproject_version_matches_package_dunder_version() -> None:
    parsed_version, regex_version = _read_pyproject_version()
    assert parsed_version == regex_version
    assert nkcolor_webui.__version__ == parsed_version
    assert SEMVER_RE.match(parsed_version), f"unexpected version format: {parsed_version!r}"


def test_release_workflow_uses_same_pyproject_version_check() -> None:
    workflow = RELEASE_WORKFLOW_PATH.read_text(encoding="utf-8")
    assert 'RELEASE_TAG' in workflow
    assert 'pyproject.toml' in workflow
    assert r'^version\s*=\s*"([^"]+)"' in workflow


def test_head_release_tags_match_pyproject_version() -> None:
    parsed_version, _ = _read_pyproject_version()
    for tag in _git_tags("tag", "--points-at", "HEAD", "--list", "v*"):
        assert tag.lstrip("v") == parsed_version, (
            f"release tag {tag} does not match pyproject.toml version {parsed_version}"
        )


def test_pyproject_version_is_not_behind_reachable_release_tags() -> None:
    parsed_version, _ = _read_pyproject_version()
    match = SEMVER_RE.match(parsed_version)
    assert match is not None
    current = tuple(int(part) for part in match.groups())
    release_versions = []
    for tag in _git_tags("tag", "--merged", "HEAD", "--list", "v*"):
        tag_match = RELEASE_TAG_RE.match(tag)
        if tag_match:
            release_versions.append((tag, tuple(int(part) for part in tag_match.groups())))
    if not release_versions:
        pytest.skip("no reachable vX.Y.Z release tags")
    latest_tag, latest_version = max(release_versions, key=lambda item: item[1])
    assert current >= latest_version, (
        f"pyproject.toml version {parsed_version} is behind reachable release tag {latest_tag}"
    )
