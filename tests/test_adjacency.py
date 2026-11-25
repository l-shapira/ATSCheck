"""Adjacency pair test: true keyword/wording pairs must be found, unrelated pairs must not (MiniLM)."""
import pytest
from ats_checker.adjacency import adjacent_keywords, phrases, AdjacencyError

POS = [("project management", "Acting as project manager for an OCC MRA"),
       ("mentor", "Coached 3 analysts on report design"),
       pytest.param("engineering best practices", "applying software engineering principles to a modular design",
                    marks=pytest.mark.xfail(reason="only Gemma found this pair; MiniLM scores 'best practices' vs "
                                                   "'principles' 0.39 < 0.50 floor. Gemma removed by owner 2026-10-19")),
       ("stakeholder management", "managed stakeholders across 20+ teams")]
NEG = [("deal execution", "analyzed insurance claim imagery"),
       ("financing workflows", "ran entitlement reviews"),
       ("mentor", "monitor endpoints"),
       ("cross-functional", "built vision models"),
       ("DCM", "deployed with Docker"),
       ("client servicing", "sealed SHA-256 manifests")]


@pytest.mark.parametrize("kw,line", POS)
def test_true_pairs_found(kw, line):
    assert kw in adjacent_keywords([kw], {kw: {kw}}, [line])


@pytest.mark.parametrize("kw,line", NEG)
def test_unrelated_pairs_rejected(kw, line):
    assert kw not in adjacent_keywords([kw], {kw: {kw}}, [line])


def test_partial_words_are_not_adjacency():
    assert "financing workflows" not in adjacent_keywords(["financing workflows"], {"financing workflows": {"financing workflows"}},
                                                          ["automated the workflow"])


def test_bad_inputs_raise():
    with pytest.raises(AdjacencyError):
        adjacent_keywords(["x"], {}, ["some text"])
    with pytest.raises(AdjacencyError):
        adjacent_keywords(["x"], {"x": {"x"}}, ["", "  "])
    with pytest.raises(AdjacencyError):
        phrases("not a list")


def test_shared_word_alone_is_not_adjacency():
    for kw, line in [("deal execution", "conditional execution and controlled escalation"),
                     ("client servicing", "client-side encryption keys")]:
        assert kw not in adjacent_keywords([kw], {kw: {kw}}, [line])


def test_comma_numbers_stay_whole():
    assert "2,500 users" in phrases(["supported 2,500 users"])


def test_numeric_wordings_never_match_semantically():
    kw = "client servicing"
    hits = adjacent_keywords([kw], {kw: {"250 users"}}, ["Restored operations for 2,500 users in India"])
    assert kw not in hits


def test_one_word_cannot_replace_three():
    kw = "dcm"
    assert kw not in adjacent_keywords([kw], {kw: {"debt capital markets"}}, ["Finance"])


@pytest.mark.xfail(reason="uses the Gemma-only pair above (Gemma removed by owner 2026-10-19)")
def test_shared_word_hits_are_labeled_partial():
    kw = "engineering best practices"
    hit = adjacent_keywords([kw], {kw: {kw}}, ["applying software engineering principles to a modular design"])[kw]
    assert hit[2].startswith("partial")
