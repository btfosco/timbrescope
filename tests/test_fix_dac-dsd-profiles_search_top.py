"""The MEASURED table's comment names the search's last level as the code has it (SEARCH_TOP_DB)."""
import re
from pathlib import Path

from dac.dsd import profiles as P


def test_measured_comment_names_the_search_top_as_searched():
    text = Path(P.__file__).read_text(encoding="utf-8")
    m = re.search(r"SEARCH_TOP_DB \(\+([0-9.]+) dB SA-CD\)", text)
    assert m, "the MEASURED comment no longer names SEARCH_TOP_DB's level"
    assert float(m.group(1)) == round(P.SEARCH_TOP_DB, 2) == 3.6
