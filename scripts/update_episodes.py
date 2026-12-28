#!/usr/bin/env python3
"""Voegt nieuwe afleveringen uit de RSS-feed toe aan de website."""
import html, io, json, re, sys, urllib.request
import xml.etree.ElementTree as ET
from difflib import SequenceMatcher
from email.utils import parsedate_to_datetime
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
FEED = "https://anchor.fm/s/f6596b44/podcast/rss"
YOUTUBE = "https://www.youtube.com/feeds/videos.xml?channel_id=UCLgL08o-H7l0Ro8JlyBz5gg"
SHOW = "https://open.spotify.com/show/3Iw8I3c7mm8ThZpwPiRBQQ"
IT = "{http://www.itunes.com/dtds/podcast-1.0.dtd}"
KEYWORDS = {
    "m": "mentaal mindset emotie angst stress burn-out burnout verslaving trauma kwetsbaar relatie zelfbeeld geluk verbinding therapie",
    "f": "fitness sport train voeding lichaam gezond hyrox lopen hormonen supplement spier slaap kracht cyclus",
    "o": "ondernem bedrijf merk business geld beleg startup leider carrière",
}


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "OpenMindedSite/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def text_of(raw):
    t = re.sub(r"<(br|/p|/li)[^>]*>", " ", raw or "", flags=re.I)
    t = html.unescape(re.sub(r"<[^>]+>", "", t))
    return re.sub(r"\s+", " ", t).strip()


def split_title(title):
    m = re.match(r"(.+?)\s*[-–—]\s*(?:live\s+)?met\s+(.+)$", title, re.I)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    m = re.match(r"(.+?)\s+met\s+(.+)$", title, re.I)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return title.strip(), "Michiel Vanhuysse"


def fmt_duration(v):
    v = (v or "").strip()
    if not v:
        return ""
    parts = [int(p) for p in v.split(":")]
    if len(parts) == 1:
        s = parts[0]
    elif len(parts) == 2:
        s = parts[0] * 60 + parts[1]
    else:
        s = parts[0] * 3600 + parts[1] * 60 + parts[2]
    h, m = s // 3600, round(s % 3600 / 60)
    if m == 60:
        h, m = h + 1, 0
    return f"{h} u {m:02d}" if h else f"{m} min"


def categories(text):
    low = text.lower()
    scores = {k: sum(w in low for w in v.split()) for k, v in KEYWORDS.items()}
    found = "".join(k for k in "mfo" if scores[k])
    return found or "m"


def chapters(text):
    hits = list(re.finditer(r"(?<![\d:])(\d{1,2}:\d{2}(?::\d{2})?)\s*(?:[-–—]\s*(?:\d{1,2}:\d{2}(?::\d{2})?\s*)?)?", text))
    if len(hits) < 4:
        return "", text
    rows = []
    for i, m in enumerate(hits):
        end = hits[i + 1].start() if i + 1 < len(hits) else min(len(text), m.end() + 70)
        title = re.sub(r"[^\w\s?!'’.,&:-]", "", text[m.end():end]).strip(" -–—")
        if title:
            rows.append(f"{re.sub(r'^0(?=\d)', '', m.group(1))} {title}".replace(";", ","))
    return ";".join(rows), text[: hits[0].start()].strip()


def summary(text, limit=260):
    if len(text) <= limit:
        return text
    cut = text[:limit]
    for mark in (". ", "? ", "! "):
        p = cut.rfind(mark)
        if p > 90:
            return cut[: p + 1]
    return cut.rsplit(" ", 1)[0] + "…"


def save_cover(url, eid):
    im = Image.open(io.BytesIO(get(url))).convert("RGB")
    im.thumbnail((480, 480))
    rel = f"img/{eid}.jpg"
    im.save(ROOT / rel, "JPEG", quality=80)
    return rel


def youtube_videos():
    try:
        root = ET.fromstring(get(YOUTUBE))
    except Exception as e:  # een aflevering mag hierdoor niet wegblijven
        print("YouTube-feed niet gelezen:", e)
        return []
    a = "{http://www.w3.org/2005/Atom}"
    y = "{http://www.youtube.com/xml/schemas/2015}"
    return [(e.findtext(a + "title") or "", e.findtext(y + "videoId") or "") for e in root.findall(a + "entry")]


def match_video(title, videos):
    def norm(s):
        return re.sub(r"[^a-z0-9 ]", "", s.lower())
    best = max(videos, key=lambda v: SequenceMatcher(None, norm(title), norm(v[0])).ratio(), default=None)
    if best and SequenceMatcher(None, norm(title), norm(best[0])).ratio() > 0.6:
        return best[1]
    return ""


def main(feed_path=None):
    eps = json.loads((ROOT / "episodes.json").read_text(encoding="utf-8"))
    newest = max(e["d"] for e in eps)
    known = {e.get("guid") for e in eps}
    raw = Path(feed_path).read_bytes() if feed_path else get(FEED)
    items = ET.fromstring(raw).findall("./channel/item")
    if not items:
        sys.exit("Feed bevat geen afleveringen: niets gewijzigd.")
    videos = None
    added = []
    renamed = []
    by_guid = {e.get("guid"): e for e in eps}
    for it in items:
        guid = (it.findtext("guid") or "").strip()
        date = parsedate_to_datetime(it.findtext("pubDate")).date().isoformat()
        if guid in by_guid:
            # titel aangepast in de feed? dan ook op de site aanpassen
            t, _ = split_title((it.findtext("title") or "").strip())
            if t and by_guid[guid].get("t") != t:
                renamed.append((by_guid[guid].get("t"), t))
                by_guid[guid]["t"] = t
            continue
        if date <= newest:
            continue
        full = (it.findtext("title") or "").strip()
        title, guest = split_title(full)
        body = text_of(it.findtext("description") or it.findtext(IT + "summary"))
        ch, intro = chapters(body)
        eid = re.sub(r"\W", "", guid) or re.sub(r"\W", "", full)[:40]
        node = it.find(IT + "image")
        img = save_cover(node.get("href"), eid) if node is not None and node.get("href") else ""
        if videos is None:
            videos = youtube_videos()
        added.append({
            "i": eid, "guid": guid, "t": title, "g": guest, "d": date,
            "u": fmt_duration(it.findtext(IT + "duration")),
            "c": categories(full + " " + body), "img": img,
            "s": summary(intro or body), "ch": ch, "y": match_video(full, videos),
            "sp": (it.findtext("link") or SHOW).strip() or SHOW,
        })
    for old, new in renamed:
        print("Titel aangepast:", old, "->", new)
    if not added and not renamed:
        print("Geen nieuwe afleveringen.")
        return
    eps = sorted(eps + added, key=lambda e: e["d"], reverse=True)
    (ROOT / "episodes.json").write_text(json.dumps(eps, ensure_ascii=False, indent=1), encoding="utf-8")
    (ROOT / "episodes.js").write_text("window.EPS=" + json.dumps(eps, ensure_ascii=False) + ";\n", encoding="utf-8")
    # cache-bust: nieuwe versie van episodes.js laten laden
    import time
    idx = ROOT / "index.html"
    h = idx.read_text(encoding="utf-8")
    h = re.sub(r'<script src="episodes\.js(\?v=\d+)?"></script>', f'<script src="episodes.js?v={time.strftime("%Y%m%d%H%M")}"></script>', h)
    idx.write_text(h, encoding="utf-8")
    for e in added:
        print("Toegevoegd:", e["d"], e["t"], "|", e["g"])


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
