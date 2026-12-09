"""Fail when a built wheel declares a runtime dependency that is not gated behind an extra.

The SDK's base install must pull in nothing beyond the standard library, so every
``Requires-Dist`` entry in the wheel's metadata must apply only when an extra is requested.

Usage: ``python scripts/check_wheel_requires.py dist/*.whl``
"""

from __future__ import annotations

import re
import sys
import zipfile
from email.parser import Parser
from pathlib import Path
from typing import Final

METADATA_SUFFIX: Final = ".dist-info/METADATA"
EXTRA_MARKER: Final = re.compile(r"\bextra\s*==")
OR_OPERATOR: Final = re.compile(r"\bor\b")


def is_extra_gated(requirement: str) -> bool:
    """Report whether a requirement applies only when an extra is requested.

    A marker is gated when every ``or`` alternative of it tests ``extra ==``.

    Args:
        requirement: One ``Requires-Dist`` value, such as ``pkg>=1; extra == "x"``.

    Returns:
        Whether the requirement is gated behind an extra.
    """
    _, _, marker = requirement.partition(";")
    alternatives = OR_OPERATOR.split(marker)
    return bool(marker.strip()) and all(EXTRA_MARKER.search(alternative) for alternative in alternatives)


def ungated_requirements(wheel: Path) -> list[str]:
    """List a wheel's runtime requirements that apply to the base install.

    Args:
        wheel: The wheel file.

    Returns:
        The ``Requires-Dist`` values not gated behind an extra.

    Raises:
        ValueError: When the wheel does not hold exactly one METADATA file.
    """
    with zipfile.ZipFile(wheel) as archive:
        names = [name for name in archive.namelist() if name.endswith(METADATA_SUFFIX) and name.count("/") == 1]
        if len(names) != 1:
            message = f"{wheel} holds {len(names)} METADATA files, expected 1"
            raise ValueError(message)
        metadata = Parser().parsestr(archive.read(names[0]).decode("utf-8"))
    return [requirement for requirement in metadata.get_all("Requires-Dist") or [] if not is_extra_gated(requirement)]


def main(arguments: list[str]) -> int:
    """Check every wheel named on the command line.

    Args:
        arguments: Wheel paths.

    Returns:
        ``0`` when every wheel's runtime requirements are extra-gated, otherwise ``1``.
    """
    if not arguments:
        sys.stderr.write("usage: check_wheel_requires.py WHEEL [WHEEL ...]\n")
        return 1
    failed = False
    for argument in arguments:
        wheel = Path(argument)
        ungated = ungated_requirements(wheel)
        for requirement in ungated:
            sys.stderr.write(f"{wheel.name}: runtime dependency not gated behind an extra: {requirement}\n")
        if not ungated:
            sys.stdout.write(f"{wheel.name}: no runtime dependencies outside extras\n")
        failed = failed or bool(ungated)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
