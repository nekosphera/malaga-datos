"""Descarga varias fuentes del portal de datos abiertos del Ayuntamiento de Málaga,
las limpia y les añade el barrio y el distrito al que pertenecen (cruce por coordenadas).
Genera en data/ un CSV por tabla, listos para cargarlos en Databricks."""
import io
import os
import time
import urllib.request

import ftfy
import pandas as pd
import shapely
from pyproj import Transformer

R = "https://datosabiertos.malaga.eu/recursos/"
OUT = "data"
os.makedirs(OUT, exist_ok=True)
a_wgs84 = Transformer.from_crs(25830, 4326, always_xy=True)


def bajar(url, intentos=5):
    """Descarga con reintentos: el portal a veces responde 503 de forma puntual."""
    for i in range(intentos):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (UAX practica)"})
            with urllib.request.urlopen(req, timeout=300) as r:
                return r.read()
        except Exception as e:
            if i == intentos - 1:
                raise
            print(f"  reintento {i + 1} ({e}) {url}")
            time.sleep(30 * (i + 1))


def csv(url, **kw):
    return pd.read_csv(io.BytesIO(bajar(url)), dtype=str, encoding="utf-8", encoding_errors="replace", **kw)


def texto(s):
    """Arregla tildes mal codificadas en origen y quita espacios sobrantes."""
    return s.map(lambda v: ftfy.fix_text(v).strip() if isinstance(v, str) else v)


def guardar(df, nombre):
    df.to_csv(f"{OUT}/{nombre}.csv", index=False)
    print(f"{nombre}: {len(df)} filas")


def lonlat(x, y):
    lon, lat = a_wgs84.transform(pd.to_numeric(x, errors="coerce").values, pd.to_numeric(y, errors="coerce").values)
    return pd.Series(lon).round(6), pd.Series(lat).round(6)


# ---------- 1. Distritos ----------
d = csv(R + "urbanismoEInfraestructura/planimetria/callejero/da_cartografiaDistritoMunicipal-25830.csv")
d["geom"] = shapely.from_wkt(d.SDOAREA)
distritos = pd.DataFrame({
    "distrito_id": d.NUMERO.astype(int),
    "nombre": texto(d.NOMBRE),
    "superficie_km2": (shapely.area(d.geom) / 1e6).round(3),
}).sort_values("distrito_id")

# ---------- 2. Barrios (con su distrito, calculado por posición) ----------
b = csv(R + "urbanismoEInfraestructura/planimetria/callejero/da_cartografiaBarrio-25830.csv")
b["geom"] = shapely.from_wkt(b.SDOAREA)
arbol_d = shapely.STRtree(d.geom.values)


def distrito_de(punto):
    i = arbol_d.query(punto, predicate="intersects")
    return int(d.NUMERO.iloc[i[0]]) if len(i) else None


b4326 = csv(R + "urbanismoEInfraestructura/planimetria/callejero/da_cartografiaBarrio-4326.csv")[["NUMBARRIO", "SDOAREA"]]
barrios = pd.DataFrame({
    "barrio_id": b.NUMBARRIO.astype(int),
    "nombre": texto(b.NOMBARRIO),
    "distrito_id": [distrito_de(shapely.point_on_surface(g)) for g in b.geom],
    "superficie_km2": (shapely.area(b.geom) / 1e6).round(3),
    "centro_longitud": lonlat(pd.Series(shapely.get_x(shapely.point_on_surface(b.geom.values))),
                              pd.Series(shapely.get_y(shapely.point_on_surface(b.geom.values))))[0].values,
    "centro_latitud": lonlat(pd.Series(shapely.get_x(shapely.point_on_surface(b.geom.values))),
                             pd.Series(shapely.get_y(shapely.point_on_surface(b.geom.values))))[1].values,
}).merge(b4326.rename(columns={"NUMBARRIO": "barrio_id", "SDOAREA": "geometria_wkt"})
         .assign(barrio_id=lambda x: x.barrio_id.astype(int)), on="barrio_id", how="left")
barrios = barrios.drop_duplicates("barrio_id").sort_values("barrio_id")
distritos = distritos.drop_duplicates("distrito_id")
guardar(distritos, "distritos")
guardar(barrios, "barrios")

arbol_b = shapely.STRtree(b.geom.values)


def ubicar(x, y):
    """Devuelve barrio_id para coordenadas UTM (EPSG:25830)."""
    pts = shapely.points(pd.to_numeric(x, errors="coerce"), pd.to_numeric(y, errors="coerce"))
    idx_pt, idx_b = arbol_b.query(pts, predicate="within")
    res = pd.Series([None] * len(pts), dtype="Int64")
    res.iloc[idx_pt] = b.NUMBARRIO.iloc[idx_b].astype(int).values
    return res


# ---------- 3. Población por barrio (padrón 2021: una fila por persona) ----------
p = csv(R + "demografia/padron/2021/padronbarrios.csv", usecols=["EDAD", "SEXO", "NACI", "BARRIO"])
p["EDAD"] = pd.to_numeric(p.EDAD, errors="coerce")
poblacion = (p.assign(barrio_id=p.BARRIO.astype(int),
                      hombre=p.SEXO.eq("1"), mujer=p.SEXO.eq("6"),
                      menor_18=p.EDAD.lt(18), mayor_65=p.EDAD.ge(65),
                      extranjero=p.NACI.ne("108"))
             .groupby("barrio_id")
             .agg(habitantes=("EDAD", "size"), hombres=("hombre", "sum"), mujeres=("mujer", "sum"),
                  menores_18=("menor_18", "sum"), mayores_65=("mayor_65", "sum"),
                  extranjeros=("extranjero", "sum"), edad_media=("EDAD", "mean"))
             .reset_index())
poblacion.insert(1, "anio", 2021)
poblacion["edad_media"] = poblacion.edad_media.round(1)
guardar(poblacion, "poblacion_barrio")

# ---------- 4. Incidencias en la vía pública (GECOR + Málaga Funciona) ----------
# Los CSV de origen mezclan ";" y "," como separador y a veces comillas: se leen con una expresión regular
import re
PATRON = re.compile(
    r'^(?P<CODIGO>[^;,]+)[;,](?P<FECHA_REGISTRO>\d{4}-\d\d-\d\d[ \d:.]*)[;,]'
    r'(?P<FECHA_RESOLUCION>\d{4}-\d\d-\d\d[ \d:.]*)[;,](?P<PRIORIDAD>[^;,]*)[;,](?P<DIRECCION>.*?)[;,]'
    r'(?P<LONGITUD>\d{5,6}(?:\.\d+)?)[;,](?P<LATITUD>\d{7}(?:\.\d+)?)[;,](?P<RESTO>.*)$')
filas, descartadas = [], 0
for anio in (2025, 2026):
    raw = bajar(R + f"urbanismoEInfraestructura/GECOR/{anio}.csv").decode("utf-8", "replace")
    for linea in raw.splitlines()[1:]:
        m = PATRON.match(linea.replace('"', "").rstrip(",;"))
        if not m:
            descartadas += 1
            continue
        f = m.groupdict()
        resto = f.pop("RESTO")
        corte = max(resto.rfind(";"), resto.rfind(","))
        f["TIPO"], f["RESPONSABLE"] = (resto[:corte], resto[corte + 1:]) if corte > 0 else (resto, "")
        filas.append(f)
    print(f"GECOR {anio}: {len(raw.splitlines()) - 1} líneas")
print(f"Incidencias leídas: {len(filas)} · descartadas por formato: {descartadas}")
g = pd.DataFrame(filas)
g = g.apply(texto)
lon, lat = lonlat(g.LONGITUD, g.LATITUD)
incidencias = pd.DataFrame({
    "incidencia_id": g.CODIGO,
    "fecha_registro": pd.to_datetime(g.FECHA_REGISTRO, errors="coerce").dt.strftime("%Y-%m-%d %H:%M:%S"),
    "fecha_resolucion": pd.to_datetime(g.FECHA_RESOLUCION, errors="coerce").dt.strftime("%Y-%m-%d %H:%M:%S"),
    "prioridad": g.PRIORIDAD,
    "categoria": g.TIPO.str.split(" - ").str[0],
    "tipo": g.TIPO,
    "responsable": g.RESPONSABLE,
    "direccion": g.DIRECCION,
    "longitud": lon, "latitud": lat,
    "barrio_id": ubicar(g.LONGITUD, g.LATITUD),
})
incidencias = (incidencias.dropna(subset=["incidencia_id", "fecha_resolucion"])
               .drop_duplicates("incidencia_id", keep="last").sort_values("fecha_resolucion"))
guardar(incidencias, "incidencias")

# ---------- 5. Equipamientos (varias fuentes en una sola tabla) ----------
fuentes = {
    "desfibrilador": ("https://datosabiertos.malaga.eu/dataset/a455c822-e695-4fc4-abc9-b18f50a59a3a/resource/"
                      "097ba043-c991-4991-9ba6-ff16d44c2718/download/da_desfibriladores-25830.csv",
                      "id", "descripcion", "direccion", "wkb_geometry"),
    "centro_deportivo": (R + "deportes/equipamientos/da_deportesCentrosDeportivos-25830.csv",
                         "ID", "NOMBRE", "DIRECCION", "SDOGEOMETRIA"),
    "sede_wifi": (R + "urbanismoEInfraestructura/sedesWifi/da_sedesWifi-25830.csv",
                  "ID_EQUIPAMIENTO", "TOOLTIP", None, "SDOPUNTO"),
    "parque_canino": (R + "ambiente/parquesCaninos/da_parquesCaninos-25830.csv", None, None, None, None),
}
eq = []
for tipo, (url, c_id, c_nom, c_dir, c_geo) in fuentes.items():
    e = csv(url)
    cols = {c.upper(): c for c in e.columns}
    c_id = c_id or cols.get("ID") or cols.get("FID")
    c_nom = c_nom or cols.get("NOMBRE") or cols.get("TOOLTIP")
    c_dir = c_dir if c_dir in e.columns else cols.get("DIRECCION")
    c_geo = c_geo or next(c for c in e.columns if e[c].astype(str).str.startswith("POINT").any())
    # Fuera los elementos sin identificador (en desfibriladores son los de los autobuses, que se mueven)
    e = e[e[c_id].notna() & e[c_geo].notna()]
    pt = shapely.from_wkt(e[c_geo])
    x, y = shapely.get_x(pt), shapely.get_y(pt)
    lon, lat = lonlat(pd.Series(x), pd.Series(y))
    eq.append(pd.DataFrame({
        "equipamiento_id": tipo + "_" + e[c_id].astype(str).str.strip(),
        "tipo": tipo,
        "nombre": texto(e[c_nom]) if c_nom else None,
        "direccion": texto(e[c_dir]) if c_dir else None,
        "longitud": lon, "latitud": lat,
        "barrio_id": ubicar(pd.Series(x), pd.Series(y)),
    }))
    print(f"{tipo}: {len(e)} (columnas: {list(e.columns)[:8]}…)")
equipamientos = pd.concat(eq, ignore_index=True).drop_duplicates()
# Algún origen repite identificador para elementos distintos: se numeran para que la clave sea única
rep = equipamientos.groupby("equipamiento_id").cumcount()
equipamientos.loc[rep > 0, "equipamiento_id"] += "_" + rep[rep > 0].astype(str)
guardar(equipamientos, "equipamientos")

# ---------- Resumen de calidad del cruce ----------
for n, t in [("incidencias", incidencias), ("equipamientos", equipamientos)]:
    print(f"{n}: {t.barrio_id.notna().mean():.1%} con barrio asignado")
print("barrios sin distrito:", barrios.distrito_id.isna().sum())
