"""RFC 9110 Accept header content negotiation for PCP 0.4 (§5.2, H02, H03)."""

from __future__ import annotations

import math

HTML_MEDIA = "text/html"
MARKDOWN_MEDIA = "text/markdown"
HTML_CONTENT_TYPE = "text/html; charset=utf-8"
MARKDOWN_CONTENT_TYPE = "text/markdown; charset=utf-8"


def _parse_accept_ranges(header_value: str) -> list[tuple[str, str, float, int]]:
    """Parse Accept header into `(type, subtype, q, param_count)` entries."""
    ranges: list[tuple[str, str, float, int]] = []
    for raw_part in header_value.split(","):
        part = raw_part.strip()
        if not part:
            continue
        pieces = [p.strip() for p in part.split(";")]
        media = pieces[0].lower()
        if "/" not in media:
            continue
        mtype, msub = media.split("/", 1)
        mtype, msub = mtype.strip(), msub.strip()
        if not mtype or not msub:
            continue
        q = 1.0
        extra_params = 0
        valid = True
        for param in pieces[1:]:
            if not param or "=" not in param:
                continue
            k, v = param.split("=", 1)
            k = k.strip().lower()
            v = v.strip().strip('"')
            if k == "q":
                try:
                    q = float(v)
                except ValueError:
                    valid = False
                    break
                # float("nan") passes both range comparisons, so reject
                # non-finite weights explicitly: q=nan is not a qvalue.
                if not math.isfinite(q) or q < 0.0 or q > 1.0:
                    valid = False
                    break
            else:
                extra_params += 1
        if valid:
            ranges.append((mtype, msub, q, extra_params))
    return ranges


def _quality_for(offered: str, ranges: list[tuple[str, str, float, int]]) -> float:
    """Return quality score for an offered media type using most-specific matching rule."""
    o_type, o_sub = offered.split("/", 1)
    best_spec = -1
    best_q = 0.0
    for r_type, r_sub, q, extra in ranges:
        if r_type == o_type and r_sub == o_sub:
            spec = 300 + extra
        elif r_type == o_type and r_sub == "*":
            spec = 200 + extra
        elif r_type == "*" and r_sub == "*":
            spec = 100 + extra
        else:
            continue
        if spec > best_spec or (spec == best_spec and q > best_q):
            best_spec = spec
            best_q = q
    return best_q


def negotiate_media_type(accept_header: str | None) -> str | None:
    """Select `text/html` or `text/markdown`, or return `None` for 406 NOT_ACCEPTABLE.

    Per PCP 0.4 §5.2:
    - Omitted/empty Accept defaults to `text/html`.
    - For each offered type, pick the most specific matching Accept entry (default q=1).
    - Prefer `text/markdown` ONLY at strictly higher quality; a tie favors `text/html`.
    - Return None if neither type has q > 0.
    """
    if not accept_header or not accept_header.strip():
        return HTML_MEDIA

    ranges = _parse_accept_ranges(accept_header)
    if not ranges:
        return None

    q_html = _quality_for(HTML_MEDIA, ranges)
    q_md = _quality_for(MARKDOWN_MEDIA, ranges)

    if q_html <= 0.0 and q_md <= 0.0:
        return None
    if q_md > q_html:
        return MARKDOWN_MEDIA
    if q_html > 0.0:
        return HTML_MEDIA
    return MARKDOWN_MEDIA
