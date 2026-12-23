"""Tests par propriétés (Hypothesis) : des règles qui doivent être vraies pour TOUTE entrée."""
import os
import tempfile
from pathlib import Path

import pytest

pytest.importorskip("hypothesis")
from hypothesis import assume, given, settings, strategies as st  # noqa: E402

from supcleaner import duplicates as dup  # noqa: E402
from supcleaner import uninstaller as un  # noqa: E402
from supcleaner.cleaning.browsers import is_whitelisted  # noqa: E402
from supcleaner.treemap_layout import squarify  # noqa: E402

sizes = st.lists(st.floats(min_value=0.01, max_value=1e6, allow_nan=False), min_size=1, max_size=40)


@given(sizes, st.floats(10, 2000), st.floats(10, 2000))
def test_treemap_fills_area_without_overlap(values, w, h):
    values = sorted(values, reverse=True)
    rects = squarify(values, 0, 0, w, h)
    total = sum(values)
    eps = 1e-6 * w * h           # tolérance relative : calcul en virgule flottante
    assert abs(sum(rw * rh for _, _, rw, rh in rects) - w * h) < max(eps, 1e-6)
    for v, (x, y, rw, rh) in zip(values, rects):
        assert abs(rw * rh - v / total * w * h) < max(eps, 1e-6)        # aire proportionnelle
        tol = 1e-9 * max(w, h)   # un « ulp » près : a + (b - a) n'est pas toujours exactement b
        assert x >= -tol and y >= -tol and x + rw <= w + tol and y + rh <= h + tol   # jamais hors cadre
    for i in range(len(rects)):                                         # aucun chevauchement
        for j in range(i + 1, len(rects)):
            x1, y1, w1, h1 = rects[i]; x2, y2, w2, h2 = rects[j]
            ox = min(x1 + w1, x2 + w2) - max(x1, x2)
            oy = min(y1 + h1, y2 + h2) - max(y1, y2)
            assert ox <= 1e-6 * w or oy <= 1e-6 * h


names = st.text(alphabet=st.characters(min_codepoint=32, max_codepoint=0x17F), max_size=40)


@given(names)
def test_norm_is_idempotent_and_clean(s):
    n = un.norm(s)
    assert un.norm(n) == n
    assert all(c.isalnum() or c == " " for c in n)
    assert n == n.strip() and "  " not in n


@given(names, names)
def test_name_keys_never_short_or_generic(name, publisher):
    for k in un.name_keys(un.Program(name=name, publisher=publisher)):
        assert len(k) >= 3 and k not in un.GENERIC


@given(st.lists(st.sampled_from(["opera", "gx", "stable", "beta", "browser", "x"]), min_size=1, max_size=6))
def test_strip_channels_never_empties(words):
    out = un.strip_channels(" ".join(words))
    assert out and out.split()[0] == words[0]


label = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789-", min_size=1, max_size=12)


@given(st.lists(label, min_size=2, max_size=4), label)
def test_cookie_whitelist_covers_subdomains_only(parts, other):
    domain = ".".join(parts)
    assert is_whitelisted(domain, [domain])
    assert is_whitelisted("." + domain, [domain])
    assert is_whitelisted(f"{other}.{domain}", [domain])
    assume(not (other + domain).endswith("." + domain) and other + domain != domain)
    assert not is_whitelisted(other + domain, [domain])                # « evilgoogle.com »


contents = st.lists(st.sampled_from([b"", b"a", b"ab", b"a" * 70_000, b"b" * 70_000, b"x" * 70_001]),
                    min_size=1, max_size=8)


@settings(max_examples=30)   # crée de vrais fichiers : plus lent sous Windows (antivirus)
@given(contents)
def test_duplicates_are_exactly_identical_nonempty_files(files):
    with tempfile.TemporaryDirectory() as d:
        for i, data in enumerate(files):
            Path(d, f"f{i}").write_bytes(data)
        groups, _ = dup.find([d], min_size=1)
        found = {}
        for g in groups:
            datas = {Path(f.path).read_bytes() for f in g.files}
            assert len(datas) == 1 and g.size > 0 and len(g.files) >= 2   # contenu identique, jamais vide
            found[datas.pop()] = len(g.files)
        expected = {c: files.count(c) for c in set(files) if c and files.count(c) >= 2}
        assert found == expected                                           # et aucun doublon oublié


def test_path_diff_html_highlights_difference():
    from supcleaner.pathdiff import path_diff_html
    a = os.path.join("C:", "Users", "s", "Documents", "Photos", "a.jpg")
    b = os.path.join("C:", "Users", "s", "Downloads", "a.jpg")
    import re
    html = path_diff_html([a, b])
    bold = re.findall(r"<b [^>]*>(.*?)</b>", html)
    grey = re.findall(r"<span [^>]*>(.*?)</span>", html)
    assert bold[0].startswith("Documents") and bold[1].startswith("Downloads")   # la différence
    assert all("Users" in g and "Documents" not in g for g in grey)              # la partie commune
