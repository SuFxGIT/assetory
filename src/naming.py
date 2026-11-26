"""Radarr-compatible folder naming.

Lifted from poster-downloader's src/naming.py so both tools land posters
in identically-named folders.
"""
import re
import unicodedata

DEFAULT_FOLDER_FORMAT = "{CleanTitle} ({Release Year})"
COLLECTION_FOLDER_FORMAT = "{CleanTitle}"

# Ported from Radarr FileNameBuilder.cs
_SCENIFY_REPLACE = re.compile(r"[/]")
_SCENIFY_REMOVE = re.compile(
    r"(?<=\s)(,|<|>|\/|\\|;|:|'|’|\"|`|\||\~|!|\?|@|\$|%|\^|\*|-|_|=)(?=\s)"
    r"|('|’|`|:|\?|,)(?=(?:(?:s|m|t|ve|ll|d|re)\s)|\s|$)"
    r"|(\(|\)|\[|\]|\{|\})",
    re.IGNORECASE,
)
_CLEANUP = re.compile(r"([- ._])(\1)+")

# A blank year leaves "Fallout ()" behind. Several ThePosterDB titles carry
# no year at all, so the empty delimiters have to go before the name is used.
_EMPTY_DELIMS = re.compile(r"\s*[(\[{]\s*[)\]}]")

# Characters that are illegal in folder names on Windows/SMB shares.
_ILLEGAL_PATH_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def remove_diacritics(text: str) -> str:
    """Normalize Unicode to ASCII base characters (é→e, ü→u)."""
    return "".join(
        c for c in unicodedata.normalize("NFD", text)
        if unicodedata.category(c) != "Mn"
    )


def clean_title(title: str) -> str:
    """Radarr-compatible CleanTitle: strip punctuation and diacritics."""
    title = title.replace("&", "and")
    title = _SCENIFY_REPLACE.sub(" ", title)
    title = _SCENIFY_REMOVE.sub("", title)
    return remove_diacritics(title)


def _clean_folder_name(name: str) -> str:
    """Radarr CleanFolderName: collapse repeated separators, trim."""
    name = _CLEANUP.sub(lambda m: m.group(0)[0], name)
    return name.strip(" .")


def build_folder_name(folder_format: str, title: str, year: str) -> str:
    """Replace format tokens and apply folder-name cleanup."""
    result = folder_format
    result = result.replace("{CleanTitle}", clean_title(title))
    result = result.replace("{Title}", title)
    result = result.replace("{Release Year}", year)
    result = _EMPTY_DELIMS.sub("", result)
    return _clean_folder_name(result)


def sanitize_folder_name(name: str) -> str:
    """Make a user-supplied folder name safe to join onto a path.

    Strips path separators and reserved characters so an edited folder name
    can never escape the destination directory.
    """
    cleaned = _ILLEGAL_PATH_CHARS.sub("", name).strip(" .")
    return _clean_folder_name(cleaned)


def poster_stem(season: int | None) -> str:
    """Output filename stem: 'poster' for a title cover, 'SeasonNN' otherwise."""
    return "poster" if season is None else f"Season{season:02d}"
