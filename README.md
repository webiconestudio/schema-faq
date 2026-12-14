# Evaluador de schema y FAQ

Script que, dada una URL (o una lista, o un sitemap), saca todo el marcado de datos estructurados
(JSON-LD, microdatos y RDFa), lo evalúa y genera un informe con **errores, avisos y sugerencias**,
más el **JSON-LD corregido** listo para pegar. Revisa también las **preguntas frecuentes** de la página:
el marcado, la forma de las respuestas y, si se le pasan, las búsquedas reales de Search Console.

Solo lee las webs: no modifica nada. Nunca inventa datos del negocio: lo que no encuentra lo deja como
`[PENDIENTE: …]` y lo pide en un cuestionario.

## Instalación (una vez)

Necesita Python 3.10 o superior.

```powershell
cd schema-faq
py -3 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

La primera ejecución descarga el vocabulario de schema.org (unos 4 MB) en `cache/`.

## Uso

```powershell
.venv\Scripts\python evaluar.py https://www.ejemplo.com/
```

| Entrada | Ejemplo |
| --- | --- |
| Una URL | `evaluar.py https://www.ejemplo.com/servicios/` |
| Varias URLs | `evaluar.py https://a.com/ https://a.com/contacto/` |
| Lista en un archivo (una por línea) | `evaluar.py urls.txt` |
| Sitemap de Yoast (web entera) | `evaluar.py https://www.ejemplo.com/sitemap_index.xml --max 30` |
| Archivo HTML guardado | `evaluar.py ejemplos\calderas.html` |

| Opción | Qué hace |
| --- | --- |
| `--cliente NOMBRE` | Nombre del cliente para el cuestionario y la carpeta del informe (por defecto, el dominio) |
| `--solo-schema` / `--solo-faq` | Ejecutar solo un módulo |
| `--preguntar` | Pide por consola los datos del negocio (Intro acepta lo encontrado) |
| `--gsc datos.csv` | Cruza las FAQ con las búsquedas de Search Console |
| `--renderizar` | Abre la página con un navegador sin interfaz, para el schema que se inyecta con JavaScript (necesita `pip install playwright` y `playwright install chromium`) |
| `--sin-enlaces` | No comprueba que URLs e imágenes del marcado respondan 200 (más rápido) |
| `--max N` | Máximo de páginas en sitemaps y listas (50 por defecto) |
| `--salida CARPETA` | Dónde dejar el informe (por defecto `informes/<cliente>-<fecha>/`) |
| `--reglas archivo.yaml` | Usar otro archivo de reglas |

### Qué genera

En `informes/<cliente>-<fecha>/`:

- `informe.html`: resumen por página y detalle de cada hallazgo (qué pasa, por qué importa, cómo arreglarlo),
  marcado encontrado, correcciones hechas y el JSON-LD propuesto.
- `propuesta-<pagina>.json`: el JSON-LD corregido y unificado en un solo grafo, listo para pegar.
- `resumen.csv`: una fila por hallazgo (url, módulo, nivel, tipo, mensaje…), para el Sheet de seguimiento.
- `cuestionario-<cliente>.json`: copia del cuestionario de datos del negocio.

### Cuestionario de datos del negocio

Se guarda en `clientes/cuestionario-<cliente>.json` (no se sube a git). Cada fila tiene el dato,
para qué sirve, el valor encontrado en la web y de dónde sale, y `valor_confirmado`.
Rellena `valor_confirmado` y vuelve a ejecutar: la propuesta usará esos valores. Si un dato obligatorio
no está ni en la web ni en el cuestionario, la propuesta lo deja como `[PENDIENTE: …]` y el informe
lo marca como **Error bloqueante**.

### Búsquedas de Search Console

Exporta la pestaña `Datos_GSC` del Sheet de seguimiento como CSV (columnas `url` y `busqueda`;
`impresiones` es opcional y sirve para ordenar). El script señala las búsquedas con forma de pregunta
(cómo, cuánto, qué, dónde…) de esa URL que las FAQ de la página no responden.
Hay un ejemplo en `ejemplos/gsc-ejemplo.csv`.

## Reglas

`reglas.yaml` contiene la lista de tipos y sus propiedades obligatorias, recomendadas y sugeridas,
los tipos retirados por Google, los tipos específicos que se proponen según el contenido y los textos
que explican cada propiedad. Se edita sin programar cuando Google cambie algo.

Niveles:

- **Error**: Google o el validador lo rechazan, o falta un dato obligatorio.
- **Aviso**: válido pero mejorable.
- **Sugerencia**: algo que hoy no está y conviene añadir.

## Qué comprueba

**Schema**: sintaxis y `@context`; que tipos y propiedades existan en schema.org y sean del tipo esperado;
propiedades obligatorias y recomendadas según `reglas.yaml`; duplicados y datos contradictorios entre
bloques (Yoast y otro plugin, por ejemplo); grafo conectado con `@id`; que teléfono, precios, valoraciones,
horario y código postal se vean en la página; URLs absolutas que responden 200, fechas ISO 8601,
teléfono con +34, precios numéricos con moneda, `sameAs` a perfiles reales; tipo más específico según el
contenido; tipos retirados por Google; reseñas propias que no dan estrellas.

**FAQ**: detecta acordeones de Elementor, bloques de Yoast y Rank Math, `<details>`, encabezados y negritas
con interrogación. Comprueba que el marcado FAQPage coincida palabra por palabra con lo visible, respuestas
recortadas o con HTML no permitido, preguntas repetidas en la página o entre páginas, longitud (20-120
palabras), que la primera frase responda sola, que las preguntas de precio, plazo o zona den un dato
concreto, y el cruce con Search Console.

## Pendiente

- Propuestas de preguntas y reescrituras con IA (opcional en el briefing; no está hecho).
- Comprobar el tamaño mínimo del logo (112 × 112 px).
- Con varias webs en la misma ejecución, el informe muestra el cuestionario de la última
  (cada una se guarda aparte en `clientes/`).

La propuesta no se valida sola contra Google: pegarla en el
[Rich Results Test](https://search.google.com/test/rich-results) antes de publicarla.
