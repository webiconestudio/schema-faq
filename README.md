# Evaluador de schema y FAQ

Script que, dada una URL (o una lista, o un sitemap), saca todo el marcado de datos estructurados
(JSON-LD, microdatos y RDFa), lo evalúa y genera un informe con **errores, avisos y sugerencias**,
más el **JSON-LD corregido** listo para pegar. Revisa también las **preguntas frecuentes** de la página:
el marcado, la forma de las respuestas y, si se le pasan, las búsquedas reales de Search Console.

Solo lee las webs: no modifica nada. Nunca inventa datos del negocio: lo que no encuentra lo deja como
`[PENDIENTE: …]` y lo pide en un cuestionario.

## Instalación (una vez)

Necesita Python 3.10 o superior y Git.

```powershell
git clone https://github.com/webiconestudio/schema-faq.git
cd schema-faq
py -3 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

La primera ejecución descarga el vocabulario de schema.org (unos 4 MB) en `cache/`.

Para bajar la última versión: `git pull`. No toca `clientes/` ni `informes/`. Si da «Repository not found»,
Git tiene guardada otra cuenta de GitHub: bórrala con
`"protocol=https`nhost=github.com`n" | git credential reject` y repite el `git pull` entrando con una cuenta
que tenga acceso al repositorio.

## Versión .exe (sin instalar Python)

`evaluar-schema-faq.exe` es el mismo script en un solo archivo. Ponlo en una carpeta propia
(por ejemplo `Escritorio\schema-faq-exe\`): la primera vez crea a su lado `reglas.yaml`, `cache\`,
y después `clientes\` e `informes\`.

- **Doble clic**: abre una ventana (estilo Iconestudio Herramientas) con la web (vale `sc-domain:dominio.com`),
  el cliente, el CSV/Sheet de Search Console, un informe anterior para comparar, qué revisar y el máximo de
  páginas. «Evaluar» enseña el progreso y abre el informe al terminar.
- **Datos del negocio**: botón de la ventana para rellenar el cuestionario del cliente sin tocar el JSON
  («Usar el de la web» copia lo encontrado). «Guardar y volver a evaluar» lo deja hecho en un paso.
- **Desde la terminal**, con las mismas opciones que `evaluar.py`:
  `.\evaluar-schema-faq.exe https://www.cliente.com/ --cliente cliente`

Windows puede avisar con SmartScreen la primera vez («Más información» → «Ejecutar de todas formas»),
porque el .exe no está firmado. `--renderizar` no funciona en el .exe.

Para construirlo de nuevo tras cambiar el código: `powershell -ExecutionPolicy Bypass -File construir-exe.ps1`
(deja el resultado en `dist\`).

## Paso a paso con un cliente

1. **Primer informe**: `.venv\Scripts\python evaluar.py https://www.cliente.com/ --cliente cliente`
   (una propiedad de Search Console `sc-domain:cliente.com` se pasa como `https://cliente.com/`).
2. **Cuestionario**: abre `clientes\cuestionario-cliente.json` y rellena `valor_confirmado` con los datos
   buenos (los encontrados en la web vienen en `valor_encontrado`). Lo que no sepas, déjalo vacío.
3. **Segundo informe**: vuelve a ejecutar el mismo comando. La propuesta ya lleva los datos del cuestionario.
   Los números de errores y avisos no bajan todavía: miden el schema que tiene la web **ahora**.
4. **Publicar**: pega en la web el complemento (si tiene Yoast, Rank Math…) o la propuesta completa (si no
   tiene plugin), cambia los ajustes del plugin que dice el informe y pásalo por el Rich Results Test.
5. **Comprobar**: ejecuta con `--comparar informes\cliente-<fecha>` (la carpeta del primer informe) para
   ver qué se ha arreglado.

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
| `--gsc datos.csv` | Cruza las FAQ con las búsquedas de Search Console (CSV o enlace del Google Sheet) |
| `--pestana NOMBRE` | Pestaña del Sheet con las búsquedas (por defecto `Datos_GSC`) |
| `--comparar CARPETA` | Compara con un informe anterior: qué se ha arreglado, qué sigue y qué es nuevo |
| `--renderizar` | Abre la página con un navegador sin interfaz, para el schema que se inyecta con JavaScript (necesita `pip install playwright` y `playwright install chromium`) |
| `--ia` | Propone FAQ nuevas (desde Search Console) y reescribe las respuestas mal formadas con IA. Necesita clave de API de Anthropic (ver «Propuestas con IA») |
| `--seranking` | Trae de SE Ranking las búsquedas por las que posiciona cada página y preguntas sobre su tema, y las cruza con las FAQ (necesita clave de API de SE Ranking, ver «Datos de SE Ranking») |
| `--sin-enlaces` | No comprueba que URLs e imágenes del marcado respondan 200 (más rápido) |
| `--max N` | Máximo de páginas en sitemaps y listas (50 por defecto) |
| `--salida CARPETA` | Dónde dejar el informe (por defecto `informes/<cliente>-<fecha>/`) |
| `--reglas archivo.yaml` | Usar otro archivo de reglas |

### Qué genera

En `informes/<cliente>-<fecha>/`:

- `informe.html`: resumen por página; «Lo primero que arreglar» (las 5 cosas más importantes de cada página);
  hallazgos comunes a varias páginas agrupados en un solo sitio; detalle de cada hallazgo (qué pasa, por qué
  importa, cómo arreglarlo) con las sugerencias plegadas; marcado encontrado, correcciones hechas y propuesta.
- `propuesta-<pagina>.json`: el JSON-LD completo, corregido y unificado en un solo grafo. Los nodos van en este orden: empresa (Organization, LocalBusiness…), Offer, Service y el resto (se cambia en `orden_propuesta` de `reglas.yaml`). Para webs **sin** plugin SEO.
- `propuesta-<pagina>-complemento.json`: solo si la web usa Yoast, Rank Math, All in One SEO o SEOPress. Lleva
  únicamente lo que el plugin no genera (Service, FAQPage, Event…), enlazado con los `@id` del plugin. El informe
  dice además qué completar en los ajustes del plugin y qué bloques duplicados quitar. **No pegues el completo
  en una web con plugin**: duplicaría la empresa y la página.
- `comparacion.csv`: solo con `--comparar`; una fila por hallazgo con estado arreglado, nuevo o sigue.
- `resumen.csv`: una fila por hallazgo (url, módulo, nivel, tipo, mensaje…), para el Sheet de seguimiento.
- `cuestionario-<cliente>.json`: copia del cuestionario de datos del negocio.

### Cuestionario de datos del negocio

Se guarda en `clientes/cuestionario-<cliente>.json` (no se sube a git). Cada fila tiene el dato,
para qué sirve, el valor encontrado en la web y de dónde sale, y `valor_confirmado`.
Rellena `valor_confirmado` y vuelve a ejecutar: la propuesta usará esos valores. Si un dato obligatorio
no está ni en la web ni en el cuestionario, la propuesta lo deja como `[PENDIENTE: …]` y el informe
lo marca como **Error bloqueante**.

### Antes y después

```powershell
.venv\Scripts\python evaluar.py https://www.ejemplo.com/ --cliente ejemplo
# ... se cambia el schema de la web ...
.venv\Scripts\python evaluar.py https://www.ejemplo.com/ --cliente ejemplo --comparar informes\ejemplo-20261214-0930
```

Solo se comparan las páginas revisadas en las dos ejecuciones.

### Búsquedas de Search Console

`--gsc` acepta el enlace del Google Sheet de seguimiento (lee la pestaña `Datos_GSC`, o la del `gid` del enlace).
El Sheet tiene que estar compartido como «Cualquier persona con el enlace puede ver»; si no, exporta la pestaña
a CSV y pasa el archivo. Columnas: `url` y `busqueda`; `impresiones` es opcional y sirve para ordenar. El script señala las búsquedas con forma de pregunta
(cómo, cuánto, qué, dónde…) de esa URL que las FAQ de la página no responden.
Hay un ejemplo en `ejemplos/gsc-ejemplo.csv`.

## Datos de SE Ranking (opcional)

Con `--seranking` (o la casilla «Búsquedas de SE Ranking» de la ventana), para cada página se piden a la API de
SE Ranking:

- las búsquedas por las que posiciona la URL, con volumen mensual, posición y visitas estimadas;
- preguntas que busca la gente sobre su tema (con la búsqueda que más tráfico le trae, o la `semilla` de `reglas.yaml`).

Se cruzan con las FAQ igual que las de Search Console: las que tienen forma de pregunta y la página no responde
salen como sugerencia con su volumen, y con `--ia` la IA redacta esas preguntas. Así no hace falta el Search Console
del cliente (si lo tienes, se usan los dos). El informe trae una tabla con las búsquedas de cada página.

Gasta créditos de SE Ranking: según su documentación, unos 100 por página para las búsquedas y 10 por cada pregunta
(10 preguntas por defecto). El informe dice los créditos aproximados. En `reglas.yaml` (`seranking:`) se cambian la
base de datos de país (`es` por defecto), cuántas búsquedas y preguntas pedir y la semilla.

**Clave de API**: cada persona usa la suya (en SE Ranking, icono API del menú de la izquierda). En la ventana,
botón «Claves de API» → SE Ranking; se guarda en el Administrador de credenciales de Windows. También vale la
variable `SERANKING_API_KEY`. No se comprueba al guardarla, para no gastar créditos: si no es válida, lo dice la
primera evaluación.

## Propuestas con IA (opcional)

Con `--ia` (o la casilla «Proponer FAQ con IA» de la ventana), en las páginas que lo necesitan la IA redacta:

- una pregunta frecuente nueva por cada búsqueda de Search Console que la página no responde (hace falta `--gsc`);
- una respuesta nueva para cada FAQ con problemas (longitud, primera frase, falta de precio, plazo o zona).

Solo ve el texto de la página y los datos del cuestionario. Cada cifra de su respuesta que no aparezca ahí se cambia
por `[PENDIENTE: confirmar …]`. Sale en el informe como borrador para revisar y en `ia-<pagina>.json`; no se mete
sola en el JSON-LD. El modelo, el esfuerzo y los precios para calcular el coste están en `reglas.yaml` (`ia:`).
Con Claude Opus 5.5 cuesta unos 0,10-0,20 $ por página que lo necesite; el informe dice el coste aproximado.

**Clave de API**: cada persona usa la suya (se crea en console.anthropic.com → API keys) y paga su uso.
En la ventana, botón «Claves de API»: la comprueba y la guarda en el Administrador de credenciales de Windows,
no en ningún archivo. También vale la variable `ANTHROPIC_API_KEY` o una sesión de `ant auth login`.
La clave nunca va en el código, en el .exe ni en git. Sin clave, todo lo demás funciona igual.

Al usar `--ia`, el texto de la página y las búsquedas de Search Console se envían a la API de Anthropic.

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
contenido; tipos retirados por Google; reseñas propias que no dan estrellas; logo de al menos 112 × 112 px.

**FAQ**: detecta acordeones de Elementor, bloques de Yoast y Rank Math, `<details>`, encabezados y negritas
con interrogación. Comprueba que el marcado FAQPage coincida palabra por palabra con lo visible, respuestas
recortadas o con HTML no permitido, preguntas repetidas en la página o entre páginas, longitud (20-120
palabras), que la primera frase responda sola, que las preguntas de precio, plazo o zona den un dato
concreto, y el cruce con Search Console.

La propuesta se pasa otra vez por todas las comprobaciones como si ya estuviera publicada en la página
(«Propuesta comprobada» en el informe). Aun así, pégala en el
[Rich Results Test](https://search.google.com/test/rich-results) antes de publicarla: es el que manda.

## Tests

```powershell
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest
```

Usan las páginas ficticias de `ejemplos/` y no tocan ninguna web real.

