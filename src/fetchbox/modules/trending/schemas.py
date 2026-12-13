"""What Trending's lists and Explore give for a title Add takes: a music artist and album,
a plugin kind's search result."""

from __future__ import annotations

from pydantic import BaseModel, Field


class TrendingArtist(BaseModel):
    """As the music search gives it (Add's artist dialog takes it as is)."""

    mbid: str
    name: str
    sort_name: str
    type: str | None
    country: str | None
    disambiguation: str
    begin_year: int | None
    in_library: str | None


class TrendingAlbum(BaseModel):
    mbid: str
    name: str
    year: int | None = None


class TrendingHit(BaseModel):
    """A plugin kind's title, as its search gives it (Add for that kind takes it)."""

    ref: str
    name: str
    year: int | None
    overview: str
    poster_url: str | None
    title_id: str | None = Field(None, description="Already in the library: its title")
    byline: str = Field("", description="Who made it (plugin API 1.5)")
    facts: list[str] = Field([], description="Short facts about it (plugin API 1.5)")
