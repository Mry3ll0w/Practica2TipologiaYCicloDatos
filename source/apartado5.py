"""Apartado 5: comparación de las tres fuentes de metadatos de los 20 ficheros.

Trabaja solo con los CSV generados en los apartados anteriores (no envía peticiones):
    dataset/metadata_description.csv   ficha del catálogo (extmetadata)
    dataset/metadata_exif_api.csv      EXIF que extrajo el catálogo (commonmetadata)
    dataset/metadata_file.csv          metadatos leídos del propio fichero (20 filas)

Cada valor se limpia y se normaliza (ver clean y parse) y se compara con la regla de
su metadato (ver coincide). Para cada fichero y metadato se asigna una categoría:
    all_present_agree     las tres fuentes tienen valor y coinciden (todas las parejas)
    all_present_disagree  las tres tienen valor pero no todas coinciden
    two_present_agree     exactamente dos tienen valor y coinciden
    two_present_disagree  exactamente dos tienen valor y discrepan
    only_one              solo una fuente tiene valor
    none                  ninguna fuente tiene valor

Uso:
    python source/apartado5.py            # resumen + bloque "analysis" de results.json
    python source/apartado5.py --detail   # anterior +la clasificación fichero a fichero
"""
import argparse
import html
import re
import sys
from datetime import datetime
from pathlib import Path

from apartado3 import read_csv
from common import DATASET_DIR, RESULTS_PATH, set_block

FIELDS = ["date", "latitude", "longitude", "altitude", "author",
          "make", "model", "software", "orientation"]
CATEGORIES = ["all_present_agree", "all_present_disagree", "two_present_agree",
              "two_present_disagree", "only_one", "none"]
SOURCES = ["ficha", "exif_api", "fichero"]

# Tolerancias numéricas de coincidencia (anexo: las reglas las define cada estudiante).
TOLERANCE = {
    "latitude": 1e-4,     # grados (~11 m); la ficha redondea a 6 decimales
    "longitude": 1e-4,
    "altitude": 0.5,      # metros; el EXIF del catálogo y Pillow escriben 372 y 372.0
    "orientation": 0.0,
}
# Textos que equivalen a "sin valor" tras la limpieza.
PLACEHOLDERS = {"unknown date", "unknown", "n/a", "none", "?"}
MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august",
     "september", "october", "november", "december"], 1)}
# Precisión de una fecha y nº de componentes (año, mes, día, hora, minuto, segundo) que se comparan.
PRECISION = {"year": 1, "day": 3, "minute": 5, "second": 6}


# --- Limpieza y normalización ---------------------------------------------------------------------
def clean(raw: str) -> str:
    """Quita etiquetas HTML, decodifica entidades, unifica espacios y descarta marcadores."""
    text = html.unescape(re.sub(r"<[^>]*>", "", raw or "")).replace("\xa0", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return "" if text.lower() in PLACEHOLDERS else text


def parse_date(text: str):
    """Devuelve ("date", (precisión, datetime)) o ("text", texto) si no se puede interpretar."""
    for fmt, prec in (("%Y:%m:%d %H:%M:%S", "second"),     # EXIF
                      ("%Y-%m-%d %H:%M:%S", "second"),
                      ("%Y-%m-%dT%H:%M:%S", "second"),
                      ("%Y-%m-%d %H:%M", "minute"),
                      ("%Y-%m-%d", "day")):
        try:
            return "date", (prec, datetime.strptime(text, fmt))
        except ValueError:
            pass
    m = re.fullmatch(r"(?:taken on )?(\d{1,2}) ([a-z]+) (\d{4})", text.lower())
    if m and m.group(2) in MONTHS:                         # "Taken on 8 April 2024"
        try:
            return "date", ("day", datetime(int(m.group(3)), MONTHS[m.group(2)], int(m.group(1))))
        except ValueError:
            pass
    if re.fullmatch(r"\d{4}", text):                       # solo el año
        return "date", ("year", datetime(int(text), 1, 1))
    return "text", text.casefold()


def parse(field: str, raw: str):
    """Valor normalizado de una fuente, o None si no hay valor."""
    text = clean(raw)
    if not text:
        return None
    if field == "date":
        return parse_date(text)
    if field in ("latitude", "longitude", "altitude", "orientation"):
        try:
            return "num", float(text)
        except ValueError:
            return "text", text.casefold()
    if field in ("make", "model", "software"):
        return "text", text.casefold()
    return "text", text            # author: seudónimo, solo se puede comparar tal cual


def coincide(field: str, a, b) -> bool:
    """Regla de coincidencia de dos valores ya normalizados."""
    if a[0] != b[0]:
        return False
    if a[0] == "text":
        return a[1] == b[1]
    if a[0] == "num":
        return abs(a[1] - b[1]) <= TOLERANCE.get(field, 0.0) + 1e-12
    (p1, d1), (p2, d2) = a[1], b[1]                        # fechas: precisión más gruesa de las dos
    n = min(PRECISION[p1], PRECISION[p2])
    key = lambda d: (d.year, d.month, d.day, d.hour, d.minute, d.second)[:n]
    return key(d1) == key(d2)


def classify(field: str, values: list) -> str:
    present = [v for v in values if v is not None]
    if not present:
        return "none"
    if len(present) == 1:
        return "only_one"
    agree = all(coincide(field, a, b) for i, a in enumerate(present) for b in present[i + 1:])
    prefix = "all_present" if len(present) == 3 else "two_present"
    return f"{prefix}_{'agree' if agree else 'disagree'}"


# --- Ejecución --------------------------------------------------------------------------------------
def run(dataset_dir: Path = DATASET_DIR, results_path: Path = RESULTS_PATH) -> dict:
    files = read_csv(dataset_dir / "metadata_file.csv")
    by_title = {name: {r["title"]: r for r in read_csv(dataset_dir / f"{name}.csv")}
                for name in ("metadata_description", "metadata_exif_api")}
    counts = {f: dict.fromkeys(CATEGORIES, 0) for f in FIELDS}
    detail = []
    for row in files:
        title = row["title"]
        layers = [by_title["metadata_description"].get(title, {}),
                  by_title["metadata_exif_api"].get(title, {}), row]
        item = {"title": title, "fields": {}}
        for f in FIELDS:
            raw = [layer.get(f, "") for layer in layers]
            category = classify(f, [parse(f, r) for r in raw])
            counts[f][category] += 1
            item["fields"][f] = (category, [clean(r) for r in raw])
        detail.append(item)
    set_block("analysis", {"comparisons": counts}, results_path)
    return {"counts": counts, "detail": detail, "n": len(files)}


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):      # evita errores con tildes y alfabetos no latinos
        sys.stdout.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--detail", action="store_true", help="mostrar la clasificación fichero a fichero")
    parser.add_argument("--dataset", type=Path, default=DATASET_DIR, help="carpeta con los CSV")
    parser.add_argument("--results", type=Path, default=RESULTS_PATH, help="results.json a actualizar")
    args = parser.parse_args()

    out = run(args.dataset, args.results)
    print(f"Ficheros comparados: {out['n']}")
    print(f"{'':12s}" + "".join(f"{c[:20]:>22s}" for c in CATEGORIES))
    for f in FIELDS:
        print(f"{f:12s}" + "".join(f"{out['counts'][f][c]:22d}" for c in CATEGORIES))
    if args.detail:
        for i, item in enumerate(out["detail"]):
            print(f"\n[{i}] {item['title'][:80]}")
            for f, (category, values) in item["fields"].items():
                if category != "none":
                    shown = " | ".join(f"{s}={v[:28]!r}" for s, v in zip(SOURCES, values) if v)
                    print(f"  {f:12s} {category:21s} {shown}")


if __name__ == "__main__":
    main()
