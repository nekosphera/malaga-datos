# Málaga por barrios · datos abiertos del Ayuntamiento de Málaga

Práctica de Databricks: varias fuentes del [portal de datos abiertos](https://datosabiertos.malaga.eu)
descargadas por GitHub cada día y relacionadas en Unity Catalog a través del **barrio** y el **distrito**.

| Fichero (`data/`) | Fuente del portal | Contenido |
|---|---|---|
| `distritos.csv` | Sistema de Información Cartográfica · Distrito municipal | 11 distritos |
| `barrios.csv` | Sistema de Información Cartográfica · Barrio | Barrios con su distrito (calculado por posición), un punto central (para mapas) y su polígono (WKT, EPSG:4326) |
| `poblacion_barrio.csv` | Padrón de habitantes por barrios 2021 | Habitantes, sexo, edad y extranjeros por barrio (último padrón publicado por barrios) |
| `incidencias.csv` | Incidencias resueltas en la vía pública 2025 y 2026 (GECOR y Málaga Funciona) | Cada incidencia con su barrio (calculado por coordenadas) |
| `equipamientos.csv` | Desfibriladores, centros deportivos, sedes wifi y parques caninos | Cada equipamiento con su barrio (calculado por coordenadas) |

- `scripts/descargar.py` descarga, limpia (tildes, separadores mezclados, coordenadas UTM → GPS) y asigna barrio por posición.
- GitHub lo ejecuta **cada día a las 06:15** y solo guarda si algo ha cambiado.

## Uso en Databricks Free Edition
- **A mano:** Workspace → Create → Git folder → pegar la URL de este repo → abrir `databricks_carga.py` → Run all.
- **Programado:** `databricks jobs create --json @job_malaga.json` (o crear el job desde la interfaz) → cada día a las 07:00.

Licencia de los datos: CC BY 4.0 · Ayuntamiento de Málaga.
