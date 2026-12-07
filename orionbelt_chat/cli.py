# SPDX-FileCopyrightText: RALFORION d.o.o.
#
# SPDX-License-Identifier: BUSL-1.1

"""Console entry point for the ``orionbelt-chat`` command.

Chainlit resolves ``public/``, ``chainlit.md`` and ``.chainlit/config.toml``
relative to ``CHAINLIT_APP_ROOT`` (defaulting to the working directory) and
writes into that directory at runtime — uploaded files land in ``.files/``, and
missing config/markdown are regenerated from Chainlit's own defaults. An
installed package lives in ``site-packages``, which is neither a sane nor a
reliably writable place for any of that.

So this shim picks a writable app root, seeds it with the assets the wheel
ships, and then hands off to Chainlit's own ``run`` command — every flag it
accepts (``--port``, ``--host``, ``--headless``, ``-w`` …) passes straight
through.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import sys
from pathlib import Path

_PACKAGE_ROOT = Path(__file__).resolve().parent

#: Chainlit's target module — the file holding the @cl decorators.
APP_MODULE = _PACKAGE_ROOT / "app.py"

#: Where the app root lands when neither environment variable is set.
DEFAULT_APP_ROOT = Path.home() / ".orionbelt-chat"

#: SHA-256 of every ``chainlit.md`` a release has seeded into an app root, the
#: current one included (a test enforces that). A copy that matches one of them
#: was put there by the launcher and never edited, so an upgrade replaces it;
#: any other content is the user's and stays. Add the new hash whenever
#: ``chainlit.md`` changes, and keep the old ones.
_SHIPPED_README_SHA256 = frozenset(
    {
        # 1.5.0 to 1.10.0, every release before this list existed.
        "ece473fec1c904ce439e92b29fc4c6e156bb72f36ded8437e60dcab7e15c8c9d",
        # The trademark notice says where OrionBelt is registered (#127).
        "43d1a99049c03ab501ce502acda518e13d78a0fb13f33d0b270bdc4572bf238f",
    }
)


def _app_root() -> Path:
    """Return the directory Chainlit should treat as the app root.

    ``CHAINLIT_APP_ROOT`` wins because Chainlit itself honours it, so anyone
    who already sets it keeps the behaviour they expect.
    """
    for var in ("CHAINLIT_APP_ROOT", "ORIONBELT_CHAT_HOME"):
        value = os.environ.get(var, "").strip()
        if value:
            return Path(value).expanduser().resolve()
    return DEFAULT_APP_ROOT


def _seed(root: Path, *, refresh_readme: bool = False) -> bool:
    """Populate *root* with the assets this package ships.

    ``public/`` is refreshed on every launch: it is app-owned UI keyed to the
    installed version (``header.js`` carries the version banner), so a stale
    copy left behind by an upgrade would misreport what is running.
    ``chainlit.md`` follows upgrades unless it was edited (see
    :func:`_seed_readme`), and ``.chainlit/config.toml`` is copied only when
    absent, so local edits survive.

    Returns True when an edited ``chainlit.md`` was kept although the package
    ships different content.
    """
    root.mkdir(parents=True, exist_ok=True)

    public_dst = root / "public"
    public_dst.mkdir(exist_ok=True)
    for asset in (_PACKAGE_ROOT / "public").iterdir():
        if asset.is_file():
            shutil.copyfile(asset, public_dst / asset.name)
        elif asset.is_dir() and asset.name != "__pycache__":
            # `elements/` holds Chainlit custom elements (the MCP elicitation form).
            shutil.copytree(asset, public_dst / asset.name, dirs_exist_ok=True)

    kept_edited_readme = _seed_readme(root / "chainlit.md", force=refresh_readme)

    config = root / ".chainlit" / "config.toml"
    if not config.exists():
        config.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(_PACKAGE_ROOT / "chainlit_config.toml", config)

    return kept_edited_readme


def _seed_readme(markdown: Path, *, force: bool) -> bool:
    """Bring *markdown* up to the packaged ``chainlit.md`` unless it was edited.

    A missing file, or one that a release seeded and nobody changed, is
    replaced; an edited one is replaced only when *force* is set. Returns True
    when an edited copy that differs from the packaged one was kept.
    """
    packaged = (_PACKAGE_ROOT / "chainlit.md").read_bytes()
    try:
        current = markdown.read_bytes()
    except FileNotFoundError:
        current = None

    if current == packaged:
        return False
    if current is None or force or hashlib.sha256(current).hexdigest() in _SHIPPED_README_SHA256:
        markdown.write_bytes(packaged)
        return False
    return True


def main(argv: list[str] | None = None) -> int:
    """Seed the app root, then run Chainlit against the packaged app."""
    args = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    parser.add_argument("--refresh-readme", action="store_true")
    options, args = parser.parse_known_args(args)

    if args and args[0] in ("--version", "-V"):
        from . import __version__

        print(f"orionbelt-chat {__version__}")
        return 0

    showing_help = "--help" in args
    if showing_help:
        print(
            "Launcher option:\n"
            "  --refresh-readme  Replace the app-root chainlit.md with the packaged copy.\n"
        )

    root = _app_root()
    kept_edited_readme = _seed(root, refresh_readme=options.refresh_readme and not showing_help)
    if kept_edited_readme and not showing_help:
        print(
            f"orionbelt-chat: keeping the edited {root / 'chainlit.md'}; start "
            "with --refresh-readme to replace it with the copy this version ships.",
            file=sys.stderr,
        )
    # Must be set before chainlit.config is imported: it snapshots the app root
    # into module-level constants (public_dir, config_dir) at import time.
    os.environ["CHAINLIT_APP_ROOT"] = str(root)

    from chainlit.cli import cli as chainlit_cli

    # standalone_mode=False returns instead of calling sys.exit, so the console
    # script owns the exit code.
    chainlit_cli(
        args=["run", str(APP_MODULE), *args],
        prog_name="orionbelt-chat",
        standalone_mode=False,
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
