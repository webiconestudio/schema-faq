"""Datos del negocio: se buscan en la web (marcado, pie, enlaces tel:/mailto:) y lo que falta se pide.

El cuestionario se guarda en clientes/cuestionario-<cliente>.json y se reutiliza en la siguiente
ejecución, para no volver a preguntar. Nunca se inventa un dato: si no aparece, queda vacío.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import urlparse

from .comun import RAIZ, Pagina, guardar_json, normalizar
from .extraccion import tipos_de

REDES = ("facebook.com", "instagram.com", "linkedin.com", "x.com", "twitter.com", "youtube.com",
         "tiktok.com", "pinterest.", "g.page", "maps.app.goo.gl", "google.com/maps", "threads.net", "bsky.app")
CIF_RE = re.compile(r"\b(?:CIF|NIF)?[:\s]*([ABCDEFGHJNPQRSUVW]-?\d{7}-?[0-9A-J])\b")
CP_RE = re.compile(r"\b(0[1-9]|[1-4]\d|5[0-2])\d{3}\b")
TEL_RE = re.compile(r"(?:\+34[\s.-]?)?\b[6789]\d{2}[\s.-]?\d{2,3}[\s.-]?\d{2,3}[\s.-]?\d{0,3}\b")


def es_empresa(tipos, reglas, vocab=None):
    empresas = set(reglas.get("tipos_empresa", []))
    for t in tipos:
        if t in empresas:
            return True
        if vocab and vocab.ok and (vocab.es_subtipo(t, "Organization") or vocab.es_subtipo(t, "LocalBusiness")):
            return True
    return False


def _formatear_tel(t: str) -> str:
    d = re.sub(r"\D", "", t)
    if d.startswith("34") and len(d) == 11:
        d = d[2:]
    return f"+34 {d}" if len(d) == 9 else t.strip()


def _direccion_texto(a):
    if isinstance(a, str):
        return a
    if isinstance(a, dict):
        partes = [a.get("streetAddress"), a.get("postalCode"), a.get("addressLocality"), a.get("addressRegion")]
        return ", ".join(str(x) for x in partes if x)
    if isinstance(a, list) and a:
        return _direccion_texto(a[0])
    return ""


VIAS = (r"Calle|C/|Avda\.?|Avenida|Av\.|Paseo|P[º°]|Plaza|Pza\.?|Pl\.|Ronda|Camino|Carretera|Ctra\.?|Traves[ií]a|"
        r"Glorieta|V[ií]a|Pasaje|Pol[ií]gono|Pol\.|Urbanizaci[oó]n|Urb\.|Parque|Gran V[ií]a|Rambla|Carrer|Avinguda|Pla[çc]a|Passeig")
VIA_RE = re.compile(rf"\b({VIAS})\s", re.I)
# Palabras que marcan que ya no sigue la dirección (horarios, enlaces, contacto…)
CORTES = {"como", "cómo", "tel", "tel.", "telefono", "teléfono", "horario", "horarios", "email", "correo", "metro", "bus",
          "autobus", "autobús", "cercanias", "cercanías", "lunes", "martes", "miercoles", "miércoles", "jueves", "viernes",
          "sabado", "sábado", "domingo", "lun", "sab", "sáb", "dom", "abierto", "contacto", "whatsapp", "llamar", "ver", "mapa",
          "aviso", "politica", "política", "cookies", "copyright", "©", "todos", "siguenos", "síguenos"}


def direccion_de_texto(texto: str) -> str | None:
    """Saca «vía + número + código postal + localidad» de un texto (normalmente el pie).
    Si no hay una vía reconocible antes del código postal, no devuelve nada: mejor pedirla que inventarla."""
    for m in CP_RE.finditer(texto or ""):
        antes = texto[max(0, m.start() - 120):m.start()]
        vias = list(VIA_RE.finditer(antes))
        if not vias:
            continue
        calle = antes[vias[-1].start():].strip(" ,.-|·")
        if len(calle.split()) > 12:
            continue
        loc = []
        for w in texto[m.end():m.end() + 80].replace(",", " ").split():
            limpio = w.strip("().,;:-|·")
            if not limpio or normalizar(limpio) in {normalizar(c) for c in CORTES} or len(loc) >= 4:
                break
            if limpio[0].isupper() or (loc and limpio.lower() in ("de", "del", "la", "las", "los", "el")):
                loc.append(w.strip(",;:-|·") if w.startswith("(") and w.rstrip(",;").endswith(")") else limpio)
            else:
                break
        while loc and loc[-1].lower() in ("de", "del", "la", "las", "los", "el"):
            loc.pop()
        return f"{calle}, {m.group(0)}" + (f" {' '.join(loc)}" if loc else "")
    return None


def buscar_datos(p: Pagina, nodos: list, reglas: dict, vocab=None) -> dict:
    """Devuelve {campo: (valor, fuente)} con lo que se encuentra en la página."""
    enc: dict[str, tuple] = {}

    def poner(campo, valor, fuente):
        if valor and campo not in enc:
            enc[campo] = (valor, fuente)

    tels = [a["href"][4:] for a in p.soup.select('a[href^="tel:"]')]
    if tels:
        poner("telephone", _formatear_tel(tels[0]), "enlace tel: de la página")
    for n in nodos:
        if not es_empresa(n["tipos"], reglas, vocab):
            continue
        d, f = n["datos"], f"marcado {n['tipos'][0]} ({n['bloque']['origen']})"
        poner("name", d.get("name"), f)
        poner("legalName", d.get("legalName"), f)
        logo = d.get("logo")
        poner("logo", logo.get("url") or logo.get("contentUrl") if isinstance(logo, dict) else logo, f)
        poner("address", d.get("address"), f)
        geo = d.get("geo")
        if isinstance(geo, dict) and geo.get("latitude"):
            poner("geo", f"{geo.get('latitude')}, {geo.get('longitude')}", f)
        poner("telephone", d.get("telephone"), f)
        poner("email", d.get("email"), f)
        poner("openingHours", d.get("openingHoursSpecification") or d.get("openingHours"), f)
        poner("areaServed", d.get("areaServed"), f)
        poner("priceRange", d.get("priceRange"), f)
        poner("sameAs", [x for x in (d.get("sameAs") if isinstance(d.get("sameAs"), list) else [d.get("sameAs")])
                         if isinstance(x, str) and any(r in x for r in REDES)], f)
        poner("taxID", d.get("taxID") or d.get("vatID"), f)
        poner("foundingDate", d.get("foundingDate"), f)

    s = p.soup
    og = s.find("meta", property="og:site_name")
    if og and og.get("content"):
        poner("name", og["content"].strip(), "etiqueta og:site_name")
    tels = [a["href"][4:] for a in s.select('a[href^="tel:"]')]
    if tels:
        poner("telephone", _formatear_tel(tels[0]), "enlace tel: de la página")
    mails = [a["href"][7:].split("?")[0] for a in s.select('a[href^="mailto:"]')]
    if mails:
        poner("email", mails[0], "enlace mailto: de la página")
    redes = []
    for a in s.select("a[href]"):
        h = a["href"]
        if any(r in h for r in REDES) and "share" not in h and "intent/" not in h and h not in redes:
            redes.append(h)
    if redes:
        poner("sameAs", redes, "enlaces a redes de la página")
    for a in s.select('a[href*="google.com/maps"], a[href*="maps.google"]'):
        m = re.search(r"@(-?\d+\.\d+),(-?\d+\.\d+)", a["href"]) or re.search(r"[?&](?:q|ll)=(-?\d+\.\d+),(-?\d+\.\d+)", a["href"])
        if m:
            poner("geo", f"{m.group(1)}, {m.group(2)}", "enlace de Google Maps")
            break
    pie = s.find("footer") or s.find(attrs={"data-elementor-type": "footer"})
    texto_pie = re.sub(r"\s+", " ", pie.get_text(" ")) if pie else ""
    # Correo y redes escritos como texto, sin enlace («MAIL: info@…», «Instagram: usuario»)
    m = re.search(r"[\w.+-]+@[\w-]+\.[\w.]+[a-z]", texto_pie or p.texto)
    if m:
        poner("email", m.group(0), "texto del pie")
    redes_txt = []
    for red, base in (("instagram", "https://www.instagram.com/"), ("tiktok", "https://www.tiktok.com/@"),
                      ("facebook", "https://www.facebook.com/")):
        m = re.search(rf"\b{red}\s*:?\s*@?([A-Za-z0-9._]{{3,30}})\b", texto_pie, re.I)
        if m and m.group(1).lower() not in ("http", "https", "www"):
            redes_txt.append(f"{base}{m.group(1).rstrip('.')}")
    if redes_txt:
        poner("sameAs", redes_txt, "nombre de usuario escrito en el pie (comprobar que existe)")
    m = CIF_RE.search(texto_pie) or CIF_RE.search(p.texto)
    if m:
        poner("taxID", m.group(1).replace("-", ""), "texto de la página")
    if texto_pie:
        if "telephone" not in enc:
            m = TEL_RE.search(texto_pie)
            if m and len(re.sub(r"\D", "", m.group(0))) >= 9:
                poner("telephone", _formatear_tel(m.group(0)), "texto del pie")
        if "address" not in enc:
            poner("address", direccion_de_texto(texto_pie), "texto del pie (confirmar)")
    logo = s.select_one(".custom-logo, header img[src*='logo'], img[class*='logo'], img[alt*='logo' i]")
    if logo and logo.get("src"):
        from urllib.parse import urljoin
        poner("logo", urljoin(p.url, logo["src"]), "imagen del logo en la cabecera")
    return enc


def nombre_cliente(url: str) -> str:
    host = urlparse(url).netloc or "local"
    return re.sub(r"^www\.", "", host).split(":")[0]


def ruta_cuestionario(cliente: str) -> Path:
    import os
    carpeta = Path(os.environ.get("SCHEMAFAQ_CLIENTES") or RAIZ / "clientes")
    return carpeta / f"cuestionario-{re.sub(r'[^a-z0-9.-]+', '-', normalizar(cliente))}.json"


def actualizar(cliente: str, encontrados: dict, reglas: dict, preguntar: bool = False) -> list[dict]:
    """Mezcla lo encontrado con el cuestionario guardado y lo vuelve a guardar."""
    ruta = ruta_cuestionario(cliente)
    previo = {}
    if ruta.exists():
        previo = {f["campo"]: f for f in json.loads(ruta.read_text(encoding="utf-8")).get("datos", [])}
    filas = []
    for d in reglas["datos_negocio"]:
        campo = d["campo"]
        valor, fuente = encontrados.get(campo, (None, ""))
        ant = previo.get(campo, {})
        fila = {
            "campo": campo,
            "para_que": d["para_que"],
            "obligatorio": d.get("obligatorio", False),
            "valor_encontrado": valor if valor is not None else ant.get("valor_encontrado"),
            "fuente": fuente or ant.get("fuente", ""),
            "valor_confirmado": ant.get("valor_confirmado", ""),
        }
        if preguntar:
            _preguntar(fila)
        filas.append(fila)
    guardar_json(ruta, {"cliente": cliente,
                        "instrucciones": "Rellena 'valor_confirmado' con el dato correcto (o copia el encontrado si es "
                                         "bueno). Déjalo vacío si no aplica. El script no inventa nada.",
                        "datos": filas})
    return filas


def _preguntar(fila):
    actual = fila["valor_confirmado"] or fila["valor_encontrado"]
    muestra = json.dumps(actual, ensure_ascii=False) if actual not in (None, "") else "(sin dato)"
    marca = " [obligatorio]" if fila["obligatorio"] else ""
    r = input(f"\n{fila['para_que']}{marca}\n  Actual: {muestra}\n  Intro = aceptar, '-' = vaciar, o escribe el valor: ").strip()
    if r == "-":
        fila["valor_confirmado"] = ""
    elif r:
        fila["valor_confirmado"] = r
    elif actual not in (None, ""):
        fila["valor_confirmado"] = actual


def valores(filas: list[dict]) -> dict:
    """Valor a usar por campo: el confirmado y, si no hay, el encontrado en la web."""
    out = {}
    for f in filas:
        v = f["valor_confirmado"] if f["valor_confirmado"] not in (None, "") else f["valor_encontrado"]
        if v not in (None, "", []):
            out[f["campo"]] = {"valor": v, "confirmado": f["valor_confirmado"] not in (None, "")}
    return out
