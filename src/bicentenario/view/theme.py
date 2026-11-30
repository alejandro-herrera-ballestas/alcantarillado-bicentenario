"""Estilo de toda la interfaz con la paleta turquesa y zafiro (ver ``palette.py``).

``apply_theme(root)`` se llama una sola vez, al crear la ventana principal, antes de
construir los paneles. Usa el tema «clam» de ttk porque es el que deja cambiar los
colores de botones, tablas y barras en todos los sistemas operativos.

Estilos propios (se usan con ``style="..."``):
    Accent.TButton   botón principal (azul oscuro), por ejemplo «Iniciar»
    Tool.TButton     botón pequeño de la barra del grafo (+, −, Ajustar)
    Muted.TLabel     texto secundario
    Status.TLabel    barra de estado
"""

from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

from bicentenario.view import palette as p


def apply_theme(root) -> ttk.Style:
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:                 # sin el tema clam se queda con el del sistema
        pass
    root.configure(background=p.MINT)
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        try:
            tkfont.nametofont(name).configure(size=9)
        except tk.TclError:
            pass
    try:
        bold = tkfont.nametofont("TkDefaultFont").copy()
        bold.configure(weight="bold")
        # Tk borra una fuente con nombre cuando el objeto Font se destruye: se guarda en la ventana
        # para que siga existiendo mientras la ventana esté abierta.
        root._bold_font = bold
    except tk.TclError:
        bold = None

    # --- base
    style.configure(".", background=p.MINT, foreground=p.NAVY, fieldbackground=p.WHITE,
                    bordercolor=p.SKY, lightcolor=p.MINT, darkcolor=p.MINT,
                    troughcolor=p.AQUA, focuscolor=p.SKY, selectbackground=p.SAPPHIRE,
                    selectforeground=p.WHITE)
    style.configure("TFrame", background=p.MINT)
    style.configure("TLabel", background=p.MINT, foreground=p.NAVY)
    style.configure("Muted.TLabel", background=p.MINT, foreground=p.MUTED)
    style.configure("Status.TLabel", background=p.AQUA, foreground=p.NAVY, padding=(8, 3))
    style.configure("TLabelframe", background=p.MINT, bordercolor=p.SKY, relief="solid",
                    lightcolor=p.MINT, darkcolor=p.MINT)
    label_font = {"font": bold} if bold is not None else {}
    style.configure("TLabelframe.Label", background=p.MINT, foreground=p.NAVY, **label_font)

    # --- botones
    for name, base, hover, pressed, pad in (
            ("TButton", p.SAPPHIRE, p.HOVER, p.NAVY, (12, 5)),
            ("Accent.TButton", p.NAVY, p.HOVER_DARK, p.SAPPHIRE, (12, 5)),
            ("Tool.TButton", p.AQUA, p.SKY, p.SAPPHIRE, (8, 3))):
        text = p.NAVY if name == "Tool.TButton" else p.WHITE
        style.configure(name, background=base, foreground=text, bordercolor=base, lightcolor=base,
                        darkcolor=base, focuscolor=p.AQUA, padding=pad, relief="flat")
        style.map(name,
                  background=[("disabled", p.DISABLED_BG), ("pressed", pressed), ("active", hover)],
                  lightcolor=[("disabled", p.DISABLED_BG), ("pressed", pressed), ("active", hover)],
                  darkcolor=[("disabled", p.DISABLED_BG), ("pressed", pressed), ("active", hover)],
                  bordercolor=[("disabled", p.DISABLED_BG)],
                  foreground=[("disabled", p.DISABLED_FG)]
                  + ([("pressed", p.WHITE)] if name == "Tool.TButton" else []))
    style.configure("TCheckbutton", background=p.MINT, foreground=p.NAVY)
    style.map("TCheckbutton", background=[("active", p.MINT)], foreground=[("disabled", p.DISABLED_FG)])

    # --- campos de texto y lista desplegable
    style.configure("TEntry", fieldbackground=p.WHITE, foreground=p.NAVY, bordercolor=p.SKY,
                    lightcolor=p.WHITE, darkcolor=p.WHITE, padding=3)
    style.map("TEntry", bordercolor=[("focus", p.SAPPHIRE)],
              fieldbackground=[("disabled", p.FIELD_DISABLED)], foreground=[("disabled", p.DISABLED_FG)])
    style.configure("TCombobox", fieldbackground=p.WHITE, background=p.AQUA, foreground=p.NAVY,
                    arrowcolor=p.NAVY, bordercolor=p.SKY, lightcolor=p.WHITE, darkcolor=p.WHITE,
                    padding=3)
    style.map("TCombobox", fieldbackground=[("disabled", p.FIELD_DISABLED), ("readonly", p.WHITE)],
              foreground=[("disabled", p.DISABLED_FG)], bordercolor=[("focus", p.SAPPHIRE)],
              background=[("active", p.SKY), ("disabled", p.DISABLED_BG)],
              arrowcolor=[("disabled", p.DISABLED_FG)])
    root.option_add("*TCombobox*Listbox.background", p.WHITE)
    root.option_add("*TCombobox*Listbox.foreground", p.NAVY)
    root.option_add("*TCombobox*Listbox.selectBackground", p.SAPPHIRE)
    root.option_add("*TCombobox*Listbox.selectForeground", p.WHITE)

    # --- barra deslizante del tiempo y barras de desplazamiento
    style.configure("Horizontal.TScale", background=p.MINT, troughcolor=p.AQUA, bordercolor=p.SAPPHIRE,
                    lightcolor=p.MINT, darkcolor=p.MINT)
    for orient in ("Vertical", "Horizontal"):
        name = f"{orient}.TScrollbar"
        style.configure(name, background=p.SKY, troughcolor=p.MINT, bordercolor=p.MINT,
                        lightcolor=p.SKY, darkcolor=p.SKY, arrowcolor=p.NAVY)
        style.map(name, background=[("active", p.SAPPHIRE), ("disabled", p.DISABLED_BG)],
                  lightcolor=[("active", p.SAPPHIRE)], darkcolor=[("active", p.SAPPHIRE)])

    # --- tablas
    style.configure("Treeview", background=p.WHITE, fieldbackground=p.WHITE, foreground=p.NAVY,
                    bordercolor=p.SKY, lightcolor=p.WHITE, darkcolor=p.WHITE, rowheight=22)
    style.map("Treeview", background=[("selected", p.SAPPHIRE)], foreground=[("selected", p.WHITE)])
    heading_font = {"font": bold} if bold is not None else {}
    style.configure("Treeview.Heading", background=p.SAPPHIRE, foreground=p.WHITE, relief="flat",
                    bordercolor=p.SAPPHIRE, lightcolor=p.SAPPHIRE, darkcolor=p.SAPPHIRE,
                    padding=(6, 4), **heading_font)
    style.map("Treeview.Heading", background=[("active", p.NAVY)])
    return style