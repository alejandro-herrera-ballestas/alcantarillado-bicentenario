# Simulación de la red de alcantarillado de Ciudad Bicentenario

## Objetivo y datos

La aplicación representa la red dirigida hasta Punta Canoa y permite comparar la utilización de sus tuberías en cinco escenarios académicos, de 0 a 100 mm/h. El dataset del docente aporta 46 nodos, 59 tuberías, un área de 388 ha, un coeficiente de escorrentía de 0,75 y capacidades máximas ya calculadas.

## Diseño y estructuras

La carga valida el Excel o los [CSV equivalentes](../../data/csv) y construye el grafo. El grafo guarda listas de adyacencia de entrada y salida e indexa nodos y tuberías en tablas hash propias. BFS usa la cola propia. DFS y la reconstrucción de caminos usan la pila. Cada tubería tiene una cola de tránsito y el historial se conserva en una lista doblemente enlazada. La interfaz navega los estados del historial y los reportes los usan para exportar las mismas mediciones.

El dibujo aplica capas y un orden por baricentro para reducir cruces. Las tuberías paralelas se separan en el dibujo conservando sus nodos de origen y destino. La ficha permite consultar una tubería o un nodo. El resaltado aguas arriba sigue las adyacencias entrantes y el de aguas abajo sigue las salientes.

## Modelo de simulación

Cada fuente recibe 48,5 ha. El método racional calcula el aporte como **0,00278 × C × I × A** en m³/s. El algoritmo convierte el caudal a volumen con la duración de cada paso, limita el transporte según la capacidad dada por el docente y conserva el remanente en los pozos. La velocidad nominal de 1 m/s y la longitud determinan los pasos de tránsito. La utilización transportada es el caudal transportado dividido por la capacidad, en porcentaje. La demanda relativa se calcula con el caudal solicitado y permite identificar sobrecarga cuando supera el 100 %.

## Resultados de referencia

Corridas de 120 minutos con intervalo de 1 minuto. Los volúmenes se expresan en m³ y se muestran redondeados a dos decimales.

| Lluvia (mm/h) | Lluvia acumulada | Descargado | Retenido en pozos | En tránsito al final | Tuberías sobrecargadas |
|---:|---:|---:|---:|---:|---:|
| 0 | 0,00 | 0,00 | 0,00 | 0,00 | 0 |
| 10 | 58.246,56 | 1.432,96 | 55.715,08 | 1.098,52 | 15 |
| 30 | 174.739,68 | 1.432,96 | 172.208,20 | 1.098,52 | 15 |
| 60 | 349.479,36 | 1.432,96 | 346.947,88 | 1.098,52 | 15 |
| 100 | 582.465,60 | 1.432,96 | 579.934,12 | 1.098,52 | 15 |

En estas corridas los escenarios lluviosos descargan el mismo volumen durante el intervalo de estudio. El contraste se observa en la demanda y en el crecimiento del volumen retenido. A 10 mm/h, P31, P39 y P43 presentan los picos más altos.

## Validación

- La carga del Excel y de los CSV produjo el mismo grafo y los mismos 121 instantes en cada uno de los cinco escenarios. BFS y DFS recorren el grafo propio. En el caso del nodo 1, ambos recorridos alcanzan el sumidero por 1 → C → 31.
- Los cinco casos cerraron el balance de masa. La desviación máxima registrada fue 6,98 × 10⁻¹⁰ m³. El verificador detecta errores locales aunque se conserve el total de la red. Las corridas lluviosas con intervalo de un minuto descargaron por primera vez en el minuto 12.
- En el escenario 2, el pico de P25 aparece en el minuto 51. La ficha, la gráfica y el CSV muestran **227,70 % de demanda** y **100,00 % de utilización transportada**.
- La interfaz permite cancelar una corrida larga sin reemplazar el último resultado completo. Para acotar el uso de memoria, una operación admite hasta 500.000 estados de nodos y tuberías. En una comparación se cuentan los dos historiales.

## Conclusiones y límites

El modelo muestra la propagación del agua, la sobrecarga relativa y la distribución del volumen dentro de la red. Usa una intensidad constante por escenario, velocidad nominal y un reparto proporcional a la capacidad en las bifurcaciones. El almacenamiento en pozos es una simplificación académica que permite seguir contabilizando el agua retenida. El esquema del grafo muestra conexiones y sentidos de flujo.

Para la sustentación, use el [recorrido de demostración](../../README.md#demostración) y las [capturas](../evidencias).
