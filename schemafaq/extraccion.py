"""Extracción de todo el marcado de una página: JSON-LD, microdatos y RDFa.

Devuelve bloques (con su origen probable) y una lista plana de nodos (cada objeto con @type).
"""
from __future__ import annotations

import json
import re

import extruct

from .comun import Hallazgo, Pagina

SCHEMA_RE = re.compile(r"^https?://schema\.org/?", re.I)


def origen_bloque(tag, html_previo: str) -> str:
    clases = " ".join(tag.get("class") or []).lower()
    ident = (tag.get("id") or "").lower()
    cerca = html_previo[-600:].lower()
    if "yoast" in clases or "yoast" in ident or "yoast seo" in cerca:
        return "Yoast"
    if "rank-math" in clases or "rank math" in cerca or "rank-math" in cerca:
        return "Rank Math"
    if "aioseo" in clases or "all in one seo" in cerca:
        return "All in One SEO"
    if "seopress" in clases or "seopress" in cerca:
        return "SEOPress"
    if "elementor" in clases or "elementor" in ident or "elementor" in cerca[-300:]:
        return "Elementor"
    if "woocommerce" in clases or "woocommerce" in cerca[-300:]:
        return "WooCommerce"
    return "a mano / otro"


def _corto(v):
    if isinstance(v, str):
        return SCHEMA_RE.sub("", v)
    return v


def _desde_rdfa(item):
    """Convierte un nodo RDFa expandido (IRIs completas) a forma corta tipo JSON-LD."""
    if not isinstance(item, dict):
        return item
    if "@value" in item:
        return item["@value"]
    out = {}
    for k, v in item.items():
        if k == "@type":
            tipos = [_corto(t) for t in (v if isinstance(v, list) else [v])]
            out["@type"] = tipos[0] if len(tipos) == 1 else tipos
        elif k == "@id":
            out["@id"] = v
        elif SCHEMA_RE.match(k):
            vals = [_desde_rdfa(x) for x in (v if isinstance(v, list) else [v])]
            out[_corto(k)] = vals[0] if len(vals) == 1 else vals
    return out


def extraer(p: Pagina) -> dict:
    """Devuelve {'bloques': [...], 'nodos': [...]} y añade a p.hallazgos los errores de sintaxis."""
    bloques = []
    for i, tag in enumerate(p.soup.find_all("script", attrs={"type": re.compile(r"application/ld\+json", re.I)})):
        crudo = tag.string or tag.get_text() or ""
        pos = p.html.find(crudo[:80]) if crudo.strip() else -1
        origen = origen_bloque(tag, p.html[:pos] if pos > 0 else "")
        try:
            datos = json.loads(crudo)
        except json.JSONDecodeError as e:
            # Algunos plugins meten comas finales o comentarios; se informa igual.
            p.hallazgos.append(Hallazgo(
                p.url, "schema", "Error", "Sintaxis",
                f"El bloque JSON-LD nº {i + 1} ({origen}) no se puede leer: {e.msg} (línea {e.lineno}).",
                "Si el código está roto, Google y los asistentes de IA ignoran todo el bloque.",
                "Pasar el bloque por un validador JSON y corregir la coma, comilla o llave que falla."))
            continue
        bloques.append({"sintaxis": "JSON-LD", "origen": origen, "indice": i + 1, "datos": datos})

    html_md = p.html
    tiempos = p.soup.find_all("time", attrs={"datetime": True, "property": True})
    if tiempos:
        from bs4 import BeautifulSoup
        copia = BeautifulSoup(p.html, "lxml")
        for t in copia.find_all("time", attrs={"datetime": True, "property": True}):
            t.attrs.setdefault("content", t["datetime"])
        html_md = str(copia)
    try:
        ext = extruct.extract(html_md, base_url=p.url, syntaxes=["microdata", "rdfa"], uniform=True, errors="ignore")
    except Exception:  # extruct falla con HTML muy roto: se sigue solo con JSON-LD
        ext = {"microdata": [], "rdfa": []}
    for item in ext.get("microdata", []):
        bloques.append({"sintaxis": "Microdatos", "origen": "plantilla HTML", "indice": len(bloques) + 1, "datos": item})
    for item in ext.get("rdfa", []):
        corto = _desde_rdfa(item)
        tipos = corto.get("@type") if isinstance(corto, dict) else None
        if tipos and all(isinstance(t, str) and "/" not in t for t in (tipos if isinstance(tipos, list) else [tipos])):
            corto["@context"] = "https://schema.org"
            bloques.append({"sintaxis": "RDFa", "origen": "plantilla HTML", "indice": len(bloques) + 1, "datos": corto})

    nodos = []
    for b in bloques:
        raices = b["datos"] if isinstance(b["datos"], list) else [b["datos"]]
        for r in raices:
            if not isinstance(r, dict):
                continue
            ctx = r.get("@context")
            if "@graph" in r:
                for g in r["@graph"] if isinstance(r["@graph"], list) else [r["@graph"]]:
                    _recorrer(g, b, nodos, raiz=True, ctx=ctx)
            else:
                _recorrer(r, b, nodos, raiz=True, ctx=ctx)
    return {"bloques": bloques, "nodos": nodos}


def tipos_de(nodo: dict) -> list[str]:
    t = nodo.get("@type")
    lista = t if isinstance(t, list) else ([t] if t else [])
    return [_corto(x) for x in lista if isinstance(x, str)]


def _recorrer(obj, bloque, nodos, raiz=False, ctx=None, ruta="", padre=None):
    if isinstance(obj, list):
        for i, x in enumerate(obj):
            _recorrer(x, bloque, nodos, False, ctx, f"{ruta}[{i}]", padre)
        return
    if not isinstance(obj, dict):
        return
    tipos = tipos_de(obj)
    if tipos:
        nodos.append({"tipos": tipos, "datos": obj, "bloque": bloque, "raiz": raiz, "ruta": ruta or "raíz",
                      "contexto": ctx, "padre": padre})
        padre = obj
    for k, v in obj.items():
        if not k.startswith("@"):
            _recorrer(v, bloque, nodos, False, ctx, f"{ruta}.{k}" if ruta else k, padre)
