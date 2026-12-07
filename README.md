# Alcantarillado de Ciudad Bicentenario

Aplicación de escritorio en Python para simular el tránsito de agua en la red de Ciudad Bicentenario en Cartagena. El caso del docente contiene 46 nodos, 59 tuberías, ocho fuentes y un sumidero en Punta Canoa.

## Ejecutar en Windows

Abra esta carpeta en PyCharm y seleccione el entorno virtual del proyecto. La interfaz usa PySide6 para las ventanas y el grafo, y PyQtGraph para las gráficas. Se comprobó con Python 3.14.3. Desde la terminal de PyCharm:

~~~powershell
python -m pip install -r requirements.txt
python main.py
~~~

La interfaz anterior se abre con python main.py --tk si el intérprete incluye Tkinter.

La ventana carga automáticamente el Excel de la carpeta de datos. También puede abrir un Excel del mismo formato o una carpeta con los cinco CSV. El plano es un esquema de conectividad y las longitudes reales se consultan en la ficha.

Activa **Animar flujo** en la barra del grafo para ver pulsos en las tuberías con agua en tránsito. Su movimiento indica el sentido del flujo. El color de la tubería sigue indicando la demanda respecto de su capacidad.

## Demostración

1. Seleccione **2 — Light rain (10 mm/h)**, duración **120 min** e intervalo **1 min**. Pulse **Iniciar**.
2. Active **Solo sobrecargas**, seleccione **P31** y pulse **Ir al pico**. Aparece el minuto 1 y la ficha muestra la demanda, el transporte, la capacidad y los volúmenes. El porcentaje y el color representan demanda nueva relativa a capacidad.
3. Busque **P25** y active **Conexiones**. Los halos azul y violeta muestran los tramos aguas arriba y aguas abajo. La gráfica de caudal se actualiza al seleccionar la tubería. Haz clic sobre la gráfica o mueve la línea de tiempo para consultar otro instante. Si la demanda es muy alta, desmarca **Demanda** para ver mejor el transporte y el límite de capacidad.
4. Pulse **Comparar escenarios**, escoja **2** y **5** y pulse **Comparar**. Revise los volúmenes descargados y retenidos además de los picos. Cierre la comparación y exporte el reporte de la última simulación.
5. Consulte el balance en el TXT y filtre el historial CSV por **P31** y paso **1**. La fila corresponde al instante que muestra la ficha. El escenario de 10 mm/h alcanza 15 sobrecargas en esta corrida.

## Archivos del reporte

| Archivo | Contenido |
|---|---|
| reporte.txt | Escenario, pico y minuto por tubería, sobrecargas, volúmenes y balance |
| resumen.csv | Indicadores y volúmenes totales y pendientes |
| tuberias_criticas.csv | Máximo, minuto del pico y estado |
| historial_utilizacion.csv | Instante, utilización, demanda, transporte, capacidad y volúmenes por tubería |
| comparacion_escenarios.csv | Diferencia de utilización máxima por tubería |
| volumenes_escenarios.csv | Lluvia, descarga, retención y tránsito final de los dos escenarios |

Los dos archivos de comparación se incluyen cuando los escenarios y parámetros de la última comparación corresponden a la simulación que se exporta. La retención atribuida a una tubería es agua en el pozo de origen. En el balance se suma el almacenamiento de cada pozo una sola vez.

## Pruebas y documentación

~~~powershell
python -m pip install -r requirements-dev.txt
python -m pytest -q
~~~

- [Informe técnico y comprobaciones](docs/informe_tecnico/informe.md)
- [Supuestos de la simulación](docs/supuestos.md)
- [Descripción de estructuras y algoritmos](docs/informe_tecnico/parte_a_estructuras_y_algoritmos.md)
- [Evidencias de la demostración](docs/evidencias)
