"""ThePosterDB (theposterdb.com): search, titles, sets, saving."""
from src.providers import Provider

from . import scraper
from .routes import page_cache, router, thumb_cache

PROVIDER = Provider(
    id="tpdb",
    name="ThePosterDB",
    prefix="/tpdb",
    router=router,
    sections=scraper.SECTIONS,
    home_url="https://theposterdb.com",
    health=lambda: {
        "cached_pages": len(page_cache),
        "cached_thumbs": len(thumb_cache),
        "thumb_cache_mb": round(thumb_cache.total_bytes / 1_048_576, 1),
    },
)
