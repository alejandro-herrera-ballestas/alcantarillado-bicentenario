# Alcantarillado de Ciudad Bicentenario

Aplicación de escritorio en Python para simular el tránsito de agua en la red de Ciudad Bicentenario en Cartagena. El caso del docente contiene 46 nodos, 59 tuberías, ocho fuentes y un sumidero en Punta Canoa.

## Ejecutar en Windows

Abra esta carpeta en PyCharm y seleccione el entorno virtual del proyecto. La interfaz usa PySide6 para las ventanas y el grafo, y PyQtGraph para las gráficas. Se comprobó con Python 3.14.3. Desde la terminal de PyCharm:

~~~powershell
python -m pip install -r requirements.txt
python main.py
~~~

La interfaz anterior se abre con python main.py --tk si el intérprete incluye Tkinter.

La ventana carga automáticamente el Excel de la carpeta de datos. Para ejecutar el mismo caso en CSV, pulse **Abrir CSV** y seleccione [data/csv](data/csv). Los cinco archivos se derivan del Excel del docente. El plano es un esquema de conectividad. La ficha muestra las longitudes reales de las tuberías.

Activa **Animar flujo** en la barra del grafo para ver pulsos en las tuberías con agua en tránsito. Su movimiento indica el sentido del flujo. La vista **Uso transportado actual** colorea el grafo según caudal transportado dividido por capacidad. **Demanda actual** usa el caudal solicitado en el mismo instante. **Picos del escenario** resalta las tuberías cuya demanda superó su capacidad durante la corrida.

Puede seleccionar un nodo en el grafo o escribir **nodo 31** para consultar el sumidero en la ficha **Nodo**. Escriba **P25** para encontrar una tubería. Dos tuberías entre los mismos nodos tienen trazos separados para poder seleccionarlas individualmente.

La interfaz calcula en segundo plano las corridas y comparaciones que requieren 40.000 estados de nodos y tuberías o más. En ese caso muestra un avance y permite cancelar. El límite de 500.000 estados por operación protege la memoria. Una comparación cuenta los dos historiales.

## Demostración

1. Seleccione **2 — Light rain (10 mm/h)**, duración **120 min** e intervalo **1 min**. Pulse **Iniciar**.
2. Busque **P25** y pulse **Ir al pico**. En el minuto 51, la ficha y la gráfica muestran **227,70 % de demanda** y **100,00 % de uso transportado**. La tabla muestra los máximos observados hasta el minuto del reloj. La columna **Mapa** refleja el color de cada tubería según la vista del grafo.
3. Active **Conexiones** para ver los tramos aguas arriba y aguas abajo. Haz clic sobre la gráfica o mueve la línea de tiempo para consultar otro instante. Si la demanda es muy alta, desmarca **Demanda** para ver mejor el transporte y el límite de capacidad.
4. Abra **Comparación** desde la barra lateral, escoja **2** y **5** y pulse **Comparar**. Revise los volúmenes descargados y retenidos además de los picos. Abra **Reportes** y exporte la última simulación.
5. Consulte el balance en el TXT y filtre el historial CSV por **P25** y paso **51**. La fila corresponde al instante que muestra la ficha. En esta corrida, 15 tuberías tienen picos de demanda superiores a su capacidad.

## Archivos del reporte

| Archivo | Contenido |
|---|---|
| reporte.txt | Escenario, pico y minuto por tubería, sobrecargas, volúmenes y balance |
| resumen.csv | Indicadores y volúmenes totales y pendientes |
| tuberias_criticas.csv | Demanda máxima, utilización transportada en el mismo instante, minuto y estado |
| historial_utilizacion.csv | Instante, porcentaje de demanda, porcentaje transportado, caudales, capacidad y volúmenes por tubería |
| comparacion_escenarios.csv | Diferencia de demanda máxima por tubería |
| volumenes_escenarios.csv | Lluvia, descarga, retención y tránsito final de los dos escenarios |

Los dos archivos de comparación se incluyen cuando los escenarios y parámetros de la última comparación corresponden a la simulación que se exporta. La retención atribuida a una tubería es agua en el pozo de origen. En el balance se suma el almacenamiento de cada pozo una sola vez.

Cada exportación TXT/CSV crea su propia carpeta. Las columnas históricas `utilizacion_pct` y `max_utilizacion_pct` conservan el porcentaje de demanda para permitir que se sigan leyendo los CSV anteriores. Los archivos nuevos incluyen columnas explícitas para demanda y utilización transportada.

## Pruebas y documentación

~~~powershell
python -m pip install -r requirements-dev.txt
python -m pytest -q
~~~

- [Informe técnico y comprobaciones](docs/informe_tecnico/informe.md)
- [Supuestos de la simulación](docs/supuestos.md)
- [Descripción de estructuras y algoritmos](docs/informe_tecnico/parte_a_estructuras_y_algoritmos.md)
- Evidencias de la demostración. [Red en el minuto 15](docs/evidencias/01-red-minuto-15.png) · [P25 en el minuto 51](docs/evidencias/02-p25-minuto-51.png) · [Consulta de la PTAR](docs/evidencias/03-nodo-ptar.png) · [Comparación](docs/evidencias/04-comparacion.png) · [Exportación](docs/evidencias/05-reportes.png)
## Distribución de Windows

En Windows x64, instala el empaquetador con `python -m pip install PyInstaller==6.22.3`. Genera el visor desde **Bicentenario → Compilar visor Windows** en Unity y ejecuta `powershell -File scripts/build_windows.ps1` desde la raíz. El resultado queda en `dist-windows/CiudadBicentenario`. Comparte esa carpeta completa, incluidos `_internal` y `visor3d`, y abre `CiudadBicentenario.exe` después de extraerla.
