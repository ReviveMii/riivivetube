"""
Copyright (C) 2026 ReviveMii Project & TheErrorExe, All rights reserved.

This program is free software: you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation, either version 3 of the License, or
(at your option) any later version.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU General Public License for more details.

You should have received a copy of the GNU General Public License
along with this program.  If not, see <http://www.gnu.org/licenses/>.
"""


import threading
import time

import requests

from .client import _get_base_headers, _build_context
from .parsing import _first_channel_id, _parse_view_count, _extract_length_text_and_seconds, _extract_videos_from_items

SEARCH_URL = "https://www.youtube.com/youtubei/v1/search"
MAX_FEED_RESULTS = 700 # capped 
MAX_CONTINUATIONS_PER_REQUEST = 8
SESSION_TTL = 5 * 60
MAX_SESSIONS = 100

FEED_FIELDS = ("videoId", "title", "author", "authorId", "publishedText", "lengthSeconds", "viewCount", "liveNow")


def _slim(video):
    return {k: video.get(k) for k in FEED_FIELDS}


def _parse_video_renderer(vd):
    title = vd["title"]["runs"][0]["text"]
    vid = vd.get("videoId", "")
    owner_runs = vd.get("ownerText", {}).get("runs", [{}])
    author = owner_runs[0].get("text", "")
    nav = owner_runs[0].get("navigationEndpoint", {}).get("browseEndpoint", {})
    authorId = nav.get("browseId", "") or _first_channel_id(vd.get("ownerText", {}))
    authorUrl = nav.get("canonicalBaseUrl", "")

    authorVerified = any(
        b.get("metadataBadgeRenderer", {}).get("style") == "BADGE_STYLE_TYPE_VERIFIED"
        for b in vd.get("ownerBadges", [])
    )

    authorThumbnails = (
        vd.get("channelThumbnailSupportedRenderers", {})
          .get("channelThumbnailWithLinkRenderer", {})
          .get("thumbnail", {}).get("thumbnails", [])
    )

    videoThumbnails = vd.get("thumbnail", {}).get("thumbnails", [])
    desc_runs = vd.get("descriptionSnippet", {}).get("runs", [{}])
    desc = desc_runs[0].get("text", "") if desc_runs else ""
    vct = vd.get("viewCountText", {})
    viewCountText = vct.get("simpleText") or "".join(r.get("text", "") for r in vct.get("runs", []))
    viewCount = _parse_view_count(viewCountText)
    publishedText = vd.get("publishedTimeText", {}).get("simpleText", "")
    liveNow = any(
        "LIVE" in b.get("metadataBadgeRenderer", {}).get("label", "").upper()
        for b in vd.get("badges", [])
    )
    lengthText, lengthSeconds = _extract_length_text_and_seconds(vd)

    return {
        "type": "video",
        "title": title,
        "videoId": vid,
        "author": author,
        "authorId": authorId,
        "authorUrl": authorUrl,
        "authorVerified": authorVerified,
        "authorThumbnails": authorThumbnails,
        "videoThumbnails": videoThumbnails,
        "description": desc,
        "viewCount": viewCount,
        "viewCountText": viewCountText,
        "publishedText": publishedText,
        "lengthSeconds": lengthSeconds,
        "lengthText": lengthText,
        "liveNow": liveNow
    }


def _page_sections(data):
    sections = (
        data.get("contents", {})
            .get("twoColumnSearchResultsRenderer", {})
            .get("primaryContents", {})
            .get("sectionListRenderer", {})
            .get("contents", [])
    )
    if sections:
        return sections

    sections = []
    for cmd in data.get("onResponseReceivedCommands", []):
        action = cmd.get("appendContinuationItemsAction") or cmd.get("reloadContinuationItemsCommand") or {}
        sections.extend(action.get("continuationItems", []))
    return sections


def _parse_page(data):
    """Parse one search response. Returns (videos, continuation_token_or_None)."""
    videos = []
    token = None
    for section in _page_sections(data):
        for item in section.get("itemSectionRenderer", {}).get("contents", []):
            vd = item.get("videoRenderer")
            if not vd:
                continue
            try:
                videos.append(_parse_video_renderer(vd))
            except Exception as e:
                print(f"[youtubei] Skipping unparsable video renderer: {e}")
        cont = section.get("continuationItemRenderer")
        if cont:
            token = (
                cont.get("continuationEndpoint", {})
                    .get("continuationCommand", {})
                    .get("token")
            ) or token
    return videos, token


def innertube_search(query, region="US", max_results=50, params=""):
    """Fetch only the first page of search results."""
    url = SEARCH_URL
    headers = _get_base_headers()
    payload = {
        "context": _build_context(),
        "query": query,
        "params": params
    }

    try:
        response = requests.post(url, json=payload, headers=headers, timeout=15)
        response.raise_for_status()
        videos, _ = _parse_page(response.json())
        return videos[:max_results]

    except Exception as e:
        print(f"[youtubei] Error searching: {e}")
        return []


class _SearchSession:

    def __init__(self, query, params):
        self.query = query
        self.params = params
        self.lock = threading.Lock()
        self.items = []
        self.seen = set()
        self.token = None
        self.started = False
        self.exhausted = False
        self.estimated = 0
        self.headers = None
        self.context = None
        self.touched = time.time()

    def fetch_next(self):
        """One YouTube round trip. Returns False when the request failed."""
        if self.headers is None:
            self.headers = _get_base_headers()
            self.context = _build_context()

        payload = {"context": self.context}
        if self.started:
            payload["continuation"] = self.token
        else:
            payload["query"] = self.query
            payload["params"] = self.params

        try:
            response = requests.post(SEARCH_URL, json=payload, headers=self.headers, timeout=15)
            response.raise_for_status()
            data = response.json()
        except Exception as e:
            print(f"[youtubei] Error fetching search page: {e}")
            return False

        videos, token = _parse_page(data)
        if not self.started:
            try:
                self.estimated = int(data.get("estimatedResults", 0))
            except (TypeError, ValueError):
                self.estimated = 0
        self.started = True
        self.token = token
        if not token:
            self.exhausted = True

        for v in videos:
            vid = v.get("videoId")
            if vid and vid not in self.seen:
                self.seen.add(vid)
                self.items.append(_slim(v))
        return True


_sessions = {}
_sessions_lock = threading.Lock()


def _get_session(query, region, params):
    key = (query, region, params)
    now = time.time()
    with _sessions_lock:
        session = _sessions.get(key)
        if session and now - session.touched > SESSION_TTL:
            session = None
        if session is None:
            if len(_sessions) >= MAX_SESSIONS:
                for old_key, _ in sorted(_sessions.items(), key=lambda kv: kv[1].touched)[:MAX_SESSIONS // 4]:
                    del _sessions[old_key]
            session = _SearchSession(query, params)
            _sessions[key] = session
        session.touched = now
        return session


def innertube_search_page(query, start=0, count=25, region="US", params=""):
    start = max(0, int(start))
    count = max(1, int(count))
    if start >= MAX_FEED_RESULTS:
        return {"items": [], "total": MAX_FEED_RESULTS, "has_more": False}

    end = min(start + count, MAX_FEED_RESULTS)
    session = _get_session(query, region, params)
    failed = False
    with session.lock:
        fetches = 0
        while len(session.items) <= end and not session.exhausted:
            if fetches >= MAX_CONTINUATIONS_PER_REQUEST:
                break
            fetches += 1
            if not session.fetch_next():
                failed = True
                break

        items = list(session.items[start:end])
        if session.exhausted:
            total = len(session.items)
        else:
            total = max(len(session.items), min(MAX_FEED_RESULTS, session.estimated))
        has_more = end < MAX_FEED_RESULTS and not failed and (
            len(session.items) > end or (not session.exhausted and fetches >= MAX_CONTINUATIONS_PER_REQUEST)
        )
        total = min(total, MAX_FEED_RESULTS)

    if failed and not items and not session.items:
        with _sessions_lock:
            if _sessions.get((query, region, params)) is session:
                del _sessions[(query, region, params)]
    return {"items": items, "total": total, "has_more": has_more}


def innertube_trending(trending_type=None, region="US", max_results=50):
    TRENDING_PARAMS = {
        "music": "4gINGgt5dG1hX2NoYXJ0cw%3D%3D",
        "gaming": "4gIcGhpnYW1pbmdfY29ycHVzX21vc3RfcG9wdWxhcg%3D%3D",
        "movies": "4gIKGgh0cmFpbGVycw%3D%3D"
    }

    url = "https://www.youtube.com/youtubei/v1/browse"
    headers = _get_base_headers()

    trending_type_key = trending_type.lower() if trending_type else ""
    params = TRENDING_PARAMS.get(trending_type_key, "")

    payload = {
        "context": _build_context(),
        "browseId": "FEtrending",
    }

    if params:
        payload["params"] = params

    try:
        resp = requests.post(url, json=payload, headers=headers, timeout=15)
        resp.raise_for_status()
        data = resp.json()

        section_list = data.get("contents", {}) \
            .get("twoColumnBrowseResultsRenderer", {}) \
            .get("tabs", [])[0] \
            .get("tabRenderer", {}) \
            .get("content", {}) \
            .get("sectionListRenderer", {}) \
            .get("contents", [])

        all_items = []
        for section in section_list:
            items = section.get("itemSectionRenderer", {}).get("contents", [])
            all_items.extend(items)

        videos = _extract_videos_from_items(all_items)
        seen = set()
        unique = []
        for v in videos:
            vid = v.get("videoId")
            if vid and vid not in seen:
                seen.add(vid)
                unique.append(v)
        videos = unique
        videos = videos[:max_results]

        def parse_video(vd):
            title = vd.get("title", {}).get("runs", [{}])[0].get("text", "")
            vid = vd.get("videoId", "")
            author = vd.get("ownerText", {}).get("runs", [{}])[0].get("text", "")
            thumbnails = vd.get("thumbnail", {}).get("thumbnails", [])
            view_count_text = vd.get("viewCountText", {}).get("simpleText", "")
            view_count = _parse_view_count(view_count_text)
            published_text = vd.get("publishedTimeText", {}).get("simpleText", "")
            length_text_obj, length_seconds = _extract_length_text_and_seconds(vd)
            return {
                "title": title,
                "videoId": vid,
                "author": author,
                "videoThumbnails": thumbnails,
                "viewCount": view_count,
                "publishedText": published_text,
                "lengthText": length_text_obj,
                "lengthSeconds": length_seconds
            }

        return [parse_video(v) for v in videos]

    except Exception as e:
        print(f"[youtubei] Error fetching trending: {e}")
        return []
