"""Evaluador de schema (JSON-LD, microdatos, RDFa) y FAQ de una web.

Uso:
    python evaluar.py https://ejemplo.com/
    python evaluar.py urls.txt --cliente vicedomini
    python evaluar.py https://ejemplo.com/sitemap_index.xml --max 30
    python evaluar.py https://ejemplo.com/servicios/ --solo-faq --gsc datos_gsc.csv

Solo lee las webs: no modifica nada.
"""
from __future__ import annotations

import argparse
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from schemafaq import cuestionario as cu
from schemafaq import faq, informe, schema
from schemafaq.comun import RAIZ, ComprobadorEnlaces, Hallazgo, cargar_reglas, descargar, guardar_json, leer_entradas
from schemafaq.extraccion import extraer, tipos_de
from schemafaq.vocabulario import Vocabulario


def slug(url: str) -> str:
    p = urlparse(url)
    ruta = (p.path.strip("/") or "inicio") if p.scheme.startswith("http") else Path(p.path).stem
    return re.sub(r"[^a-z0-9]+", "-", ruta.lower()).strip("-")[:80] or "pagina"


def quitar_repetidos(hs):
    vistos, out = set(), []
    for h in hs:
        k = (h.url, h.modulo, h.nivel, h.mensaje)
        if k not in vistos:
            vistos.add(k)
            out.append(h)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Evalúa el schema y las FAQ de una o varias páginas y propone el JSON-LD corregido.")
    ap.add_argument("entradas", nargs="+", help="URL, archivo .txt con una URL por línea, sitemap .xml o archivo .html local")
    ap.add_argument("--cliente", help="Nombre del cliente (por defecto, el dominio). Se usa para el cuestionario.")
    ap.add_argument("--solo-schema", action="store_true", help="Solo el módulo de schema")
    ap.add_argument("--solo-faq", action="store_true", help="Solo el módulo de FAQ")
    ap.add_argument("--preguntar", action="store_true", help="Preguntar en la consola los datos del negocio")
    ap.add_argument("--renderizar", action="store_true", help="Abrir la página con un navegador sin interfaz (schema inyectado con JS)")
    ap.add_argument("--gsc", help="CSV de la pestaña Datos_GSC (columnas url, busqueda[, impresiones])")
    ap.add_argument("--sin-enlaces", action="store_true", help="No comprobar que las URLs e imágenes del marcado respondan")
    ap.add_argument("--max", type=int, default=50, help="Máximo de páginas (sitemaps y listas). Por defecto 50")
    ap.add_argument("--salida", help="Carpeta de salida (por defecto informes/<cliente>-<fecha>)")
    ap.add_argument("--reglas", help="Archivo de reglas alternativo (por defecto reglas.yaml)")
    a = ap.parse_args(argv)
    if a.solo_schema and a.solo_faq:
        ap.error("--solo-schema y --solo-faq no se pueden usar juntos")
    modulos = {"schema", "faq"} - ({"faq"} if a.solo_schema else set()) - ({"schema"} if a.solo_faq else set())

    reglas = cargar_reglas(a.reglas)
    urls = leer_entradas(a.entradas, a.max)
    if not urls:
        sys.exit("No hay ninguna URL que revisar.")
    notas = []
    vocab = Vocabulario() if "schema" in modulos else None
    if vocab is not None and not vocab.ok:
        notas.append("No se pudo cargar el vocabulario de schema.org: no se ha comprobado que tipos y propiedades existan.")
    enlaces = ComprobadorEnlaces(activo=not a.sin_enlaces)
    gsc = faq.leer_gsc(a.gsc) if a.gsc else None

    paginas, faqs_por_pagina, cliente, filas_cuest = [], {}, a.cliente, []
    dominios = {cu.nombre_cliente(u) for u in urls if u.startswith("http")} or {"local"}
    for i, url in enumerate(urls, 1):
        print(f"[{i}/{len(urls)}] {url}", file=sys.stderr)
        try:
            p = descargar(url, renderizar=a.renderizar)
        except Exception as ex:  # una página caída no para el resto
            paginas.append({"url": url, "modulos": modulos, "estado": 0, "hallazgos": [Hallazgo(
                url, "schema", "Error", "Descarga", f"No se pudo abrir la página: {ex}", "", "Comprobar la URL.")]})
            continue
        # Un cuestionario por negocio: si la lista mezcla dominios, cada dominio tiene el suyo.
        cliente = a.cliente if a.cliente and len(dominios) == 1 else cu.nombre_cliente(p.url)
        ext = extraer(p)
        hs = list(p.hallazgos)
        faqs = []
        if "faq" in modulos:
            h_faq, faqs = faq.evaluar(p, ext["nodos"], reglas, gsc)
            hs += h_faq
            faqs_por_pagina[p.url] = faqs
        pg = {"url": p.url, "estado": p.estado, "modulos": modulos, "faqs": faqs,
              "bloques": [{"sintaxis": b["sintaxis"], "origen": b["origen"],
                           "tipos": sorted({t for n in ext["nodos"] if n["bloque"] is b for t in n["tipos"]})}
                          for b in ext["bloques"]]}
        if "schema" in modulos:
            hs += schema.evaluar(p, ext, reglas, vocab, enlaces)
            encontrados = cu.buscar_datos(p, ext["nodos"], reglas, vocab)
            # El cuestionario es por cliente: se actualiza con lo que se vaya encontrando en cada página.
            filas_cuest = cu.actualizar(cliente, encontrados, reglas, preguntar=a.preguntar and i == 1)
            prop, pendientes, cambios = schema.proponer(p, ext, reglas, vocab, cu.valores(filas_cuest), faqs)
            for tipo, prop_ in dict.fromkeys(pendientes):
                hs.append(Hallazgo(p.url, "schema", "Error", tipo,
                                   f"Falta {schema.explicar(prop_, reglas)} («{prop_}» de {tipo}) y no está ni en la web ni en el cuestionario.",
                                   "Es obligatorio: sin él el marcado no es válido para Google.",
                                   f"Rellenarlo en el cuestionario del cliente y volver a ejecutar. En la propuesta va como [PENDIENTE].",
                                   bloqueante=True))
            pg["cambios"] = list(dict.fromkeys(cambios))
            pg["propuesta"], pg["archivo_propuesta"] = prop, f"propuesta-{slug(p.url)}.json"
        pg["hallazgos"] = quitar_repetidos(hs)
        paginas.append(pg)

    if "faq" in modulos and len(faqs_por_pagina) > 1:
        extra = faq.repetidas_entre_paginas(faqs_por_pagina)
        for pg in paginas:
            pg["hallazgos"] += [h for h in extra if h.url == pg["url"]]

    cliente = (a.cliente or cliente or "sin-cliente") if len(dominios) == 1 else (a.cliente or "varios")
    salida = Path(a.salida) if a.salida else RAIZ / "informes" / f"{re.sub(r'[^a-z0-9.-]+', '-', cliente.lower())}-{datetime.now():%Y%m%d-%H%M}"
    salida.mkdir(parents=True, exist_ok=True)
    for pg in paginas:
        if pg.get("propuesta"):
            guardar_json(salida / pg["archivo_propuesta"], pg["propuesta"])
    ruta_c = cu.ruta_cuestionario(cliente)
    if ruta_c.exists():
        shutil.copy(ruta_c, salida / ruta_c.name)
    informe.escribir(salida, paginas, cliente, filas_cuest, ruta_c, notas)

    tot = {n: sum(1 for pg in paginas for h in pg["hallazgos"] if h.nivel == n) for n in ("Error", "Aviso", "Sugerencia")}
    print(f"\n{len(paginas)} página(s): {tot['Error']} errores, {tot['Aviso']} avisos, {tot['Sugerencia']} sugerencias.")
    print(f"Informe: {salida / 'informe.html'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
