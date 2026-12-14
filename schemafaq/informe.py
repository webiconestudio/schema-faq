"""Salidas: informe.html (para quien no programa), resumen.csv y propuestas JSON-LD."""
from __future__ import annotations

import csv
import html
import json
from datetime import datetime
from pathlib import Path

from .comun import NIVELES

ORDEN = {n: i for i, n in enumerate(NIVELES)}
CSS = """
:root{--tinta:#1d2433;--suave:#5b6474;--linea:#e3e6ec;--fondo:#f7f8fa;--error:#b42318;--aviso:#b54708;--sug:#175cd3}
*{box-sizing:border-box}body{margin:0;font:16px/1.55 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;color:var(--tinta);background:var(--fondo)}
main{max-width:1100px;margin:0 auto;padding:40px 24px 80px}h1{font-size:28px;margin:0 0 4px}h2{font-size:21px;margin:48px 0 8px;word-break:break-all}
h3{font-size:16px;margin:28px 0 8px;text-transform:uppercase;letter-spacing:.04em;color:var(--suave)}
.meta{color:var(--suave);margin:0 0 28px}table{width:100%;border-collapse:collapse;background:#fff;border:1px solid var(--linea)}
th,td{padding:10px 12px;border-bottom:1px solid var(--linea);text-align:left;vertical-align:top}th{font-size:13px;color:var(--suave);font-weight:600}
td.n{text-align:right;font-variant-numeric:tabular-nums;width:90px}td a{color:inherit}
.h{background:#fff;border:1px solid var(--linea);border-left:4px solid var(--c);border-radius:6px;padding:14px 16px;margin:10px 0}
.h.Error{--c:var(--error)}.h.Aviso{--c:var(--aviso)}.h.Sugerencia{--c:var(--sug)}
.et{display:inline-block;font-size:12px;font-weight:700;color:var(--c);margin-right:8px;text-transform:uppercase;letter-spacing:.04em}
.tipo{font-size:12px;color:var(--suave)}.h p{margin:6px 0 0}.h .por{color:var(--suave)}.blo{font-size:12px;font-weight:700;color:var(--error);margin-left:6px}
.Error-n{color:var(--error);font-weight:700}.Aviso-n{color:var(--aviso);font-weight:700}.Sugerencia-n{color:var(--sug);font-weight:700}
details{background:#fff;border:1px solid var(--linea);border-radius:6px;margin:12px 0}summary{cursor:pointer;padding:10px 14px;font-weight:600}
pre{margin:0;padding:14px;overflow:auto;font-size:13px;background:#0f172a;color:#e2e8f0;border-radius:0 0 6px 6px}
.vacio{color:var(--suave);font-style:italic}ul.faq{background:#fff;border:1px solid var(--linea);border-radius:6px;padding:12px 12px 12px 32px}
"""


def _cuenta(hs):
    c = {n: 0 for n in NIVELES}
    for h in hs:
        c[h.nivel] += 1
    return c


def escribir(salida: Path, paginas: list[dict], cliente: str, cuestionario: list[dict], ruta_cuest: Path, notas: list[str]):
    salida.mkdir(parents=True, exist_ok=True)
    e = html.escape

    # resumen.csv
    with open(salida / "resumen.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["url", "modulo", "nivel", "tipo", "mensaje", "por_que", "como_arreglarlo", "bloqueante"])
        for pg in paginas:
            for h in sorted(pg["hallazgos"], key=lambda h: ORDEN[h.nivel]):
                w.writerow([h.url, h.modulo, h.nivel, h.tipo, h.mensaje, h.porque, h.arreglo, "sí" if h.bloqueante else ""])

    filas, cuerpo = [], []
    for i, pg in enumerate(paginas, 1):
        c = _cuenta(pg["hallazgos"])
        filas.append(f'<tr><td><a href="#p{i}">{e(pg["url"])}</a></td>'
                     + "".join(f'<td class="n {n}-n">{c[n]}</td>' for n in NIVELES) + "</tr>")
        partes = [f'<h2 id="p{i}">{e(pg["url"])}</h2>']
        if pg.get("estado") not in (None, 200):
            partes.append(f'<p class="meta">La página respondió con el código {pg["estado"]}.</p>')
        for mod, titulo in (("schema", "Datos estructurados (schema)"), ("faq", "Preguntas frecuentes (FAQ)")):
            if mod not in pg["modulos"]:
                continue
            partes.append(f"<h3>{titulo}</h3>")
            hs = sorted([h for h in pg["hallazgos"] if h.modulo == mod], key=lambda h: (ORDEN[h.nivel], h.tipo))
            if not hs:
                partes.append('<p class="vacio">Sin observaciones.</p>')
            for h in hs:
                partes.append(
                    f'<div class="h {h.nivel}"><span class="et">{h.nivel}</span><span class="tipo">{e(h.tipo)}</span>'
                    + ('<span class="blo">BLOQUEANTE</span>' if h.bloqueante else "")
                    + f"<p>{e(h.mensaje)}</p>"
                    + (f'<p class="por">Por qué importa: {e(h.porque)}</p>' if h.porque else "")
                    + (f"<p>Cómo arreglarlo: {e(h.arreglo)}</p>" if h.arreglo else "") + "</div>")
            if mod == "schema":
                if pg.get("bloques"):
                    lista = "".join(f"<li>{e(b['sintaxis'])} · {e(b['origen'])} · {e(', '.join(b['tipos']) or '—')}</li>" for b in pg["bloques"])
                    partes.append(f'<details><summary>Marcado encontrado ({len(pg["bloques"])} bloques)</summary><ul>{lista}</ul></details>')
                if pg.get("cambios"):
                    partes.append("<details><summary>Correcciones hechas en la propuesta</summary><ul>"
                                  + "".join(f"<li>{e(c)}</li>" for c in pg["cambios"]) + "</ul></details>")
                if pg.get("propuesta"):
                    partes.append(f'<details><summary>JSON-LD propuesto (archivo {e(pg["archivo_propuesta"])})</summary>'
                                  f'<pre>{e(json.dumps(pg["propuesta"], ensure_ascii=False, indent=2))}</pre></details>')
            if mod == "faq" and pg.get("faqs"):
                partes.append("<details><summary>Preguntas detectadas en la página</summary><ul class=faq>"
                              + "".join(f"<li><b>{e(f['pregunta'])}</b> <span class=tipo>({e(f['origen'])}, "
                                        f"{len(f['respuesta'].split())} palabras)</span></li>" for f in pg["faqs"])
                              + "</ul></details>")
        cuerpo.append("".join(partes))

    total = _cuenta([h for pg in paginas for h in pg["hallazgos"]])
    cuest = "".join(
        f"<tr><td>{e(f['para_que'])}{' <b>(obligatorio)</b>' if f['obligatorio'] else ''}</td>"
        f"<td>{e(_txt(f['valor_encontrado'])) or '<span class=vacio>no encontrado</span>'}<br><span class=tipo>{e(f['fuente'] or '')}</span></td>"
        f"<td>{e(_txt(f['valor_confirmado'])) or '<span class=vacio>pendiente</span>'}</td></tr>" for f in cuestionario)
    doc = f"""<!DOCTYPE html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Informe de schema y FAQ · {e(cliente)}</title><style>{CSS}</style></head><body><main>
<h1>Informe de schema y FAQ · {e(cliente)}</h1>
<p class="meta">{datetime.now():%d/%m/%Y %H:%M} · {len(paginas)} página(s) ·
<span class="Error-n">{total['Error']} errores</span> · <span class="Aviso-n">{total['Aviso']} avisos</span> ·
<span class="Sugerencia-n">{total['Sugerencia']} sugerencias</span></p>
<p><b>Error</b>: Google o el validador lo rechazan, o falta un dato obligatorio. <b>Aviso</b>: válido pero mejorable.
<b>Sugerencia</b>: algo que hoy no está y conviene añadir.</p>
{''.join(f'<p class="meta">{e(n)}</p>' for n in notas)}
<table><tr><th>Página</th>{''.join(f'<th class="n">{n}es</th>' if n != 'Error' else '<th class="n">Errores</th>' for n in NIVELES).replace('Avisoes', 'Avisos').replace('Sugerenciaes', 'Sugerencias')}</tr>{''.join(filas)}</table>
{f"""<h2>Datos del negocio</h2>
<p class="meta">Se guardan en {e(str(ruta_cuest))}. Rellena «valor_confirmado» y vuelve a ejecutar: la propuesta los usará.
Nunca se inventan datos: lo que falta queda como [PENDIENTE] en el JSON-LD.</p>
<table><tr><th>Dato</th><th>Encontrado en la web</th><th>Confirmado</th></tr>{cuest}</table>""" if cuestionario else ""}
{''.join(cuerpo)}
</main></body></html>"""
    (salida / "informe.html").write_text(doc, encoding="utf-8")


def _txt(v):
    if v in (None, ""):
        return ""
    return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
