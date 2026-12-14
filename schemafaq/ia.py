"""Propuestas de FAQ con IA (opcional, --ia): preguntas nuevas desde Search Console y respuestas reescritas.

Usa la clave de API de Anthropic de cada persona: variable ANTHROPIC_API_KEY, la guardada con la ventana
(Administrador de credenciales de Windows) o una sesión de `ant auth login`. La clave nunca va en el código,
en el .exe ni en git.

La IA solo ve el texto de la página y los datos del cuestionario. Cualquier cifra de su respuesta que no esté
ahí se cambia por [PENDIENTE: …] antes de enseñarla: el script no inventa datos.
"""
from __future__ import annotations

import json
import os
import re

from pydantic import BaseModel

from .comun import Pagina, solo_digitos

SERVICIO_CLAVE = "iconestudio-schema-faq"
USUARIO_CLAVE = "anthropic-api-key"


# ---------- clave ----------
def clave_guardada() -> str | None:
    try:
        import keyring
        return keyring.get_password(SERVICIO_CLAVE, USUARIO_CLAVE) or None
    except Exception:
        return None


def guardar_clave(clave: str | None) -> None:
    import keyring
    if clave:
        keyring.set_password(SERVICIO_CLAVE, USUARIO_CLAVE, clave.strip())
    else:
        try:
            keyring.delete_password(SERVICIO_CLAVE, USUARIO_CLAVE)
        except Exception:
            pass


def obtener_clave() -> str | None:
    return os.environ.get("ANTHROPIC_API_KEY") or clave_guardada()


def cliente():
    import anthropic
    clave = obtener_clave()
    # Sin clave, el SDK prueba también la sesión de `ant auth login`.
    return anthropic.Anthropic(api_key=clave) if clave else anthropic.Anthropic()


def comprobar_clave(clave: str) -> str | None:
    """Devuelve None si la clave funciona, o el motivo en llano si no."""
    import anthropic
    try:
        anthropic.Anthropic(api_key=clave.strip()).models.list(limit=1)
        return None
    except anthropic.AuthenticationError:
        return "La clave no es válida."
    except anthropic.PermissionDeniedError:
        return "La clave no tiene permiso para usar la API."
    except anthropic.APIConnectionError:
        return "No hay conexión con Anthropic. Revisa internet."
    except anthropic.APIStatusError as ex:
        return f"Anthropic respondió con un error ({ex.status_code})."


# ---------- salida estructurada ----------
class PreguntaNueva(BaseModel):
    busqueda: str
    pregunta: str
    respuesta: str
    pendientes: list[str]


class Reescritura(BaseModel):
    pregunta: str
    respuesta_nueva: str
    que_cambia: str
    pendientes: list[str]


class PropuestaIA(BaseModel):
    preguntas_nuevas: list[PreguntaNueva]
    reescrituras: list[Reescritura]


INSTRUCCIONES = """Eres redactor SEO de una agencia. Escribes preguntas frecuentes (FAQ) para la web de un cliente.

Recibirás el texto visible de una página, los datos confirmados del negocio, las FAQ que tiene la página con los
problemas que se les han detectado y las búsquedas reales de Search Console que la página no responde.

Tareas:
1. Por cada búsqueda sin responder, una pregunta frecuente nueva: la pregunta como la haría un cliente y su respuesta.
2. Por cada FAQ con problemas, una respuesta nueva que los corrija. Conserva lo que la respuesta original dice bien.

Reglas de cada respuesta:
- Entre 40 y 80 palabras, en el mismo idioma y tono que la página. Texto plano, sin HTML ni markdown.
- La primera frase se entiende sola: repite el tema de la pregunta y da la respuesta directa.
- Si preguntan por precio, plazo o zona, da la cifra, el plazo o los lugares concretos.
- Usa SOLO datos que estén en el texto de la página o en los datos del negocio. No inventes precios, plazos,
  teléfonos, direcciones, horarios, años, garantías, certificaciones ni nombres.
- Si un dato necesario no está, escribe en su lugar [PENDIENTE: qué dato falta] y añade ese dato a «pendientes».
- No prometas nada que la página no prometa.
En «que_cambia» explica en una frase qué has corregido. En «busqueda» copia la búsqueda tal cual.
Si no hay búsquedas o no hay FAQ con problemas, devuelve esa lista vacía."""


def _entrada(p: Pagina, faqs: list, hallazgos: list, datos: dict) -> tuple[list, list]:
    problemas = []
    for f in faqs:
        motivos = [h.mensaje.split("»: ", 1)[-1] for h in hallazgos
                   if h.modulo == "faq" and h.tipo == "Respuesta" and h.mensaje.startswith(f"«{f['pregunta']}»")]
        if motivos:
            problemas.append({"pregunta": f["pregunta"], "respuesta": f["respuesta"], "problemas": motivos})
    busquedas = [m.group(1) for h in hallazgos if h.modulo == "faq" and h.tipo == "Búsquedas"
                 for m in [re.match(r"La gente busca «(.+?)»", h.mensaje)] if m]
    return problemas, busquedas


def necesita(p: Pagina, faqs: list, hallazgos: list) -> bool:
    problemas, busquedas = _entrada(p, faqs, hallazgos, {})
    return bool(problemas or busquedas)


# ---------- no inventar ----------
NUM = re.compile(r"\+?\d[\d.,:\s]*\d|\d")


def _sin_inventar(texto: str, fuente: str, pendientes: list) -> str:
    """Cambia por [PENDIENTE] cada cifra que no esté en la página ni en los datos del negocio."""
    enteras = {solo_digitos(m.group()) for m in NUM.finditer(fuente)}
    trozos = set(re.findall(r"\d+", fuente))

    def cambiar(m):
        tok = m.group()
        partes = re.findall(r"\d+", tok)
        if tok.lstrip().startswith("+34"):
            partes = partes[1:]
        if solo_digitos(tok) in enteras or all(x in trozos for x in partes):
            return tok
        limpio = tok.strip()
        pendientes.append(f"confirmar «{limpio}»: no aparece en la página")
        return tok[: len(tok) - len(tok.lstrip())] + f"[PENDIENTE: confirmar {limpio}]" + tok[len(tok.rstrip()):]

    return NUM.sub(cambiar, texto)


# ---------- llamada ----------
def proponer(p: Pagina, faqs: list, hallazgos: list, datos: dict, reglas: dict) -> dict | None:
    """Devuelve {"preguntas_nuevas", "reescrituras", "uso"} o None si la página no lo necesita."""
    problemas, busquedas = _entrada(p, faqs, hallazgos, datos)
    if not problemas and not busquedas:
        return None
    conf = reglas.get("ia", {})
    datos_txt = {k: v["valor"] for k, v in datos.items()}
    mensaje = (f"URL: {p.url}\n\nTEXTO DE LA PÁGINA:\n{p.texto}\n\n"
               f"DATOS DEL NEGOCIO:\n{json.dumps(datos_txt, ensure_ascii=False, indent=1)}\n\n"
               f"FAQ CON PROBLEMAS:\n{json.dumps(problemas, ensure_ascii=False, indent=1)}\n\n"
               f"BÚSQUEDAS SIN RESPONDER:\n{json.dumps(busquedas, ensure_ascii=False, indent=1)}")
    r = cliente().beta.messages.parse(
        model=conf.get("modelo", "claude-opus-5-5"),
        max_tokens=16000,
        output_config={"effort": conf.get("esfuerzo", "medium")},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        cache_control={"type": "ephemeral"},
        system=INSTRUCCIONES,
        messages=[{"role": "user", "content": mensaje}],
        output_format=PropuestaIA,
    )
    if r.stop_reason == "refusal" or r.parsed_output is None:
        raise RuntimeError("La IA no ha devuelto propuesta para esta página.")
    fuente = p.texto + " " + json.dumps(datos_txt, ensure_ascii=False)
    out = r.parsed_output.model_dump()
    for x in out["preguntas_nuevas"]:
        x["respuesta"] = _sin_inventar(x["respuesta"], fuente, x["pendientes"])
    for x in out["reescrituras"]:
        x["respuesta_nueva"] = _sin_inventar(x["respuesta_nueva"], fuente, x["pendientes"])
        orig = next((f["respuesta"] for f in faqs if f["pregunta"] == x["pregunta"]), "")
        x["respuesta_original"] = orig
    u = r.usage
    entrada = (u.input_tokens or 0) + (getattr(u, "cache_read_input_tokens", 0) or 0) + (getattr(u, "cache_creation_input_tokens", 0) or 0)
    out["uso"] = {"entrada": entrada, "salida": u.output_tokens or 0, "modelo": r.model,
                  "coste": round(entrada / 1e6 * conf.get("precio_entrada", 4) + (u.output_tokens or 0) / 1e6 * conf.get("precio_salida", 20), 4)}
    return out
