"""Evaluador de schema (JSON-LD, microdatos, RDFa) y FAQ de una web.

Uso:
    python evaluar.py https://ejemplo.com/
    python evaluar.py urls.txt --cliente vicedomini
    python evaluar.py https://ejemplo.com/sitemap_index.xml --max 30
    python evaluar.py https://ejemplo.com/servicios/ --solo-faq --gsc datos_gsc.csv
    python evaluar.py https://ejemplo.com/ --comparar informes/ejemplo-20261214-0930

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

from schemafaq import comparar as cmp
from schemafaq import cuestionario as cu
from schemafaq import faq, informe, schema
from schemafaq.comun import RAIZ, ComprobadorEnlaces, Hallazgo, cargar_reglas, descargar, guardar_json, leer_entradas
from schemafaq.extraccion import extraer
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
    ap.add_argument("--gsc", help="Búsquedas de Search Console: CSV, o enlace del Google Sheet de seguimiento")
    ap.add_argument("--pestana", default="Datos_GSC", help="Pestaña del Sheet con las búsquedas (por defecto Datos_GSC)")
    ap.add_argument("--comparar", help="Carpeta (o resumen.csv) de un informe anterior para ver qué se ha arreglado")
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
    anterior = cmp.leer_anterior(a.comparar) if a.comparar else None
    notas = []
    vocab = Vocabulario() if "schema" in modulos else None
    if vocab is not None and not vocab.ok:
        notas.append("No se pudo cargar el vocabulario de schema.org: no se ha comprobado que tipos y propiedades existan.")
    enlaces = ComprobadorEnlaces(activo=not a.sin_enlaces)
    gsc = faq.leer_gsc(a.gsc, a.pestana) if a.gsc else None

    paginas, faqs_por_pagina, cuestionarios = [], {}, {}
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
        hs = [h for h in p.hallazgos if h.modulo in modulos]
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
            preguntar = a.preguntar and cliente not in cuestionarios
            cuestionarios[cliente] = cu.actualizar(cliente, encontrados, reglas, preguntar=preguntar)
            prop = schema.proponer(p, ext, reglas, vocab, cu.valores(cuestionarios[cliente]), faqs)
            for tipo, prop_ in dict.fromkeys(prop["pendientes"]):
                hs.append(Hallazgo(p.url, "schema", "Error", tipo,
                                   f"Falta {schema.explicar(prop_, reglas)} («{prop_}» de {tipo}) y no está ni en la web ni en el cuestionario.",
                                   "Es obligatorio: sin él el marcado no es válido para Google.",
                                   "Rellenarlo en el cuestionario del cliente y volver a ejecutar. En la propuesta va como [PENDIENTE].",
                                   bloqueante=True))
            base = f"propuesta-{slug(p.url)}"
            pg.update({"propuesta": prop["completa"], "archivo_propuesta": f"{base}.json",
                       "complemento": prop["complemento"], "archivo_complemento": f"{base}-complemento.json" if prop["complemento"] else None,
                       "ajustes": prop["ajustes"], "plugin": prop["plugin"], "cambios": list(dict.fromkeys(prop["cambios"])),
                       "autocomprobacion": schema.comprobar_propuesta(p, prop["completa"], reglas, vocab)})
        pg["hallazgos"] = quitar_repetidos(hs)
        paginas.append(pg)

    if "faq" in modulos and len(faqs_por_pagina) > 1:
        extra = faq.repetidas_entre_paginas(faqs_por_pagina)
        for pg in paginas:
            pg["hallazgos"] += [h for h in extra if h.url == pg["url"]]

    nombre = (a.cliente or next(iter(cuestionarios), None) or next(iter(dominios))) if len(dominios) == 1 else (a.cliente or "varios")
    salida = Path(a.salida) if a.salida else RAIZ / "informes" / f"{re.sub(r'[^a-z0-9.-]+', '-', nombre.lower())}-{datetime.now():%Y%m%d-%H%M}"
    salida.mkdir(parents=True, exist_ok=True)
    for pg in paginas:
        if pg.get("propuesta"):
            guardar_json(salida / pg["archivo_propuesta"], pg["propuesta"])
        if pg.get("complemento"):
            guardar_json(salida / pg["archivo_complemento"], pg["complemento"])
    for c in cuestionarios:
        ruta_c = cu.ruta_cuestionario(c)
        if ruta_c.exists():
            shutil.copy(ruta_c, salida / ruta_c.name)
    comparacion = None
    if anterior is not None:
        comparacion = cmp.comparar(anterior, paginas)
        cmp.escribir_csv(salida / "comparacion.csv", comparacion)
    informe.escribir(salida, paginas, nombre, {c: (f, cu.ruta_cuestionario(c)) for c, f in cuestionarios.items()},
                     notas, reglas, comparacion)

    tot = {n: sum(1 for pg in paginas for h in pg["hallazgos"] if h.nivel == n) for n in ("Error", "Aviso", "Sugerencia")}
    print(f"\n{len(paginas)} página(s): {tot['Error']} errores, {tot['Aviso']} avisos, {tot['Sugerencia']} sugerencias.")
    if comparacion:
        print(f"Desde el informe anterior: {len(comparacion['arreglados'])} arreglados, {len(comparacion['nuevos'])} nuevos, "
              f"{len(comparacion['siguen'])} siguen.")
    print(f"Informe: {salida / 'informe.html'}")
    return salida


def modo_guiado():
    """Sin argumentos (doble clic en el .exe): pide los datos por consola y abre el informe."""
    import webbrowser
    print("Evaluador de schema y FAQ (solo lee las webs, no modifica nada)\n")
    while True:
        web = input("URL, sitemap o archivo .txt con URLs (vacío para salir): ").strip().strip('"')
        if not web:
            return
        if web.startswith("sc-domain:"):
            web = "https://" + web.split(":", 1)[1].strip("/") + "/"
        elif not web.startswith("http") and "." in web and not Path(web).exists():
            web = "https://" + web
        argv = [web]
        cliente = input("Nombre del cliente (Intro = el dominio): ").strip()
        if cliente:
            argv += ["--cliente", cliente]
        gsc = input("CSV o enlace del Sheet de Search Console (Intro = ninguno): ").strip().strip('"')
        if gsc:
            argv += ["--gsc", gsc]
        anterior = input("Carpeta de un informe anterior para comparar (Intro = ninguna): ").strip().strip('"')
        if anterior:
            argv += ["--comparar", anterior]
        print()
        try:
            salida = main(argv)
            webbrowser.open((salida / "informe.html").resolve().as_uri())
            print("Para usar los datos del negocio, rellena el cuestionario de la carpeta 'clientes' y vuelve a ejecutar.\n")
        except SystemExit as ex:
            print(f"\n{ex}\n")
        except Exception as ex:
            print(f"\nAlgo ha fallado: {ex}\n")


if __name__ == "__main__":
    if len(sys.argv) == 1 and sys.stdin and sys.stdin.isatty():
        modo_guiado()
    else:
        main()
