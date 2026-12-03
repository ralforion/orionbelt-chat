# SPDX-FileCopyrightText: RALFORION d.o.o.
#
# SPDX-License-Identifier: BUSL-1.1

"""The ® stands only in the notice that says where OrionBelt is registered.

The word mark is an EU trade mark only, and the app and its README are read
everywhere: a bare ® claims a registration wherever it is read. So the sign
appears in the notice, which names the register and the owners, and nowhere
else that the app shows.
"""

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
PACKAGE = REPO_ROOT / "orionbelt_chat"

NOTICE = (
    "OrionBelt® is a trademark registered in the European Union "
    "(EUTM 019338987), owned by Ralf Becher and RALFORION d.o.o."
)

# The sign written out, or escaped as Markdown, HTML, JavaScript or Python would.
REGISTERED = re.compile(
    r"®|&reg;|&#174;|&#xae;|\\u00ae|\\xae|\\N\{REGISTERED SIGN\}", re.IGNORECASE
)

# The README's footer, the Readme panel and the page footer.
NOTICE_FILES = [
    REPO_ROOT / "README.md",
    PACKAGE / "chainlit.md",
    PACKAGE / "public" / "header.js",
]


@pytest.mark.parametrize("path", NOTICE_FILES, ids=lambda path: path.name)
def test_the_notice_says_where_the_mark_is_registered(path):
    if not path.is_file():
        pytest.skip("not a source checkout")
    text = path.read_text(encoding="utf-8")
    assert NOTICE in text
    assert len(REGISTERED.findall(text)) == 1, "every ® needs that notice"


def test_nothing_else_the_app_shows_carries_a_registration_mark():
    """Titles, the welcome message, prompts and config have no room for the notice."""
    offenders = [
        str(path.relative_to(PACKAGE))
        for path in sorted(PACKAGE.rglob("*"))
        if path.suffix in {".py", ".md", ".js", ".jsx", ".css", ".toml"}
        and path not in NOTICE_FILES
        and REGISTERED.search(path.read_text(encoding="utf-8"))
    ]
    assert not offenders, f"® outside the notice: {offenders}"
