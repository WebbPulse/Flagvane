"""Tests of the CI check that keeps runtime dependencies out of the base install."""

from __future__ import annotations

import zipfile
from typing import TYPE_CHECKING

import pytest

from scripts.check_wheel_requires import is_extra_gated, main, ungated_requirements

if TYPE_CHECKING:
    from pathlib import Path


def _wheel(directory: Path, *requires: str) -> Path:
    """Write a minimal wheel whose metadata declares the given requirements.

    Args:
        directory: Where to write it.
        *requires: The ``Requires-Dist`` values.

    Returns:
        The wheel's path.
    """
    path = directory / "flagvane-0.0.0-py3-none-any.whl"
    lines = ["Metadata-Version: 2.4", "Name: flagvane", "Version: 0.0.0", *(f"Requires-Dist: {r}" for r in requires)]
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("flagvane/__init__.py", "")
        archive.writestr("flagvane-0.0.0.dist-info/METADATA", "\n".join(lines) + "\n")
    return path


@pytest.mark.parametrize(
    ("requirement", "gated"),
    [
        ('openfeature-sdk>=0.8; extra == "openfeature"', True),
        ("httpx; extra=='http'", True),
        ('a; extra == "x" and python_version < "3.11"', True),
        ("requests>=2", False),
        ('typing-extensions; python_version < "3.11"', False),
        ('a; extra == "x" or python_version < "3.11"', False),
    ],
)
def test_classifies_requirements(requirement: str, *, gated: bool) -> None:
    """Only requirements whose every marker alternative names an extra are gated."""
    assert is_extra_gated(requirement) is gated


def test_passes_a_wheel_whose_dependencies_are_all_extras(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A wheel with only extra-gated requirements passes."""
    wheel = _wheel(tmp_path, 'openfeature-sdk>=0.8; extra == "openfeature"')
    assert main([str(wheel)]) == 0
    assert "no runtime dependencies" in capsys.readouterr().out


def test_fails_a_wheel_with_a_runtime_dependency(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A wheel declaring an ungated requirement fails and names it."""
    wheel = _wheel(tmp_path, "requests>=2", 'openfeature-sdk; extra == "openfeature"')
    assert ungated_requirements(wheel) == ["requests>=2"]
    assert main([str(wheel)]) == 1
    assert "requests>=2" in capsys.readouterr().err


def test_fails_without_arguments() -> None:
    """Running with no wheel is an error rather than a silent pass."""
    assert main([]) == 1


def test_rejects_a_wheel_without_metadata(tmp_path: Path) -> None:
    """A wheel with no METADATA file is reported as invalid."""
    path = tmp_path / "broken.whl"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("flagvane/__init__.py", "")
    with pytest.raises(ValueError, match="0 METADATA files"):
        ungated_requirements(path)
