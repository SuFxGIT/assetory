"""The target folder a "missing poster" click is filling.

Clicking a missing poster in the Libraries view carries the title's asset
folder (``into``), its library folder (``lib``) and the title's year through
search, title and set, so a save lands in exactly the folder Kometa reads
instead of one named from ThePosterDB's spelling.

The folder name is used verbatim. It already exists on disk (or is the media
folder name Kometa matches on), so "cleaning" it would write to a sibling:
sanitising "What If... (2021)" gave "What If. (2021)", "Mission: Impossible"
lost its colon. Only names that could escape the asset root are refused, and
the downloader re-checks the resolved path.
"""
import re
from dataclasses import dataclass


def safe_component(name: str) -> str:
    """``name`` if it is a single, ordinary path component, else ""."""
    name = (name or "").strip()
    if not name or name in (".", "..") or name.startswith("."):
        return ""
    if any(c in name for c in ("/", "\\", "\x00")):
        return ""
    return name


def _loose(text: str) -> str:
    return re.sub(r"[\W_]+", " ", (text or "").lower()).strip()


@dataclass(frozen=True)
class Target:
    into: str
    lib: str
    year: str = ""
    term: str = ""
    section: str = ""

    @property
    def active(self) -> bool:
        return bool(self.into and self.lib)


def make_target(into: str, lib: str, year: str = "", term: str = "",
                section: str = "") -> Target:
    into, lib = safe_component(into), safe_component(lib)
    if not (into and lib):
        return Target("", "")
    year = year if year.isdigit() and len(year) == 4 else ""
    return Target(into, lib, year, term.strip(), section)


def applies(poster, posters, cover_id, target: Target) -> bool:
    """Whether ``poster`` (one of a set's ``posters``) belongs in the target.

    - A one-title set (a show and its seasons, or one film): every poster.
    - Searching collections: only the set's collection artwork.
    - Otherwise (a film opened from a collection set): the member that is
      that film — same year, and the same title when the year is shared.
    """
    if not target.active:
        return False
    if len({p.title for p in posters}) == 1:
        return True
    if target.section == "collections":
        return cover_id is not None and poster.poster_id == cover_id
    if not target.year:
        return False
    same_year = [p for p in posters if p.year == target.year]
    if len({p.title for p in same_year}) == 1:
        return poster in same_year
    titled = [p for p in same_year if _loose(p.title) == _loose(target.term)]
    return poster in titled
