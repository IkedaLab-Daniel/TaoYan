import pytest
from pydantic import ValidationError

from taoyan.tools.results import CheckResult, DnsData, clean


def test_clean():
    assert clean("a\x1b[31mb\u202ec").value == "a[31mbc"
    assert len(clean("x" * 999).value) == 256
    assert clean("x").untrusted is True


@pytest.mark.parametrize("raw", ["\n", "\x00", "\x9b", "\u200b", "\u2028", "\ud800", "\ue000"])
def test_clean_strips(raw):
    assert clean(f"a{raw}b").value == "ab"


def test_result_survives_json():
    r = CheckResult(number=1, check="dns_lookup", status="ok", detail="",
                    data=DnsData(host={"A": [clean("8.8.8.8")]}, zone_name=None, zone={}))
    assert CheckResult.model_validate_json(r.model_dump_json()) == r


def test_unknown_status_is_refused():
    with pytest.raises(ValidationError):
        CheckResult(number=1, check="dns_lookup", status="fine", detail="", data=None)
