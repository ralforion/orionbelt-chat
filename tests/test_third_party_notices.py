# SPDX-FileCopyrightText: RALFORION d.o.o.
#
# SPDX-License-Identifier: BUSL-1.1

"""How scripts/third_party_notices.py reads this project's own licence.

The notice's first sentence states what the project itself is under, derived
from pyproject's `license`. That value can name a partial licence beside the
main one (`BUSL-1.1 AND LicenseRef-RALFORION-Logo`), and the sentence has to
say which files it covers rather than drop it or refuse to build.
"""

import importlib.util
import sys
import tomllib
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "third_party_notices.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("third_party_notices", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    # Registered first: dataclasses resolves annotations through sys.modules.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


notices = _load_script()


class TestParseProjectLicense:
    def test_a_single_licence(self):
        licence = notices.parse_project_license("BUSL-1.1")
        assert licence == notices.ProjectLicense("BUSL-1.1", "Business Source License 1.1")

    def test_the_legacy_text_table(self):
        licence = notices.parse_project_license({"text": "BUSL-1.1"})
        assert licence.identifier == "BUSL-1.1"
        assert licence.partial == ()

    def test_a_partial_licence_beside_the_main_one(self):
        licence = notices.parse_project_license("BUSL-1.1 AND LicenseRef-RALFORION-Logo")
        assert licence.identifier == "BUSL-1.1"
        assert licence.partial == ("LicenseRef-RALFORION-Logo",)

    @pytest.mark.parametrize(
        "expression",
        [
            "BUSL-1.1 OR Apache-2.0",
            "(BUSL-1.1 AND LicenseRef-RALFORION-Logo)",
            "Apache-2.0 WITH LLVM-exception",
        ],
    )
    def test_refuses_what_the_sentence_cannot_say(self, expression):
        with pytest.raises(SystemExit):
            notices.parse_project_license(expression)

    def test_refuses_a_partial_licence_it_cannot_describe(self):
        with pytest.raises(SystemExit, match="PARTIAL_LICENSES"):
            notices.parse_project_license("BUSL-1.1 AND LicenseRef-Unknown")

    def test_refuses_an_unknown_main_licence(self):
        with pytest.raises(SystemExit, match="BSL-1.1"):
            notices.parse_project_license("BSL-1.1")

    def test_refuses_no_licence(self):
        with pytest.raises(SystemExit):
            notices.parse_project_license(None)

    def test_reads_this_projects_pyproject(self):
        declared = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))[
            "project"
        ]["license"]
        assert notices.project_license() == notices.parse_project_license(declared)


class TestOwnLicenseSentence:
    def test_a_single_licence_reads_as_before(self):
        licence = notices.parse_project_license("BUSL-1.1")
        assert notices.own_license_sentence("OrionBelt Chat", licence) == (
            "OrionBelt Chat itself is licensed under the [Business Source License "
            "1.1](LICENSE). This file covers the third-party packages it depends on "
            "and reproduces the attribution each one requires."
        )

    def test_names_the_files_a_partial_licence_covers(self):
        licence = notices.parse_project_license("BUSL-1.1 AND LicenseRef-RALFORION-Logo")
        sentence = notices.own_license_sentence("OrionBelt Chat", licence)
        assert sentence.startswith(
            "OrionBelt Chat itself is licensed under the [Business Source License "
            "1.1](LICENSE), except its logo files, which are all rights reserved "
            "([LicenseRef-RALFORION-Logo](LICENSES/LicenseRef-RALFORION-Logo.txt))."
        )

    def test_every_partial_licence_links_to_its_text(self):
        for ref in notices.PARTIAL_LICENSES:
            assert (REPO_ROOT / "LICENSES" / f"{ref}.txt").is_file(), ref
