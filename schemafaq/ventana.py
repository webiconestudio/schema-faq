"""Ventana del evaluador con el estilo de Iconestudio Herramientas (oscuro, acento carmesí).

Se abre al ejecutar el .exe (o `python evaluar.py`) sin argumentos. Hace lo mismo que la terminal:
llama a `evaluar.main()` con las opciones elegidas, en un hilo aparte, y enseña el progreso.
"""
from __future__ import annotations

import io
import json
import os
import queue
import re
import sys
import threading
import webbrowser
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, font as tkfont, messagebox

from .comun import RAIZ, guardar_json

FONDO = "#16161b"
PANEL = "#212128"
BORDE = "#34343e"
CAMPO = "#1b1b21"
ACENTO = "#e0014d"
ACENTO_HOVER = "#f0225f"
ACENTO_OSCURO = "#3a1724"
TEXTO = "#f2f2f5"
TENUE = "#9b9ba8"
OK = "#3fbf7f"


class _Cola(io.TextIOBase):
    """Manda lo que se imprime a la ventana."""

    def __init__(self, cola):
        self.cola = cola

    def write(self, s):
        if s:
            self.cola.put(("log", s))
        return len(s)


class Boton(tk.Label):
    def __init__(self, padre, texto, accion, primario=False, **kw):
        self.fondo = ACENTO if primario else PANEL
        self.hover = ACENTO_HOVER if primario else BORDE
        super().__init__(padre, text=texto, bg=self.fondo, fg=TEXTO, cursor="hand2", padx=18, pady=9,
                         highlightthickness=0 if primario else 1, highlightbackground=BORDE, **kw)
        self.accion, self.activo = accion, True
        self.bind("<Button-1>", lambda e: self.activo and self.accion())
        self.bind("<Enter>", lambda e: self.activo and self.config(bg=self.hover))
        self.bind("<Leave>", lambda e: self.config(bg=self.fondo if self.activo else PANEL))

    def activar(self, si=True):
        self.activo = si
        self.config(bg=self.fondo if si else PANEL, fg=TEXTO if si else TENUE, cursor="hand2" if si else "arrow")


class Ventana:
    def __init__(self, evaluar_main):
        self.evaluar_main = evaluar_main
        self.raiz = tk.Tk()
        self.raiz.title("Iconestudio · Evaluador de schema y FAQ")
        self.raiz.configure(bg=FONDO)
        alto = min(860, self.raiz.winfo_screenheight() - 90)
        self.raiz.geometry(f"1100x{alto}+{max(0, (self.raiz.winfo_screenwidth() - 1100) // 2)}+20")
        self.raiz.minsize(900, 600)
        icono = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent)) / "recursos" / "icono.ico"
        if icono.exists():
            try:
                import ctypes
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("iconestudio.schemafaq")
            except Exception:
                pass
            self.raiz.iconbitmap(default=str(icono))
        base = "Segoe UI" if "Segoe UI" in tkfont.families() else "TkDefaultFont"
        self.f = {"marca": (base, 17, "bold"), "sub": (base, 8, "bold"), "titulo": (base, 21, "bold"),
                  "texto": (base, 10), "etiqueta": (base, 10, "bold"), "boton": (base, 10, "bold"),
                  "mono": ("Cascadia Mono" if "Cascadia Mono" in tkfont.families() else "Consolas", 9)}
        self.cola = queue.Queue()
        self.salida = None
        self.clientes = set()
        self._cabecera()
        self._cuerpo()
        self.raiz.after(100, self._leer_cola)

    # ---------- construcción ----------
    def _cabecera(self):
        cab = tk.Frame(self.raiz, bg=PANEL)
        cab.pack(fill="x")
        dentro = tk.Frame(cab, bg=PANEL)
        dentro.pack(fill="x", padx=26, pady=14)
        logo = tk.Canvas(dentro, width=42, height=42, bg=PANEL, highlightthickness=0)
        logo.create_oval(3, 3, 39, 39, outline=ACENTO, width=3)
        logo.create_line(13, 13, 28, 28, fill=TEXTO, width=4, capstyle="round")
        logo.create_line(27, 27, 31, 31, fill=ACENTO, width=4, capstyle="round")
        logo.pack(side="left", padx=(0, 16))
        txt = tk.Frame(dentro, bg=PANEL)
        txt.pack(side="left")
        tk.Label(txt, text="iconestudio", font=self.f["marca"], bg=PANEL, fg=TEXTO).pack(anchor="w")
        tk.Label(txt, text="SCHEMA Y FAQ", font=self.f["sub"], bg=PANEL, fg=ACENTO).pack(anchor="w", padx=(2, 0))
        tk.Frame(self.raiz, bg=ACENTO, height=2).pack(fill="x")

    def _cuerpo(self):
        cuerpo = tk.Frame(self.raiz, bg=FONDO)
        cuerpo.pack(fill="both", expand=True, padx=40, pady=(26, 24))
        tk.Label(cuerpo, text="¿Qué web revisamos hoy?", font=self.f["titulo"], bg=FONDO, fg=TEXTO).pack()
        tk.Label(cuerpo, text="Evalúa el schema y las preguntas frecuentes y propone el JSON-LD corregido. "
                              "Solo lee la web: no modifica nada.",
                 font=self.f["texto"], bg=FONDO, fg=TENUE).pack(pady=(6, 20))

        tarjeta = tk.Frame(cuerpo, bg=PANEL, highlightthickness=1, highlightbackground=BORDE)
        tarjeta.pack(fill="x")
        rejilla = tk.Frame(tarjeta, bg=PANEL)
        rejilla.pack(fill="x", padx=24, pady=20)
        rejilla.columnconfigure(1, weight=1)

        self.v_web = self._fila(rejilla, 0, "Web", "URL, sitemap .xml, lista .txt o sc-domain:dominio.com",
                                ("Archivo…", lambda: self._elegir(self.v_web, [("Lista o sitemap", "*.txt *.xml *.html")])))
        self.v_cliente = self._fila(rejilla, 1, "Cliente", "Opcional. Por defecto, el dominio")
        self.v_gsc = self._fila(rejilla, 2, "Search Console", "Opcional. CSV o enlace del Google Sheet",
                                ("Archivo…", lambda: self._elegir(self.v_gsc, [("CSV", "*.csv")])))
        self.v_comp = self._fila(rejilla, 3, "Comparar con", "Opcional. Carpeta de un informe anterior",
                                 ("Carpeta…", self._elegir_carpeta))

        opciones = tk.Frame(rejilla, bg=PANEL)
        opciones.grid(row=4, column=1, columnspan=2, sticky="w", pady=(10, 0))
        self.v_modulo = tk.StringVar(value="ambos")
        for valor, texto in (("ambos", "Schema y FAQ"), ("schema", "Solo schema"), ("faq", "Solo FAQ")):
            tk.Radiobutton(opciones, text=texto, value=valor, variable=self.v_modulo, font=self.f["texto"],
                           bg=PANEL, fg=TEXTO, selectcolor=CAMPO, activebackground=PANEL, activeforeground=TEXTO,
                           highlightthickness=0, bd=0).pack(side="left", padx=(0, 16))
        self.v_ser = tk.BooleanVar(value=False)
        tk.Checkbutton(opciones, text="Búsquedas de SE Ranking", variable=self.v_ser, font=self.f["texto"],
                       bg=PANEL, fg=TEXTO, selectcolor=CAMPO, activebackground=PANEL, activeforeground=TEXTO,
                       highlightthickness=0, bd=0, command=self._revisar_ser).pack(side="left", padx=(8, 16))
        self.v_enlaces = tk.BooleanVar(value=True)
        opciones2 = tk.Frame(rejilla, bg=PANEL)
        opciones2.grid(row=5, column=1, columnspan=2, sticky="w", pady=(8, 0))
        tk.Checkbutton(opciones2, text="Comprobar enlaces e imágenes", variable=self.v_enlaces, font=self.f["texto"],
                       bg=PANEL, fg=TEXTO, selectcolor=CAMPO, activebackground=PANEL, activeforeground=TEXTO,
                       highlightthickness=0, bd=0).pack(side="left", padx=(0, 24))
        self.v_ia = tk.BooleanVar(value=False)
        tk.Checkbutton(opciones2, text="Proponer FAQ con IA", variable=self.v_ia, font=self.f["texto"],
                       bg=PANEL, fg=TEXTO, selectcolor=CAMPO, activebackground=PANEL, activeforeground=TEXTO,
                       highlightthickness=0, bd=0, command=self._revisar_ia).pack(side="left", padx=(0, 24))
        tk.Label(opciones2, text="Máx. páginas (sitemaps y listas)", font=self.f["texto"], bg=PANEL, fg=TENUE).pack(side="left")
        self.v_max = tk.StringVar(value="50")
        tk.Spinbox(opciones2, from_=1, to=500, width=5, textvariable=self.v_max, font=self.f["texto"], bg=CAMPO,
                   fg=TEXTO, buttonbackground=PANEL, insertbackground=TEXTO, relief="flat",
                   highlightthickness=1, highlightbackground=BORDE, highlightcolor=ACENTO).pack(side="left", padx=8)

        acciones = tk.Frame(tarjeta, bg=PANEL)
        acciones.pack(fill="x", padx=24, pady=(0, 20))
        self.b_evaluar = Boton(acciones, "Evaluar", self._evaluar, primario=True, font=self.f["boton"])
        self.b_evaluar.pack(side="left")
        self.b_datos = Boton(acciones, "Datos del negocio", self._editar_datos, font=self.f["boton"])
        self.b_datos.pack(side="left", padx=10)
        self.b_clave = Boton(acciones, "Claves de API", self._editar_clave, font=self.f["boton"])
        self.b_clave.pack(side="left")
        self.estado = tk.Label(acciones, text="", font=self.f["texto"], bg=PANEL, fg=TENUE)
        self.estado.pack(side="left", padx=8)

        # Progreso y resultado
        abajo = tk.Frame(cuerpo, bg=FONDO)
        abajo.pack(fill="both", expand=True, pady=(18, 0))
        barra = tk.Frame(abajo, bg=FONDO)
        barra.pack(fill="x", pady=(0, 8))
        tk.Label(barra, text="PROGRESO", font=self.f["sub"], bg=FONDO, fg=ACENTO).pack(side="left")
        self.b_carpeta = Boton(barra, "Abrir carpeta", self._abrir_carpeta, font=self.f["boton"])
        self.b_carpeta.pack(side="right")
        self.b_informe = Boton(barra, "Abrir informe", self._abrir_informe, primario=True, font=self.f["boton"])
        self.b_informe.pack(side="right", padx=10)
        self.b_informe.activar(False)
        self.b_carpeta.activar(False)
        caja = tk.Frame(abajo, bg=PANEL, highlightthickness=1, highlightbackground=BORDE)
        caja.pack(fill="both", expand=True)
        self.log = tk.Text(caja, bg=PANEL, fg=TEXTO, font=self.f["mono"], relief="flat", wrap="word",
                           insertbackground=TEXTO, padx=14, pady=12, height=10, state="disabled")
        self.log.tag_config("ok", foreground=OK)
        self.log.tag_config("error", foreground=ACENTO_HOVER)
        self.log.tag_config("tenue", foreground=TENUE)
        self.log.tag_config("etiqueta", foreground=TEXTO, font=(self.f["mono"][0], 9, "bold"))
        self.log.pack(fill="both", expand=True)
        self._escribir("Escribe la web y pulsa «Evaluar». El informe se abre en el navegador al terminar.\n", "tenue")

    def _fila(self, padre, fila, etiqueta, ayuda, boton=None):
        tk.Label(padre, text=etiqueta, font=self.f["etiqueta"], bg=PANEL, fg=TEXTO, anchor="w", width=15) \
            .grid(row=fila, column=0, sticky="w", pady=6)
        var = tk.StringVar()
        caja = tk.Frame(padre, bg=CAMPO, highlightthickness=1, highlightbackground=BORDE, highlightcolor=ACENTO)
        caja.grid(row=fila, column=1, sticky="ew", pady=6)
        e = tk.Entry(caja, textvariable=var, font=self.f["texto"], bg=CAMPO, fg=TEXTO, insertbackground=TEXTO,
                     relief="flat", highlightthickness=0)
        e.pack(fill="x", padx=10, pady=7)
        # Texto de ayuda dentro del campo mientras está vacío
        marca = tk.Label(caja, text=ayuda, font=self.f["texto"], bg=CAMPO, fg=TENUE)
        marca.place(x=12, rely=0.5, anchor="w")
        marca.bind("<Button-1>", lambda ev: e.focus_set())
        var.trace_add("write", lambda *a: marca.place_forget() if var.get() else marca.place(x=12, rely=0.5, anchor="w"))
        e.bind("<FocusIn>", lambda ev: caja.config(highlightbackground=ACENTO))
        e.bind("<FocusOut>", lambda ev: caja.config(highlightbackground=BORDE))
        if fila == 0:
            e.bind("<Return>", lambda ev: self._evaluar())
            e.focus_set()
        if boton:
            Boton(padre, boton[0], boton[1], font=self.f["boton"]).grid(row=fila, column=2, padx=(10, 0), pady=6)
        return var

    # ---------- acciones ----------
    def _elegir(self, var, tipos):
        r = filedialog.askopenfilename(filetypes=tipos + [("Todos", "*.*")])
        if r:
            var.set(r)

    def _elegir_carpeta(self):
        r = filedialog.askdirectory(initialdir=RAIZ / "informes" if (RAIZ / "informes").exists() else RAIZ)
        if r:
            self.v_comp.set(r)

    def _argumentos(self):
        web = self.v_web.get().strip().strip('"')
        if not web:
            return None
        if web.startswith("sc-domain:"):
            web = "https://" + web.split(":", 1)[1].strip("/") + "/"
        elif not web.startswith("http") and not Path(web).exists() and "." in web:
            web = "https://" + web
        argv = [web, "--max", self.v_max.get().strip() or "50"]
        for var, opcion in ((self.v_cliente, "--cliente"), (self.v_gsc, "--gsc"), (self.v_comp, "--comparar")):
            if var.get().strip():
                argv += [opcion, var.get().strip().strip('"')]
        if self.v_modulo.get() == "schema":
            argv.append("--solo-schema")
        elif self.v_modulo.get() == "faq":
            argv.append("--solo-faq")
        if not self.v_enlaces.get():
            argv.append("--sin-enlaces")
        if self.v_ia.get():
            argv.append("--ia")
        if self.v_ser.get():
            argv.append("--seranking")
        return argv

    def _evaluar(self):
        argv = self._argumentos()
        if not argv:
            messagebox.showinfo("Falta la web", "Escribe la URL de la web que quieres revisar.")
            return
        self.b_evaluar.activar(False)
        self.b_informe.activar(False)
        self.b_carpeta.activar(False)
        self.estado.config(text="Revisando…", fg=TENUE)
        self._escribir(f"\n▶ {argv[0]}\n", "etiqueta")
        threading.Thread(target=self._trabajo, args=(argv,), daemon=True).start()

    def _trabajo(self, argv):
        salida_out, salida_err = sys.stdout, sys.stderr
        sys.stdout = sys.stderr = _Cola(self.cola)
        try:
            carpeta = self.evaluar_main(argv)
            self.cola.put(("fin", carpeta))
        except SystemExit as ex:
            self.cola.put(("error", str(ex) if ex.code not in (0, None) else "Se ha parado."))
        except Exception as ex:  # que la ventana no se quede colgada
            self.cola.put(("error", f"Algo ha fallado: {ex}"))
        finally:
            sys.stdout, sys.stderr = salida_out, salida_err

    def _leer_cola(self):
        try:
            while True:
                tipo, dato = self.cola.get_nowait()
                if tipo == "log":
                    self._escribir(dato)
                elif tipo == "fin":
                    self.salida = Path(dato)
                    self._recordar_clientes()
                    self._escribir("✓ Listo. Para usar los datos del negocio, pulsa «Datos del negocio», "
                                   "rellénalos y vuelve a evaluar.\n", "ok")
                    self.estado.config(text="Terminado", fg=OK)
                    self.b_evaluar.activar()
                    self.b_informe.activar()
                    self.b_carpeta.activar()
                    self._abrir_informe()
                elif tipo == "error":
                    self._escribir(f"✕ {dato}\n", "error")
                    self.estado.config(text="Con errores", fg=ACENTO_HOVER)
                    self.b_evaluar.activar()
        except queue.Empty:
            pass
        self.raiz.after(100, self._leer_cola)

    def _escribir(self, texto, etiqueta=None):
        self.log.config(state="normal")
        self.log.insert("end", texto, etiqueta or ())
        self.log.see("end")
        self.log.config(state="disabled")

    def _abrir_informe(self):
        if self.salida and (self.salida / "informe.html").exists():
            webbrowser.open((self.salida / "informe.html").resolve().as_uri())

    def _abrir_carpeta(self):
        if self.salida and self.salida.exists():
            os.startfile(self.salida) if hasattr(os, "startfile") else webbrowser.open(self.salida.as_uri())

    def _recordar_clientes(self):
        for f in (self.salida or Path()).glob("cuestionario-*.json"):
            self.clientes.add(f.name)

    # ---------- cuestionario ----------
    def _editar_datos(self):
        from . import cuestionario as cu
        carpeta = cu.ruta_cuestionario("x").parent
        if not carpeta.exists() or not list(carpeta.glob("cuestionario-*.json")):
            messagebox.showinfo("Sin cuestionarios", "Todavía no hay ningún cuestionario. Evalúa primero una web.")
            return
        recientes = [carpeta / n for n in self.clientes if (carpeta / n).exists()]
        if len(recientes) == 1:
            ruta = recientes[0]
        else:
            r = filedialog.askopenfilename(initialdir=carpeta, title="Elige el cuestionario del cliente",
                                           filetypes=[("Cuestionario", "cuestionario-*.json")])
            if not r:
                return
            ruta = Path(r)
        EditorDatos(self, ruta)

    # ---------- IA ----------
    def _revisar_ia(self):
        from . import ia
        if self.v_ia.get() and not ia.obtener_clave():
            self.v_ia.set(False)
            messagebox.showinfo("Falta la clave de API", "Para proponer FAQ con IA hace falta una clave de API de Anthropic. "
                                "Ponla en el cuadro que se abre ahora.")
            self._editar_clave(activar="ia")

    def _revisar_ser(self):
        from . import seranking
        if self.v_ser.get() and not seranking.obtener_clave():
            self.v_ser.set(False)
            messagebox.showinfo("Falta la clave de API", "Para traer las búsquedas de SE Ranking hace falta su clave de API. "
                                "Ponla en el cuadro que se abre ahora.")
            self._editar_clave(activar="ser")

    def _editar_clave(self, activar=None):
        DialogoClaves(self, activar)

    def ejecutar(self):
        self.raiz.mainloop()


class EditorDatos:
    """Formulario para rellenar «valor_confirmado» sin tocar el JSON."""

    def __init__(self, app: Ventana, ruta: Path):
        self.app, self.ruta = app, ruta
        self.datos = json.loads(ruta.read_text(encoding="utf-8"))
        v = self.v = tk.Toplevel(app.raiz)
        v.title(f"Datos del negocio · {self.datos.get('cliente', ruta.stem)}")
        v.configure(bg=FONDO)
        v.geometry("1000x760")
        v.transient(app.raiz)
        f = app.f
        tk.Label(v, text=f"Datos del negocio: {self.datos.get('cliente', '')}", font=f["titulo"], bg=FONDO,
                 fg=TEXTO).pack(pady=(22, 4))
        tk.Label(v, text="Escribe el dato bueno en cada campo (o copia el encontrado). Déjalo vacío si no aplica: "
                         "el script no inventa nada.", font=f["texto"], bg=FONDO, fg=TENUE).pack(pady=(0, 14))

        marco = tk.Frame(v, bg=PANEL, highlightthickness=1, highlightbackground=BORDE)
        marco.pack(fill="both", expand=True, padx=30)
        lienzo = tk.Canvas(marco, bg=PANEL, highlightthickness=0)
        barra = tk.Scrollbar(marco, orient="vertical", command=lienzo.yview)
        lista = tk.Frame(lienzo, bg=PANEL)
        lista.bind("<Configure>", lambda e: lienzo.configure(scrollregion=lienzo.bbox("all")))
        ventana_lista = lienzo.create_window((0, 0), window=lista, anchor="nw")
        lienzo.bind("<Configure>", lambda e: lienzo.itemconfigure(ventana_lista, width=e.width))
        lienzo.configure(yscrollcommand=barra.set)
        lienzo.pack(side="left", fill="both", expand=True)
        barra.pack(side="right", fill="y")
        v.bind("<MouseWheel>", lambda e: lienzo.yview_scroll(int(-e.delta / 120), "units"))
        lista.columnconfigure(0, weight=1)

        self.vars = []
        for i, fila in enumerate(self.datos.get("datos", [])):
            bloque = tk.Frame(lista, bg=PANEL)
            bloque.grid(row=i, column=0, sticky="ew", padx=20, pady=(14, 0))
            bloque.columnconfigure(0, weight=1)
            tit = fila["para_que"] + ("  · obligatorio" if fila.get("obligatorio") else "")
            tk.Label(bloque, text=tit, font=f["etiqueta"], bg=PANEL, fg=ACENTO if fila.get("obligatorio") else TEXTO,
                     anchor="w").grid(row=0, column=0, sticky="w")
            enc = fila.get("valor_encontrado")
            enc_txt = self._texto(enc) if enc not in (None, "", []) else "nada"
            fuente = f"  ({fila['fuente']})" if fila.get("fuente") else ""
            tk.Label(bloque, text=f"En la web: {enc_txt}{fuente}", font=f["texto"], bg=PANEL, fg=TENUE, anchor="w",
                     justify="left", wraplength=780).grid(row=1, column=0, sticky="w", pady=(2, 4))
            var = tk.StringVar(value=self._texto(fila.get("valor_confirmado")))
            caja = tk.Frame(bloque, bg=CAMPO, highlightthickness=1, highlightbackground=BORDE)
            caja.grid(row=2, column=0, sticky="ew")
            e = tk.Entry(caja, textvariable=var, font=f["texto"], bg=CAMPO, fg=TEXTO, insertbackground=TEXTO,
                         relief="flat")
            e.pack(fill="x", padx=10, pady=6)
            e.bind("<FocusIn>", lambda ev, c=caja: c.config(highlightbackground=ACENTO))
            e.bind("<FocusOut>", lambda ev, c=caja: c.config(highlightbackground=BORDE))
            if enc not in (None, "", []):
                Boton(bloque, "Usar el de la web", lambda var=var, enc=enc: var.set(self._texto(enc)),
                      font=f["boton"]).grid(row=2, column=1, padx=(10, 0))
            self.vars.append((fila, var))
        tk.Frame(lista, bg=PANEL, height=16).grid(row=len(self.vars), column=0)

        pie = tk.Frame(v, bg=FONDO)
        pie.pack(fill="x", padx=30, pady=16)
        Boton(pie, "Guardar y volver a evaluar", lambda: self.guardar(evaluar_de_nuevo=True), primario=True,
              font=f["boton"]).pack(side="right")
        Boton(pie, "Guardar", self.guardar, font=f["boton"]).pack(side="right", padx=10)
        tk.Label(pie, text=ruta.name, font=f["texto"], bg=FONDO, fg=TENUE).pack(side="left")

    @staticmethod
    def _texto(valor):
        if valor in (None, ""):
            return ""
        if isinstance(valor, list):
            return ", ".join(str(x) for x in valor)
        if isinstance(valor, dict):
            if "latitude" in valor:
                return f"{valor.get('latitude')}, {valor.get('longitude')}"
            if any(k in valor for k in ("streetAddress", "postalCode", "addressLocality")):
                from .cuestionario import _direccion_texto
                return _direccion_texto(valor)
            return json.dumps(valor, ensure_ascii=False)
        return str(valor)

    def guardar(self, evaluar_de_nuevo=False):
        for fila, var in self.vars:
            t = var.get().strip()
            enc = fila.get("valor_encontrado")
            if t and enc not in (None, "", []) and t == self._texto(enc):
                fila["valor_confirmado"] = enc  # el de la web, con su estructura original
                continue
            if fila["campo"] == "sameAs" and t:
                partes = [p for p in re.split(r"[\s,]+", t) if p]
                t = partes if len(partes) > 1 else partes[0]
            fila["valor_confirmado"] = t
        guardar_json(self.ruta, self.datos)
        self.v.destroy()
        self.app._escribir(f"✓ Datos guardados en {self.ruta.name}\n", "ok")
        if evaluar_de_nuevo:
            self.app._evaluar()


class DialogoClaves:
    """Claves de API de quien usa el programa (Anthropic para la IA y SE Ranking). Se guardan en el Administrador de
    credenciales de Windows, no en archivos ni en el .exe."""

    def __init__(self, app: Ventana, activar=None):
        from . import ia, seranking
        self.app, self.activar = app, activar
        v = self.v = tk.Toplevel(app.raiz)
        v.title("Claves de API")
        v.configure(bg=FONDO)
        v.geometry("700x480")
        v.transient(app.raiz)
        v.grab_set()
        f = app.f
        tk.Label(v, text="Claves de API", font=f["titulo"], bg=FONDO, fg=TEXTO).pack(pady=(22, 6))
        tk.Label(v, text="Cada persona usa sus propias claves y paga su propio uso. Se guardan en el Administrador de "
                         "credenciales de Windows de este ordenador, no en ningún archivo.", font=f["texto"], bg=FONDO,
                 fg=TENUE, wraplength=600, justify="center").pack(padx=30, pady=(0, 8))
        self.secciones = {
            "ia": self._seccion(ia, "IA para proponer FAQ (Anthropic)", "ANTHROPIC_API_KEY",
                                "Crear una clave en console.anthropic.com → API keys",
                                "https://console.anthropic.com/settings/keys", ia.comprobar_clave, self.app.v_ia),
            "ser": self._seccion(seranking, "Búsquedas y preguntas (SE Ranking)", "SERANKING_API_KEY",
                                 "La clave está en SE Ranking → API (icono API del menú de la izquierda). Ver seranking.com/api",
                                 "https://seranking.com/api/", None, self.app.v_ser),
        }
        if activar in self.secciones:
            self.secciones[activar]["entrada"].focus_set()

    def _seccion(self, modulo, titulo, variable, texto_enlace, url, comprobar, casilla):
        f = self.app.f
        marco = tk.Frame(self.v, bg=PANEL, highlightthickness=1, highlightbackground=BORDE)
        marco.pack(fill="x", padx=30, pady=8)
        tk.Label(marco, text=titulo, font=f["etiqueta"], bg=PANEL, fg=TEXTO).pack(anchor="w", padx=18, pady=(14, 2))
        enlace = tk.Label(marco, text=texto_enlace, font=f["texto"], bg=PANEL, fg=ACENTO, cursor="hand2")
        enlace.pack(anchor="w", padx=18)
        enlace.bind("<Button-1>", lambda e: webbrowser.open(url))
        fila = tk.Frame(marco, bg=PANEL)
        fila.pack(fill="x", padx=18, pady=(8, 4))
        caja = tk.Frame(fila, bg=CAMPO, highlightthickness=1, highlightbackground=BORDE)
        caja.pack(side="left", fill="x", expand=True)
        var = tk.StringVar()
        entrada = tk.Entry(caja, textvariable=var, show="•", font=f["texto"], bg=CAMPO, fg=TEXTO,
                           insertbackground=TEXTO, relief="flat")
        entrada.pack(fill="x", padx=10, pady=7)
        estado = tk.Label(marco, font=f["texto"], bg=PANEL, fg=TENUE, anchor="w")
        s = {"modulo": modulo, "variable": variable, "var": var, "entrada": entrada, "estado": estado,
             "comprobar": comprobar, "casilla": casilla}
        Boton(fila, "Borrar", lambda: self.borrar(s), font=f["boton"]).pack(side="right", padx=(8, 0))
        Boton(fila, "Guardar", lambda: self.guardar(s), primario=True, font=f["boton"]).pack(side="right", padx=(8, 0))
        entrada.bind("<Return>", lambda e: self.guardar(s))
        estado.pack(fill="x", padx=18, pady=(0, 14))
        self._estado(s)
        return s

    def _estado(self, s, texto=None, color=TENUE):
        if texto is None:
            g = s["modulo"].clave_guardada()
            if os.environ.get(s["variable"]):
                texto = f"Ahora se usa la clave de la variable {s['variable']}."
            else:
                texto = f"Hay una clave guardada (termina en …{g[-4:]})." if g else "No hay ninguna clave guardada."
        s["estado"].config(text=texto, fg=color)

    def guardar(self, s):
        clave = s["var"].get().strip()
        if not clave:
            return
        if s["comprobar"]:
            self._estado(s, "Comprobando la clave…")
            self.v.update()
            error = s["comprobar"](clave)
            if error:
                self._estado(s, error, ACENTO_HOVER)
                return
        try:
            s["modulo"].guardar_clave(clave)
        except Exception as ex:
            self._estado(s, f"No se ha podido guardar: {ex}", ACENTO_HOVER)
            return
        s["var"].set("")
        extra = "" if s["comprobar"] else " Se comprobará en la primera evaluación (así no se gastan créditos)."
        self._estado(s, "✓ Clave guardada." + extra, OK)
        s["casilla"].set(True)
        self.app._escribir("✓ Clave de API guardada.\n", "ok")

    def borrar(self, s):
        s["modulo"].guardar_clave(None)
        s["casilla"].set(False)
        self._estado(s)


def abrir(evaluar_main):
    Ventana(evaluar_main).ejecutar()
