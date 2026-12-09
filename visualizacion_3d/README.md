# Maqueta de alcantarillado de Ciudad Bicentenario

Abre `Maqueta_Bicentenario.blend` en Blender 4.5 LTS para inspeccionar o editar la red modelada. Los diámetros visuales se amplían para facilitar la lectura. La geometría es esquemática y el inspector del visor muestra los valores originales del Excel.

## Abrir el visor

En Qt, **Simulación → Ver en 3D** abre el visor con la red cargada. Si hay una
corrida, se copia su historial y se abre en el instante que muestra Qt.
**Actualizar vista 3D** envía la red y el instante actuales a la misma ventana.

Para generar el ejecutable, abre el proyecto Unity y elige
**Bicentenario → Compilar visor Windows**. Qt busca
`visualizacion_3d/unity/Build/Bicentenario.exe`. Si guardas la compilación en
otra carpeta, define `BICENTENARIO_VIEWER` con la ruta del ejecutable.

### Abrir desde el editor de Unity

1. Añade la carpeta `visualizacion_3d/unity` en Unity Hub y ábrela con Unity 6.3 LTS.
2. Selecciona **Bicentenario → Abrir maqueta**. El editor crea la escena y entra en modo de juego.
3. Selecciona una lluvia con las flechas y pulsa **Iniciar**. Puedes pausar y arrastrar el tiempo, o buscar `P12` y acercarte al tramo. Usa botón derecho para orbitar, botón central para desplazar y rueda para acercar.
4. En **Datos** puedes cargar un Excel o una carpeta CSV, ver los avisos y exportar el último escenario. En **Comparar** puedes contrastar dos escenarios con la duración y el paso indicados en Simulación.

Unity busca primero el Python de `.venv` en la raíz del repositorio. Para cambiarlo, define `BICENTENARIO_PYTHON` antes de abrir el editor. Abre el proyecto de Unity dentro del repositorio. Si lo mueves, define `BICENTENARIO_ROOT` con la ruta a la raíz antes de abrirlo. El lector de Excel necesita `openpyxl`.

## Conectar la hidráulica definitiva

`puente.py` reutiliza el cargador, los escenarios, el simulador, las comparaciones y los reportes de la aplicación de escritorio. Para ver el formato JSON, ejecuta `python -B visualizacion_3d/puente.py run --scenario 5 --duration 10 --interval 1` desde la raíz.

`hidraulica_provisional.py` concentra la estimación visual. El proveedor recibe el dataset y el paso, y devuelve una función que recibe cada snapshot. Cuando el backend publique profundidades y reboses, cambia el proveedor que importa `puente.py` y desactiva el indicador provisional de `network()`. Conserva las claves del contrato:

- Tubería: `id`, `utilization`, `offered_m3_s`, `depth_fraction` y `spill_strength`. La profundidad se expresa como fracción de su diámetro entre 0 y 1. El rebose es una intensidad visual de 0 a 1 y se dibuja en la boca de entrada del tramo en corte.
- Pozo: `id`, `depth_fraction` y `spill_strength`. Normaliza la profundidad contra la altura efectiva del pozo y convierte el caudal de rebose a una intensidad visual entre 0 y 1.

El visor muestra rebose simulado en la entrada de cada tramo cuando su caudal ofrecido supera su propio Qmax. La intensidad visual aumenta con el exceso relativo y se limita a 1. El llenado y el rebose de los pozos conservan su estimación provisional. Para observar el efecto en una tubería, ejecuta el escenario 5, busca `P12` y mantén desactivada la opción **Superficie**. La intensidad de lluvia y la utilización provienen de los escenarios y cálculos del proyecto.

## Regenerar el modelo

Ejecuta `puente.py load` y guarda su JSON. Pasa ese archivo a Blender en modo de fondo con `--python visualizacion_3d/modelar_blender.py -- red.json visualizacion_3d/Maqueta_Bicentenario.blend visualizacion_3d/unity/Assets/Resources/Tapa.fbx`. Esto actualiza la maqueta y la tapa de fundición usada en Unity.
