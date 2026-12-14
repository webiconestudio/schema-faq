"""Comparación con un informe anterior: qué se ha arreglado, qué sigue y qué es nuevo."""
from __future__ import annotations

import csv
import re
from pathlib import Path


def _url(u: str) -> str:
    return re.sub(r"^https?://(www\.)?", "", u.strip()).split("#")[0].rstrip("/").lower()


def _clave(url, modulo, nivel, mensaje):
    return (_url(url), modulo, nivel, re.sub(r"\s+", " ", mensaje).strip())


def leer_anterior(ruta: str) -> list[dict]:
    r = Path(ruta)
    if r.is_dir():
        r = r / "resumen.csv"
    if not r.exists():
        raise SystemExit(f"No encuentro el informe anterior: {r}")
    with open(r, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def comparar(anterior: list[dict], paginas: list[dict]) -> dict:
    """Solo compara las páginas revisadas en las dos ejecuciones."""
    urls_ahora = {_url(pg["url"]) for pg in paginas}
    urls_antes = {_url(f["url"]) for f in anterior}
    comunes = urls_ahora & urls_antes
    antes = {_clave(f["url"], f["modulo"], f["nivel"], f["mensaje"]): f for f in anterior if _url(f["url"]) in comunes}
    ahora = {}
    for pg in paginas:
        for h in pg["hallazgos"]:
            if _url(h.url) in comunes:
                ahora[_clave(h.url, h.modulo, h.nivel, h.mensaje)] = h
    arreglados = [antes[k] for k in antes if k not in ahora]
    nuevos = [ahora[k] for k in ahora if k not in antes]
    siguen = [ahora[k] for k in ahora if k in antes]
    return {
        "paginas": len(comunes),
        "solo_antes": sorted(urls_antes - urls_ahora),
        "solo_ahora": sorted(urls_ahora - urls_antes),
        "arreglados": [{"url": f["url"], "modulo": f["modulo"], "nivel": f["nivel"], "tipo": f["tipo"], "mensaje": f["mensaje"]}
                       for f in arreglados],
        "nuevos": [{"url": h.url, "modulo": h.modulo, "nivel": h.nivel, "tipo": h.tipo, "mensaje": h.mensaje} for h in nuevos],
        "siguen": [{"url": h.url, "modulo": h.modulo, "nivel": h.nivel, "tipo": h.tipo, "mensaje": h.mensaje} for h in siguen],
    }


def escribir_csv(ruta: Path, comp: dict):
    with open(ruta, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["estado", "url", "modulo", "nivel", "tipo", "mensaje"])
        for estado in ("arreglados", "nuevos", "siguen"):
            for x in comp[estado]:
                w.writerow([estado[:-1] if estado != "siguen" else "sigue", x["url"], x["modulo"], x["nivel"], x["tipo"], x["mensaje"]])
