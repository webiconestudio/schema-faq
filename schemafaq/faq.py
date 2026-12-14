"""Módulo FAQ: detecta las preguntas frecuentes visibles y evalúa marcado, forma y si responden
a lo que la gente busca (búsquedas de Search Console)."""
from __future__ import annotations

import csv
import difflib
import re
from pathlib import Path

from bs4 import Tag

from .comun import Hallazgo, Pagina, normalizar
from .extraccion import tipos_de

INTERROGATIVAS = r"(como|cuanto|cuantos|cuanta|cuantas|que|donde|cual|cuales|por que|cuando|quien|puedo|se puede|es posible|hay|necesito)"
PREGUNTA_BUSQUEDA = re.compile(rf"^(?:{INTERROGATIVAS})\b|\b(?:{INTERROGATIVAS})\b.*\?$|\b(precio|cuesta|coste|tarifa)s?\b")
DATOS_CONCRETOS = {
    "precio": re.compile(r"\b(precio|cuesta|cuanto vale|coste|tarifa|presupuesto|cuanto cobr)"),
    "plazo": re.compile(r"\b(plazo|cuanto tarda|cuanto tiempo|cuando|duracion|tarda|dias|horas)\b"),
    "zona": re.compile(r"\b(donde|zona|zonas|municipios|provincia|ciudad|desplaza|a domicilio|ubicad|direccion)\b"),
}
ARRANQUES_DEPENDIENTES = re.compile(r"^(si|no|depende|esto|eso|ello|ademas|por eso|por ello|"
                                    r"tambien|asi|claro|exacto|correcto|efectivamente|en efecto|por supuesto)\b[ ,.!:]")
VACIAS = set("de la el en y a los las del un una que es por con para se al lo su sus o mi mis tu".split())


def _limpio(t: str) -> str:
    return re.sub(r"\s+", " ", t or "").strip()


def _texto(tag) -> str:
    return _limpio(tag.get_text(" ")) if tag else ""


def detectar(p: Pagina) -> list[dict]:
    """Devuelve [{'pregunta', 'respuesta', 'origen'}] con las FAQ visibles de la página."""
    s, out = p.soup, []

    def add(q, a, origen):
        q, a = _limpio(q), _limpio(a)
        if q and a and len(q) < 300:
            out.append({"pregunta": q, "respuesta": a, "origen": origen})

    for it in s.select(".elementor-accordion-item, .elementor-toggle-item"):
        add(_texto(it.select_one(".elementor-tab-title")), _texto(it.select_one(".elementor-tab-content")), "acordeón de Elementor")
    for it in s.select("details.e-n-accordion-item"):
        t = it.select_one(".e-n-accordion-item-title-text") or it.find("summary")
        cuerpo = it.find(attrs={"role": "region"}) or it
        resp = _texto(cuerpo).replace(_texto(t), "", 1) if cuerpo is it else _texto(cuerpo)
        add(_texto(t), resp, "acordeón de Elementor")
    for it in s.select(".schema-faq-section"):
        add(_texto(it.select_one(".schema-faq-question")), _texto(it.select_one(".schema-faq-answer")), "bloque FAQ de Yoast")
    for it in s.select(".rank-math-list-item"):
        add(_texto(it.select_one(".rank-math-question")), _texto(it.select_one(".rank-math-answer")), "bloque FAQ de Rank Math")
    for it in s.select("details"):
        if "e-n-accordion-item" in (it.get("class") or []):
            continue
        sm = it.find("summary")
        if sm:
            add(_texto(sm), _texto(it).replace(_texto(sm), "", 1), "desplegable <details>")
    # Encabezados o negritas con interrogación seguidos de su respuesta
    for tag in s.find_all(["h2", "h3", "h4", "h5", "h6", "strong", "b", "dt"]):
        q = _texto(tag)
        if not q.endswith("?") or tag.find_parent(["details", "summary"]) or tag.find_parent(class_=re.compile(r"accordion|toggle|schema-faq|rank-math")):
            continue
        partes = []
        if tag.name in ("strong", "b"):
            par = tag.find_parent(["p", "li"])
            if par:
                resto = _texto(par).replace(q, "", 1).strip()
                if resto:
                    partes.append(resto)
                ini = par
            else:
                ini = tag
        else:
            ini = tag
        if tag.name == "dt":
            dd = tag.find_next_sibling("dd")
            partes.append(_texto(dd))
        else:
            for sib in ini.find_next_siblings():
                if not isinstance(sib, Tag):
                    continue
                if sib.name in ("h1", "h2", "h3", "h4", "h5", "h6") or (sib.find(["strong", "b"]) and _texto(sib.find(["strong", "b"])).endswith("?")):
                    break
                partes.append(_texto(sib))
                if len(" ".join(partes).split()) > 250:
                    break
        add(q, " ".join(x for x in partes if x), "encabezado con interrogación")

    vistas, unicas = set(), []
    for f in out:
        k = (f["pregunta"], f["respuesta"])  # mismo bloque leído por dos selectores
        if k not in vistas:
            vistas.add(k)
            unicas.append(f)
    return unicas


def faq_marcado(nodos: list) -> list[dict]:
    out = []
    for n in nodos:
        if "FAQPage" not in n["tipos"]:
            continue
        for q in n["datos"].get("mainEntity", []) if isinstance(n["datos"].get("mainEntity"), list) else [n["datos"].get("mainEntity")]:
            if not isinstance(q, dict):
                continue
            ans = q.get("acceptedAnswer")
            ans = ans[0] if isinstance(ans, list) and ans else ans
            out.append({"pregunta": _limpio(str(q.get("name", ""))),
                        "respuesta_html": str(ans.get("text", "")) if isinstance(ans, dict) else "",
                        "origen": n["bloque"]["origen"]})
    return out


def _clave(t):
    return re.sub(r"[¿?¡!.,:;\"'«»()]", "", normalizar(t)).strip()


def _primera_frase(t):
    m = re.match(r"(.+?[.!?])(\s|$)", t)
    return m.group(1) if m else t


def _palabras(t):
    return [w for w in re.findall(r"[a-zñ0-9]+", normalizar(t)) if w not in VACIAS and len(w) > 2]


def evaluar(p: Pagina, nodos: list, reglas: dict, gsc: list | None = None) -> tuple[list, list]:
    H = []

    def h(nivel, tipo, mensaje, porque="", arreglo=""):
        H.append(Hallazgo(p.url, "faq", nivel, tipo, mensaje, porque, arreglo))

    visibles = detectar(p)
    marcadas = faq_marcado(nodos)

    # 1. Marcado
    if visibles and not marcadas:
        h("Sugerencia", "Marcado", f"La página tiene {len(visibles)} preguntas frecuentes visibles y no tienen marcado FAQPage.",
          "Google ya no muestra las FAQ como resultado enriquecido (mayo de 2026), pero el marcado ayuda a buscadores "
          "y asistentes de IA a reconocer las preguntas y sus respuestas.", "Añadir el FAQPage de la propuesta.")
    if marcadas and not visibles:
        h("Error", "Marcado", f"Hay marcado FAQPage con {len(marcadas)} preguntas, pero la página no muestra ninguna.",
          "Marcar contenido que el usuario no ve va contra las normas de Google.", "Mostrar las preguntas en la página o quitar el FAQPage.")
    if marcadas and visibles:
        claves_v = {_clave(f["pregunta"]): f for f in visibles}
        for m in marcadas:
            k = _clave(m["pregunta"])
            permitidas = set(reglas.get("html_permitido_faq", []))
            malas = sorted({t.lower() for t in re.findall(r"</?\s*([a-zA-Z0-9]+)", m["respuesta_html"])} - permitidas)
            if malas:
                h("Aviso", "Marcado", f"La respuesta marcada de «{m['pregunta']}» lleva HTML no permitido: {', '.join(malas)}.",
                  "Google solo admite enlaces, listas, párrafos, negritas y encabezados dentro de las respuestas.",
                  "Quitar esas etiquetas del texto marcado.")
            if k not in claves_v:
                cerca = difflib.get_close_matches(k, list(claves_v), 1, 0.6)
                extra = f" La más parecida en la página es «{claves_v[cerca[0]]['pregunta']}»." if cerca else ""
                h("Error", "Marcado", f"La pregunta marcada «{m['pregunta']}» no aparece igual en la página.{extra}",
                  "Las preguntas del marcado tienen que coincidir palabra por palabra con las visibles.",
                  "Copiar el texto exacto de la pregunta visible en el marcado (la propuesta ya lo hace).")
                continue
            vis = claves_v[k]
            txt_m = _limpio(re.sub(r"<[^>]+>", " ", m["respuesta_html"]))
            if len(txt_m.split()) < 0.8 * len(vis["respuesta"].split()) or txt_m.endswith(("...", "…")):
                h("Aviso", "Marcado", f"La respuesta marcada de «{m['pregunta']}» está recortada respecto a la visible.",
                  "Los asistentes de IA citan la respuesta del marcado: si está incompleta, citan media respuesta.",
                  "Poner la respuesta completa en el marcado.")
        claves_m = {_clave(m["pregunta"]) for m in marcadas}
        sin = [f["pregunta"] for f in visibles if _clave(f["pregunta"]) not in claves_m]
        if sin:
            h("Aviso", "Marcado", f"Hay {len(sin)} preguntas visibles que no están en el marcado: " + "; ".join(f"«{x}»" for x in sin[:5]) + ".",
              "El marcado debería recoger todas las preguntas de la página.", "Usar el FAQPage de la propuesta.")

    # 2. Forma de las respuestas
    for f in visibles:
        q, a = f["pregunta"], f["respuesta"]
        n = len(a.split())
        if n < 20:
            h("Aviso", "Respuesta", f"«{q}»: la respuesta es muy corta ({n} palabras).",
              "Con menos de 20 palabras suele faltar contexto para que un asistente la cite.", "Ampliarla a 40-80 palabras con un dato concreto.")
        elif n > 120:
            h("Aviso", "Respuesta", f"«{q}»: la respuesta es muy larga ({n} palabras).",
              "Las respuestas largas se citan peor; los asistentes buscan una respuesta directa.",
              "Resumir en 40-80 palabras y mover el detalle a otra sección o página.")
        pf = _primera_frase(a)
        pfn = normalizar(pf)
        raices_q = {w[:5] for w in _palabras(q)}
        comparte = bool(raices_q & {w[:5] for w in _palabras(pf)}) or bool(re.search(r"\d", pf))
        if ARRANQUES_DEPENDIENTES.match(pfn + " ") or (len(pf.split()) < 6 and not comparte):
            h("Aviso", "Respuesta", f"«{q}»: la primera frase («{pf[:90]}») no se entiende sola.",
              "Los asistentes de IA suelen citar solo la primera frase; tiene que responder por sí misma.",
              "Empezar con una frase completa que repita el tema y dé la respuesta, por ejemplo: «El cambio de caldera cuesta desde 1.800 €…».")
        qn = normalizar(q)
        for clase, rx in DATOS_CONCRETOS.items():
            if rx.search(qn):
                tiene = bool(re.search(r"\d", a)) if clase in ("precio", "plazo") else bool(re.search(r"\b[A-ZÁÉÍÓÚÑ][a-záéíóúñ]{3,}", a[1:]))
                if not tiene:
                    h("Aviso", "Respuesta", f"«{q}»: pregunta por {clase} y la respuesta no da ningún "
                      + ("número ni fecha." if clase != "zona" else "lugar concreto."),
                      "Sin un dato concreto, la respuesta no resuelve la duda y no se cita.",
                      "Añadir la cifra, el plazo o los municipios (aunque sea «desde…» o «entre…»).")
                break
    for i, a in enumerate(visibles):
        for b in visibles[i + 1:]:
            if difflib.SequenceMatcher(None, _clave(a["pregunta"]), _clave(b["pregunta"])).ratio() > 0.85:
                h("Aviso", "Preguntas", f"Hay dos preguntas casi iguales: «{a['pregunta']}» y «{b['pregunta']}».",
                  "Las preguntas repetidas dividen la respuesta y confunden.", "Unirlas en una.")

    # 3. ¿Son las preguntas que la gente busca? (Search Console)
    if gsc is not None:
        filas = [g for g in gsc if _misma_url(g["url"], p.url)]
        contenido = set(_palabras(" ".join(f["pregunta"] + " " + f["respuesta"] for f in visibles)) or _palabras(p.texto))
        sin_respuesta = []
        for g in filas:
            b = normalizar(g["busqueda"])
            if not PREGUNTA_BUSQUEDA.search(b):
                continue
            pal = _palabras(b)
            if pal and sum(w in contenido for w in pal) / len(pal) < 0.6:
                sin_respuesta.append(g)
        sin_respuesta.sort(key=lambda g: -g.get("impresiones", 0))
        for g in sin_respuesta[:10]:
            if g.get("fuente", "").startswith("SE Ranking"):
                pos = f", la página está en la posición {g['posicion']}" if g.get("posicion") else ""
                extra = f" ({g.get('volumen', 0)} búsquedas al mes{pos}, según {g['fuente']})"
            else:
                extra = f" ({g['impresiones']} impresiones)" if g.get("impresiones") else ""
            h("Sugerencia", "Búsquedas", f"La gente busca «{g['busqueda']}»{extra} y la página no lo responde en sus FAQ.",
              "Son preguntas reales de los usuarios (Search Console o SE Ranking): responderlas atrae ese tráfico y las citas de IA.",
              "Añadir una pregunta frecuente que responda a esa búsqueda.")
        if not filas:
            h("Sugerencia", "Búsquedas", "No hay búsquedas para esta URL (ni en el archivo de Search Console ni en SE Ranking).",
              "Sin ese cruce no se puede saber si faltan preguntas.",
              "Comprobar que la URL coincide con la del Sheet, o que la página posiciona por alguna búsqueda.")
    return H, visibles


def _misma_url(a, b):
    f = lambda u: re.sub(r"^https?://(www\.)?", "", u.strip()).split("#")[0].split("?")[0].rstrip("/").lower()
    return f(a) == f(b)


def url_csv_sheet(url: str, pestana: str = "Datos_GSC") -> str:
    """Convierte el enlace de un Google Sheet en el de su exportación CSV (de la pestaña indicada o del gid del enlace)."""
    m = re.search(r"docs\.google\.com/spreadsheets/d/([\w-]+)", url)
    if not m:
        return url
    gid = re.search(r"[#&?]gid=(\d+)", url)
    if gid:
        return f"https://docs.google.com/spreadsheets/d/{m.group(1)}/export?format=csv&gid={gid.group(1)}"
    from urllib.parse import quote
    return f"https://docs.google.com/spreadsheets/d/{m.group(1)}/gviz/tq?tqx=out:csv&sheet={quote(pestana)}"


def leer_gsc(ruta: str, pestana: str = "Datos_GSC") -> list[dict]:
    """Lee las búsquedas de Search Console: un CSV local, un enlace a CSV o el enlace del Google Sheet
    de seguimiento (pestaña Datos_GSC). Columnas: url y busqueda; opcional impresiones."""
    import io
    if re.match(r"^https?://", ruta):
        import requests
        from .comun import UA
        r = requests.get(url_csv_sheet(ruta, pestana), headers={"User-Agent": UA}, timeout=30)
        tipo = r.headers.get("content-type", "")
        if r.status_code != 200 or "html" in tipo:
            raise SystemExit("No se pudo leer el Sheet: tiene que estar compartido como «Cualquier persona con el enlace "
                             "puede ver», o exporta la pestaña Datos_GSC a CSV y pasa el archivo.")
        texto = r.content.decode("utf-8-sig")
    else:
        texto = Path(ruta).read_text(encoding="utf-8-sig")
    with io.StringIO(texto, newline="") as fh:
        muestra = fh.read(4096)
        fh.seek(0)
        dialecto = csv.Sniffer().sniff(muestra, delimiters=",;\t")
        filas = []
        for r in csv.DictReader(fh, dialect=dialecto):
            r = {normalizar(k or ""): (v or "").strip() for k, v in r.items()}
            url = r.get("url") or r.get("pagina") or r.get("page")
            q = r.get("busqueda") or r.get("query") or r.get("consulta")
            if url and q:
                imp = re.sub(r"\D", "", r.get("impresiones") or r.get("impressions") or "")
                filas.append({"url": url, "busqueda": q, "impresiones": int(imp) if imp else 0})
    return filas


def repetidas_entre_paginas(por_pagina: dict) -> list:
    """Avisa de la misma pregunta en varias páginas (solo cuando se revisan varias URLs)."""
    H, donde = [], {}
    for url, faqs in por_pagina.items():
        for f in faqs:
            donde.setdefault(_clave(f["pregunta"]), (f["pregunta"], []))[1].append(url)
    for _, (q, urls) in donde.items():
        if len(urls) > 1:
            for u in urls:
                H.append(Hallazgo(u, "faq", "Aviso", "Preguntas",
                                  f"La pregunta «{q}» se repite en {len(urls)} páginas: {', '.join(urls)}.",
                                  "Las páginas compiten entre sí por la misma pregunta.",
                                  "Dejarla en la página más adecuada y enlazarla desde las demás."))
    return H
