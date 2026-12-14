"""Piezas compartidas: hallazgos, carga de reglas, descarga y texto visible."""
from __future__ import annotations

import json
import re
import shutil
import sys
import unicodedata
from dataclasses import dataclass, field, asdict
from pathlib import Path
from urllib.parse import urlparse

import requests
import yaml
from bs4 import BeautifulSoup

RAIZ = Path(__file__).resolve().parent.parent
if getattr(sys, "frozen", False):
    # Ejecutable de PyInstaller: los datos (reglas, informes, clientes, cache) van junto al .exe.
    # La primera vez se sacan del paquete las reglas y el vocabulario, para que se puedan editar.
    _PAQUETE = Path(getattr(sys, "_MEIPASS", RAIZ))
    RAIZ = Path(sys.executable).resolve().parent
    for _rel in ("reglas.yaml", "cache/schemaorg-current-https.jsonld"):
        if (_PAQUETE / _rel).exists() and not (RAIZ / _rel).exists():
            (RAIZ / _rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(_PAQUETE / _rel, RAIZ / _rel)
UA = "schema-faq-evaluador/1.0 (solo lectura)"
NIVELES = ("Error", "Aviso", "Sugerencia")


@dataclass
class Hallazgo:
    url: str
    modulo: str          # schema | faq
    nivel: str           # Error | Aviso | Sugerencia
    tipo: str            # tipo de schema o comprobación (Organization, FAQ, Enlaces…)
    mensaje: str         # qué pasa
    porque: str = ""     # por qué importa
    arreglo: str = ""    # cómo arreglarlo
    bloqueante: bool = False

    def dict(self):
        return asdict(self)


@dataclass
class Pagina:
    url: str
    html: str
    estado: int = 200
    soup: BeautifulSoup | None = None
    texto: str = ""          # texto visible
    texto_norm: str = ""     # texto visible normalizado (minúsculas, sin tildes, espacios simples)
    hallazgos: list = field(default_factory=list)
    extra: dict = field(default_factory=dict)

    @property
    def base(self):
        p = urlparse(self.url)
        return f"{p.scheme}://{p.netloc}" if p.scheme.startswith("http") else ""


def cargar_reglas(ruta: str | Path | None = None) -> dict:
    ruta = Path(ruta) if ruta else RAIZ / "reglas.yaml"
    with open(ruta, encoding="utf-8") as f:
        return yaml.safe_load(f)


def normalizar(t: str) -> str:
    t = unicodedata.normalize("NFKD", t or "")
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", t).strip().lower()


def solo_digitos(t: str) -> str:
    return re.sub(r"\D", "", str(t or ""))


def texto_visible(soup: BeautifulSoup) -> str:
    s = BeautifulSoup(str(soup), "lxml")
    for t in s(["script", "style", "noscript", "template", "svg", "iframe", "head"]):
        t.decompose()
    return re.sub(r"\s+", " ", s.get_text(" ")).strip()


def descargar(url: str, renderizar: bool = False, timeout: int = 20) -> Pagina:
    """Descarga una URL (o lee un archivo .html local). Nunca envía nada a la web: solo GET."""
    if not re.match(r"^https?://", url):
        ruta = Path(url)
        html = ruta.read_text(encoding="utf-8")
        # Un archivo local puede indicar su URL real con <link rel="canonical">.
        m = re.search(r'<link[^>]+rel=["\']canonical["\'][^>]+href=["\']([^"\']+)', html)
        return preparar(Pagina(url=m.group(1) if m else ruta.resolve().as_uri(), html=html))
    if renderizar:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            raise SystemExit("--renderizar necesita Playwright: pip install playwright && playwright install chromium")
        with sync_playwright() as p:
            nav = p.chromium.launch()
            pag = nav.new_page(user_agent=UA)
            r = pag.goto(url, wait_until="networkidle", timeout=timeout * 1000)
            html = pag.content()
            final = pag.url
            nav.close()
        return preparar(Pagina(url=final, html=html, estado=r.status if r else 0))
    r = requests.get(url, headers={"User-Agent": UA, "Accept-Language": "es-ES,es;q=0.9"}, timeout=timeout)
    r.encoding = r.encoding if r.encoding and r.encoding.lower() != "iso-8859-1" else r.apparent_encoding
    return preparar(Pagina(url=r.url, html=r.text, estado=r.status_code))


def preparar(p: Pagina) -> Pagina:
    p.soup = BeautifulSoup(p.html, "lxml")
    p.texto = texto_visible(p.soup)
    p.texto_norm = normalizar(p.texto)
    return p


def urls_de_sitemap(url: str, maximo: int = 50) -> list[str]:
    """Lee un sitemap (o sitemap_index de Yoast) y devuelve las URLs de páginas."""
    vistos, salida, cola = set(), [], [url]
    while cola and len(salida) < maximo:
        u = cola.pop(0)
        if u in vistos:
            continue
        vistos.add(u)
        r = requests.get(u, headers={"User-Agent": UA}, timeout=20)
        s = BeautifulSoup(r.content, "xml")
        if s.find("sitemapindex"):
            cola += [l.get_text(strip=True) for l in s.select("sitemap > loc")]
        else:
            salida += [l.get_text(strip=True) for l in s.select("url > loc")]
    return salida[:maximo]


def leer_entradas(entradas: list[str], maximo: int) -> list[str]:
    urls = []
    for e in entradas:
        if re.search(r"sitemap[^/]*\.xml", e):
            urls += urls_de_sitemap(e, maximo)
        elif not e.startswith("http") and Path(e).suffix.lower() in (".txt", ".lst"):
            urls += [l.strip() for l in Path(e).read_text(encoding="utf-8").splitlines()
                     if l.strip() and not l.startswith("#")]
        else:
            urls.append(e)
    return list(dict.fromkeys(urls))[:maximo]


class ComprobadorEnlaces:
    """Comprueba que URLs e imágenes respondan 200. Guarda resultados para no repetir."""

    def __init__(self, activo=True, limite=60):
        self.activo, self.limite, self.cache, self.usadas = activo, limite, {}, 0

    def estado(self, url: str):
        if not self.activo or not url.startswith("http"):
            return None
        if url in self.cache:
            return self.cache[url]
        if self.usadas >= self.limite:
            return None
        self.usadas += 1
        try:
            r = requests.head(url, headers={"User-Agent": UA}, timeout=10, allow_redirects=True)
            if r.status_code in (403, 405, 501) or r.status_code >= 500:
                r = requests.get(url, headers={"User-Agent": UA}, timeout=10, stream=True, allow_redirects=True)
                r.close()
            self.cache[url] = r.status_code
        except requests.RequestException:
            self.cache[url] = 0
        return self.cache[url]

    def dimensiones(self, url: str):
        if not self.activo:
            return None
        try:
            r = requests.get(url, headers={"User-Agent": UA, "Range": "bytes=0-131071"}, timeout=10, stream=True)
            datos = r.raw.read(131072, decode_content=True)
            r.close()
            return medir_imagen(datos)
        except (requests.RequestException, OSError):
            return None


def medir_imagen(datos: bytes):
    """Ancho y alto de una imagen PNG, GIF, JPEG o WebP leyendo solo la cabecera. None si no se sabe."""
    import struct
    if datos[:8] == b"\x89PNG\r\n\x1a\n" and len(datos) >= 24:
        return struct.unpack(">II", datos[16:24])
    if datos[:6] in (b"GIF87a", b"GIF89a") and len(datos) >= 10:
        return struct.unpack("<HH", datos[6:10])
    if datos[:4] == b"RIFF" and datos[8:12] == b"WEBP" and len(datos) >= 30:
        tipo = datos[12:16]
        if tipo == b"VP8X":
            return (int.from_bytes(datos[24:27], "little") + 1, int.from_bytes(datos[27:30], "little") + 1)
        if tipo == b"VP8 ":
            w, h = struct.unpack("<HH", datos[26:30])
            return (w & 0x3FFF, h & 0x3FFF)
        if tipo == b"VP8L":
            b = int.from_bytes(datos[21:25], "little")
            return ((b & 0x3FFF) + 1, ((b >> 14) & 0x3FFF) + 1)
    if datos[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(datos):
            if datos[i] != 0xFF:
                i += 1
                continue
            marca = datos[i + 1]
            if marca in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                h, w = struct.unpack(">HH", datos[i + 5:i + 9])
                return (w, h)
            i += 2 + struct.unpack(">H", datos[i + 2:i + 4])[0]
    return None


def guardar_json(ruta: Path, datos):
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
