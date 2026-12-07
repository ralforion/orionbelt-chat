# SPDX-FileCopyrightText: RALFORION d.o.o.
#
# SPDX-License-Identifier: BUSL-1.1

"""The launcher keeps the Readme panel current without losing local edits."""

import hashlib
import sys
from types import ModuleType
from unittest.mock import Mock

import pytest

from orionbelt_chat import cli


@pytest.mark.parametrize("refresh", [False, True])
def test_readme_refresh_preserves_config_and_passes_server_flags(tmp_path, monkeypatch, refresh):
    root = tmp_path / "app"
    cli._seed(root)
    markdown = root / "chainlit.md"
    config = root / ".chainlit" / "config.toml"
    markdown.write_text("Locally customized Readme", encoding="utf-8")
    config.write_text("# Locally customized config", encoding="utf-8")
    monkeypatch.setenv("CHAINLIT_APP_ROOT", str(root))

    server = Mock()
    chainlit_cli = ModuleType("chainlit.cli")
    chainlit_cli.cli = server
    monkeypatch.setitem(sys.modules, "chainlit.cli", chainlit_cli)

    args = ["--port", "8765", "--headless"]
    if refresh:
        args.append("--refresh-readme")
    assert cli.main(args) == 0

    expected = (
        (cli._PACKAGE_ROOT / "chainlit.md").read_text(encoding="utf-8")
        if refresh
        else "Locally customized Readme"
    )
    assert markdown.read_text(encoding="utf-8") == expected
    assert config.read_text(encoding="utf-8") == "# Locally customized config"
    server.assert_called_once_with(
        args=["run", str(cli.APP_MODULE), "--port", "8765", "--headless"],
        prog_name="orionbelt-chat",
        standalone_mode=False,
    )


@pytest.mark.parametrize("informational_flag", ["--help", "--version"])
def test_help_and_version_do_not_replace_custom_readme(tmp_path, monkeypatch, informational_flag):
    markdown = tmp_path / "chainlit.md"
    markdown.write_text("Locally customized Readme", encoding="utf-8")
    monkeypatch.setenv("CHAINLIT_APP_ROOT", str(tmp_path))
    chainlit_cli = ModuleType("chainlit.cli")
    chainlit_cli.cli = Mock()
    monkeypatch.setitem(sys.modules, "chainlit.cli", chainlit_cli)

    assert cli.main(["--refresh-readme", informational_flag]) == 0
    assert markdown.read_text(encoding="utf-8") == "Locally customized Readme"


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_packaged_readme_is_a_listed_release_copy():
    # A changed chainlit.md must add its hash, or the next upgrade would take
    # this release's untouched copies for edited ones and keep them.
    packaged = (cli._PACKAGE_ROOT / "chainlit.md").read_bytes()
    assert _sha256(packaged) in cli._SHIPPED_README_SHA256


def test_unedited_copy_from_an_earlier_release_is_replaced(tmp_path, monkeypatch):
    earlier = b"# Readme as an earlier release shipped it\n"
    monkeypatch.setattr(
        cli, "_SHIPPED_README_SHA256", cli._SHIPPED_README_SHA256 | {_sha256(earlier)}
    )
    markdown = tmp_path / "chainlit.md"
    markdown.write_bytes(earlier)

    assert cli._seed(tmp_path) is False
    assert markdown.read_bytes() == (cli._PACKAGE_ROOT / "chainlit.md").read_bytes()


def test_edited_copy_is_kept_and_reported(tmp_path):
    markdown = tmp_path / "chainlit.md"
    markdown.write_text("Locally customized Readme", encoding="utf-8")

    assert cli._seed(tmp_path) is True
    assert markdown.read_text(encoding="utf-8") == "Locally customized Readme"


def test_missing_or_current_copy_is_not_reported(tmp_path):
    assert cli._seed(tmp_path) is False  # created
    assert cli._seed(tmp_path) is False  # already the packaged copy


@pytest.mark.parametrize(
    ("readme", "flags", "notice"),
    [
        ("edited", [], True),
        ("edited", ["--refresh-readme"], False),
        ("edited", ["--help"], False),
        ("packaged", [], False),
    ],
)
def test_launch_notice_only_for_a_kept_edited_copy(
    tmp_path, monkeypatch, capsys, readme, flags, notice
):
    markdown = tmp_path / "chainlit.md"
    if readme == "edited":
        markdown.write_text("Locally customized Readme", encoding="utf-8")
    monkeypatch.setenv("CHAINLIT_APP_ROOT", str(tmp_path))
    chainlit_cli = ModuleType("chainlit.cli")
    chainlit_cli.cli = Mock()
    monkeypatch.setitem(sys.modules, "chainlit.cli", chainlit_cli)

    assert cli.main(flags) == 0
    assert ("--refresh-readme to replace it" in capsys.readouterr().err) is notice
