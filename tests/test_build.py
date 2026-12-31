"""What people install: the same code, with the exact versions of all libraries that were tested."""

from __future__ import annotations

import importlib.util
import tomllib
from pathlib import Path
from types import ModuleType

import pytest
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet

from nodoscope import launch

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "packages" / "nodoscope" / "pyproject.toml"
WINDOWS = {
    "sys_platform": "win32",
    "platform_machine": "AMD64",
    "python_version": "3.14",
    "python_full_version": "3.14.1",
}


@pytest.fixture(scope="module")
def build() -> ModuleType:
    spec = importlib.util.spec_from_file_location("build", ROOT / "scripts" / "build.py")
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    return build


@pytest.fixture(scope="module")
def published(build: ModuleType) -> dict:
    return tomllib.loads(build.with_tested_versions(APP.read_text(encoding="utf-8")))


def test_every_library_has_one_version(published: dict) -> None:
    ours = {
        Requirement(line).name for line in tomllib.loads(APP.read_text(encoding="utf-8"))["project"]["dependencies"]
    }
    pinned = {need.name: need for need in map(Requirement, published["project"]["dependencies"])}
    assert ours <= set(pinned) and len(pinned) > 40  # also the libraries of the libraries
    for need in pinned.values():
        (version,) = need.specifier
        assert version.operator == "==" and "*" not in version.version
    changed = {"dependencies", "requires-python"}
    before = tomllib.loads(APP.read_text(encoding="utf-8"))
    assert {key for key in before["project"] if before["project"][key] != published["project"][key]} == changed
    assert {**published, "project": 0} == {**before, "project": 0}


@pytest.mark.parametrize(
    ("computer", "complete"),
    [
        ({}, True),
        ({"python_version": "3.12"}, True),
        ({"sys_platform": "linux", "platform_machine": "aarch64"}, True),
        ({"sys_platform": "darwin", "platform_machine": "arm64"}, True),
        ({"sys_platform": "darwin", "platform_machine": "x86_64", "python_version": "3.13"}, True),
        ({"python_version": "3.15"}, False),
        ({"platform_machine": "ARM64"}, False),
        ({"sys_platform": "darwin", "platform_machine": "x86_64"}, False),
    ],
)
def test_where_a_library_is_missing_only_uv_is_installed(published: dict, computer: dict, complete: bool) -> None:
    needs = map(Requirement, published["project"]["dependencies"])
    names = {need.name for need in needs if need.marker is None or need.marker.evaluate({**WINDOWS, **computer})}
    assert {"numpy", "onnxruntime", "scikit-image", "nodoscope-sdk", "uv"} <= names if complete else names == {"uv"}


def test_what_makes_the_packages_is_known(build: ModuleType) -> None:
    """It could put anything into them."""
    exported = build.export(build.BUILDERS)
    exact = {line.split()[0] for line in exported.splitlines() if not line.startswith(" ")}
    assert {name.partition("==")[0] for name in exact} >= {"hatchling", "packaging", "pathspec", "pluggy"}
    assert exported.count("--hash=sha256:") >= len(exact)
    settings = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["uv"]
    assert set(settings["build-constraint-dependencies"]) == exact


def test_the_supported_versions_are_the_same_everywhere() -> None:
    oldest, newest = launch.OLDEST, launch.NEWEST
    supported = f">={oldest[0]}.{oldest[1]},<{newest[0]}.{newest[1] + 1}"
    for file in (APP, ROOT / "pyproject.toml"):
        assert tomllib.loads(file.read_text(encoding="utf-8"))["project"]["requires-python"] == supported
    assert f"python_version < '{newest[0]}.{newest[1] + 1}'" in (ROOT / "scripts" / "build.py").read_text(
        encoding="utf-8"
    )
    intel = f"python_version < '{launch.NEWEST_ON_INTEL_MACS[0]}.{launch.NEWEST_ON_INTEL_MACS[1] + 1}'"
    assert intel in (ROOT / "scripts" / "build.py").read_text(encoding="utf-8")
    assert SpecifierSet(supported).contains((ROOT / ".python-version").read_text().strip())


def test_the_packages_carry_the_licence_and_the_notices() -> None:
    for file in ("nodoscope/LICENSE", "nodoscope/NOTICE", "nodoscope-sdk/LICENSE"):
        assert (ROOT / "packages" / file).read_bytes() == (ROOT / Path(file).name).read_bytes(), file
