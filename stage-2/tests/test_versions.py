"""Stage 2 version equivalence, order and grammar (L210–L245)."""
import pytest

from app.versions import key


@pytest.mark.parametrize("ecosystem, ordered", [
    ("plain", ["0.0.0", "0.9.999999999", "0.10.0", "1.0.0"]),
    ("wren", ["1.0.0--", "1.0.0-0a", "1.0.0-Z", "1.0.0-a", "1.0.0-a.a",
              "1.0.0-a.0", "1.0.0-z", "1.0.0-0", "1.0.0-9", "1.0.0-10",
              "1.0.0", "1.0.1-0"]),
    ("heron", ["1.dev0", "1a0", "1b0", "1rc2", "1rc10", "1", "1.0.post0",
               "1.0.0.0.1.dev0", "1!0", "10!0"]),
    ("crane", ["0", "1~~", "1~rc9", "1~rc10", "1-~", "1", "1-9", "1-10",
               "1-A", "1-Z", "1-a", "1-.", "1-+", "1a~", "1a", "1a1", "1aa",
               "1.", "1+", "9", "10", "1:0"]),
])
def test_order(ecosystem, ordered):
    keys = [key(ecosystem, text) for text in ordered]
    assert all(a < b for a, b in zip(keys, keys[1:]))


@pytest.mark.parametrize("ecosystem, aliases", [
    ("wren", ["1.0.0-a", "1.0.0-a+01", "1.0.0-a+1234567890.ab-9"]),
    ("heron", ["1", "0!1.0", "1.0.0.0.0"]),
    ("crane", ["01", "0:1", "1-000"]),
    ("crane", ["1.2a", "01.02a0", "0:1.2a00-0"]),
    ("crane", ["1-a", "1-a000"]),
])
def test_aliases_are_one_key(ecosystem, aliases):
    assert len({key(ecosystem, alias) for alias in aliases}) == 1


@pytest.mark.parametrize("ecosystem, invalid", [
    ("plain", ["0", "0.0", "0.0.0+x", "0.0.00"]),
    ("wren", ["1.0.0-", "1.0.0+", "1.0.0-01", "1.0.0-1234567890", "1.0.0-a..b",
              "1.0.0-a.", "1.0.0-rc+.", "1.0.0+a++b", "1.0.0+_x", "01.0.0"]),
    ("heron", ["1.0.0.0.0.0", "00!1", "1.01", "1.", "1.0.rc1", "1post1", "1rc",
               "1a01", "1.dev", "1rc0.post1", "1a1234567890", "1234567890!0"]),
    ("crane", ["a1", "01:1", "1:", ":1", "1-", "1-0-0", "1-a:b", "1_0", "1a1234567890",
               "1234567890", "1-0000000000", "1234567890:1"]),
])
def test_invalid(ecosystem, invalid):
    for text in invalid + [None, True, [], {}, 42, "", "١.0.0", "1.0.0\n", " 1.0.0"]:
        with pytest.raises(ValueError):
            key(ecosystem, text)


def test_version_length():
    assert key("wren", "1.0.0+" + "a" * 58) == key("wren", "1.0.0")
    with pytest.raises(ValueError):
        key("wren", "1.0.0+" + "a" * 59)
