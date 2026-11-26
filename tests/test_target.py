from dataclasses import dataclass

from src.target import applies, make_target, safe_component


@dataclass(frozen=True)
class P:
    poster_id: str
    title: str
    year: str = ""


def test_safe_component_keeps_real_names_verbatim():
    # Names that sanitising used to rewrite into a sibling folder.
    for name in ("What If... (2021)", "Mission: Impossible", "Thunderbolts* (2025)",
                 "Monsters, Inc. (2001)", "28... Later"):
        assert safe_component(name) == name


def test_safe_component_refuses_path_tricks():
    for name in ("", " ", ".", "..", "../x", "a/b", "a\\b", ".hidden", "x\x00y"):
        assert safe_component(name) == ""


def test_target_needs_both_halves():
    assert not make_target("Dune (2021)", "").active
    assert not make_target("", "Movies").active
    assert make_target("Dune (2021)", "Movies", "2021").year == "2021"
    assert make_target("Dune (2021)", "Movies", "21").year == ""


SHOW = [P("1", "Fallout", "2024"), P("2", "Fallout", "2024"), P("3", "Fallout", "2024")]
COLLECTION = [P("10", "Star Wars Collection"), P("11", "Star Wars", "1977"),
              P("12", "The Empire Strikes Back", "1980")]


def test_one_title_set_fills_target():
    t = make_target("Fallout (2024)", "TV Shows", "2024", "Fallout", "shows")
    assert all(applies(p, SHOW, "1", t) for p in SHOW)


def test_collection_search_targets_only_the_artwork():
    t = make_target("Star Wars Collection", "Movies", "", "Star Wars Collection", "collections")
    assert [p.poster_id for p in COLLECTION if applies(p, COLLECTION, "10", t)] == ["10"]


def test_movie_in_collection_set_targets_only_that_film():
    t = make_target("Star Wars (1977)", "Movies", "1977", "Star Wars", "movies")
    assert [p.poster_id for p in COLLECTION if applies(p, COLLECTION, "10", t)] == ["11"]


def test_movie_without_year_never_takes_collection_art():
    t = make_target("Star Wars", "Movies", "", "Star Wars", "movies")
    assert not any(applies(p, COLLECTION, "10", t) for p in COLLECTION)


def test_shared_year_falls_back_to_title():
    posters = [P("1", "Alpha", "2000"), P("2", "Beta", "2000")]
    t = make_target("Beta (2000)", "Movies", "2000", "beta", "movies")
    assert [p.poster_id for p in posters if applies(p, posters, None, t)] == ["2"]
