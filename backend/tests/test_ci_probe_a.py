"""Deliberately failing tests for a CI probe, file a."""


def test_probe_a_fails() -> None:
    """Fail on purpose."""
    assert "probe-a" == "fixed"


def test_probe_a_passes_after_the_failure() -> None:
    """Show that the run carries on after a failure."""
    assert "probe-a".endswith("a")
