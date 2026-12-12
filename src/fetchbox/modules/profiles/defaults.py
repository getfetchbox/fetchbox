"""Built-in profiles and custom formats, created on first start.

They are ordinary rows afterwards: users can edit or delete them. Seeding happens only
while the respective table is empty, so edits survive restarts.
"""

from __future__ import annotations

from typing import Any

WEB_720 = ["WEBRip-720p", "WEBDL-720p"]
WEB_1080 = ["WEBRip-1080p", "WEBDL-1080p"]
WEB_2160 = ["WEBRip-2160p", "WEBDL-2160p"]

# Custom formats, keyed by a stable slug so profiles can refer to them before ids exist.
FORMATS: dict[str, dict[str, Any]] = {
    "hardcoded_subs": {
        "name": "Hardcoded subtitles",
        "default_score": -10000,
        "conditions": [{"type": "flag", "values": ["hardcoded_subs"]}],
    },
    "three_d": {
        "name": "3D",
        "default_score": -10000,
        "conditions": [{"type": "flag", "values": ["three_d"]}],
    },
    "dolby_vision": {
        "name": "Dolby Vision",
        "default_score": 0,
        "conditions": [{"type": "hdr", "values": ["DV"]}],
    },
    "hdr10_plus": {
        "name": "HDR10+",
        "default_score": 0,
        "conditions": [{"type": "hdr", "values": ["HDR10+"]}],
    },
    "atmos": {
        "name": "Atmos",
        "default_score": 5,
        "conditions": [{"type": "flag", "values": ["atmos"]}],
    },
    "lossless_audio": {
        "name": "Lossless audio",
        "default_score": 5,
        "conditions": [
            {"type": "audio_codec", "values": ["truehd", "dts-hd ma", "dts-x", "flac", "pcm"]}
        ],
    },
}

# Music profiles: offered only when adding an artist. Seeded while none exists.
LOSSY_HQ = ["MP3-VBR-V0", "MP3-320", "AAC"]
MUSIC_PROFILES: list[dict[str, Any]] = [
    {
        "name": "Lossless",
        "media": "music",
        "ladder": [
            {"name": "FLAC 24-bit", "qualities": ["FLAC-24bit"]},
            {"name": "FLAC", "qualities": ["FLAC", "ALAC"]},
        ],
        "cutoff": "FLAC",
        "format_scores": {},
        "languages": [],
    },
    {
        "name": "High-quality lossy",
        "media": "music",
        "ladder": [{"name": "MP3 320 / V0", "qualities": LOSSY_HQ}],
        "cutoff": "MP3 320 / V0",
        "format_scores": {},
        "languages": [],
    },
    {
        "name": "Any audio",
        "media": "music",
        "ladder": [
            {"name": "Unknown", "qualities": ["Unknown-Audio"]},
            {"name": "Lossy", "qualities": ["MP3-128", "MP3-192", "MP3-256", "MP3-VBR-V2"]},
            {"name": "Lossless", "qualities": ["FLAC", "ALAC", "FLAC-24bit"]},
            {"name": "High-quality lossy", "qualities": LOSSY_HQ},
        ],
        "cutoff": "High-quality lossy",
        "format_scores": {},
        "languages": [],
    },
]

# Every list is worst first, and what it's after is its last (top) tier: the cutoff, where
# upgrades stop. (Lists from before 0.18.7 had it lower; migration 0048 moved it up.)
# format_scores here use FORMATS slugs; seeding maps them to ids.
# Named by resolution: each takes only that resolution (sources ranked within it), so
# what you pick is what you get. "Any" also takes releases that don't state a quality.
WEB_480 = ["WEBRip-480p", "WEBDL-480p"]
PROFILES: list[dict[str, Any]] = [
    {
        "name": "1080p",
        "ladder": [
            {"name": "HDTV-1080p", "qualities": ["HDTV-1080p"]},
            {"name": "Bluray-1080p", "qualities": ["Bluray-1080p"]},
            {"name": "WEB 1080p", "qualities": WEB_1080},
        ],
        "cutoff": "WEB 1080p",
        "format_scores": {},
    },
    {
        "name": "2160p",
        "ladder": [
            {"name": "Bluray-2160p", "qualities": ["Bluray-2160p"]},
            {"name": "WEB 2160p", "qualities": WEB_2160},
        ],
        "cutoff": "WEB 2160p",
        "format_scores": {"dolby_vision": 20, "hdr10_plus": 10},
    },
    {
        "name": "720p",
        "ladder": [
            {"name": "HDTV-720p", "qualities": ["HDTV-720p"]},
            {"name": "Bluray-720p", "qualities": ["Bluray-720p"]},
            {"name": "WEB 720p", "qualities": WEB_720},
        ],
        "cutoff": "WEB 720p",
        "format_scores": {},
    },
    {
        "name": "480p",
        "ladder": [
            {"name": "SDTV", "qualities": ["SDTV", "Unknown-480p"]},
            {"name": "DVD", "qualities": ["DVD", "Bluray-480p", "Bluray-576p"]},
            {"name": "WEB 480p", "qualities": WEB_480},
        ],
        "cutoff": "WEB 480p",
        "format_scores": {},
    },
    {
        # Releases that don't state a quality land here, e.g. Internet Archive films
        # (the built-in indexer): the file's real resolution is read on import.
        "name": "Any",
        "ladder": [
            {"name": "Unknown", "qualities": ["Unknown"]},
            {
                "name": "480p",
                "qualities": [
                    "SDTV",
                    "DVD",
                    "Unknown-480p",
                    "WEBRip-480p",
                    "WEBDL-480p",
                    "Bluray-480p",
                    "Bluray-576p",
                ],
            },
            {"name": "720p", "qualities": ["Unknown-720p", "HDTV-720p", *WEB_720, "Bluray-720p"]},
            # taken when there's no 1080p: 1080p is what it's after (the top), so it isn't
            # swapped for a bigger file
            {
                "name": "2160p",
                "qualities": ["Unknown-2160p", "HDTV-2160p", *WEB_2160, "Bluray-2160p"],
            },
            {
                "name": "1080p",
                "qualities": ["Unknown-1080p", "HDTV-1080p", *WEB_1080, "Bluray-1080p"],
            },
        ],
        "cutoff": "1080p",
        "format_scores": {},
    },
]

# The kinds of copy each list is made of, by family: a resolution's kinds (what its list
# can hold; Settings shows the ones not on it greyed, to put back), Any's resolutions,
# and music's. Not here: Unknown (releases that don't say what they are), which only Any
# takes, at the bottom; the screeners and cam copies; and Raw-HD and BR-DISK.
_ANY_TIERS = {t["name"]: t["qualities"] for t in PROFILES[-1]["ladder"]}
_ANY_AUDIO = {t["name"]: t["qualities"] for t in MUSIC_PROFILES[-1]["ladder"]}
KINDS: list[dict[str, Any]] = [
    *(
        {"family": "2160p", "media": "video", "name": n, "qualities": q}
        for n, q in (
            ("WEB 2160p", WEB_2160),
            ("Bluray-2160p", ["Bluray-2160p"]),
            ("HDTV-2160p", ["HDTV-2160p"]),
            ("Remux-2160p", ["Remux-2160p"]),
        )
    ),
    *(
        {"family": "1080p", "media": "video", "name": n, "qualities": q}
        for n, q in (
            ("WEB 1080p", WEB_1080),
            ("Bluray-1080p", ["Bluray-1080p"]),
            ("HDTV-1080p", ["HDTV-1080p"]),
            ("Remux-1080p", ["Remux-1080p"]),
        )
    ),
    *(
        {"family": "720p", "media": "video", "name": n, "qualities": q}
        for n, q in (
            ("WEB 720p", WEB_720),
            ("Bluray-720p", ["Bluray-720p"]),
            ("HDTV-720p", ["HDTV-720p"]),
        )
    ),
    *(
        {"family": "480p", "media": "video", "name": n, "qualities": q}
        for n, q in (
            ("WEB 480p", WEB_480),
            ("DVD", ["DVD", "Bluray-480p", "Bluray-576p"]),
            ("SDTV", ["SDTV", "Unknown-480p"]),
            ("DVD-Remux", ["DVD-Remux"]),
        )
    ),
    *(
        {"family": "any", "media": "video", "name": n, "qualities": _ANY_TIERS[n]}
        for n in ("2160p", "1080p", "720p", "480p")
    ),
    *(
        {"family": "lossless", "media": "music", "name": n, "qualities": q}
        for n, q in (("FLAC 24-bit", ["FLAC-24bit"]), ("FLAC", ["FLAC", "ALAC"]))
    ),
    {"family": "lossy", "media": "music", "name": "MP3 320 / V0", "qualities": LOSSY_HQ},
    *(
        {"family": "any-audio", "media": "music", "name": n, "qualities": _ANY_AUDIO[n]}
        for n in ("Lossless", "High-quality lossy", "Lossy")
    ),
]
