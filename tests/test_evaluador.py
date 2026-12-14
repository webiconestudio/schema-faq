"""Tests con las páginas ficticias de ejemplos/. No usan la red salvo para descargar el vocabulario
de schema.org la primera vez (queda en cache/)."""
import csv
import json
import struct
from pathlib import Path

import pytest

import evaluar
from schemafaq.comun import cargar_reglas, medir_imagen
from schemafaq.faq import url_csv_sheet

EJ = Path(__file__).resolve().parent.parent / "ejemplos"


@pytest.fixture(autouse=True)
def clientes_temporales(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHEMAFAQ_CLIENTES", str(tmp_path / "clientes"))


def ejecutar(tmp_path, *args, nombre="salida"):
    salida = tmp_path / nombre
    evaluar.main([*map(str, args), "--sin-enlaces", "--salida", str(salida)])
    return salida


def resumen(salida):
    with open(salida / "resumen.csv", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def mensajes(salida, nivel=None):
    return [r["mensaje"] for r in resumen(salida) if nivel is None or r["nivel"] == nivel]


# ------------------------------------------------------------ reglas

def test_reglas_en_yaml_con_tipos_principales():
    r = cargar_reglas()
    for t in ("Organization", "LocalBusiness", "BreadcrumbList", "Product", "Offer", "Event", "FAQPage", "Service"):
        assert t in r["tipos"]
    assert r["tipos"]["FAQPage"]["google"] == "retirado"


# ------------------------------------------------------------ módulo schema

def test_detecta_errores_de_schema(tmp_path):
    s = ejecutar(tmp_path, EJ / "calderas.html", "--gsc", EJ / "gsc-ejemplo.csv")
    errores = " | ".join(mensajes(s, "Error"))
    assert "no se puede leer" in errores                      # coma final en un bloque
    assert "«telefono» no existe" in errores                   # propiedad inventada
    assert "12/11/2026" in errores                             # fecha no ISO
    assert "relativa" in errores                               # URL relativa en las migas
    assert "distinto nombre" in errores                        # dos empresas con datos distintos
    assert "916 000 111) no aparece" in errores                # teléfono que no se ve
    avisos = " | ".join(mensajes(s, "Aviso"))
    assert "HowTo" in avisos and "FAQPage" in avisos           # tipos retirados
    assert "piezas sueltas" in avisos


def test_propuesta_corregida_y_autocomprobada(tmp_path):
    s = ejecutar(tmp_path, EJ / "calderas.html")
    prop = json.loads((s / "propuesta-servicios-cambio-de-caldera.json").read_text(encoding="utf-8"))
    texto = json.dumps(prop, ensure_ascii=False)
    org = prop["@graph"][0]
    assert org["@type"] == "HVACBusiness"
    assert org["telephone"] == "+34 916 000 222"               # el teléfono visible manda
    assert "telefono" not in org and "aggregateRating" not in org
    assert "12/11/2026" not in texto and "2026-11-12" in texto
    assert "/servicios/" in texto and '"item": "/servicios/"' not in texto
    # El precio 1890 no se ve en la página: queda pendiente y es bloqueante
    assert "[PENDIENTE: el precio" in texto
    assert any(r["bloqueante"] == "sí" for r in resumen(s))
    html = (s / "informe.html").read_text(encoding="utf-8")
    assert "Propuesta comprobada" in html


def test_complemento_para_yoast(tmp_path):
    s = ejecutar(tmp_path, EJ / "calderas.html")
    comp = json.loads((s / "propuesta-servicios-cambio-de-caldera-complemento.json").read_text(encoding="utf-8"))
    tipos = [n["@type"] for n in comp["@graph"]]
    assert "FAQPage" in tipos and "Service" in tipos
    assert not {"Organization", "HVACBusiness", "WebSite", "WebPage"} & set(tipos)
    html = (s / "informe.html").read_text(encoding="utf-8")
    assert "La web usa Yoast" in html and "Quitar el bloque LocalBusiness" in html


def test_sin_plugin_no_hay_complemento(tmp_path):
    s = ejecutar(tmp_path, EJ / "inicio-microdatos.html")
    assert not list(s.glob("*-complemento.json"))
    prop = json.loads((s / "propuesta-inicio.json").read_text(encoding="utf-8"))
    assert prop["@graph"][0]["@type"] == "Restaurant"
    assert not any(str(n.get("@id", "")).startswith("_:") for n in prop["@graph"])


def test_fecha_rdfa_se_lee_del_atributo_datetime(tmp_path):
    s = ejecutar(tmp_path, EJ / "inicio-microdatos.html")
    assert not any("startDate" in m and "ISO" in m for m in mensajes(s, "Error"))


def test_sin_sugerencias_redundantes_entre_empresas(tmp_path):
    s = ejecutar(tmp_path, EJ / "calderas.html")
    # El LocalBusiness manual no tiene logo, pero el Organization de Yoast sí: no se pide dos veces.
    assert not any("LocalBusiness" in m and "(«logo»)" in m for m in mensajes(s))


# ------------------------------------------------------------ módulo FAQ

def test_faq(tmp_path):
    s = ejecutar(tmp_path, EJ / "calderas.html", "--gsc", EJ / "gsc-ejemplo.csv")
    todo = " | ".join(mensajes(s))
    assert "no aparece igual en la página" in todo
    assert "recortada" in todo and "HTML no permitido" in todo
    assert "casi iguales" in todo
    assert "muy corta" in todo
    assert "qué ayudas hay para cambiar la caldera" in todo
    assert "cuánto cuesta cambiar una caldera»" not in todo.split("La gente busca")[-1]  # sí está respondida
    # «La caldera tiene 5 años…» responde sola: no debe avisar
    assert not any("Qué garantía" in m and "primera frase" in m for m in mensajes(s))


def test_solo_faq(tmp_path):
    s = ejecutar(tmp_path, EJ / "calderas.html", "--solo-faq")
    assert {r["modulo"] for r in resumen(s)} == {"faq"}
    assert not list(s.glob("propuesta-*"))


# ------------------------------------------------------------ varias páginas

def test_agrupa_comunes_y_preguntas_repetidas(tmp_path):
    otra = tmp_path / "calderas-2.html"
    otra.write_text((EJ / "calderas.html").read_text(encoding="utf-8").replace(
        "servicios/cambio-de-caldera/", "servicios/reparacion-de-calderas/"), encoding="utf-8")
    s = ejecutar(tmp_path, EJ / "calderas.html", otra)
    html = (s / "informe.html").read_text(encoding="utf-8")
    assert 'id="comunes"' in html and "en 2 páginas" in html
    assert any("se repite en 2 páginas" in m for m in mensajes(s))


def test_comparar_con_informe_anterior(tmp_path):
    a = ejecutar(tmp_path, EJ / "calderas.html", "--gsc", EJ / "gsc-ejemplo.csv", nombre="a")
    b = ejecutar(tmp_path, EJ / "calderas.html", "--comparar", a, nombre="b")
    with open(b / "comparacion.csv", encoding="utf-8-sig") as f:
        filas = list(csv.DictReader(f))
    estados = {r["estado"] for r in filas}
    assert "sigue" in estados and "arreglado" in estados       # sin --gsc desaparecen las búsquedas
    assert all(r["tipo"] == "Búsquedas" for r in filas if r["estado"] == "arreglado")


def test_cuestionario_por_dominio(tmp_path):
    ejecutar(tmp_path, EJ / "lista.txt")
    carpeta = tmp_path / "clientes"
    nombres = sorted(p.name for p in carpeta.glob("*.json"))
    assert nombres == ["cuestionario-calorsur.example.json", "cuestionario-danonna.example.json"]
    datos = json.loads((carpeta / nombres[1]).read_text(encoding="utf-8"))
    assert "calorsur" not in json.dumps(datos)                  # no se mezclan los negocios


# ------------------------------------------------------------ utilidades

def test_medir_imagen():
    png = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + struct.pack(">II", 100, 80) + b"\x08\x06\x00\x00\x00"
    assert medir_imagen(png) == (100, 80)
    gif = b"GIF89a" + struct.pack("<HH", 200, 50)
    assert medir_imagen(gif) == (200, 50)
    jpg = b"\xff\xd8" + b"\xff\xe0\x00\x04ab" + b"\xff\xc0\x00\x11\x08" + struct.pack(">HH", 30, 40) + b"\x03"
    assert medir_imagen(jpg) == (40, 30)
    assert medir_imagen(b"<svg") is None


def test_url_del_sheet():
    u = "https://docs.google.com/spreadsheets/d/ABC123/edit#gid=456"
    assert url_csv_sheet(u) == "https://docs.google.com/spreadsheets/d/ABC123/export?format=csv&gid=456"
    assert url_csv_sheet("https://docs.google.com/spreadsheets/d/ABC123/edit").endswith("sheet=Datos_GSC")
    assert url_csv_sheet("datos.csv") == "datos.csv"


def test_direccion_del_pie_sin_horarios():
    from schemafaq.cuestionario import direccion_de_texto as d
    pie = ("Lun-Vie: 6:30 – 21:00 Sáb: 09:00 – 13:00 Dom: 10:00 – 13:00 Dirección Paseo del Ejemplo, 21 28005 "
           "Arganzuela Cómo llegar Metro: PRÍNCIPE")
    assert d(pie) == "Paseo del Ejemplo, 21, 28005 Arganzuela"
    assert d("Calor Sur · Calle Mayor 10, 28911 Leganés (Madrid) · CIF B12345678") == "Calle Mayor 10, 28911 Leganés (Madrid)"
    assert d("Av. de la Constitución 5, 41001 Sevilla Tel 954000000") == "Av. de la Constitución 5, 41001 Sevilla"
    assert d("Código 28001 sin ninguna calle delante") is None   # mejor pedirla que inventarla


def test_direccion_del_pie_en_la_propuesta(tmp_path):
    html = (EJ / "inicio-microdatos.html").read_text(encoding="utf-8")
    html = html.replace('itemscope itemtype="https://schema.org/LocalBusiness"', "").replace(
        "</body>", "<footer>Horario: Lun-Vie 9:00 – 14:00 Dirección Calle del Horno 3, 28001 Madrid Cómo llegar</footer></body>")
    pagina = tmp_path / "sin-marcado.html"
    pagina.write_text(html, encoding="utf-8")
    s = ejecutar(tmp_path, pagina)
    prop = json.loads(next(s.glob("propuesta-*.json")).read_text(encoding="utf-8"))
    dir_ = prop["@graph"][0]["address"]
    assert dir_ == {"@type": "PostalAddress", "streetAddress": "Calle del Horno 3", "postalCode": "28001", "addressLocality": "Madrid"}


def test_correo_e_instagram_escritos_en_el_pie(tmp_path):
    html = (EJ / "inicio-microdatos.html").read_text(encoding="utf-8").replace(
        "</body>", "<footer>CONTACTO TEL: 600 000 000 MAIL: info@ejemplo.example Instagram: ejemplo.yoga</footer></body>")
    pagina = tmp_path / "pie-texto.html"
    pagina.write_text(html, encoding="utf-8")
    ejecutar(tmp_path, pagina)
    datos = {f["campo"]: f["valor_encontrado"] for f in json.loads(next((tmp_path / "clientes").glob("*.json")).read_text(encoding="utf-8"))["datos"]}
    assert datos["email"] == "info@ejemplo.example"
    assert datos["sameAs"] == ["https://www.instagram.com/ejemplo.yoga"]


# ------------------------------------------------------------ IA (sin llamar a la API)

class _Falso:
    """Imita client.beta.messages.parse y guarda lo que se le pide."""

    def __init__(self, salida):
        self.salida, self.pedido = salida, None
        self.beta = self
        self.messages = self

    def parse(self, **kw):
        from types import SimpleNamespace
        from schemafaq.ia import PropuestaIA
        self.pedido = kw
        return SimpleNamespace(stop_reason="end_turn", model=kw["model"], parsed_output=PropuestaIA(**self.salida),
                               usage=SimpleNamespace(input_tokens=1000, output_tokens=500,
                                                     cache_read_input_tokens=0, cache_creation_input_tokens=0))


def test_ia_propone_sin_inventar_cifras(tmp_path, monkeypatch):
    from schemafaq import ia
    falso = _Falso({"preguntas_nuevas": [{"busqueda": "cuanto cuesta cambiar caldera", "pregunta": "¿Cuánto cuesta?",
                                          "respuesta": "El cambio de caldera cuesta 999 € con instalación.", "pendientes": []}],
                    "reescrituras": []})
    monkeypatch.setattr(ia, "cliente", lambda: falso)
    salida = ejecutar(tmp_path, EJ / "calderas.html", "--ia", "--gsc", EJ / "gsc-ejemplo.csv")
    archivos = list(salida.glob("ia-*.json"))
    assert archivos and falso.pedido["model"] == "claude-opus-5-5"
    r = json.loads(archivos[0].read_text(encoding="utf-8"))
    assert "[PENDIENTE: confirmar 999]" in r["preguntas_nuevas"][0]["respuesta"]  # 999 no está en la página
    assert "Propuestas con IA" in (salida / "informe.html").read_text(encoding="utf-8")


def test_ia_sin_clave_no_rompe(tmp_path, monkeypatch):
    from schemafaq import ia

    def sin_clave():
        raise TypeError("Could not resolve authentication method. Expected api_key to be set")
    monkeypatch.setattr(ia, "cliente", sin_clave)
    salida = ejecutar(tmp_path, EJ / "calderas.html", "--ia", "--gsc", EJ / "gsc-ejemplo.csv")
    html = (salida / "informe.html").read_text(encoding="utf-8")
    assert "falta la clave de API" in html and not list(salida.glob("ia-*.json"))


def test_orden_del_grafo_propuesto():
    from schemafaq.schema import ordenar_grafo
    from schemafaq.vocabulario import Vocabulario
    grafo = [{"@type": "WebPage"}, {"@type": "Service"}, {"@type": "AggregateOffer"}, {"@type": "FAQPage"},
             {"@type": "Offer"}, {"@type": "ExerciseGym"}, {"@type": "WebSite"}]
    tipos = [n["@type"] for n in ordenar_grafo(grafo, cargar_reglas(), Vocabulario())]
    assert tipos == ["ExerciseGym", "AggregateOffer", "Offer", "Service", "WebPage", "FAQPage", "WebSite"]


# ------------------------------------------------------------ SE Ranking (sin llamar a la API)

def test_seranking_aporta_busquedas_y_preguntas(tmp_path, monkeypatch):
    from schemafaq import seranking
    pedidas = []

    def falso(ruta, params):
        pedidas.append((ruta, params))
        if ruta == "/v1/domain/keywords":
            return [{"keyword": "cambio de caldera leganes", "volume": 320, "position": 4, "traffic": 40},
                    {"keyword": "cuanto tarda en instalarse una caldera de condensacion", "volume": 90, "position": 12, "traffic": 3}]
        return {"keywords": [{"keyword": "que caldera de condensacion es mejor para un piso", "volume": 210}]}
    monkeypatch.setattr(seranking, "_get", falso)
    salida = ejecutar(tmp_path, EJ / "calderas.html", "--seranking")
    todo = " | ".join(mensajes(salida))
    assert "según SE Ranking" in todo and "que caldera de condensacion es mejor para un piso" in todo
    assert pedidas[0][1]["source"] == "es" and pedidas[1][1]["keyword"] == "cambio de caldera leganes"
    html = (salida / "informe.html").read_text(encoding="utf-8")
    assert "Datos de SE Ranking" in html and "créditos" in html


def test_seranking_sin_clave_no_rompe(tmp_path, monkeypatch):
    from schemafaq import seranking
    monkeypatch.delenv("SERANKING_API_KEY", raising=False)
    monkeypatch.setattr(seranking, "clave_guardada", lambda: None)
    salida = ejecutar(tmp_path, EJ / "calderas.html", "--seranking")
    assert "falta la clave de API de SE Ranking" in (salida / "informe.html").read_text(encoding="utf-8")


def test_seranking_errores_en_llano(monkeypatch):
    from types import SimpleNamespace
    from schemafaq import seranking
    monkeypatch.setenv("SERANKING_API_KEY", "clave-de-prueba")
    for codigo, texto in ((401, "no es válida"), (402, "créditos"), (429, "limitado")):
        monkeypatch.setattr(seranking.requests, "get", lambda *a, c=codigo, **k: SimpleNamespace(status_code=c, text="", json=dict))
        with pytest.raises(seranking.ErrorSERanking, match=texto):
            seranking.busquedas_de_url("https://x.example/", {})
