"""Datos de SE Ranking (opcional, --seranking): búsquedas por las que posiciona cada página y preguntas sobre su tema.

Sirve para el cruce de FAQ aunque el cliente no comparta su Search Console: cada búsqueda llega con su volumen
mensual y la posición de la página. Usa la clave de API de SE Ranking de cada persona: variable
SERANKING_API_KEY o la guardada con la ventana (Administrador de credenciales de Windows). Nunca va en archivos.

Gasta créditos de SE Ranking (según su documentación): unos 100 por página para las búsquedas y 10 por cada
pregunta devuelta. Los límites están en reglas.yaml (apartado seranking).
"""
from __future__ import annotations

import os

import requests

from .comun import UA

BASE = "https://api.seranking.com"
SERVICIO_CLAVE = "iconestudio-schema-faq"
USUARIO_CLAVE = "seranking-api-key"


class ErrorSERanking(Exception):
    pass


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
    return os.environ.get("SERANKING_API_KEY") or clave_guardada()


# ---------- llamadas ----------
def _get(ruta: str, params: dict) -> object:
    clave = obtener_clave()
    if not clave:
        raise ErrorSERanking("falta la clave de API de SE Ranking (ponla en la ventana o en SERANKING_API_KEY).")
    try:
        r = requests.get(BASE + ruta, params=params, timeout=60,
                         headers={"Authorization": f"Token {clave}", "User-Agent": UA, "Accept": "application/json"})
    except requests.RequestException:
        raise ErrorSERanking("no hay conexión con SE Ranking.")
    if r.status_code in (401, 403):
        raise ErrorSERanking("la clave de API de SE Ranking no es válida o no tiene acceso a la Data API.")
    if r.status_code == 402:
        raise ErrorSERanking("no quedan créditos en la cuenta de SE Ranking.")
    if r.status_code == 429:
        raise ErrorSERanking("SE Ranking ha limitado las peticiones; prueba más tarde.")
    if r.status_code == 404:
        return []  # sin datos para esa URL
    if r.status_code >= 400:
        try:
            detalle = r.json().get("message") or r.text[:200]
        except Exception:
            detalle = r.text[:200]
        raise ErrorSERanking(f"SE Ranking respondió con un error ({r.status_code}): {detalle}")
    try:
        return r.json()
    except ValueError:
        raise ErrorSERanking("SE Ranking devolvió una respuesta que no se entiende.")


def _lista(datos) -> list:
    """La respuesta puede ser una lista o venir dentro de una clave (data, keywords, items…)."""
    if isinstance(datos, list):
        return datos
    if isinstance(datos, dict):
        for k in ("data", "keywords", "items", "results", "questions"):
            if isinstance(datos.get(k), list):
                return datos[k]
    return []


def _num(v) -> int:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def busquedas_de_url(url: str, conf: dict) -> list[dict]:
    """Búsquedas orgánicas por las que posiciona la URL, ordenadas por volumen."""
    datos = _get("/v1/domain/keywords", {"source": conf.get("base", "es"), "url": url, "type": "organic",
                                         "order_field": "volume", "order_type": "desc",
                                         "limit": conf.get("busquedas", 100)})
    out = []
    for x in _lista(datos):
        if isinstance(x, dict) and x.get("keyword"):
            out.append({"busqueda": str(x["keyword"]), "volumen": _num(x.get("volume")),
                        "posicion": _num(x.get("position")) or None, "trafico": _num(x.get("traffic")),
                        "url": x.get("url") or url})
    return out


def preguntas(semilla: str, conf: dict) -> list[dict]:
    """Preguntas que busca la gente sobre una palabra clave, con su volumen."""
    datos = _get("/v1/keywords/questions", {"source": conf.get("base", "es"), "keyword": semilla,
                                            "limit": conf.get("preguntas", 10), "sort": "volume", "sort_order": "desc"})
    return [{"busqueda": str(x["keyword"]), "volumen": _num(x.get("volume"))}
            for x in _lista(datos) if isinstance(x, dict) and x.get("keyword")]


def datos_de_pagina(url: str, conf: dict) -> dict:
    """{"busquedas", "preguntas", "semilla", "creditos"}: lo que se usa en el informe y en el cruce de FAQ."""
    bus = busquedas_de_url(url, conf)
    creditos = 100
    semilla = (conf.get("semilla") or "").strip() or (max(bus, key=lambda b: (b["trafico"], b["volumen"]))["busqueda"] if bus else "")
    pre = []
    if semilla and conf.get("preguntas", 10):
        pre = preguntas(semilla, conf)
        creditos += 10 * len(pre)
    return {"busquedas": bus, "preguntas": pre, "semilla": semilla, "creditos": creditos}


def filas_para_faq(url: str, d: dict) -> list[dict]:
    """Mismo formato que las filas de Search Console, para el cruce de FAQ."""
    filas = [{"url": url, "busqueda": b["busqueda"], "impresiones": b["volumen"], "volumen": b["volumen"],
              "posicion": b["posicion"], "fuente": "SE Ranking"} for b in d["busquedas"]]
    vistas = {f["busqueda"].lower() for f in filas}
    filas += [{"url": url, "busqueda": q["busqueda"], "impresiones": q["volumen"], "volumen": q["volumen"],
               "posicion": None, "fuente": "SE Ranking (preguntas)"} for q in d["preguntas"]
              if q["busqueda"].lower() not in vistas]
    return filas
