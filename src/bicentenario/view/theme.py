"""Estilos compartidos por los paneles, las tablas y las ventanas auxiliares."""

from __future__ import annotations

from tkinter import font as tkfont
from tkinter import ttk

from bicentenario.view import palette as p


def apply_theme(root) -> ttk.Style:
    style = ttk.Style(root)
    if "clam" in style.theme_names():
        style.theme_use("clam")
    root.configure(background=p.WORKSPACE)

    families = tkfont.families(root)
    default = tkfont.nametofont("TkDefaultFont", root=root)
    family = p.FONT_FAMILY if p.FONT_FAMILY in families else default.actual("family")
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        tkfont.nametofont(name, root=root).configure(family=family, size=10)
    bold = (family, 10, "bold")
    line_height = default.metrics("linespace")

    style.configure(".", background=p.WHITE, foreground=p.INK, fieldbackground=p.WHITE,
                    bordercolor=p.BORDER, lightcolor=p.WHITE, darkcolor=p.WHITE,
                    focuscolor=p.SAPPHIRE, selectbackground=p.SAPPHIRE, selectforeground=p.WHITE)
    style.configure("TFrame", background=p.WHITE)
    style.configure("Workspace.TFrame", background=p.WORKSPACE)
    style.configure("Header.TFrame", background=p.HEADER)
    style.configure("Toolbar.TFrame", background=p.WHITE)
    style.configure("TLabel", background=p.WHITE, foreground=p.INK)
    style.configure("Muted.TLabel", background=p.WHITE, foreground=p.MUTED)
    style.configure("Section.TLabel", background=p.WHITE, foreground=p.INK, font=bold)
    style.configure("Title.TLabel", background=p.HEADER, foreground=p.WHITE,
                    font=(family, 19, "bold"))
    style.configure("HeaderMeta.TLabel", background=p.HEADER, foreground=p.HEADER_MUTED)
    style.configure("Metric.TLabel", background=p.WHITE, foreground=p.INK,
                    font=(family, 16, "bold"))
    style.configure("Warning.Metric.TLabel", foreground=p.WARNING)
    style.configure("Chip.TLabel", foreground=p.PRIMARY, background=p.WASH,
                    padding=(8, 4), font=bold)
    style.configure("Status.TLabel", background=p.WORKSPACE, foreground=p.MUTED, padding=(16, 5))
    style.configure("TLabelframe", background=p.WHITE, bordercolor=p.BORDER, borderwidth=1,
                    relief="solid", lightcolor=p.WHITE, darkcolor=p.WHITE)
    style.configure("TLabelframe.Label", background=p.WHITE, foreground=p.INK, font=bold)
    style.configure("TNotebook", background=p.WORKSPACE, bordercolor=p.BORDER, tabmargins=(0, 0, 0, 0))
    style.configure("TNotebook.Tab", background=p.WORKSPACE, foreground=p.MUTED,
                    padding=(14, 6), font=bold)
    style.map("TNotebook.Tab", background=[("selected", p.WHITE), ("active", p.HOVER)],
              foreground=[("selected", p.PRIMARY)])

    for name, base, foreground, hover, pressed, border, padding in (
        ("TButton", p.SHEET, p.INK, p.HOVER, p.WASH, p.BORDER, (10, 5)),
        ("Accent.TButton", p.PRIMARY, p.WHITE, p.HOVER_DARK, p.HEADER, p.PRIMARY, (12, 5)),
        ("Tool.TButton", p.SHEET, p.INK, p.HOVER, p.WASH, p.BORDER, (7, 4)),
    ):
        style.configure(name, background=base, foreground=foreground, bordercolor=border,
                        lightcolor=base, darkcolor=base, relief="flat", padding=padding)
        background = [("disabled", p.DISABLED_BG), ("pressed", pressed), ("active", hover)]
        style.map(name, background=background, lightcolor=background, darkcolor=background,
                  bordercolor=[("focus", p.SAPPHIRE), ("disabled", p.BORDER)],
                  foreground=[("disabled", p.DISABLED_FG)])
    style.configure("TCheckbutton", background=p.WHITE, foreground=p.INK)
    style.map("TCheckbutton", background=[("active", p.WHITE)],
              indicatorcolor=[("selected", p.PRIMARY)], foreground=[("disabled", p.DISABLED_FG)])

    style.configure("TEntry", padding=(6, 4))
    style.map("TEntry", bordercolor=[("focus", p.SAPPHIRE)], fieldbackground=[("disabled", p.FIELD_DISABLED)])
    style.configure("TCombobox", background=p.SHEET, arrowcolor=p.INK, padding=(6, 4))
    style.map("TCombobox", fieldbackground=[("disabled", p.FIELD_DISABLED), ("readonly", p.WHITE)],
              selectbackground=[("readonly", p.WHITE)], selectforeground=[("readonly", p.INK)],
              foreground=[("disabled", p.DISABLED_FG)], bordercolor=[("focus", p.SAPPHIRE)],
              background=[("active", p.HOVER), ("disabled", p.DISABLED_BG)])
    root.option_add("*TCombobox*Listbox.background", p.WHITE)
    root.option_add("*TCombobox*Listbox.foreground", p.INK)
    root.option_add("*TCombobox*Listbox.selectBackground", p.SAPPHIRE)
    root.option_add("*TCombobox*Listbox.selectForeground", p.WHITE)

    style.configure("Horizontal.TScale", background=p.PRIMARY, troughcolor=p.GRID_MAJOR,
                    bordercolor=p.BORDER, lightcolor=p.PRIMARY, darkcolor=p.PRIMARY,
                    sliderlength=16, sliderthickness=13)
    style.map("Horizontal.TScale", background=[("active", p.HOVER_DARK)])
    for orient in ("Vertical", "Horizontal"):
        name = f"{orient}.TScrollbar"
        style.configure(name, background=p.BORDER, troughcolor=p.SHEET, bordercolor=p.SHEET,
                        lightcolor=p.BORDER, darkcolor=p.BORDER, arrowcolor=p.MUTED, arrowsize=11)
        style.map(name, background=[("active", p.SKY)])

    style.configure("Treeview", rowheight=line_height + 9, borderwidth=1, relief="flat")
    style.map("Treeview", background=[("selected", p.SAPPHIRE)], foreground=[("selected", p.WHITE)])
    style.configure("Treeview.Heading", background=p.SHEET, foreground=p.INK, relief="flat",
                    bordercolor=p.BORDER, lightcolor=p.SHEET, darkcolor=p.SHEET,
                    padding=(7, 6), font=bold)
    style.map("Treeview.Heading", background=[("active", p.HOVER)])
    return style


def style_result_rows(tree) -> None:
    """Da contraste a las filas y destaca los umbrales altos sin llenar la tabla de color."""
    tree.tag_configure("alternate", background=p.ALTER_ROW)
    tree.tag_configure("near", foreground=p.WARNING)
    tree.tag_configure("exceeded", foreground=p.WARNING, background=p.WARNING_SURFACE)


def result_row_tags(index: int, level: str) -> tuple[str, ...]:
    if level == "exceeded":
        return (level,)
    return (("alternate", level) if index % 2 else (level,))
