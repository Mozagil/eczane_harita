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
# 1) OSM website tags (Overpass mirrors, short timeouts)
osm = []
q = '[out:json][timeout:60];(nwr[amenity=pharmacy](48.55,11.15,48.85,11.80);nwr[amenity=pharmacy](48.235,11.42,48.275,11.49);nwr[amenity=pharmacy](48.132,11.555,48.165,11.592););out center tags;'
for host in ("https://overpass.openstreetmap.fr/api/interpreter", "https://maps.mail.ru/osm/tools/overpass/api/interpreter", "https://overpass-api.de/api/interpreter"):
    try:
        r = requests.post(host, data={"data": q}, headers={"User-Agent": "eczane-harita/1.0 (github.com/Mozagil/eczane_harita)"}, timeout=(10, 75))
        osm = r.json()["elements"]; break
    except Exception as e:
        print("overpass fail", host, str(e)[:80], flush=True)
print("osm pharmacies", len(osm), flush=True)
OVR = {"Stadt-Apotheke|Ingolstadt": "https://www.stadt-apotheke-ingolstadt.de", "Süd-Apotheke|Ingolstadt": "https://www.suedapotheke-ingolstadt.de",
       "St. Josefs-Apotheke|Ingolstadt": "http://st-josefs-apotheke-ingolstadt.de", "Florian-Apotheke|Ingolstadt": "http://www.florian-apotheke-ingolstadt.de",
       "Hollis Apotheke|Ingolstadt": "https://www.hollis-apotheken.de", "Apotheke am Klinikum|Ingolstadt": "https://www.hollis-apotheken.de",
       "gesundleben Apotheke im Medi-IN-Park|Ingolstadt": "https://www.hollis-apotheken.de", "Bären-Apotheke|Ingolstadt": "https://www.hollis-apotheken.de"}
def okurl(w):
    return w and not any(x in w.lower() for x in DIRS)
for p in PH:
    p["site"] = OVR.get(p["name"] + "|" + p["sec"]); p["src"] = "known" if p["site"] else None
    if p["site"]: continue
    best = None
    for e in osm:
        la = e.get("lat") or e.get("center", {}).get("lat"); lo = e.get("lon") or e.get("center", {}).get("lon")
        if la is None: continue
        d = dist(p["lat"], p["lon"], la, lo)
        if d < 150 and (best is None or d < best[0]): best = (d, e.get("tags", {}))
    if best:
        t = best[1]; w = t.get("website") or t.get("contact:website") or t.get("url")
        p["osm_name"] = t.get("name")
        if okurl(w):
            p["site"] = w if w.startswith("http") else "https://" + w; p["src"] = "osm"
# 1b) Nominatim extratags
NUA = {"User-Agent": "eczane-harita/1.0 (github.com/Mozagil/eczane_harita)", "Accept-Language": "de"}
nfail = 0
for p in PH:
    if p["site"] or nfail > 6: continue
    try:
        r = requests.get("https://nominatim.openstreetmap.org/search", params={"q": "Apotheke", "format": "jsonv2", "extratags": 1, "limit": 20, "bounded": 1,
                         "viewbox": f'{p["lon"]-0.003},{p["lat"]+0.002},{p["lon"]+0.003},{p["lat"]-0.002}'}, headers=NUA, timeout=(8, 20))
        best = None
        for e in r.json():
            d = dist(p["lat"], p["lon"], float(e["lat"]), float(e["lon"]))
            if e.get("type") == "pharmacy" and d < 150 and (best is None or d < best[0]): best = (d, e)
        if best:
            t = best[1].get("extratags") or {}; w = t.get("website") or t.get("contact:website") or t.get("url")
            p["osm_name"] = best[1].get("name")
            if okurl(w):
                p["site"] = w if w.startswith("http") else "https://" + w; p["src"] = "nominatim"
        nfail = 0
    except Exception as e:
        nfail += 1; print("nominatim fail", str(e)[:80], flush=True)
    time.sleep(1.1)
print("after osm/nominatim:", sum(1 for p in PH if p["site"]), flush=True)
# 2) validate + discover (search engines with generic link extraction, domain guesses), all validated by postcode on the site
from urllib.parse import unquote
import base64
def fetch(u, to=(6, 12)):
    try:
        r = requests.get(u, headers=UA, timeout=to, allow_redirects=True)
        return r.text if r.status_code < 400 else "", r.url
    except Exception:
        return "", u
def validate(u, p):
    """True if the site mentions the pharmacy's postcode (homepage, impressum or kontakt) and 'apothe'."""
    plz = p["city"].split()[0]
    html, final = fetch(u)
    if not html: return None
    host = urlparse(final).netloc.lower()
    if any(x in host for x in DIRS): return None
    low = html.lower()
    if "apothe" not in low: return None
    if plz in html: return final
    root = f"{urlparse(final).scheme}://{urlparse(final).netloc}"
    s = BeautifulSoup(html, "html.parser"); extra = []
    for a in s.find_all("a", href=True):
        if re.search(r"impressum|kontakt|contact|standort|filial", a["href"] + " " + a.get_text(" "), re.I):
            extra.append(urljoin(final, a["href"]))
    for e in list(dict.fromkeys(extra))[:4] + [root + "/impressum", root + "/kontakt"]:
        h2, _ = fetch(e)
        if plz in h2: return final
    return None
ENG = [("mojeek", "https://www.mojeek.com/search?q={q}"), ("brave", "https://search.brave.com/search?q={q}"),
       ("qwant", "https://lite.qwant.com/?q={q}&locale=de_DE"), ("ecosia", "https://www.ecosia.org/search?q={q}"),
       ("bing", "https://www.bing.com/search?q={q}&cc=DE&setlang=de"), ("ddg", "https://lite.duckduckgo.com/lite/?q={q}&kl=de-de")]
ENGDOM = ("mojeek", "brave.com", "qwant", "ecosia", "bing.", "microsoft", "duckduckgo", "msn.", "live.com", "go.microsoft")
engfail = {n: 0 for n, _ in ENG}; engok = {n: 0 for n, _ in ENG}
def links(html):
    out = []
    for a in BeautifulSoup(html, "html.parser").find_all("a", href=True):
        h = a["href"]
        m = re.search(r"uddg=([^&]+)", h)
        if m: h = unquote(m.group(1))
        m = re.search(r"[?&]u=a1([A-Za-z0-9_-]+)", h)
        if m:
            try: h = base64.urlsafe_b64decode(m.group(1) + "=" * (-len(m.group(1)) % 4)).decode("utf-8", "ignore")
            except Exception: pass
        if not h.startswith("http"): continue
        host = urlparse(h).netloc.lower()
        if any(x in host for x in ENGDOM) or any(x in host for x in DIRS): continue
        root = f"{urlparse(h).scheme}://{host}"
        if root not in out: out.append(root)
    return out
def slug(t):
    t = t.lower()
    for a_, b_ in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")): t = t.replace(a_, b_)
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")
def guesses(p):
    n = slug(re.sub(r"\b(ohg|e\.k\.|e\. k\.)\b", "", p["name"], flags=re.I)); c = slug(re.sub(r"^\d+\s*", "", p["city"]).split(" a.d.")[0].split(" an der")[0])
    c = c.split("-")[0] if c.startswith(("ingolstadt", "muenchen", "dachau")) else c
    n2 = n.replace("-", ""); out = []
    for nn in (n, n2):
        for dom in (f"{nn}-{c}", f"{nn}{c}", nn, f"{nn}-{c.split('-')[0]}"):
            for tld in (".de",):
                out.append(f"https://www.{dom}{tld}")
    return list(dict.fromkeys(out))
def discover(p):
    if p["src"] == "known": p["valid"] = True; return
    if p["site"]:
        v = validate(p["site"], p)
        if v: p["site"] = v; p["valid"] = True; return
        p["osm_site_unverified"] = p["site"]
    cands = []
    q = quote(f'{p["name"]} {p["street"]} {p["city"]}')
    for n, tpl in ENG:
        if engfail[n] > 8: continue
        html, _ = fetch(tpl.format(q=q), (6, 12))
        ls = links(html) if html else []
        if ls: engok[n] += 1; engfail[n] = 0
        else: engfail[n] += 1
        for l in ls[:8]:
            if l not in cands: cands.append(l)
        if len(cands) >= 10: break
    cands.sort(key=lambda u: 0 if "apothe" in u or "apo" in urlparse(u).netloc else 1)
    p["cands"] = cands[:10]
    for u in cands[:10] + guesses(p):
        v = validate(u, p)
        if v: p["site"] = v; p["src"] = "found"; p["valid"] = True; return
    if p.get("osm_site_unverified"):
        p["site"] = p["osm_site_unverified"]; p["valid"] = False
    else:
        p["site"] = None; p["src"] = None
with ThreadPoolExecutor(6) as ex:
    list(ex.map(discover, PH))
print("engines ok", engok, flush=True)
print("with site", sum(1 for p in PH if p["site"]), "valid", sum(1 for p in PH if p.get("valid")), {k: sum(1 for p in PH if p["src"] == k) for k in ("known", "osm", "nominatim", "found")}, flush=True)
json.dump(PH, open("jobs/results.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
# 3) crawl
LINK = re.compile(r"karriere|job|stellen|mitarbeit|bewerb|team|ueber-uns|über uns|uber-uns|aktuell|ausbildung|wir-suchen|verstaerkung|verstärkung|news", re.I)
JOBCTX = re.compile(r"stellenangebot|stellenanzeige|wir suchen|suchen wir|gesucht|verstärkung|verstaerkung|bewerbung|bewerben|m\s*/\s*w\s*/\s*d|w\s*/\s*m\s*/\s*d|vollzeit|teilzeit|karriere|jobs?\b|offene stelle", re.I)
APO = re.compile(r"(?<![a-zäöü])(apotheker(\s*[/*:_]?\s*-?in(nen)?)?|approbierte[rn]?|filialleit\w*|pharmazeut(\s*[/*:_]?\s*in)?)(?![a-zäöü])", re.I)
OTHER = re.compile(r"\bPTA\b|\bPKA\b|pharmazeutisch-technisch|pharmazeutisch-kaufm|bote|fahrer|praktikant|\bPhiP\b|auszubildende", re.I)
def get(u):
    try:
        r = requests.get(u, headers=UA, timeout=(8, 15), allow_redirects=True)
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
