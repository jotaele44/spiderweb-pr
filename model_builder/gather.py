"""Finds what is published about a place: its position, an aerial photo, drawings and photographs.

Everything found is listed with where it came from and its licence, so that a recipe can
name its sources. Only the name of the place is sent out. Nothing here goes into git.
"""

from __future__ import annotations

import http.client
import json
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .measure import AGENT, metres_per_degree

LOC = "https://www.loc.gov"
COMMONS = "https://commons.wikimedia.org/w/api.php"
GEOCODER = "https://geocode.arcgis.com/arcgis/rest/services/World/GeocodeServer/findAddressCandidates"
AERIAL = "https://basemap.nationalmap.gov/arcgis/rest/services/USGSImageryOnly/MapServer/export"


def get(url: str, params: dict | None = None, tries: int = 3) -> bytes:
    from scripts.check_3dep_vertical_realization import CA_BUNDLE

    context = ssl.create_default_context(cafile=CA_BUNDLE if Path(CA_BUNDLE).exists() else None)
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers={"User-Agent": AGENT})
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(request, context=context, timeout=45) as answer:
                data = answer.read()
                stated = answer.headers.get("Content-Length")
                if stated and len(data) < int(stated):
                    raise ConnectionError("the download was cut short")
                return data
        except urllib.error.HTTPError as error:
            if error.code not in (429, 500, 502, 503, 504) or attempt == tries - 1:
                raise
        except (OSError, http.client.HTTPException):
            if attempt == tries - 1:
                raise OSError(f"{url} could not be read") from None
        time.sleep(3 * (attempt + 1))
    raise AssertionError("unreachable")


def locate(name: str) -> list[dict]:
    """Candidate positions. A named place can be hundreds of metres off: check it on the relief map."""
    found = json.loads(get(GEOCODER, {"SingleLine": name, "f": "json", "maxLocations": 5}))
    return [{"label": c["address"], "lon": round(c["location"]["x"], 6), "lat": round(c["location"]["y"], 6)}
            for c in found.get("candidates", [])]


def aerial(lon: float, lat: float, half: float, path: Path) -> dict:
    ex, ny = metres_per_degree(lat)
    box = (lon - half / ex, lat - half / ny, lon + half / ex, lat + half / ny)
    # Asked for in degrees, so its pixels are not square on the ground: give it the matching shape.
    path.write_bytes(get(AERIAL, {"bbox": ",".join(f"{v:.7f}" for v in box), "bboxSR": 4326, "imageSR": 3857, "size": "1000,1000",
                                  "format": "jpg", "f": "image"}))
    return {"id": "aerial", "title": "USGS The National Map orthoimagery", "url": AERIAL.rsplit("/", 1)[0],
            "licence": "public domain", "files": [path.name]}


def _best(files: list[dict]) -> dict | None:
    """The clearest ordinary picture of one sheet or photograph."""
    pictures = [f for f in files if f.get("mimetype") == "image/jpeg" and f.get("url")]
    return max(pictures, key=lambda f: f.get("width") or 0) if pictures else None


def library(name: str, folder: Path, most: int = 45) -> list[dict]:
    """Measured drawings and photographs from the Historic American Buildings Survey and its sister surveys."""
    found = json.loads(get(f"{LOC}/collections/historic-american-buildings-landscapes-and-engineering-records/",
                           {"q": name, "fo": "json", "c": 5}))
    out = []
    for result in found.get("results", [])[:3]:
        item = json.loads(get(f"{result['url'].rstrip('/')}/", {"fo": "json"}))
        sheets = []
        for resource in item.get("resources", []):
            caption = resource.get("caption") or "Files"
            for files in resource.get("files", []):
                picture = _best(files)
                if picture and len(sheets) < most:
                    full = next((f["url"] for f in files if f.get("mimetype") == "image/tiff"), None)
                    sheets.append({"kind": "drawing" if "rawing" in caption else "photo", "url": picture["url"], "full_size": full})
        key = re.sub(r"\W+", "-", result["url"].rstrip("/").rsplit("/", 1)[-1])

        def download(sheet, key=key):
            path = folder / f"{key}-{sheet['kind']}-{sheet['url'].rsplit('/', 1)[-1]}"
            try:
                if not path.exists():
                    path.write_bytes(get(sheet["url"]))
                sheet["file"] = path.name
            except OSError as error:
                sheet["problem"] = str(error)

        with ThreadPoolExecutor(6) as pool:
            list(pool.map(download, sheets))
        out.append({"id": f"loc-{key}", "title": result["title"], "url": result["url"],
                    "licence": item.get("item", {}).get("rights_advisory") or "see the item's rights statement", "files": sheets})
    return out


def commons(name: str, most: int = 12) -> list[dict]:
    """Photographs on Wikimedia Commons with their licences; listed, not downloaded."""
    found = json.loads(get(COMMONS, {"action": "query", "generator": "search", "gsrnamespace": 6, "gsrsearch": name, "gsrlimit": most,
                                     "prop": "imageinfo", "iiprop": "url|extmetadata", "iiurlwidth": 1280, "format": "json"}))
    if "error" in found:
        raise OSError(found["error"].get("info", "search failed"))
    out = []
    for page in found.get("query", {}).get("pages", {}).values():
        info = page.get("imageinfo", [{}])[0]
        meta = info.get("extmetadata", {})
        out.append({"id": f"commons-{page['pageid']}", "title": page["title"], "url": info.get("descriptionurl"),
                    "licence": meta.get("LicenseShortName", {}).get("value", "unknown"),
                    "by": re.sub(r"<[^>]+>", "", meta.get("Artist", {}).get("value", "")).strip(), "picture": info.get("thumburl")})
    return out
