"""Explora el portal de datos abiertos de Málaga (API CKAN): datasets, recursos y cabeceras CSV."""
import io, json, sys, urllib.request, urllib.parse
API = "https://datosabiertos.malaga.eu/api/3/action/"
def get(u, n=None):
    req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0 (UAX practica)"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read(n) if n else r.read()
def buscar(q, rows=8):
    d = json.loads(get(API + "package_search?" + urllib.parse.urlencode({"q": q, "rows": rows, "sort": "metadata_modified desc"})))
    print(f"\n######## {q}  ({d['result']['count']} resultados)")
    for p in d["result"]["results"]:
        print(f"\n== {p['title']}  [{p['name']}]  mod={p['metadata_modified'][:10]}  freq={p.get('frequency') or p.get('accrualPeriodicity') or ''}")
        for r in p["resources"]:
            fmt = (r.get("format") or "").upper()
            print(f"   - {fmt:8} {r.get('last_modified') or r.get('created','')[:10]}  {r['url']}")
            if fmt == "CSV" and len(sys.argv) > 1:
                try:
                    txt = get(r["url"], 3000).decode("latin-1", "replace")
                    for l in txt.splitlines()[:3]: print("       |", l[:400])
                except Exception as e: print("       ! ", e)
for q in sys.argv[1].split(";") if len(sys.argv) > 1 else []:
    buscar(q)
