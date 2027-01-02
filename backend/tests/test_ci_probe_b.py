"""Deliberately failing tests for a CI probe, file b."""


def test_probe_b_fails() -> None:
    """Fail on purpose."""
    assert "probe-b" == "fixed"


def test_probe_b_passes_after_the_failure() -> None:
    """Show that the run carries on after a failure."""
    assert "probe-b".endswith("b")
