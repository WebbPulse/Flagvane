"""Tests for the SDK's version constant."""

from importlib.metadata import version

import flagvane


def test_version_matches_the_installed_distribution() -> None:
    """The exported version equals the version the package was installed as."""
    assert flagvane.__version__ == version("flagvane")
