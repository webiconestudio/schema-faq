"""Vocabulario oficial de schema.org: tipos, herencia y propiedades válidas.

Se descarga una vez (unos 4 MB) y se guarda en cache/. Si no hay conexión ni copia,
el nivel general se salta y el informe lo dice.
"""
from __future__ import annotations

import json
from pathlib import Path

import requests

from .comun import RAIZ, UA

URL_VOCAB = "https://schema.org/version/latest/schemaorg-current-https.jsonld"
TIPOS_DATO = {"Text", "URL", "Number", "Integer", "Float", "Boolean", "Date", "DateTime", "Time",
              "DataType", "CssSelectorType", "XPathType", "PronounceableText"}
NUMERICOS = {"Number", "Integer", "Float"}


def _id(x):
    return x["@id"].replace("schema:", "") if isinstance(x, dict) else str(x).replace("schema:", "")


def _lista(v):
    return v if isinstance(v, list) else ([v] if v is not None else [])


class Vocabulario:
    def __init__(self, ruta_cache: Path | None = None, descargar: bool = True):
        self.ok = False
        self.padres: dict[str, set] = {}
        self.props: dict[str, dict] = {}
        ruta = ruta_cache or RAIZ / "cache" / "schemaorg-current-https.jsonld"
        if not ruta.exists() and descargar:
            try:
                r = requests.get(URL_VOCAB, headers={"User-Agent": UA}, timeout=60)
                r.raise_for_status()
                ruta.parent.mkdir(parents=True, exist_ok=True)
                ruta.write_bytes(r.content)
            except requests.RequestException:
                return
        if not ruta.exists():
            return
        grafo = json.loads(ruta.read_text(encoding="utf-8"))["@graph"]
        for n in grafo:
            tipos = {_id(t) for t in _lista(n.get("@type"))}
            nombre = _id(n["@id"])
            if "rdfs:Class" in tipos or tipos & TIPOS_DATO:
                self.padres[nombre] = {_id(p) for p in _lista(n.get("rdfs:subClassOf"))}
            if "rdf:Property" in tipos:
                self.props[nombre] = {
                    "dominio": {_id(d) for d in _lista(n.get("schema:domainIncludes"))},
                    "rango": {_id(r) for r in _lista(n.get("schema:rangeIncludes"))},
                    "sustituida": [_id(s) for s in _lista(n.get("schema:supersededBy"))],
                }
        for t in TIPOS_DATO:
            self.padres.setdefault(t, set())
        self.ok = True
        self._anc = {}

    def existe_tipo(self, t: str) -> bool:
        return t in self.padres

    def ancestros(self, t: str) -> set:
        if t in self._anc:
            return self._anc[t]
        vistos, cola = {t}, [t]
        while cola:
            for p in self.padres.get(cola.pop(), ()):
                if p not in vistos:
                    vistos.add(p)
                    cola.append(p)
        self._anc[t] = vistos
        return vistos

    def es_subtipo(self, t: str, de: str) -> bool:
        return de in self.ancestros(t)

    def propiedad_aplica(self, prop: str, tipos: list[str]) -> bool:
        info = self.props.get(prop)
        if not info:
            return False
        anc = set().union(*(self.ancestros(t) for t in tipos)) if tipos else set()
        return bool(info["dominio"] & anc)

    def rango(self, prop: str) -> set:
        return self.props.get(prop, {}).get("rango", set())
