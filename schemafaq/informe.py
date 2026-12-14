"""Salidas: informe.html (para quien no programa), resumen.csv y propuestas JSON-LD."""
from __future__ import annotations

import csv
import html
import json
from datetime import datetime
from pathlib import Path

from .comun import NIVELES

ORDEN = {n: i for i, n in enumerate(NIVELES)}
PRIO = {"alta": 0, "media": 1, "baja": 2}
SIEMPRE_ALTA = {"Sintaxis", "Página", "Descarga", "Marcado", "Grafo", "Organization", "LocalBusiness"}
CSS = """
:root{--tinta:#1d2433;--suave:#5b6474;--linea:#e3e6ec;--fondo:#f7f8fa;--error:#b42318;--aviso:#b54708;--sug:#175cd3;--ok:#067647}
*{box-sizing:border-box}body{margin:0;font:16px/1.55 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;color:var(--tinta);background:var(--fondo)}
main{max-width:1100px;margin:0 auto;padding:40px 24px 80px}h1{font-size:28px;margin:0 0 4px}h2{font-size:21px;margin:48px 0 8px;word-break:break-all}
h3{font-size:15px;margin:28px 0 8px;text-transform:uppercase;letter-spacing:.04em;color:var(--suave)}
.meta{color:var(--suave);margin:0 0 20px}table{width:100%;border-collapse:collapse;background:#fff;border:1px solid var(--linea)}
th,td{padding:10px 12px;border-bottom:1px solid var(--linea);text-align:left;vertical-align:top}th{font-size:13px;color:var(--suave);font-weight:600}
td.n{text-align:right;font-variant-numeric:tabular-nums;width:100px}td a{color:inherit}
.h{background:#fff;border:1px solid var(--linea);border-left:4px solid var(--c);border-radius:6px;padding:14px 16px;margin:10px 0}
.h.Error{--c:var(--error)}.h.Aviso{--c:var(--aviso)}.h.Sugerencia{--c:var(--sug)}
.et{display:inline-block;font-size:12px;font-weight:700;color:var(--c);margin-right:8px;text-transform:uppercase;letter-spacing:.04em}
.tipo{font-size:12px;color:var(--suave)}.h p{margin:6px 0 0}.h .por{color:var(--suave)}.blo{font-size:12px;font-weight:700;color:var(--error);margin-left:6px}
.Error-n{color:var(--error);font-weight:700}.Aviso-n{color:var(--aviso);font-weight:700}.Sugerencia-n{color:var(--sug);font-weight:700}.ok{color:var(--ok);font-weight:700}
details{background:#fff;border:1px solid var(--linea);border-radius:6px;margin:12px 0}summary{cursor:pointer;padding:10px 14px;font-weight:600}
details>ul,details>ol,details>div{margin:0;padding:4px 16px 12px 36px}details>div{padding-left:16px}
pre{margin:0;padding:14px;overflow:auto;font-size:13px;background:#0f172a;color:#e2e8f0;border-radius:0 0 6px 6px}
.vacio{color:var(--suave);font-style:italic}ul.faq{background:#fff}
.prim{background:#fff;border:1px solid var(--linea);border-radius:6px;padding:8px 16px 8px 40px;margin:12px 0}.prim li{margin:8px 0}
.caja{background:#fff;border:1px solid var(--linea);border-radius:6px;padding:12px 16px;margin:12px 0}.caja ul{margin:6px 0 0;padding-left:20px}
"""


def prioridad(h, reglas):
    p = 0 if h.tipo in SIEMPRE_ALTA else PRIO.get(reglas.get("tipos", {}).get(h.tipo, {}).get("prioridad"), 1)
    return (0 if h.bloqueante else 1, ORDEN[h.nivel], p, h.modulo != "schema")


def _cuenta(hs):
    c = {n: 0 for n in NIVELES}
    for h in hs:
        c[h.nivel] += 1
    return c


def _txt(v):
    if v in (None, ""):
        return ""
    return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)


def comunes(paginas) -> dict:
    """Hallazgos idénticos en dos o más páginas: {clave: [urls]}."""
    if len(paginas) < 2:
        return {}
    donde = {}
    for pg in paginas:
        for h in pg["hallazgos"]:
            donde.setdefault((h.modulo, h.nivel, h.tipo, h.mensaje), []).append(pg["url"])
    return {k: list(dict.fromkeys(v)) for k, v in donde.items() if len(set(v)) > 1}


def escribir(salida: Path, paginas: list[dict], cliente: str, cuestionarios: dict, notas: list[str], reglas: dict,
             comparacion: dict | None = None):
    salida.mkdir(parents=True, exist_ok=True)
    e = html.escape

    with open(salida / "resumen.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["url", "modulo", "nivel", "tipo", "mensaje", "por_que", "como_arreglarlo", "bloqueante"])
        for pg in paginas:
            for h in sorted(pg["hallazgos"], key=lambda h: prioridad(h, reglas)):
                w.writerow([h.url, h.modulo, h.nivel, h.tipo, h.mensaje, h.porque, h.arreglo, "sí" if h.bloqueante else ""])

    com = comunes(paginas)
    claves_com = set(com)

    def tarjeta(h):
        return (f'<div class="h {h.nivel}"><span class="et">{h.nivel}</span><span class="tipo">{e(h.tipo)}</span>'
                + ('<span class="blo">BLOQUEANTE</span>' if h.bloqueante else "")
                + f"<p>{e(h.mensaje)}</p>"
                + (f'<p class="por">Por qué importa: {e(h.porque)}</p>' if h.porque else "")
                + (f"<p>Cómo arreglarlo: {e(h.arreglo)}</p>" if h.arreglo else "") + "</div>")

    def bloque_ser(pg):
        if pg.get("seranking_error"):
            return f'<div class="caja"><b>SE Ranking:</b> no se han podido traer datos: {e(pg["seranking_error"])}</div>'
        d = pg["seranking"]
        if not d["busquedas"] and not d["preguntas"]:
            return '<div class="caja"><b>SE Ranking:</b> la página no posiciona por ninguna búsqueda en esta base de datos.</div>'
        filas = "".join(f'<tr><td>{e(b["busqueda"])}</td><td class="n">{b["volumen"]}</td>'
                        f'<td class="n">{b["posicion"] or "—"}</td><td class="n">{b["trafico"]}</td></tr>'
                        for b in d["busquedas"][:30])
        tabla = ('<table><tr><th>Búsqueda</th><th>Búsquedas/mes</th><th>Posición</th><th>Visitas/mes (est.)</th></tr>'
                 + filas + "</table>") if filas else ""
        pre = ("<h3>Preguntas sobre «" + e(d["semilla"]) + "»</h3><ul class=faq>"
               + "".join(f'<li>{e(q["busqueda"])} <span class=tipo>({q["volumen"]} búsquedas/mes)</span></li>' for q in d["preguntas"])
               + "</ul>") if d["preguntas"] else ""
        mas = f' (se muestran 30 de {len(d["busquedas"])})' if len(d["busquedas"]) > 30 else ""
        return (f'<details><summary>Datos de SE Ranking: {len(d["busquedas"])} búsquedas y {len(d["preguntas"])} preguntas'
                f'</summary><div><p class="meta">Búsquedas por las que posiciona esta página{mas}. Las que tienen forma de '
                'pregunta y no están respondidas en sus FAQ salen arriba como sugerencias.</p>' + tabla + pre + "</div></details>")

    def bloque_ia(pg):
        if pg.get("ia_error"):
            return f'<div class="caja"><b>Propuestas con IA:</b> no se han podido hacer: {e(pg["ia_error"])}</div>'
        r = pg["ia"]

        def pend(x):
            return (f'<p class="tipo">Falta confirmar: {e("; ".join(x["pendientes"]))}</p>' if x["pendientes"] else "")
        nuevas = "".join(f'<div class="h Sugerencia"><span class="tipo">Búsqueda: {e(x["busqueda"])}</span>'
                         f'<p><b>{e(x["pregunta"])}</b></p><p>{e(x["respuesta"])}</p>{pend(x)}</div>'
                         for x in r["preguntas_nuevas"])
        reesc = "".join(f'<div class="h Aviso"><p><b>{e(x["pregunta"])}</b></p>'
                        f'<p class="por">Antes: {e(x["respuesta_original"])}</p><p>Ahora: {e(x["respuesta_nueva"])}</p>'
                        f'<p class="tipo">{e(x["que_cambia"])}</p>{pend(x)}</div>' for x in r["reescrituras"])
        u = r["uso"]
        return (f'<details open><summary>Propuestas con IA: {len(r["preguntas_nuevas"])} preguntas nuevas y '
                f'{len(r["reescrituras"])} respuestas reescritas (borrador, revisar antes de publicar)</summary><div>'
                '<p class="meta">Redactadas con IA solo con el texto de la página y los datos del negocio. Las cifras que '
                'no aparecen en la página van como [PENDIENTE]. Archivo: ' + e(pg["archivo_ia"]) + '.</p>'
                + (f"<h3>Preguntas nuevas (desde Search Console)</h3>{nuevas}" if nuevas else "")
                + (f"<h3>Respuestas reescritas</h3>{reesc}" if reesc else "")
                + f'<p class="tipo">{e(u["modelo"])} · {u["entrada"]} tokens de entrada, {u["salida"]} de salida · '
                  f'unos {u["coste"]:.3f} $</p></div></details>')

    filas, cuerpo = [], []
    for i, pg in enumerate(paginas, 1):
        c = _cuenta(pg["hallazgos"])
        filas.append(f'<tr><td><a href="#p{i}">{e(pg["url"])}</a></td>'
                     + "".join(f'<td class="n {n}-n">{c[n]}</td>' for n in NIVELES) + "</tr>")
        partes = [f'<h2 id="p{i}">{e(pg["url"])}</h2>']
        if pg.get("estado") not in (None, 200):
            partes.append(f'<p class="meta">La página respondió con el código {pg["estado"]}.</p>')
        orden = sorted(pg["hallazgos"], key=lambda h: prioridad(h, reglas))
        primero = [h for h in orden if h.nivel != "Sugerencia"][:5] or orden[:5]
        if primero:
            partes.append("<h3>Lo primero que arreglar</h3><ol class=prim>" + "".join(
                f'<li><span class="{h.nivel}-n">{h.nivel}</span> · {e(h.mensaje)}'
                + (f"<br><span class=tipo>{e(h.arreglo)}</span>" if h.arreglo else "") + "</li>" for h in primero) + "</ol>")
        for mod, titulo in (("schema", "Datos estructurados (schema)"), ("faq", "Preguntas frecuentes (FAQ)")):
            if mod not in pg["modulos"]:
                continue
            partes.append(f"<h3>{titulo}</h3>")
            hs = [h for h in orden if h.modulo == mod]
            propios = [h for h in hs if (h.modulo, h.nivel, h.tipo, h.mensaje) not in claves_com]
            n_com = len(hs) - len(propios)
            if not hs:
                partes.append('<p class="vacio">Sin observaciones.</p>')
            partes += [tarjeta(h) for h in propios if h.nivel != "Sugerencia"]
            sug = [h for h in propios if h.nivel == "Sugerencia"]
            if sug:
                partes.append(f"<details><summary>{len(sug)} sugerencias</summary><div>"
                              + "".join(tarjeta(h) for h in sug) + "</div></details>")
            if n_com:
                partes.append(f'<p class="meta">Y {n_com} observaciones que se repiten en otras páginas: '
                              f'ver <a href="#comunes">Comunes a varias páginas</a>.</p>')
            if mod == "schema":
                if pg.get("ajustes"):
                    partes.append(f'<div class="caja"><b>La web usa {e(pg["plugin"])}.</b> No pegues el grafo completo: '
                                  "duplicaría el marcado del plugin. Haz esto:<ul>"
                                  + "".join(f"<li>{e(x)}</li>" for x in pg["ajustes"]) + "</ul></div>")
                if "autocomprobacion" in pg:
                    if pg["autocomprobacion"]:
                        partes.append('<div class="caja"><b class="Error-n">La propuesta todavía tiene errores:</b><ul>'
                                      + "".join(f"<li>{e(x)}</li>" for x in pg["autocomprobacion"]) + "</ul></div>")
                    else:
                        pend = sum(1 for h in pg["hallazgos"] if h.bloqueante)
                        partes.append('<div class="caja"><span class="ok">Propuesta comprobada:</span> pasa las mismas '
                                      "comprobaciones sin errores" + (f", salvo {pend} dato(s) [PENDIENTE] por rellenar." if pend else ".")
                                      + " Antes de publicarla, pégala en el Rich Results Test de Google.</div>")
                if pg.get("bloques"):
                    lista = "".join(f"<li>{e(b['sintaxis'])} · {e(b['origen'])} · {e(', '.join(b['tipos']) or '—')}</li>" for b in pg["bloques"])
                    partes.append(f'<details><summary>Marcado encontrado ({len(pg["bloques"])} bloques)</summary><ul>{lista}</ul></details>')
                if pg.get("cambios"):
                    partes.append("<details><summary>Correcciones hechas en la propuesta</summary><ul>"
                                  + "".join(f"<li>{e(x)}</li>" for x in pg["cambios"]) + "</ul></details>")
                if pg.get("complemento"):
                    partes.append(f'<details><summary>Complemento para pegar junto a {e(pg["plugin"])} '
                                  f'(archivo {e(pg["archivo_complemento"])})</summary>'
                                  f'<pre>{e(json.dumps(pg["complemento"], ensure_ascii=False, indent=2))}</pre></details>')
                if pg.get("propuesta"):
                    rot = "JSON-LD completo (para webs sin plugin SEO)" if pg.get("plugin") else "JSON-LD propuesto"
                    partes.append(f'<details><summary>{rot} (archivo {e(pg["archivo_propuesta"])})</summary>'
                                  f'<pre>{e(json.dumps(pg["propuesta"], ensure_ascii=False, indent=2))}</pre></details>')
            if mod == "faq" and (pg.get("seranking") or pg.get("seranking_error")):
                partes.append(bloque_ser(pg))
            if mod == "faq" and (pg.get("ia") or pg.get("ia_error")):
                partes.append(bloque_ia(pg))
            if mod == "faq" and pg.get("faqs"):
                partes.append("<details><summary>Preguntas detectadas en la página</summary><ul class=faq>"
                              + "".join(f"<li><b>{e(f['pregunta'])}</b> <span class=tipo>({e(f['origen'])}, "
                                        f"{len(f['respuesta'].split())} palabras)</span></li>" for f in pg["faqs"])
                              + "</ul></details>")
        cuerpo.append("".join(partes))

    bloque_com = ""
    if com:
        items = sorted(com.items(), key=lambda kv: (ORDEN[kv[0][1]], -len(kv[1])))
        bloque_com = (f'<h2 id="comunes">Comunes a varias páginas</h2><p class="meta">Se arreglan una vez '
                      "(normalmente en el plugin o en la plantilla) y desaparecen de todas.</p>" + "".join(
            f'<div class="h {k[1]}"><span class="et">{k[1]}</span><span class="tipo">{e(k[2])} · {e(k[0])} · '
            f'en {len(urls)} páginas</span><p>{e(k[3])}</p>'
            f'<details><summary>Páginas</summary><ul>{"".join(f"<li>{e(u)}</li>" for u in urls)}</ul></details></div>'
            for k, urls in items))

    bloque_cmp = ""
    if comparacion:
        def lista_cmp(xs):
            return "<ul>" + "".join(f"<li><span class='{x['nivel']}-n'>{e(x['nivel'])}</span> · {e(x['url'])}<br>{e(x['mensaje'])}</li>"
                                    for x in xs) + "</ul>" if xs else "<div class=vacio>Ninguno.</div>"
        extra = ""
        if comparacion["solo_ahora"] or comparacion["solo_antes"]:
            extra = (f'<p class="meta">Solo se comparan las {comparacion["paginas"]} páginas revisadas en las dos ejecuciones. '
                     f'Nuevas: {len(comparacion["solo_ahora"])}; ya no revisadas: {len(comparacion["solo_antes"])}.</p>')
        bloque_cmp = (f'<h2>Comparación con el informe anterior</h2>{extra}'
                      f'<p><span class="ok">{len(comparacion["arreglados"])} arreglados</span> · '
                      f'<span class="Error-n">{len(comparacion["nuevos"])} nuevos</span> · {len(comparacion["siguen"])} siguen igual</p>'
                      f'<details open><summary>Arreglados</summary>{lista_cmp(comparacion["arreglados"])}</details>'
                      f'<details><summary>Nuevos</summary>{lista_cmp(comparacion["nuevos"])}</details>'
                      f'<details><summary>Siguen igual</summary>{lista_cmp(comparacion["siguen"])}</details>')

    bloque_cuest = ""
    for nombre, (filas_c, ruta) in cuestionarios.items():
        cuest = "".join(
            f"<tr><td>{e(f['para_que'])}{' <b>(obligatorio)</b>' if f['obligatorio'] else ''}</td>"
            f"<td>{e(_txt(f['valor_encontrado'])) or '<span class=vacio>no encontrado</span>'}<br><span class=tipo>{e(f['fuente'] or '')}</span></td>"
            f"<td>{e(_txt(f['valor_confirmado'])) or '<span class=vacio>pendiente</span>'}</td></tr>" for f in filas_c)
        bloque_cuest += (f"<h2>Datos del negocio · {e(nombre)}</h2>"
                         f'<p class="meta">Se guardan en {e(str(ruta))}. Rellena «valor_confirmado» y vuelve a ejecutar: '
                         "la propuesta los usará. Nunca se inventan datos: lo que falta queda como [PENDIENTE] en el JSON-LD.</p>"
                         f"<table><tr><th>Dato</th><th>Encontrado en la web</th><th>Confirmado</th></tr>{cuest}</table>")

    total = _cuenta([h for pg in paginas for h in pg["hallazgos"]])
    cab = "".join(f'<th class="n">{t}</th>' for t in ("Errores", "Avisos", "Sugerencias"))
    doc = f"""<!DOCTYPE html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Informe de schema y FAQ · {e(cliente)}</title><style>{CSS}</style></head><body><main>
<h1>Informe de schema y FAQ · {e(cliente)}</h1>
<p class="meta">{datetime.now():%d/%m/%Y %H:%M} · {len(paginas)} página(s) ·
<span class="Error-n">{total['Error']} errores</span> · <span class="Aviso-n">{total['Aviso']} avisos</span> ·
<span class="Sugerencia-n">{total['Sugerencia']} sugerencias</span></p>
<p><b>Error</b>: Google o el validador lo rechazan, o falta un dato obligatorio. <b>Aviso</b>: válido pero mejorable.
<b>Sugerencia</b>: algo que hoy no está y conviene añadir.</p>
{''.join(f'<p class="meta">{e(n)}</p>' for n in notas)}
{bloque_cmp}
<table><tr><th>Página</th>{cab}</tr>{''.join(filas)}</table>
{bloque_com}
{bloque_cuest}
{''.join(cuerpo)}
</main></body></html>"""
    (salida / "informe.html").write_text(doc, encoding="utf-8")
