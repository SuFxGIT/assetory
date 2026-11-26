"""Poster sources.

A source is a folder under src/providers/ that exposes a ``PROVIDER``:

- ``router``   FastAPI router for its pages, mounted under ``prefix``
               (e.g. /tpdb/search, /tpdb/title/<id>, /tpdb/download).
- ``search_path``  where the masthead and the Libraries view send a search.
               It takes ``term`` and ``section`` plus the target-folder
               params ``into``, ``lib`` and ``year`` (see src/target.py),
               and must carry the target through to its save buttons.
- ``sections`` the categories it can search, in the masthead's order.
- templates under templates/<id>/, extending base.html.

Saving goes through src.downloader and src.web.resolve_target, so every
source writes the same layout into the asset folder. To add a source
(MediUX, fanart.tv, ...), add its folder and list it in PROVIDERS below.
The masthead turns into a source picker, and each poster in the Libraries
view gets one search action per source.
"""
from dataclasses import dataclass, field
from typing import Callable

from fastapi import APIRouter


@dataclass(frozen=True)
class Provider:
    id: str                     # short, URL-safe: "tpdb"
    name: str                   # shown to people: "ThePosterDB"
    prefix: str                 # route prefix: "/tpdb"
    router: APIRouter
    sections: tuple[str, ...]   # searchable categories
    home_url: str = ""          # the site itself, for links
    health: Callable[[], dict] = field(default=lambda: {})

    @property
    def search_path(self) -> str:
        return f"{self.prefix}/search"

    def as_json(self) -> dict:
        """What the browser needs: the Libraries view builds searches from it."""
        return {"id": self.id, "name": self.name, "searchPath": self.search_path,
                "sections": list(self.sections)}


from src.providers.theposterdb import PROVIDER as _THEPOSTERDB  # noqa: E402

PROVIDERS: list[Provider] = [_THEPOSTERDB]
DEFAULT: Provider = PROVIDERS[0]
BY_ID = {p.id: p for p in PROVIDERS}
