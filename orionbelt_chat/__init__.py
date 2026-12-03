# SPDX-FileCopyrightText: RALFORION d.o.o.
#
# SPDX-License-Identifier: BUSL-1.1

"""OrionBelt Chat - Chainlit + Pydantic AI chat client for OrionBelt Analytics."""

import tomllib
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _pkg_version
from pathlib import Path

_DISTRIBUTION = "orionbelt-chat"


def _version(checkout: Path = Path(__file__).resolve().parent.parent) -> str:
    """The version of this code: a source checkout's pyproject.toml, else the installed one.

    Every AI Act provenance record states it, so it must never be stale. The
    installed metadata can be: an editable or source install records the
    version it had when installed and keeps it through every later bump until
    the environment is synced again. pyproject.toml is what the release checks
    hold to the tag, so a checkout (and the Docker image, built from one)
    reads it there. A wheel has no pyproject.toml beside the package, and its
    metadata is exact.
    """
    try:
        project = tomllib.loads((checkout / "pyproject.toml").read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        project = {}
    declared = project.get("project", {})
    if declared.get("name") == _DISTRIBUTION and isinstance(declared.get("version"), str):
        return str(declared["version"])
    try:
        return _pkg_version(_DISTRIBUTION)
    except PackageNotFoundError:  # pragma: no cover - neither a checkout nor installed
        return "unknown"


__version__ = _version()

__all__ = ["__version__"]
