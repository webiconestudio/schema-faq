# CLAUDE.md — Evaluador de schema y FAQ
Script de terminal que revisa el schema (JSON-LD, microdatos, RDFa) y las FAQ de una web, genera un informe HTML/CSV y propone el JSON-LD corregido.

## Stack
- anthropic + keyring (solo para `--ia`; la clave la pone cada usuario); requests para la API de SE Ranking (`--seranking`)
- Python 3.10+ (probado con 3.15) en `.venv`
- extruct (microdatos y RDFa), BeautifulSoup + lxml, requests, PyYAML
- Playwright opcional (`--renderizar`)

## Arquitectura
- `evaluar.py`: comando único. Descarga cada página una vez y pasa por los dos módulos.
- `reglas.yaml`: tipos, obligatorias/recomendadas/sugerencias, retirados, tipos específicos por palabras y textos de cada propiedad. Nada de reglas en el código.
- `schemafaq/comun.py`: `Hallazgo`, `Pagina`, descarga (URL, archivo .html local, sitemap, lista .txt), comprobador de enlaces.
- `schemafaq/extraccion.py`: bloques con sintaxis y origen (Yoast, Rank Math, Elementor…) y lista plana de nodos.
- `schemafaq/vocabulario.py`: vocabulario de schema.org descargado a `cache/`.
- `schemafaq/schema.py`: `evaluar()` (hallazgos) y `proponer()` (grafo unificado + `_sanear` que corrige formatos sin inventar).
- `schemafaq/faq.py`: detección de FAQ visibles, marcado, forma de respuestas, cruce con CSV de Search Console.
- `schemafaq/cuestionario.py`: datos del negocio encontrados y `clientes/cuestionario-<cliente>.json`.
- `schemafaq/informe.py`: `informe.html` (prioridades, comunes entre páginas, sugerencias plegadas) y `resumen.csv`.
- `schemafaq/ventana.py`: ventana tkinter con el estilo de Iconestudio Herramientas (fondo #16161b, paneles #212128, acento #e0014d); llama a `evaluar.main()` en un hilo y trae `EditorDatos` para el cuestionario. Se abre sin argumentos.
- `recursos/`: `crear_icono.py` genera `icono.ico` (sin Pillow) para el .exe y la ventana.
- `schemafaq/ia.py`: `--ia`. Claude (modelo en `reglas.yaml` → `ia`) con `beta.messages.parse` + Pydantic, fallbacks por defecto; `_sin_inventar` cambia por [PENDIENTE] las cifras que no están en la página o el cuestionario. Clave: `ANTHROPIC_API_KEY` → keyring (servicio `iconestudio-schema-faq`) → `ant auth login`.
- `schemafaq/seranking.py`: `--seranking`. Data API (`https://api.seranking.com`, cabecera `Authorization: Token …`): `/v1/domain/keywords` (búsquedas de la URL) y `/v1/keywords/questions`; se convierten en filas como las de Search Console para la capa 3 de FAQ. Clave: `SERANKING_API_KEY` → keyring (`iconestudio-schema-faq` / `seranking-api-key`). Ajustes en `reglas.yaml` → `seranking`.
- `schemafaq/comparar.py`: `--comparar` con un `resumen.csv` anterior → `comparacion.csv`.
- `tests/test_evaluador.py`: pytest sobre `ejemplos/`; `SCHEMAFAQ_CLIENTES` desvía los cuestionarios a una carpeta temporal.
- Salidas en `informes/` y cuestionarios en `clientes/` (ambos fuera de git, son datos de clientes).

## Comandos
- Instalar: `py -3 -m venv .venv` y `.venv\Scripts\python -m pip install -r requirements.txt`
- Ejecutar: `.venv\Scripts\python evaluar.py <url|lista.txt|sitemap.xml|archivo.html> [--cliente X] [--gsc datos.csv]`
- Tests: `.venv\Scripts\python -m pytest` (instalar antes `requirements-dev.txt`)
- Construir .exe: `powershell -ExecutionPolicy Bypass -File construir-exe.ps1` → `dist\evaluar-schema-faq.exe` (PyInstaller onefile con ventana; sin argumentos abre la ventana, con argumentos escribe en la terminal que lo lanza)
- Prueba sin red: `.venv\Scripts\python evaluar.py ejemplos\lista.txt --sin-enlaces --gsc ejemplos\gsc-ejemplo.csv`

## Decisiones
- 2026-12-14: también va como quinto módulo («Schema y FAQ») de la app Iconestudio Herramientas (carpeta `codigo`, fuera de este repo): `modulo_schema.py` llama a una copia de `schemafaq/`, `evaluar.py` (como `evaluar_schema.py`), `reglas.yaml` y `cache/`. Al cambiar el evaluador hay que volver a copiar esos archivos allí.
- 2026-12-14: SE Ranking como fuente de búsquedas por página (volumen y posición) y de preguntas, para no depender del Search Console del cliente; la clave no se valida al guardarla porque cualquier llamada gasta créditos. Los nombres de campos salen de la documentación y falta confirmarlos con una llamada real.
- 2026-12-14: los nodos del JSON-LD propuesto salen en el orden de `orden_propuesta` (reglas.yaml): empresa, Offer, Service y el resto, a petición del usuario; los subtipos cuentan como su tipo.
- 2026-12-14: IA opcional con la clave de cada usuario guardada en el Administrador de credenciales de Windows (nunca en el .exe ni en archivos); solo se llama en páginas con FAQ mal formadas o búsquedas sin responder, y sus propuestas van al informe como borrador, no al JSON-LD.
- 2026-12-14: interfaz con tkinter (viene con Python y PyInstaller la empaqueta sin más) copiando el estilo de la app Iconestudio Herramientas; el .exe es de ventana y con argumentos se engancha a la consola de quien lo lanza (`AttachConsole`).
- 2026-12-14: versión .exe con PyInstaller para usarlo sin Python; con el .exe `RAIZ` es la carpeta del .exe y la primera vez se copian `reglas.yaml` y el vocabulario para que sigan siendo editables. El .exe no va a git (21 MB).
- 2026-12-14: si la web tiene plugin SEO, además del grafo completo se genera un complemento solo con lo que el plugin no da y una lista de ajustes del plugin, porque pegar el completo duplica empresa y página.
- 2026-12-14: la propuesta se autocomprueba metiéndola en el HTML original (sin el marcado viejo) y pasando `schema.evaluar`; un precio que no se ve queda [PENDIENTE].
- 2026-12-14: en el informe, las 5 prioridades por página van arriba y lo repetido en varias páginas se agrupa una vez, para que se pueda enseñar al cliente.
- 2026-12-14: las pruebas usan páginas ficticias en `ejemplos/` (dominios .example); las webs de clientes las lanza el usuario, por la norma de no hacer recogidas en este PC.
- 2026-12-14: el cuestionario manda sobre el marcado en la propuesta, y el teléfono visible (enlace tel:) va antes que el marcado, porque Google exige que lo marcado se vea.
- 2026-12-14: la propuesta corrige solo lo deducible (fecha dd/mm/aaaa a ISO, precio «1.890 €» a 1890 + EUR, URLs relativas, +34, quitar propiedades inexistentes y valoraciones que no se ven); lo demás queda como [PENDIENTE].
- 2026-12-14: un script con dos módulos (schema y FAQ) que comparten la descarga, como pide el briefing.

## Patrones reutilizables
- **Reglas en YAML con herencia**: `reglas_para()` en `schemafaq/schema.py` busca el ancestro más cercano en schema.org con reglas (Restaurant → LocalBusiness).
- **Medir imágenes sin Pillow**: `medir_imagen()` en `comun.py` lee ancho y alto de PNG, GIF, JPEG y WebP de la cabecera.
- **Hallazgo en lenguaje llano**: cada hallazgo lleva mensaje, por qué importa y cómo arreglarlo (`Hallazgo` en `comun.py`).

## Última actualización
2026-12-14
