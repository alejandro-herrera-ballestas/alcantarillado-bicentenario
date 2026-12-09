"""
Abre la ventana y carga automáticamente ``data/DataSetBicentenario.xlsx`` si existe.
"""
# Juan Primera - 6902510051
# Ismael Caro - 6902510042
# Alejandro Herrera - 6902510014


import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))      # para poder hacer "import bicentenario"
DATA_ROOT = Path(getattr(sys, "_MEIPASS", ROOT)) / "data"


def main() -> None:
    if sys.argv[1:2] == ["--bridge"]:
        from visualizacion_3d.puente import main as bridge_main

        raise SystemExit(bridge_main(sys.argv[2:]))

    if "--tk" not in sys.argv[1:]:
        try:
            from bicentenario.qt_view.window import run
        except ModuleNotFoundError as exc:
            if exc.name not in {"PySide6", "pyqtgraph"}:
                raise
            raise SystemExit("Instala las dependencias con python -m pip install -r requirements.txt "
                             "o ejecuta python main.py --tk.") from exc
        raise SystemExit(run(DATA_ROOT / "DataSetBicentenario.xlsx"))

    import tkinter as tk

    from bicentenario.view.main_window import MainWindow

    root = tk.Tk()
    MainWindow(root, default_data=DATA_ROOT / "DataSetBicentenario.xlsx")
    root.mainloop()


if __name__ == "__main__":
    main()
