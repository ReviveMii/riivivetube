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

import re
from urllib.parse import urlencode

from flask import request

MAX_PAGE_SIZE = 50  # gotta be the same as the player's
MAX_FEED_RESULTS = 700

_TAG_RE = re.compile(r'<(/?)entry\b[^>]*?(/?)>')
_TOTAL_RE = re.compile(r'<openSearch:totalResults>.*?</openSearch:totalResults>', re.DOTALL)
_START_RE = re.compile(r'<openSearch:startIndex>.*?</openSearch:startIndex>', re.DOTALL)
_PER_RE = re.compile(r'<openSearch:itemsPerPage>.*?</openSearch:itemsPerPage>', re.DOTALL)


def _int_arg(name, default):
    try:
        return int(request.args.get(name, default))
    except (ValueError, TypeError):
        return default


def split_entries(xml):
    entries = []
    depth = 0
    first = None
    last_end = None
    entry_start = None
    for m in _TAG_RE.finditer(xml):
        closing, selfclose = m.group(1), m.group(2)
        if closing:
            depth -= 1
            if depth == 0:
                entries.append(xml[entry_start:m.end()])
                last_end = m.end()
        elif selfclose:
            if depth == 0:
                entries.append(m.group(0))
                if first is None:
                    first = m.start()
                last_end = m.end()
        else:
            if depth == 0:
                entry_start = m.start()
                if first is None:
                    first = m.start()
            depth += 1
    if first is None:
        idx = xml.rfind('</feed>')
        return (xml[:idx] if idx != -1 else xml), [], ('</feed>' if idx != -1 else '')
    return xml[:first], entries, xml[last_end:]


def paginate_feed_xml(xml):
    if 'start-index' not in request.args and 'max-results' not in request.args:
        return xml
    try:
        start = max(1, _int_arg('start-index', 1))
        size = _int_arg('max-results', 0)
        size = MAX_PAGE_SIZE if size <= 0 else min(size, MAX_PAGE_SIZE)

        head, entries, tail = split_entries(xml)
        total = min(len(entries), MAX_FEED_RESULTS)
        page = entries[start - 1:start - 1 + size] if start <= MAX_FEED_RESULTS else []
        end = start - 1 + len(page)

        head = _TOTAL_RE.sub(f'<openSearch:totalResults>{total}</openSearch:totalResults>', head, 1)
        head = _START_RE.sub(f'<openSearch:startIndex>{start}</openSearch:startIndex>', head, 1)
        head = _PER_RE.sub(f'<openSearch:itemsPerPage>{size}</openSearch:itemsPerPage>', head, 1)

        if page and end < total:
            args = request.args.to_dict(flat=True)
            args['start-index'] = end + 1
            args['max-results'] = size
            href = (request.base_url + '?' + urlencode(args)).replace('&', '&amp;')
            head += f'<link rel="next" type="application/atom+xml" href="{href}"/>'

        return head + ''.join(page) + (tail or '</feed>')
    except Exception as e:
        print(f"[paginate] skipped: {e}")
        return xml
