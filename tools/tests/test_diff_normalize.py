from __future__ import annotations

from tools import diff_normalize


def test_nfc_normalization():
    # 'ü' als U+00FC vs. U+0075 + U+0308.
    composed = "über"
    decomposed = "über"
    assert diff_normalize.normalize(composed) == diff_normalize.normalize(decomposed)


def test_nbsp_variants_become_space():
    text = " Foo Bar Baz"
    out = diff_normalize.normalize(text)
    assert " " not in out
    assert " " not in out
    assert " " not in out
    assert out == " Foo Bar Baz\n"


def test_crlf_to_lf():
    assert diff_normalize.normalize("a\r\nb\r\nc") == "a\nb\nc\n"
    assert diff_normalize.normalize("a\rb") == "a\nb\n"


def test_trailing_whitespace_stripped():
    assert diff_normalize.normalize("foo   \nbar\t\t\n") == "foo\nbar\n"


def test_multiple_blank_lines_collapsed():
    assert diff_normalize.normalize("a\n\n\n\nb") == "a\n\nb\n"


def test_ends_with_exactly_one_newline():
    assert diff_normalize.normalize("a") == "a\n"
    assert diff_normalize.normalize("a\n") == "a\n"
    assert diff_normalize.normalize("a\n\n\n") == "a\n"


def test_idempotent():
    sample = "  über \r\nfoo \n\n\n\n bar  baz\n\n"
    once = diff_normalize.normalize(sample)
    twice = diff_normalize.normalize(once)
    assert once == twice


def test_is_meaningful_change_detects_only_cosmetic_as_unchanged():
    old = "§ 1\n\nAbsatz eins."
    new = "§ 1  \n\n\nAbsatz eins.\n"  # nur whitespace-Differenzen
    assert not diff_normalize.is_meaningful_change(old, new)


def test_is_meaningful_change_detects_real_diff():
    old = "§ 1\n\nAbsatz eins."
    new = "§ 1\n\nAbsatz eins ist geändert."
    assert diff_normalize.is_meaningful_change(old, new)


def test_is_meaningful_change_unicode_normalization():
    old = "über"  # NFC
    new = "über"  # NFD
    assert not diff_normalize.is_meaningful_change(old, new)
