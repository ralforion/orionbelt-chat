# SPDX-FileCopyrightText: RALFORION d.o.o.
#
# SPDX-License-Identifier: BUSL-1.1

"""The version the app states — in every provenance record — is the code's own.

An editable install keeps the version it was installed with through every
later bump, until the environment is synced again; the caption under a chart
then named a release older than the code drawing it.
"""

import re
import tomllib
from importlib.metadata import version as installed_version
from pathlib import Path

import pytest

import orionbelt_chat
from orionbelt_chat import provenance

REPO_ROOT = Path(__file__).resolve().parent.parent
PYPROJECT = REPO_ROOT / "pyproject.toml"
HEADER_JS = REPO_ROOT / "orionbelt_chat" / "public" / "header.js"

pytestmark = pytest.mark.skipif(not PYPROJECT.is_file(), reason="not a source checkout")


def declared() -> str:
    return tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]["version"]


def test_a_checkout_states_its_pyproject_version():
    assert orionbelt_chat.__version__ == declared()


def test_provenance_records_state_it():
    assert provenance.APP_VERSION == declared()
    assert provenance.provenance_record()["producer"] == f"OrionBelt Chat v{declared()}"


def test_the_header_states_it_too():
    # release.yml holds the header to the tag; this catches a drift on the PR.
    match = re.search(r'var VERSION = "v([^"]+)"', HEADER_JS.read_text(encoding="utf-8"))
    assert match and match.group(1) == declared()


def test_stale_installed_metadata_is_not_believed(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "orionbelt-chat"\nversion = "9.9.9"\n', encoding="utf-8"
    )
    assert orionbelt_chat._version(tmp_path) == "9.9.9"


@pytest.mark.parametrize(
    "pyproject",
    [None, '[project]\nname = "something-else"\nversion = "0.1.0"\n', "not toml ["],
)
def test_without_its_own_pyproject_the_installed_version_counts(tmp_path, pyproject):
    if pyproject is not None:
        (tmp_path / "pyproject.toml").write_text(pyproject, encoding="utf-8")
    assert orionbelt_chat._version(tmp_path) == installed_version("orionbelt-chat")
