# Databricks notebook source
# MAGIC %md
# MAGIC # Málaga por barrios · carga en Unity Catalog
# MAGIC Crea el esquema `workspace.malaga` con 5 tablas relacionadas por **barrio** y **distrito**:
# MAGIC
# MAGIC | Tabla | Clave principal | Relaciones |
# MAGIC |---|---|---|
# MAGIC | `distritos` | `distrito_id` | — |
# MAGIC | `barrios` | `barrio_id` | → `distritos` |
# MAGIC | `poblacion_barrio` | `barrio_id`, `anio` | → `barrios` |
# MAGIC | `incidencias` | `incidencia_id` | → `barrios` |
# MAGIC | `equipamientos` | `equipamiento_id` | → `barrios` |
# MAGIC
# MAGIC Las incidencias se cargan de forma **incremental** (MERGE); el resto se reemplaza en cada ejecución.
# MAGIC Se puede ejecutar a mano (haz **Pull** antes en el Git folder) o como job programado.

# COMMAND ----------
import os
import pandas as pd

try:
    base = os.path.dirname(dbutils.notebook.entry_point.getDbutils().notebook().getContext().notebookPath().get())
    repo = f"/Workspace{base}" if os.path.isdir(f"/Workspace{base}/data") else os.getcwd()
except Exception:
    repo = os.getcwd()
print("Leyendo datos de", repo)

E = "workspace.malaga"
spark.sql(f"CREATE SCHEMA IF NOT EXISTS {E}")

# COMMAND ----------
# 1. Definición de tablas con claves principales (PK) y foráneas (FK)
ddl = {
    "distritos": """
        distrito_id INT NOT NULL, nombre STRING, superficie_km2 DOUBLE,
        CONSTRAINT pk_distritos PRIMARY KEY (distrito_id)""",
    "barrios": f"""
        barrio_id INT NOT NULL, nombre STRING, distrito_id INT, superficie_km2 DOUBLE,
        centro_longitud DOUBLE, centro_latitud DOUBLE, geometria_wkt STRING,
        CONSTRAINT pk_barrios PRIMARY KEY (barrio_id),
        CONSTRAINT fk_barrios_distrito FOREIGN KEY (distrito_id) REFERENCES {E}.distritos""",
    "poblacion_barrio": f"""
        barrio_id INT NOT NULL, anio INT NOT NULL, habitantes INT, hombres INT, mujeres INT,
        menores_18 INT, mayores_65 INT, extranjeros INT, edad_media DOUBLE,
        CONSTRAINT pk_poblacion PRIMARY KEY (barrio_id, anio),
        CONSTRAINT fk_poblacion_barrio FOREIGN KEY (barrio_id) REFERENCES {E}.barrios""",
    "incidencias": f"""
        incidencia_id STRING NOT NULL, fecha_registro TIMESTAMP, fecha_resolucion TIMESTAMP,
        prioridad STRING, categoria STRING, tipo STRING, responsable STRING, direccion STRING,
        longitud DOUBLE, latitud DOUBLE, barrio_id INT,
        CONSTRAINT pk_incidencias PRIMARY KEY (incidencia_id),
        CONSTRAINT fk_incidencias_barrio FOREIGN KEY (barrio_id) REFERENCES {E}.barrios""",
    "equipamientos": f"""
        equipamiento_id STRING NOT NULL, tipo STRING, nombre STRING, direccion STRING,
        longitud DOUBLE, latitud DOUBLE, barrio_id INT,
        CONSTRAINT pk_equipamientos PRIMARY KEY (equipamiento_id),
        CONSTRAINT fk_equipamientos_barrio FOREIGN KEY (barrio_id) REFERENCES {E}.barrios""",
}
for tabla, cols in ddl.items():          # en este orden: primero las tablas a las que otras apuntan
    spark.sql(f"CREATE TABLE IF NOT EXISTS {E}.{tabla} ({cols})")

# Si una versión nueva del repositorio trae columnas nuevas, se añaden a la tabla existente
for tabla in ddl:
    actuales = {c.name for c in spark.table(f"{E}.{tabla}").schema}
    nuevas = [c for c in pd.read_csv(f"{repo}/data/{tabla}.csv", nrows=0).columns if c not in actuales]
    if nuevas:
        spark.sql(f"ALTER TABLE {E}.{tabla} ADD COLUMNS ({', '.join(c + ' DOUBLE' for c in nuevas)})")
        print(f"{tabla}: columnas añadidas {nuevas}")

# COMMAND ----------
# 2. Carga de datos
def leer(tabla):
    pdf = pd.read_csv(f"{repo}/data/{tabla}.csv")
    esquema = spark.table(f"{E}.{tabla}").schema
    for c in esquema:
        t = c.dataType.simpleString()
        if t == "timestamp":
            pdf[c.name] = pd.to_datetime(pdf[c.name], errors="coerce")
        elif t == "int":
            pdf[c.name] = pd.to_numeric(pdf[c.name], errors="coerce").astype("Int64")
    pdf = pdf.astype(object).where(pdf.notna(), None)
    return spark.createDataFrame(pdf[[c.name for c in esquema]], esquema)

resumen = []
for tabla in ["distritos", "barrios", "poblacion_barrio", "equipamientos"]:
    df = leer(tabla)
    df.write.mode("overwrite").insertInto(f"{E}.{tabla}")
    resumen.append((tabla, "reemplazada", df.count()))

antes = spark.table(f"{E}.incidencias").count()
leer("incidencias").createOrReplaceTempView("nuevas")
spark.sql(f"""
    MERGE INTO {E}.incidencias t USING nuevas n ON t.incidencia_id = n.incidencia_id
    WHEN MATCHED THEN UPDATE SET *
    WHEN NOT MATCHED THEN INSERT *""")
resumen.append(("incidencias", "incremental (MERGE)", spark.table(f"{E}.incidencias").count() - antes))
display(spark.createDataFrame(resumen, "tabla string, modo string, filas long"))

# COMMAND ----------
# 3. Vista con indicadores por barrio (usa todas las relaciones)
spark.sql(f"""
CREATE OR REPLACE VIEW {E}.indicadores_barrio AS
SELECT b.barrio_id, b.nombre AS barrio, d.nombre AS distrito, b.centro_longitud, b.centro_latitud,
       p.habitantes,
       i.incidencias,
       round(1000 * i.incidencias / p.habitantes, 1)             AS incidencias_por_1000_hab,
       e.desfibriladores, e.equipamientos,
       round(10000 * e.equipamientos / p.habitantes, 1)          AS equipamientos_por_10000_hab
FROM {E}.barrios b
JOIN {E}.distritos d USING (distrito_id)
LEFT JOIN {E}.poblacion_barrio p ON p.barrio_id = b.barrio_id
LEFT JOIN (SELECT barrio_id, count(*) AS incidencias FROM {E}.incidencias GROUP BY barrio_id) i
       ON i.barrio_id = b.barrio_id
LEFT JOIN (SELECT barrio_id, count(*) AS equipamientos,
                  count_if(tipo = 'desfibrilador') AS desfibriladores
           FROM {E}.equipamientos GROUP BY barrio_id) e
       ON e.barrio_id = b.barrio_id
""")

# COMMAND ----------
# MAGIC %sql
# MAGIC -- Ejemplo: los 10 barrios con más incidencias por cada 1.000 habitantes (barrios de más de 1.000 habitantes)
# MAGIC SELECT barrio, distrito, habitantes, incidencias, incidencias_por_1000_hab, desfibriladores
# MAGIC FROM workspace.malaga.indicadores_barrio
# MAGIC WHERE habitantes > 1000
# MAGIC ORDER BY incidencias_por_1000_hab DESC
# MAGIC LIMIT 10
