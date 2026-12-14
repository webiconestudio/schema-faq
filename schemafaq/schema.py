"""Módulo schema: revisa el marcado de una página y propone un JSON-LD corregido y unificado."""
from __future__ import annotations

import copy
import difflib
import re
from urllib.parse import urljoin, urlparse

from .comun import Hallazgo, Pagina, normalizar, solo_digitos
from .cuestionario import CP_RE, es_empresa
from .extraccion import tipos_de

FECHA_RE = re.compile(r"^\d{4}(-\d{2}(-\d{2}(T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?)?)?)?$")
PAGINAS = {"WebPage", "CollectionPage", "ItemPage", "AboutPage", "ContactPage", "ProfilePage", "SearchResultsPage",
           "CheckoutPage", "MedicalWebPage", "RealEstateListing", "QAPage"}
PLUGINS_SEO = {"Yoast", "Rank Math", "All in One SEO", "SEOPress"}


def pendiente(v) -> bool:
    return isinstance(v, str) and v.startswith("[PENDIENTE")
ARTICULOS = {"Article", "BlogPosting", "NewsArticle", "TechArticle", "Report", "ScholarlyArticle", "SocialMediaPosting"}


# ---------------------------------------------------------------- reglas por tipo

def reglas_para(tipo: str, reglas: dict, vocab) -> dict | None:
    """Reglas que se aplican a un tipo: las suyas, las del tipo del que hereda y, si no tiene,
    las del ancestro más cercano en schema.org (Restaurant -> LocalBusiness)."""
    tabla = reglas["tipos"]
    base = tipo if tipo in tabla else None
    if not base and vocab and vocab.ok:
        nivel, vistos = [tipo], {tipo}
        while nivel and not base:
            sig = []
            for t in nivel:
                for p in vocab.padres.get(t, ()):
                    if p in tabla and not base:
                        base = p
                    if p not in vistos:
                        vistos.add(p)
                        sig.append(p)
            nivel = sig
    if not base and tipo in reglas.get("tipos_empresa", []):
        base = "LocalBusiness"
    if not base:
        return None
    out = {"tipo_regla": base, "obligatorias": [], "una_de": [], "recomendadas": [], "sugerencias": [],
           "google": tabla[base].get("google"), "nota_google": tabla[base].get("nota_google", "")}
    cadena, t = [], base
    while t and t not in cadena:
        cadena.append(t)
        t = tabla.get(t, {}).get("hereda")
    for t in cadena:
        r = tabla.get(t, {})
        for k in ("obligatorias", "recomendadas", "sugerencias"):
            out[k] += [x for x in r.get(k, []) or [] if x not in out[k]]
        out["una_de"] += r.get("una_de", []) or []
    out["recomendadas"] = [x for x in out["recomendadas"] if x not in out["obligatorias"]]
    out["sugerencias"] = [x for x in out["sugerencias"] if x not in out["obligatorias"] + out["recomendadas"]]
    return out


def explicar(prop: str, reglas: dict) -> str:
    return reglas.get("explicaciones", {}).get(prop, f"la propiedad «{prop}»")


def vacio(v) -> bool:
    return v is None or v == "" or v == [] or v == {}


# ---------------------------------------------------------------- utilidades de nodos

def unificar(nodos: list) -> list:
    """Junta los nodos que comparten @id (Yoast los parte en varios sitios del grafo)."""
    por_id, out = {}, []
    for n in nodos:
        i = n["datos"].get("@id")
        if i and i in por_id:
            m = por_id[i]
            for k, v in n["datos"].items():
                if vacio(m["datos"].get(k)):
                    m["datos"][k] = v
            m["tipos"] = list(dict.fromkeys(m["tipos"] + n["tipos"]))
            m["raiz"] = m["raiz"] or n["raiz"]
            continue
        m = dict(n, datos=dict(n["datos"]))
        if i:
            por_id[i] = m
        out.append(m)
    return out


def refs(v, acc=None):
    """Todos los @id a los que apunta un valor."""
    acc = set() if acc is None else acc
    if isinstance(v, list):
        for x in v:
            refs(x, acc)
    elif isinstance(v, dict):
        if "@id" in v:
            acc.add(v["@id"])
        for k, x in v.items():
            if not k.startswith("@"):
                refs(x, acc)
    return acc


def lista(v):
    return v if isinstance(v, list) else [v]


def url_de(v):
    if isinstance(v, dict):
        return v.get("url") or v.get("contentUrl") or v.get("@id")
    return v if isinstance(v, str) else None


def numeros_visibles(texto: str) -> set:
    out = set()
    for m in re.finditer(r"\d[\d.,]*", texto):
        s = m.group(0).rstrip(".,")
        cand = {s.replace(".", "").replace(",", "."), s.replace(",", "")}
        for c in cand:
            try:
                out.add(round(float(c), 2))
            except ValueError:
                pass
    return out


def etiqueta(n) -> str:
    t = n["tipos"][0]
    nombre = n["datos"].get("name") or n["datos"].get("headline")
    return f"{t} «{str(nombre)[:50]}»" if isinstance(nombre, str) and nombre else t


# ---------------------------------------------------------------- evaluación

def evaluar(p: Pagina, ext: dict, reglas: dict, vocab, enlaces) -> list:
    H = []

    def h(nivel, tipo, mensaje, porque="", arreglo="", bloqueante=False):
        H.append(Hallazgo(p.url, "schema", nivel, tipo, mensaje, porque, arreglo, bloqueante))

    bloques, nodos = ext["bloques"], unificar(ext["nodos"])
    props_emp = {k for n in nodos if es_empresa(n["tipos"], reglas, vocab) for k, v in n["datos"].items() if not vacio(v)}
    if "openingHours" in props_emp:
        props_emp.add("openingHoursSpecification")
    if not bloques and not any(x.modulo == "schema" for x in p.hallazgos):
        h("Error", "Página", "La página no tiene ningún dato estructurado (schema).",
          "Sin schema, buscadores y asistentes de IA tienen que adivinar qué empresa es, qué ofrece y dónde está.",
          "Usar el JSON-LD propuesto en este informe como punto de partida.")

    # Sintaxis: @context
    for b in bloques:
        if b["sintaxis"] != "JSON-LD":
            continue
        for r in lista(b["datos"]):
            if not isinstance(r, dict):
                continue
            ctx = r.get("@context")
            ctx_txt = ctx if isinstance(ctx, str) else (ctx.get("@vocab") if isinstance(ctx, dict) else str(ctx))
            if ctx is None:
                h("Error", "Sintaxis", f"El bloque JSON-LD nº {b['indice']} ({b['origen']}) no tiene «@context».",
                  "Sin @context no se sabe que el marcado usa el vocabulario de schema.org y se ignora.",
                  'Añadir "@context": "https://schema.org" al principio del bloque.')
            elif not re.match(r"^https?://schema\.org/?$", str(ctx_txt or "")):
                h("Error", "Sintaxis", f"El bloque nº {b['indice']} ({b['origen']}) usa un @context distinto de schema.org: {ctx_txt}.",
                  "Google solo entiende el vocabulario de schema.org.", 'Poner "@context": "https://schema.org".')
            elif str(ctx_txt).startswith("http://"):
                h("Aviso", "Sintaxis", f"El bloque nº {b['indice']} ({b['origen']}) usa «http://schema.org» en vez de «https://schema.org».",
                  "Funciona, pero la forma recomendada hoy es https.", 'Cambiar a "@context": "https://schema.org".')

    # Nivel general (vocabulario) y nivel detallado (reglas) por nodo
    for n in nodos:
        d, tipos = n["datos"], n["tipos"]
        donde = f"{etiqueta(n)} ({n['bloque']['sintaxis']}, {n['bloque']['origen']})"
        if vocab and vocab.ok:
            for t in tipos:
                if not vocab.existe_tipo(t):
                    parecido = difflib.get_close_matches(t, list(vocab.padres), 1)
                    h("Error", t, f"El tipo «{t}» no existe en schema.org" + (f" (¿quería decir «{parecido[0]}»?)." if parecido else "."),
                      "Un tipo inventado se ignora entero.", "Usar un tipo de schema.org: https://schema.org/docs/full.html")
            tipos_ok = [t for t in tipos if vocab.existe_tipo(t)]
            for k, v in d.items():
                if k.startswith("@"):
                    continue
                if k not in vocab.props:
                    parecido = difflib.get_close_matches(k, list(vocab.props), 1)
                    h("Error", tipos[0], f"{donde}: la propiedad «{k}» no existe en schema.org"
                      + (f" (¿quería decir «{parecido[0]}»?)." if parecido else "."),
                      "Las propiedades que no existen se ignoran.", "Corregir el nombre o quitarla.")
                    continue
                info = vocab.props[k]
                if info["sustituida"]:
                    h("Aviso", tipos[0], f"{donde}: «{k}» está anticuada; schema.org recomienda «{info['sustituida'][0]}».",
                      "Las propiedades anticuadas pueden dejar de entenderse.", f"Cambiar «{k}» por «{info['sustituida'][0]}».")
                if tipos_ok and not vocab.propiedad_aplica(k, tipos_ok):
                    h("Aviso", tipos[0], f"{donde}: la propiedad «{k}» no corresponde al tipo {tipos_ok[0]}.",
                      "Los buscadores pueden ignorarla porque no es de ese tipo.", "Moverla al tipo adecuado o quitarla.")
                rango = info["rango"]
                for x in lista(v):
                    if isinstance(x, str) and rango and rango <= {"Number", "Integer", "Float"}:
                        if not re.match(r"^-?\d+(\.\d+)?$", x.strip()):
                            h("Error", tipos[0], f"{donde}: «{k}» debe ser un número y vale «{x}».",
                              "Si el valor no es un número, Google no lo puede usar.", "Poner solo el número, con punto decimal (p. ej. 29.90).")
                    if isinstance(x, dict) and tipos_de(x) and rango and not (rango & {"Text", "URL"}):
                        tx = [t for t in tipos_de(x) if vocab.existe_tipo(t)]
                        if tx and not any(vocab.es_subtipo(t, r) for t in tx for r in rango):
                            h("Aviso", tipos[0], f"{donde}: «{k}» espera {', '.join(sorted(rango))} y recibe {tx[0]}.",
                              "El valor no es del tipo esperado y puede ignorarse.", f"Usar un {sorted(rango)[0]}.")

        for t in tipos:
            r = reglas_para(t, reglas, vocab)
            if not r:
                continue
            for k in r["obligatorias"]:
                if vacio(d.get(k)):
                    h("Error", t, f"{donde}: no tiene {explicar(k, reglas)} («{k}»), que es obligatorio para Google.",
                      "Sin las propiedades obligatorias Google descarta el resultado enriquecido.",
                      f"Añadir «{k}» (en la propuesta va como [PENDIENTE] si no se encontró el dato).")
            for grupo in r["una_de"]:
                if all(vacio(d.get(k)) for k in grupo):
                    h("Error", t, f"{donde}: hace falta al menos una de estas propiedades: {', '.join(grupo)}.",
                      "Google exige una de ellas para este tipo.", f"Añadir {grupo[0]}.")
            emp = es_empresa(tipos, reglas, vocab)
            for k in r["recomendadas"]:
                if vacio(d.get(k)) and not (k == "openingHoursSpecification" and d.get("openingHours")) \
                        and not (emp and k in props_emp):
                    h("Aviso", t, f"{donde}: no tiene {explicar(k, reglas)} («{k}»).",
                      "Es recomendado: sin él el marcado es válido pero más pobre.", f"Añadir «{k}».")
            if n["raiz"] or d.get("@id"):
                for k in r["sugerencias"]:
                    if vacio(d.get(k)) and not (emp and k in props_emp):
                        h("Sugerencia", t, f"{donde}: se puede añadir {explicar(k, reglas)} («{k}»).",
                          "Da más contexto a buscadores y asistentes de IA.", f"Añadir «{k}» si el dato existe.")
            break  # las reglas del primer tipo con reglas bastan

        # Calidad de los valores
        for k, v in d.items():
            if k in reglas.get("propiedades_fecha", []):
                for x in lista(v):
                    if isinstance(x, str) and not FECHA_RE.match(x.strip()):
                        h("Error", tipos[0], f"{donde}: la fecha «{k}» = «{x}» no está en formato ISO 8601.",
                          "Las fechas en otro formato no se entienden.", "Usar AAAA-MM-DD o AAAA-MM-DDTHH:MM:SS+01:00.")
                    elif isinstance(x, str) and "Event" in tipos and "T" in x and not re.search(r"(Z|[+-]\d{2}:?\d{2})$", x):
                        h("Aviso", "Event", f"{donde}: «{k}» tiene hora pero no zona horaria ({x}).",
                          "Sin zona horaria, la hora puede mostrarse mal.", "Añadir +01:00 (o +02:00 en verano).")
            if k in reglas.get("propiedades_url", []) + reglas.get("propiedades_imagen", []):
                for x in lista(v):
                    u = url_de(x)
                    if not isinstance(u, str) or (isinstance(x, dict) and set(x) == {"@id"}):
                        continue
                    if not re.match(r"^https?://", u):
                        h("Error", tipos[0], f"{donde}: «{k}» tiene una dirección relativa o incompleta: «{u}».",
                          "Las URLs del marcado tienen que ser completas para que se entiendan fuera de la web.",
                          f"Poner la URL completa: {urljoin(p.url, u)}")
                        continue
                    if "#" in u and k in ("url", "item", "mainEntityOfPage"):
                        u = u.split("#")[0]
                    est = enlaces.estado(u)
                    if est not in (None, 200):
                        nivel = "Error" if est in (0, 404, 410) else "Aviso"
                        h(nivel, tipos[0], f"{donde}: «{k}» apunta a {u}, que responde {est or 'sin respuesta'}.",
                          "Un enlace o imagen rota en el marcado se descarta.", "Corregir la dirección o la imagen.")
                    elif est == 200 and k == "logo":
                        dim = enlaces.dimensiones(u)
                        if dim and min(dim) < 112:
                            h("Aviso", tipos[0], f"{donde}: el logo mide {dim[0]} × {dim[1]} px; Google pide al menos 112 × 112 px.",
                              "Si el logo es más pequeño, Google no lo usa en la ficha de la empresa.",
                              "Subir una versión del logo de al menos 112 × 112 px (mejor cuadrada).")
            if k == "telephone":
                for x in lista(v):
                    if isinstance(x, str) and not x.strip().startswith("+"):
                        h("Aviso", tipos[0], f"{donde}: el teléfono «{x}» no lleva prefijo internacional.",
                          "Con +34 el número funciona desde cualquier país y en los asistentes.", "Escribirlo como +34 912 345 678.")
            if k == "sameAs":
                for x in lista(v):
                    if isinstance(x, str) and not any(dom in x for dom in reglas.get("perfiles_validos", [])):
                        h("Aviso", tipos[0], f"{donde}: «sameAs» incluye {x}, que no parece un perfil oficial.",
                          "sameAs solo debe apuntar a perfiles de la propia empresa (redes, Google Business, Wikipedia).",
                          "Quitarlo o cambiarlo por un perfil oficial.")
        if "Offer" in tipos or any(vocab and vocab.ok and vocab.es_subtipo(t, "Offer") for t in tipos):
            pr = d.get("price")
            if isinstance(pr, str) and not re.match(r"^\d+(\.\d+)?$", pr.strip()):
                h("Error", "Offer", f"{donde}: el precio «{pr}» no es un número válido.",
                  "Google necesita el precio como número, sin símbolo de moneda y con punto decimal.",
                  "Poner p. ej. \"price\": \"29.90\" y \"priceCurrency\": \"EUR\".")
            cur = d.get("priceCurrency")
            if isinstance(cur, str) and not re.match(r"^[A-Z]{3}$", cur):
                h("Error", "Offer", f"{donde}: la moneda «{cur}» no es un código ISO.", "Google espera códigos como EUR.", "Poner \"EUR\".")
            av = d.get("availability")
            if isinstance(av, str) and "schema.org/" not in av:
                h("Aviso", "Offer", f"{donde}: la disponibilidad «{av}» no es un valor de schema.org.",
                  "Solo se entienden valores como https://schema.org/InStock.", "Usar https://schema.org/InStock u OutOfStock.")

        # Reseñas propias
        if set(tipos) & {"Review", "AggregateRating"}:
            sujeto = n.get("padre") if n.get("padre") is not d else None
            item = d.get("itemReviewed")
            obj = item if isinstance(item, dict) else sujeto
            if isinstance(obj, dict) and es_empresa(tipos_de(obj), reglas, vocab):
                h("Aviso", tipos[0], f"{donde}: son reseñas de la propia empresa.",
                  "Google no muestra estrellas de reseñas que una empresa pone sobre sí misma.",
                  "Se puede dejar (ayuda a entender la reputación), pero no saldrán estrellas.")

        # Tipos retirados
        for t in tipos:
            nota = reglas.get("retirados", {}).get(t)
            if nota:
                h("Aviso", t, f"Se usa {t}. {nota}",
                  "No es un error: sigue ayudando a entender la página, pero no dará aspecto especial en Google.", "Nada obligatorio.")

    # Coherencia con lo visible
    tel_hrefs = " ".join(solo_digitos(a["href"]) for a in p.soup.select('a[href^="tel:"]'))
    digitos = solo_digitos(p.texto) + " " + tel_hrefs
    nums = numeros_visibles(p.texto)
    for n in nodos:
        d, donde = n["datos"], etiqueta(n)
        for x in lista(d.get("telephone") or []):
            dx = solo_digitos(x)[-9:]
            if dx and dx not in digitos:
                h("Error", n["tipos"][0], f"{donde}: el teléfono del marcado ({x}) no aparece en la página.",
                  "Google pide que lo marcado sea visible para el usuario; si no, puede ignorarlo o penalizarlo.",
                  "Mostrar el teléfono en la página (p. ej. en el pie) o corregirlo en el marcado.")
        if "price" in d and not vacio(d["price"]):
            try:
                val = round(float(_precio(str(d["price"])) or "x"), 2)
                if val not in nums and val != 0:
                    h("Error", n["tipos"][0], f"{donde}: el precio del marcado ({d['price']}) no aparece en la página.",
                      "Un precio marcado que no se ve se considera engañoso.", "Hacer que coincidan.")
            except ValueError:
                pass
        if "ratingValue" in d:
            rv = str(d["ratingValue"])
            if rv not in p.texto and rv.replace(".", ",") not in p.texto:
                h("Error", n["tipos"][0], f"{donde}: la nota media ({rv}) no aparece en la página.",
                  "Las valoraciones marcadas tienen que verse en la página.", "Mostrar las valoraciones o quitar AggregateRating.")
        addr = d.get("address")
        cp = addr.get("postalCode") if isinstance(addr, dict) else None
        if cp and str(cp) not in p.texto:
            h("Aviso", n["tipos"][0], f"{donde}: el código postal del marcado ({cp}) no aparece en la página.",
              "Lo marcado debería coincidir con lo que ve el usuario.", "Mostrar la dirección en el pie o en contacto.")
        ohs = d.get("openingHoursSpecification")
        if ohs:
            horas = {str(o.get("opens", ""))[:5] for o in lista(ohs) if isinstance(o, dict) and o.get("opens")}
            visibles = [hh for hh in horas if hh and (hh in p.texto or hh.lstrip("0") in p.texto)]
            if horas and not visibles:
                h("Aviso", n["tipos"][0], f"{donde}: el horario del marcado no se ve en la página.",
                  "Google pide que el horario marcado sea visible.", "Mostrar el horario en la página o en contacto.")

    # Duplicados y conflictos entre «empresas»
    empresas = [n for n in nodos if es_empresa(n["tipos"], reglas, vocab) and (n["raiz"] or len(n["datos"]) > 4)]
    if len(empresas) > 1:
        for campo, nombre in (("name", "nombre"), ("telephone", "teléfono"), ("address", "dirección")):
            vals = {}
            for e in empresas:
                v = e["datos"].get(campo)
                if vacio(v):
                    continue
                clave = solo_digitos(v)[-9:] if campo == "telephone" else normalizar(
                    v if isinstance(v, str) else " ".join(str(x) for x in (v.values() if isinstance(v, dict) else lista(v))
                                                          if not str(x).startswith("PostalAddress")))
                vals.setdefault(clave, []).append(f"{e['tipos'][0]} ({e['bloque']['origen']})")
            if len(vals) > 1:
                h("Error", "Organization", f"Hay {len(empresas)} bloques de empresa con distinto {nombre}: "
                  + "; ".join(f"«{k}» en {', '.join(v)}" for k, v in vals.items()) + ".",
                  "Si los datos no coinciden, Google no sabe cuál es el bueno y puede no usar ninguno.",
                  "Dejar un solo bloque de empresa (la propuesta lo unifica) o hacer que coincidan.")
    raices = [n for n in nodos if n["raiz"]]
    por_tipo = {}
    for n in raices:
        for t in n["tipos"]:
            if t in ("Organization", "LocalBusiness", "WebSite", "BreadcrumbList", "Product", "FAQPage") or es_empresa([t], reglas, vocab) \
                    or t in PAGINAS or t in ARTICULOS:
                por_tipo.setdefault(t, []).append(n)
    for t, ns in por_tipo.items():
        if len(ns) > 1 and len({id(x["datos"]) for x in ns}) > 1:
            origenes = sorted({f"{x['bloque']['sintaxis']} {x['bloque']['origen']}" for x in ns})
            h("Aviso", t, f"{t} aparece {len(ns)} veces ({', '.join(origenes)}).",
              "El marcado duplicado (por ejemplo, Yoast y otro plugin a la vez) confunde y puede contradecirse.",
              "Desactivar el marcado de uno de los plugins o dejar un solo bloque.")

    # Grafo conectado
    if len(raices) > 1:
        ids = {n["datos"].get("@id") for n in nodos if n["datos"].get("@id")}
        apuntados, sueltos = set(), []
        for n in nodos:
            apuntados |= {r for r in refs({k: v for k, v in n["datos"].items() if not k.startswith("@")})}
        for n in raices:
            sale = refs({k: v for k, v in n["datos"].items() if not k.startswith("@")}) & ids
            if not sale and n["datos"].get("@id") not in apuntados:
                sueltos.append(etiqueta(n))
        if sueltos:
            h("Aviso", "Grafo", f"Hay piezas sueltas en el marcado: {', '.join(sueltos)}.",
              "Si los bloques no se enlazan con @id, no queda claro que la página, la web y la empresa son lo mismo.",
              "Enlazarlos (WebPage → WebSite → Organization) como en la propuesta.")
        faltan = sorted(r for r in apuntados - ids if isinstance(r, str) and r.startswith("http"))
        if faltan:
            h("Aviso", "Grafo", f"El marcado enlaza a @id que no están definidos en la página: {', '.join(faltan[:5])}.",
              "Un enlace a un @id que no existe deja la pieza sin datos.", "Definir esos nodos o quitar el enlace.")

    # Tipo adecuado a la página
    todos = {t for n in nodos for t in n["tipos"]}
    for e in empresas or [n for n in nodos if es_empresa(n["tipos"], reglas, vocab)]:
        for regla in reglas.get("especificos", []):
            if e["tipos"][0] in regla["de"] and any(normalizar(w) in p.texto_norm for w in regla["palabras"]):
                h("Sugerencia", e["tipos"][0], f"La empresa está marcada como {e['tipos'][0]}; por el contenido encaja mejor «{regla['proponer']}».",
                  "Cuanto más específico el tipo, mejor entienden buscadores e IA a qué se dedica el negocio.",
                  f"Cambiar el @type a {regla['proponer']} (la propuesta lo hace).")
                break
    if not any(es_empresa([t], reglas, vocab) for t in todos):
        h("Sugerencia", "Organization", "No hay marcado de la empresa (Organization o LocalBusiness).",
          "Es la pieza que dice quién está detrás de la web: nombre, logo, teléfono, redes.", "Añadirlo una vez, enlazado desde WebSite.")
    if not todos & PAGINAS:
        h("Sugerencia", "WebPage", "No hay marcado WebPage.", "Estructura el resto del marcado y lo conecta con la web.", "Ver la propuesta.")
    ruta = urlparse(p.url).path.strip("/")
    if ruta and "BreadcrumbList" not in todos:
        h("Sugerencia", "BreadcrumbList", "La página no tiene migas de pan (BreadcrumbList).",
          "Google las muestra en el resultado en lugar de la URL y ayudan a entender la estructura.",
          "Activar las migas de pan de Yoast/Rank Math o añadirlas a mano.")
    og = p.soup.find("meta", property="og:type")
    ogt = (og.get("content") or "").lower() if og else ""
    if ogt == "article" and not todos & ARTICULOS:
        h("Sugerencia", "BlogPosting", "La página es una entrada de blog y no tiene marcado Article/BlogPosting.",
          "Con él Google conoce autor y fechas, y puede mostrarla en Noticias y Discover.", "Ver la propuesta.")
    if ogt == "product" and "Product" not in todos:
        h("Sugerencia", "Product", "La página es de producto y no tiene marcado Product.",
          "Sin él no salen precio, disponibilidad ni estrellas en Google.", "Añadir Product + Offer.")
    claves = reglas.get("paginas", {}).get("servicio", {}).get("ruta", [])
    if any(c in ruta.lower() for c in claves) and "Service" not in todos:
        h("Sugerencia", "Service", "Parece una página de servicio y no tiene marcado Service.",
          "Explica a buscadores y asistentes de IA qué se ofrece, quién lo presta y en qué zona.",
          "Añadir un Service con name, description, provider y areaServed.")
    return H


# ---------------------------------------------------------------- propuesta

def _tipo_mas_especifico(tipos, vocab):
    if not tipos:
        return None
    if vocab and vocab.ok:
        return max(tipos, key=lambda t: len(vocab.ancestros(t)))
    return tipos[0]


def _cambiar_ids(obj, mapa):
    if isinstance(obj, list):
        return [_cambiar_ids(x, mapa) for x in obj]
    if isinstance(obj, dict):
        if set(obj) == {"@id"} and obj["@id"] in mapa:
            return {"@id": mapa[obj["@id"]]}
        return {k: (mapa.get(v, v) if k == "@id" else _cambiar_ids(v, mapa)) for k, v in obj.items()}
    return obj


def _rellenar(obj, reglas, vocab, pendientes, hay_euro):
    """Recorre un nodo y sus hijos: lo obligatorio que falta queda como [PENDIENTE: ...]."""
    if isinstance(obj, list):
        for x in obj:
            _rellenar(x, reglas, vocab, pendientes, hay_euro)
        return
    if not isinstance(obj, dict):
        return
    tipos = tipos_de(obj)
    if tipos and set(obj) != {"@id"}:
        r = reglas_para(tipos[0], reglas, vocab)
        if r:
            for k in r["obligatorias"]:
                if pendiente(obj.get(k)):
                    pendientes.append((tipos[0], k))
                elif vacio(obj.get(k)):
                    if k == "priceCurrency" and hay_euro:
                        obj[k] = "EUR"
                        continue
                    obj[k] = f"[PENDIENTE: {explicar(k, reglas)}]"
                    pendientes.append((tipos[0], k))
            for grupo in r["una_de"]:
                if all(vacio(obj.get(k)) for k in grupo):
                    obj[grupo[0]] = f"[PENDIENTE: {explicar(grupo[0], reglas)}]"
                    pendientes.append((tipos[0], grupo[0]))
    for k, v in obj.items():
        if not k.startswith("@"):
            _rellenar(v, reglas, vocab, pendientes, hay_euro)


def ordenar_grafo(grafo: list, reglas: dict, vocab) -> list:
    """Orden de los nodos según `orden_propuesta` de reglas.yaml (por defecto: empresa, Offer, Service, el resto).

    «empresa» es cualquier tipo de `tipos_empresa`; los demás valen también para sus subtipos
    (AggregateOffer cuenta como Offer). Dentro de cada grupo se mantiene el orden original."""
    orden = reglas.get("orden_propuesta") or ["empresa", "Offer", "Service"]

    def grupo(n):
        tipos = tipos_de(n)
        for i, o in enumerate(orden):
            if o == "empresa":
                if es_empresa(tipos, reglas, vocab):
                    return i
            elif any(x == o or (vocab is not None and getattr(vocab, "ok", False) and vocab.es_subtipo(x, o)) for x in tipos):
                return i
        return len(orden)

    return sorted(grafo, key=grupo)


def proponer(p: Pagina, ext: dict, reglas: dict, vocab, datos: dict, faqs: list) -> tuple[dict, list]:
    nodos = unificar(ext["nodos"])
    raices = [n for n in nodos if n["raiz"]]
    base = p.base or ""
    url = p.url.split("#")[0]
    hay_euro = "€" in p.texto or " eur" in p.texto_norm
    lang = (p.soup.html.get("lang") if p.soup.html else None) or None

    empresas = [n for n in nodos if es_empresa(n["tipos"], reglas, vocab) and (n["raiz"] or n["datos"].get("@id"))]
    empresas.sort(key=lambda n: -len(n["datos"]))
    sitios = [n for n in raices if "WebSite" in n["tipos"]]
    paginas = [n for n in raices if set(n["tipos"]) & PAGINAS]
    migas = [n for n in raices if "BreadcrumbList" in n["tipos"]]

    org_id = next((e["datos"]["@id"] for e in empresas if e["datos"].get("@id")), f"{base}/#organization")
    web_id = next((s["datos"]["@id"] for s in sitios if s["datos"].get("@id")), f"{base}/#website")
    pag_id = next((s["datos"]["@id"] for s in paginas if s["datos"].get("@id")), f"{url}#webpage")
    bc_id = next((s["datos"]["@id"] for s in migas if s["datos"].get("@id")), f"{url}#breadcrumb")
    mapa = {}
    for grupo, nuevo in ((empresas, org_id), (sitios, web_id), (paginas, pag_id), (migas, bc_id)):
        for n in grupo:
            if n["datos"].get("@id"):
                mapa[n["datos"]["@id"]] = nuevo

    # Empresa
    tipos_emp = list(dict.fromkeys(t for e in empresas for t in e["tipos"] if es_empresa([t], reglas, vocab)))
    tipo = _tipo_mas_especifico(tipos_emp, vocab) or ("LocalBusiness" if "address" in datos else "Organization")
    for regla in reglas.get("especificos", []):
        if tipo in regla["de"] and any(normalizar(w) in p.texto_norm for w in regla["palabras"]):
            tipo = regla["proponer"]
            break
    org = {"@type": tipo, "@id": org_id}
    for e in empresas:
        for k, v in e["datos"].items():
            if not k.startswith("@") and vacio(org.get(k)):
                org[k] = copy.deepcopy(v)
    org.setdefault("url", f"{base}/")
    for campo, info in datos.items():
        # El cuestionario manda: valor confirmado o, si no, el primero encontrado (lo visible va antes).
        v = info["valor"]
        if campo == "openingHours" and not info["confirmado"] and (org.get("openingHours") or org.get("openingHoursSpecification")):
            continue
        if campo == "address" and isinstance(v, str):
            dir_ = {"@type": "PostalAddress", "streetAddress": v}
            m = CP_RE.search(v)
            if m:
                # «Calle Mayor 10, 28911 Leganés (Madrid)» -> calle, código postal, localidad y provincia
                dir_["streetAddress"] = v[:m.start()].strip(" ,") or v
                dir_["postalCode"] = m.group(0)
                resto = v[m.end():].strip(" ,")
                prov = re.search(r"\(([^)]+)\)", resto)
                loc = re.sub(r"\([^)]*\)", "", resto).strip(" ,")
                if loc:
                    dir_["addressLocality"] = loc
                if prov:
                    dir_["addressRegion"] = prov.group(1).strip()
            org["address"] = dir_
        elif campo == "geo" and isinstance(v, str) and "," in v:
            lat, lng = [x.strip() for x in v.split(",")[:2]]
            org["geo"] = {"@type": "GeoCoordinates", "latitude": lat, "longitude": lng}
        elif campo == "openingHours":
            org["openingHoursSpecification" if isinstance(v, (list, dict)) else "openingHours"] = v
        elif campo == "sameAs" and isinstance(v, str):
            org["sameAs"] = [x.strip() for x in re.split(r"[\s,]+", v) if x.strip()]
        else:
            org[campo] = v
    # Las reseñas propias no dan estrellas, pero se conservan.
    grafo = [org]

    # WebSite y WebPage
    sitio = {"@type": "WebSite", "@id": web_id, "url": f"{base}/"}
    for s in sitios:
        for k, v in s["datos"].items():
            if not k.startswith("@") and k not in sitio:
                sitio[k] = copy.deepcopy(v)
    sitio.setdefault("name", org.get("name") or f"[PENDIENTE: {explicar('name', reglas)}]")
    sitio["publisher"] = {"@id": org_id}
    if lang:
        sitio.setdefault("inLanguage", lang)
    grafo.append(sitio)

    tipos_pag = [t for t in (paginas[0]["tipos"] if paginas else ["WebPage"]) if t != "FAQPage"] or ["WebPage"]
    pagina = {"@type": tipos_pag[0] if len(tipos_pag) == 1 else tipos_pag, "@id": pag_id, "url": url}
    for s in paginas:
        for k, v in s["datos"].items():
            if not k.startswith("@") and k not in pagina and k != "mainEntity":
                pagina[k] = copy.deepcopy(v)
    titulo = p.soup.title.get_text(strip=True) if p.soup.title else ""
    pagina.setdefault("name", titulo or f"[PENDIENTE: {explicar('name', reglas)}]")
    pagina["isPartOf"] = {"@id": web_id}
    if not urlparse(url).path.strip("/"):
        pagina.setdefault("about", {"@id": org_id})
    if lang:
        pagina.setdefault("inLanguage", lang)
    ogimg = p.soup.find("meta", property="og:image")
    if ogimg and ogimg.get("content") and "primaryImageOfPage" not in pagina:
        pagina["primaryImageOfPage"] = {"@type": "ImageObject", "url": urljoin(url, ogimg["content"])}
    if migas:
        pagina["breadcrumb"] = {"@id": bc_id}
    grafo.append(pagina)

    if migas:
        bc = copy.deepcopy(migas[0]["datos"])
        bc.pop("@context", None)
        bc["@id"] = bc_id
        for it in lista(bc.get("itemListElement", [])):
            if isinstance(it, dict):
                item = it.get("item")
                if isinstance(item, str):
                    it["item"] = urljoin(url, item)
                elif isinstance(item, dict) and isinstance(item.get("@id"), str):
                    it["item"] = urljoin(url, item["@id"])
        grafo.append(bc)

    # Resto de nodos raíz (productos, artículos, servicios, eventos…)
    usados = {id(n["datos"]) for n in empresas + sitios + paginas + migas}
    contador = {}
    for n in raices:
        if id(n["datos"]) in usados or "FAQPage" in n["tipos"]:
            continue
        if es_empresa(n["tipos"], reglas, vocab):
            continue
        nodo = copy.deepcopy(n["datos"])
        nodo.pop("@context", None)
        t = n["tipos"][0]
        if str(nodo.get("@id", "")).startswith("_:"):  # nodo anónimo de RDFa/microdatos
            nodo.pop("@id")
        if "@id" not in nodo:
            contador[t] = contador.get(t, 0) + 1
            nodo["@id"] = f"{url}#{t.lower()}" + (f"-{contador[t]}" if contador[t] > 1 else "")
        if t in ARTICULOS:
            nodo.setdefault("publisher", {"@id": org_id})
            nodo.setdefault("isPartOf", {"@id": pag_id})
            nodo.setdefault("mainEntityOfPage", {"@id": pag_id})
        if t == "Service":
            nodo.setdefault("provider", {"@id": org_id})
        grafo.append(nodo)

    # FAQ: se construye con las preguntas visibles, palabra por palabra.
    if faqs:
        grafo.append({"@type": "FAQPage", "@id": f"{url}#faq", "isPartOf": {"@id": pag_id},
                      "mainEntity": [{"@type": "Question", "name": f["pregunta"],
                                      "acceptedAnswer": {"@type": "Answer", "text": f["respuesta"]}} for f in faqs]})

    # Unificar @id y reemplazar copias anidadas de la empresa por una referencia
    grafo = _cambiar_ids(grafo, mapa)

    def a_ref(obj, profundidad=0):
        if isinstance(obj, list):
            return [a_ref(x, profundidad) for x in obj]
        if isinstance(obj, dict):
            if profundidad > 0 and es_empresa(tipos_de(obj), reglas, vocab) and (
                    obj.get("@id") == org_id or normalizar(str(obj.get("name", ""))) == normalizar(str(org.get("name", "")))):
                return {"@id": org_id}
            return {k: a_ref(v, profundidad + 1) if not k.startswith("@") else v for k, v in obj.items()}
        return obj

    grafo = [grafo[0]] + [a_ref(x) for x in grafo[1:]]
    grafo[0] = {k: (a_ref(v, 1) if not k.startswith("@") else v) for k, v in grafo[0].items()}
    grafo = ordenar_grafo(grafo, reglas, vocab)

    cambios = []
    grafo = [_sanear(n, p, reglas, vocab, cambios) for n in grafo]
    pendientes = []
    _rellenar(grafo, reglas, vocab, pendientes, hay_euro)
    completa = {"@context": "https://schema.org", "@graph": grafo}

    # Si la web ya tiene un plugin SEO, pegar el grafo completo duplicaría su marcado:
    # se da aparte solo lo que el plugin no genera y la lista de ajustes que hacer en el plugin.
    plugin = next((b["origen"] for b in ext["bloques"] if b["origen"] in PLUGINS_SEO), None)
    complemento, ajustes = None, []
    if plugin:
        ids_plugin = {n["datos"].get("@id") for n in nodos if n["bloque"]["origen"] == plugin and n["datos"].get("@id")}
        ids_plugin |= {org_id, web_id, pag_id}
        nodos_c = [n for n in grafo if n.get("@id") not in ids_plugin and not es_empresa(tipos_de(n), reglas, vocab)]
        if nodos_c:
            complemento = {"@context": "https://schema.org", "@graph": nodos_c}
        org_plugin = next((e for e in empresas if e["bloque"]["origen"] == plugin), None)
        donde_plugin = {"Yoast": "Yoast SEO → Ajustes → Representación del sitio (y Yoast Local SEO para negocios con local)",
                        "Rank Math": "Rank Math → Títulos y meta → Local SEO",
                        "All in One SEO": "All in One SEO → Apariencia en buscadores → Grafo de conocimiento",
                        "SEOPress": "SEOPress → Títulos y metas → Grafo de conocimiento"}[plugin]
        if org_plugin:
            faltan = [k for k, v in grafo[0].items() if not k.startswith("@") and not pendiente(v)
                      and vacio(org_plugin["datos"].get(k)) and k not in ("aggregateRating", "review")]
            if faltan:
                ajustes.append(f"Completar en {donde_plugin}: " + "; ".join(f"{explicar(k, reglas)} ({k})" for k in faltan) + ".")
            if tipo not in org_plugin["tipos"]:
                ajustes.append(f"{plugin} marca la empresa como {org_plugin['tipos'][0]}; lo adecuado es {tipo}. Cambiarlo en {donde_plugin}.")
        else:
            ajustes.append(f"{plugin} no publica los datos de la empresa: rellenarlos en {donde_plugin}.")
        for e in empresas:
            if e["bloque"]["origen"] != plugin:
                ajustes.append(f"Quitar el bloque {e['tipos'][0]} que viene de «{e['bloque']['origen']}»: duplica la empresa del plugin. "
                               "Sus datos válidos ya están en la propuesta para pasarlos al plugin.")
        for n in raices:
            if n["bloque"]["origen"] != plugin and set(n["tipos"]) & (PAGINAS | {"WebSite", "FAQPage"}):
                ajustes.append(f"Quitar el bloque {n['tipos'][0]} que viene de «{n['bloque']['origen']}»"
                               + (": el complemento trae el FAQPage nuevo." if "FAQPage" in n["tipos"] else ": el plugin ya lo genera."))
        if complemento:
            ajustes.append("Pegar el complemento (propuesta-…-complemento.json) en la página, por ejemplo con un widget HTML de "
                           "Elementor o un plugin de código en la cabecera. Enlaza con los @id del plugin.")
    return {"completa": completa, "complemento": complemento, "ajustes": list(dict.fromkeys(ajustes)),
            "plugin": plugin, "pendientes": pendientes, "cambios": cambios}


def comprobar_propuesta(p: Pagina, propuesta: dict, reglas: dict, vocab) -> list[str]:
    """Pasa la propuesta por las mismas comprobaciones, como si ya estuviera publicada en la página.
    Devuelve los errores que no son datos pendientes."""
    import json
    from .comun import ComprobadorEnlaces, preparar
    from .extraccion import extraer
    from bs4 import BeautifulSoup
    s = BeautifulSoup(p.html, "lxml")
    for t in s.find_all("script", attrs={"type": re.compile(r"ld\+json", re.I)}):
        t.decompose()
    for t in s.find_all(True):
        for a in ("itemscope", "itemtype", "itemprop", "typeof", "property", "vocab"):
            if a in t.attrs and not (t.name == "meta" and a == "property"):
                del t.attrs[a]
    nuevo = s.new_tag("script", type="application/ld+json")
    nuevo.string = json.dumps(propuesta, ensure_ascii=False)
    (s.head or s).append(nuevo)
    q = preparar(Pagina(url=p.url, html=str(s)))
    ext = extraer(q)
    hs = q.hallazgos + evaluar(q, ext, reglas, vocab, ComprobadorEnlaces(activo=False))
    return [h.mensaje for h in hs if h.nivel == "Error" and "[PENDIENTE" not in h.mensaje
            and h.tipo != "Página"]


def _precio(v: str):
    s = re.sub(r"[^\d.,]", "", v)
    if not s:
        return None
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    elif re.search(r"\.\d{3}$", s):
        s = s.replace(".", "")
    try:
        return f"{float(s):.2f}".rstrip("0").rstrip(".") if float(s) % 1 == 0 else f"{float(s):.2f}"
    except ValueError:
        return None


def _sanear(obj, p, reglas, vocab, cambios, prop=None):
    """Corrige en la propuesta lo que se puede corregir sin inventar: formatos, URLs relativas,
    propiedades inexistentes y datos marcados que no se ven en la página."""
    if isinstance(obj, list):
        return [x for x in (_sanear(x, p, reglas, vocab, cambios, prop) for x in obj) if x is not None]
    if not isinstance(obj, dict):
        return obj
    tipos = tipos_de(obj)
    out = {}
    for k, v in obj.items():
        if k.startswith("@"):
            out[k] = v
            continue
        if vocab and vocab.ok and k not in vocab.props:
            cambios.append(f"Quitada la propiedad «{k}», que no existe en schema.org.")
            continue
        if k in reglas.get("propiedades_fecha", []) and isinstance(v, str) and not FECHA_RE.match(v.strip()):
            m = re.match(r"^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})$", v.strip())
            if m:
                nuevo = f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
                cambios.append(f"Fecha «{k}» pasada de «{v}» a «{nuevo}» (formato ISO 8601).")
                v = nuevo
            else:
                v = f"[PENDIENTE: {explicar(k, reglas)} en formato AAAA-MM-DD]"
        if k == "price" and isinstance(v, str) and not re.match(r"^\d+(\.\d+)?$", v.strip()):
            nuevo = _precio(v)
            if nuevo:
                cambios.append(f"Precio «{v}» escrito como número: «{nuevo}».")
                if "€" in v and vacio(obj.get("priceCurrency")):
                    out["priceCurrency"] = "EUR"
                v = nuevo
        if k == "price" and isinstance(v, str) and re.match(r"^\d+(\.\d+)?$", v.strip()):
            val = round(float(v), 2)
            if val != 0 and val not in numeros_visibles(p.texto):
                cambios.append(f"El precio {v} no se ve en la página: queda como [PENDIENTE].")
                v = "[PENDIENTE: el precio que se muestra en la página]"
        if k == "telephone":
            v = [_tel(x) for x in v] if isinstance(v, list) else _tel(v)
        if k == "sameAs":
            v = [x for x in lista(v) if isinstance(x, str) and any(d in x for d in reglas.get("perfiles_validos", []))]
            if vacio(v):
                continue
        if k in reglas.get("propiedades_url", []) + reglas.get("propiedades_imagen", []):
            v = _absolutas(v, p.url)
        if k in ("aggregateRating", "review"):
            notas = [str(x.get("ratingValue") or (x.get("reviewRating") or {}).get("ratingValue", "")) for x in lista(v) if isinstance(x, dict)]
            if notas and not any(n and (n in p.texto or n.replace(".", ",") in p.texto) for n in notas):
                cambios.append(f"Quitado «{k}»: la valoración no se ve en la página.")
                continue
        out[k] = _sanear(v, p, reglas, vocab, cambios, k)
    return out


def _tel(x):
    if not isinstance(x, str):
        return x
    d = solo_digitos(x)
    if d.startswith("34") and len(d) == 11:
        d = d[2:]
    return f"+34 {d[:3]} {d[3:6]} {d[6:]}" if len(d) == 9 and not x.strip().startswith("+") or (len(d) == 9 and x.strip().startswith("+34")) else x


def _absolutas(v, base):
    if isinstance(v, str) and not v.startswith(("http", "[PENDIENTE")) and (v.startswith("/") or "." in v.split("/")[0]):
        return urljoin(base, v)
    if isinstance(v, list):
        return [_absolutas(x, base) for x in v]
    return v
