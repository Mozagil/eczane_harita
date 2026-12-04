import json, re, math, time, sys
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, urlparse, quote
import requests
from bs4 import BeautifulSoup
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36", "Accept-Language": "de-DE,de;q=0.9"}
PH = json.load(open("jobs/pharmacies.json", encoding="utf-8"))
DIRS = ("gelbeseiten", "dasoertliche", "11880", "apotheken.de", "aponet", "google.", "facebook", "instagram", "yelp", "golocal", "cylex", "meinestadt",
        "werkenntdenbesten", "apotheken-umschau", "ihreapotheken", "sellwerk", "branchenbuch", "tripadvisor", "wikipedia", "jameda", "kununu", "indeed",
        "stepstone", "apotheke-adhoc", "dastelefonbuch", "hotfrog", "yellowmap", "stadtbranchenbuch", "duckduckgo", "bing.", "pflegesuche", "apomio", "docinsider",
        "linkedin", "xing", "youtube", "gesund.de", "aposuche", "nachtapotheke", "apotheken-notdienst", "oeffnungszeiten", "mapquest", "foursquare", "pointoo", "firmenwissen", "northdata")
def dist(a, b, c, d):
    return 6371000 * math.hypot(math.radians(c - a), math.radians(d - b) * math.cos(math.radians(a)))
# 1) OSM website tags
osm = []
q = '[out:json][timeout:90];(nwr[amenity=pharmacy](48.55,11.15,48.85,11.80);nwr[amenity=pharmacy](48.235,11.42,48.275,11.49);nwr[amenity=pharmacy](48.132,11.555,48.165,11.592););out center tags;'
for host in ("https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter", "https://overpass.private.coffee/api/interpreter"):
    try:
        r = requests.post(host, data={"data": q}, headers=UA, timeout=120)
        osm = r.json()["elements"]; break
    except Exception as e:
        print("overpass fail", host, e, flush=True)
print("osm pharmacies", len(osm), flush=True)
for p in PH:
    best = None
    for e in osm:
        la = e.get("lat") or e.get("center", {}).get("lat"); lo = e.get("lon") or e.get("center", {}).get("lon")
        if la is None: continue
        d = dist(p["lat"], p["lon"], la, lo)
        if d < 150 and (best is None or d < best[0]): best = (d, e.get("tags", {}))
    p["site"] = None; p["src"] = None
    if best:
        t = best[1]; w = t.get("website") or t.get("contact:website") or t.get("url")
        p["osm_name"] = t.get("name"); p["osm_d"] = round(best[0])
        if w and not any(x in w for x in DIRS):
            p["site"] = w if w.startswith("http") else "https://" + w; p["src"] = "osm"
# 2) fallback: web search
def ddg(qs):
    out = []
    try:
        r = requests.post("https://html.duckduckgo.com/html/", data={"q": qs, "kl": "de-de"}, headers=UA, timeout=30)
        s = BeautifulSoup(r.text, "html.parser")
        for a in s.select("a.result__a"):
            h = a.get("href", "")
            m = re.search(r"uddg=([^&]+)", h)
            if m:
                from urllib.parse import unquote
                h = unquote(m.group(1))
            out.append(h)
    except Exception as e:
        print("ddg fail", e, flush=True)
    return out
for p in PH:
    if p["site"]: continue
    res = ddg(f'{p["name"]} {p["street"]} {p["city"]}')
    time.sleep(2.5)
    p["cands"] = res[:6]
    for h in res:
        host = urlparse(h).netloc.lower()
        if host and not any(x in host for x in DIRS):
            p["site"] = h; p["src"] = "search"; break
print("with site", sum(1 for p in PH if p["site"]), "of", len(PH), flush=True)
# 3) crawl
LINK = re.compile(r"karriere|job|stellen|mitarbeit|bewerb|team|ueber-uns|über uns|uber-uns|aktuell|ausbildung|wir-suchen|verstaerkung|verstärkung|news", re.I)
JOBCTX = re.compile(r"stellenangebot|stellenanzeige|wir suchen|suchen wir|gesucht|verstärkung|verstaerkung|bewerbung|bewerben|m\s*/\s*w\s*/\s*d|w\s*/\s*m\s*/\s*d|vollzeit|teilzeit|karriere|jobs?\b|offene stelle", re.I)
APO = re.compile(r"(?<![a-zäöü])(apotheker(\s*[/*:_]?\s*-?in(nen)?)?|approbierte[rn]?|filialleit\w*|pharmazeut(\s*[/*:_]?\s*in)?)(?![a-zäöü])", re.I)
OTHER = re.compile(r"\bPTA\b|\bPKA\b|pharmazeutisch-technisch|pharmazeutisch-kaufm|bote|fahrer|praktikant|\bPhiP\b|auszubildende", re.I)
def get(u):
    try:
        r = requests.get(u, headers=UA, timeout=25, allow_redirects=True)
        if "text/html" not in r.headers.get("content-type", "text/html"): return None, r.url, r.status_code
        return r.text, r.url, r.status_code
    except Exception as e:
        return None, u, str(e)[:60]
def text_of(html):
    s = BeautifulSoup(html, "html.parser")
    for t in s(["script", "style", "noscript"]): t.decompose()
    return s, re.sub(r"\s+", " ", s.get_text(" "))
def crawl(p):
    if not p["site"]: return
    html, final, st = get(p["site"])
    p["status"] = st; p["final"] = final; p["pages"] = []; p["apo"] = []; p["other"] = []
    if not html: return
    seen = {final.rstrip("/")}; queue = [(final, html)]
    s, _ = text_of(html)
    base = urlparse(final).netloc.replace("www.", "")
    links = []
    for a in s.find_all("a", href=True):
        h = urljoin(final, a["href"]).split("#")[0]
        if urlparse(h).netloc.replace("www.", "") != base: 
            if not re.search(r"karriere|job|stellen|bewerb", h, re.I): continue
        if LINK.search(a["href"]) or LINK.search(a.get_text(" ")):
            if h.rstrip("/") not in seen and not re.search(r"\.(pdf|jpg|png|zip)$", h, re.I):
                seen.add(h.rstrip("/")); links.append(h)
    links.sort(key=lambda h: 0 if re.search(r"karriere|job|stellen|bewerb|wir-suchen", h, re.I) else 1)
    for h in links[:8]:
        t, f, st2 = get(h)
        if t: queue.append((f, t))
    for u, t in queue:
        _, txt = text_of(t)
        p["pages"].append(u)
        for m in APO.finditer(txt):
            ctx = txt[max(0, m.start() - 170): m.end() + 170]
            if JOBCTX.search(ctx):
                sn = ctx.strip()
                if not any(sn[:60] in x["t"] or x["t"][:60] in sn for x in p["apo"]) and len(p["apo"]) < 4:
                    p["apo"].append({"u": u, "t": sn})
        for m in OTHER.finditer(txt):
            ctx = txt[max(0, m.start() - 120): m.end() + 120]
            if JOBCTX.search(ctx) and len(p["other"]) < 2 and not any(ctx[:50] in x["t"] for x in p["other"]):
                p["other"].append({"u": u, "t": ctx.strip()})
with ThreadPoolExecutor(8) as ex:
    list(ex.map(crawl, PH))
json.dump(PH, open("jobs/results.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("apo hits", sum(1 for p in PH if p.get("apo")), flush=True)
