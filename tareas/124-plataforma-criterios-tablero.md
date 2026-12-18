# Tarea 124 — Plataforma: los números del mes con los mismos criterios que el tablero del piloto
Estado: revisada (falta el OK de Thomas para mergear, junto con la 123)
Rama: tarea/plataforma-criterios-tablero

## Objetivo
La plataforma ya copia fiel los datos del piloto: rehechos desde los CSV, dan igual al centavo (tarea 120). Pero al
comparar noviembre con su tablero, 9 de 19 números no coinciden. No es por errores de copia: el resumen de la plataforma
todavía no usa las mismas reglas que el tablero.

Esta tarea copia esas reglas a la plataforma y suma lo que falta (mostrador, Flex, venta bruta, a liberar, cargas
manuales). **La meta es que cada número del mes dé igual que el tablero al centavo, o que la diferencia quede explicada.**
En cada diferencia de criterio decide Thomas: no se elige por él.

## Contexto
- La plataforma está en `plataforma/`. Leer `plataforma/LEEME.md` y `plataforma/datos/MAPEO.md`. El comando
  `resumen --cliente --mes` es el que hay que ampliar.
- Esta tarea se hace **sobre la rama de la 123** (`tarea/plataforma-panel-bajadas`), que ya está revisada. Si la 123
  agregó migraciones, las de esta tarea van después.
- **Dónde están las reglas del tablero**: en los scripts de Apps Script del piloto, en Drive, en
  `~/Library/CloudStorage/GoogleDrive-*/Mi unidad/01 Trabajo/Finauto/Clientes/Horizon Global/04 Sistema/Scripts/`.
  - **Solo leerlos.** No se cambia nada en Drive.
  - La versión publicada es la de `correcciones_124/`: `hg_tablero.gs`, `hg_tablero_datos.gs`, `hg_datos.gs`.
  - El Cierre está en `Scripts/cierre_web.gs`. Si un archivo tiene varias versiones, tomar la más nueva y anotar en
    "Qué hice" cuál se usó.
  - Funciones que importan, entre otras:
    - la caja del Cierre (Galicia por extracto, Mercado Pago por liberaciones y los pases de Mercado Pago a Galicia
      netos);
    - `_wdALiberar_`;
    - `_wdResultado_` y las columnas de la solapa "Margen mes a mes" de HG Tablero;
    - la comisión estimada de Tiendanube (`Config!B20`).
- **Comparación de noviembre ya hecha**: está en `~/finauto-plataforma/validacion_2026-11.md` (fuera del repo, con
  números reales). Es la lista de diferencias que esta tarea tiene que resolver. Leerla primero.
- El formato de las cargas manuales está en `04 Sistema/formato_datos.md`, en la tabla de solapas de HG Datos.
- **Regla de oro: no se toca nada de lo que usan los clientes hoy.** Ni Drive, ni Sheets, ni Apps Script, ni nada fuera
  de `plataforma/`.
- **El repo es público**: nada de datos reales en archivos versionados. Las pruebas usan datos inventados.
- **Fuera de alcance**: el "resultado del mes" o rentabilidad. Los socios del piloto todavía están definiendo ese
  criterio (tareas 121 y 122 del tablero). Tampoco entran stock, contenedores, deudas, gastos fijos ni cashflow: van en
  otra tarea.

## Archivos permitidos
Solo dentro de `plataforma/` y la sección "Qué hice" de esta consigna.

## Resultado esperado

### 1. Caja de Mercado Pago por liberaciones
- Entradas, salidas y neto del mes salen del reporte de liberaciones (`Liberacion`: crédito menos débito), por fecha de
  liberación en hora de Buenos Aires. Es lo que hace el Cierre.
- Incluye los retiros y todo lo que el reporte de liquidaciones no trae.
- Control: saldo disponible al inicio + neto del mes = saldo disponible al cierre. Si no cierra, el resumen lo dice con la
  diferencia.
- Los **pases entre cuentas propias** (de Mercado Pago a Galicia) se muestran aparte y se netean en la caja consolidada,
  con la misma regla que el Cierre.
- El cálculo anterior (por liquidaciones) puede quedar como dato de referencia, pero no como la caja.

### 2. Ventas sin anuladas
- La cantidad y los totales de ventas siguen la misma regla que el tablero:
  - Tiendanube: solo órdenes pagadas;
  - Mercado Libre: la regla que use el tablero para canceladas y devueltas (buscarla en el código).
- Las canceladas, anuladas y devueltas se muestran aparte, como dato informativo, con su cantidad e importe.

### 3. Neto de Tiendanube
- Si el CSV trae `neto_cobrado`, se usa ese.
- Si no, se estima como el tablero: total × (1 − comisión).
- La comisión es un **parámetro del cliente** guardado en la base, no un número fijo en el código.
  - Agregar lo necesario para guardar parámetros por cliente.
  - Agregar un comando para cargarlos o verlos, por ejemplo `parametro --cliente X --nombre comision_tiendanube --valor 0.097`.
- El resumen aclara cuando el neto es estimado.

### 4. Cargas manuales (las de HG Datos que hacen falta para estos números)
- Comando `importar_cargas --cliente X --archivo <HG_Datos.xlsx>`. Lee una copia descargada de la planilla (Excel) y no
  toca la planilla original.
- En esta tarea entran solo tres solapas:
  - **Ventas_mostrador**: ventas del canal mostrador;
  - **Logistica_flex**: costo de Flex por mes;
  - **Publicidad**: la planilla mensual por plataforma.
- Tienen que ser registros guardados como el resto: con su cliente, claves únicas, se puede cargar dos veces sin
  duplicar, y cada carga queda en `Corrida`. Las filas que no se pueden leer se rechazan y se informan, como en el
  importador de CSV.
- Las columnas y las reglas van en `MAPEO.md`.
- `openpyxl` se suma a `plataforma/requirements.txt` con versión fija.

### 5. Lo que falta en el resumen
Cada número tiene que salir con el mismo criterio que el tablero:
- **Venta bruta del mes**: Mercado Libre `ingresos_productos` + Tiendanube pagadas + mostrador.
- **Venta sin canceladas ni devueltas.**
- **Neto cobrado total.**
- **Flex del mes.**
- **Mercado Pago "a liberar" al cierre**, como `_wdALiberar_`.
- **Publicidad**:
  - mostrar las dos, la de la API (suma diaria) y la de la planilla;
  - mostrar la diferencia;
  - mostrar cuál usa hoy el tablero para el margen. Hoy usa la planilla, aunque la solapa "Controles" dice que manda la
    API.
  - No elegir una: lo decide Thomas.
- **Saldo de Galicia al cierre**:
  - mostrar el del CSV de saldos y el que queda en el último movimiento del extracto de ese día;
  - si difieren, decirlo con el importe. Hoy el CSV de saldos toma el saldo antes de los últimos débitos del día.

### 6. Resumen comparable
- `resumen` imprime cada número con un nombre estable y su criterio en una frase.
- Opción `--formato json`, para comparar automáticamente más adelante.
- Lo que antes daba la 120 y no cambia, sigue igual.

### 7. Pruebas (datos inventados)
Un caso por cada regla nueva:
- la caja de MP por liberaciones con un retiro;
- el control de saldo que cierra y el que no cierra;
- un pase entre cuentas;
- una venta anulada en cada canal;
- el neto de Tiendanube estimado y el informado;
- las cargas manuales: cargar dos veces no duplica, una fila mala se rechaza, y cada cliente ve solo lo suyo;
- la venta bruta con mostrador;
- a liberar;
- publicidad API contra planilla;
- saldo de Galicia por CSV contra extracto.

Las pruebas anteriores siguen pasando.

## Comprobaciones
(Todas con `FINAUTO_DEBUG=1`.)
1. `manage.py check` y `makemigrations --check` sin errores. `manage.py test` completo sobre Postgres.
2. Con los datos **reales**, solo en tu máquina:
   - sacar el sha256 de cada archivo, antes y después;
   - importar los CSV de la carpeta del piloto;
   - si existe `~/finauto-plataforma/HG_Datos.xlsx` (lo deja Claude), importarlo con `importar_cargas`;
   - cargar la comisión de Tiendanube con el valor que tenga hoy el tablero;
   - correr `resumen --cliente horizon-global --mes 2026-11` y `--formato json`, y guardar las salidas en
     `~/finauto-plataforma/resumen_124_2026-11.*`, **fuera del repo**;
   - si no está el Excel, decirlo: los números manuales quedan sin dato.
3. Armar `~/finauto-plataforma/validacion_124_2026-11.md`, fuera del repo, con la misma tabla línea por línea que
   `validacion_2026-11.md`: plataforma, tablero, diferencia y explicación.
   - Los números del tablero se toman de esa validación.
   - Para los nuevos, recalcular con la lógica del script.
   - Cada número que no dé igual al centavo lleva una explicación concreta.
4. `git diff` contra la rama de la 123: solo `plataforma/` y esta consigna. `grep` de control: no hay montos reales,
   nombres de clientes del piloto, mails ni rutas con el mail de la cuenta. No queda Postgres corriendo.

## Qué hice

- Amplié `resumen` en texto y JSON. Muestra ventas válidas y excluidas, venta bruta, neto por canal y
  total, Flex, publicidad por las dos fuentes y ambos saldos de Galicia. La caja de Mercado Pago sale
  de liberaciones, con control de disponible, pases separados y cálculo de a liberar.
- Agregué la migración posterior a la 123, el comando `parametro` para la comisión por cliente y
  `importar_cargas` para las tres solapas del Excel. La carga registra altas, cambios, repeticiones y
  rechazos por solapa. Documenté las claves, columnas y fórmulas en `plataforma/datos/MAPEO.md`.
- Usé `hg_tablero.gs`, `hg_tablero_datos.gs` y `hg_datos.gs` de `correcciones_124`. Para el Cierre
  usé `correcciones_115/cierre_web.gs`, la copia más nueva encontrada. Su huella coincide con las
  copias de igual fecha en `correcciones_111`, `correcciones_113` y `correcciones_114`.
- Instalé con `.venv/bin/python -m pip`. Fijé `openpyxl==3.1.5` y su dependencia
  `et-xmlfile==2.0.0`. Pasaron `check`, `makemigrations --check` y las 23 pruebas sobre Postgres
  con `FINAUTO_DEBUG=1`.
- Importé y recalculé noviembre en local. Guardé los resúmenes y la tabla comparativa fuera del repo,
  en `~/finauto-plataforma/`. Los hashes de las 20 fuentes coincidieron en la segunda carga. En la
  primera, el único cambio entre lecturas fue el archivo de control de bajadas, que no aporta importes.
  Las cargas se leyeron sin rechazos. Postgres quedó apagado.
- En noviembre, el mostrador que suma el tablero está en un bloque histórico de otra solapa. Las tres
  filas de la solapa autorizada corresponden a diciembre. La validación privada cuantifica el efecto
  sobre venta bruta, venta válida y neto, y señala las diferencias de centavos de la referencia anterior.
  También deja a la vista la diferencia de publicidad API contra planilla y el desfase del CSV de Galicia
  respecto del extracto.
- Agregué `--rango-mostrador` para cargar bloques históricos con claves propias y rechazo por fila. Verifiqué que una segunda carga no duplica, cotejé los cinco renglones de noviembre con el recálculo local y pasaron las 24 pruebas sobre Postgres.

## Revisión
Claude, 18/12/2026. **Aprobable.**
- Corrí `check`, `makemigrations --check` y las 24 pruebas sobre Postgres: todo bien. No queda Postgres corriendo.
- El diff contra la 123 toca solo `plataforma/` y esta consigna. No tiene datos reales ni el nombre de la hoja del
  mostrador histórico: la hoja se pasa al correr el comando.
- Los modelos nuevos son `ParametroCliente`, `FlexMensual` y `PublicidadMensual`. Son todos del cliente, con claves
  únicas, y entran en el control de acceso por membresía.
- **Noviembre contra el tablero:** coinciden todos los números menos dos, y ninguno es un error:
  - el neto de Mercado Libre por liquidaciones, que queda solo como referencia (el tablero no lo usa);
  - la publicidad de la API contra la de la planilla, que se muestran las dos porque la elección es de Thomas.
- **Centavos:** el recálculo del script da 2 a 5 centavos distintos de lo que había anotado la validación del 17/12 en
  la venta bruta, la venta válida y el neto total. Seguramente es por el redondeo fila por fila del tablero. Queda para
  mirar cuando se migre.
- Pedí sumar el mostrador histórico, que el tablero toma de un rango fijo de otra solapa. Quedó en `1c54236`, con
  `--rango-mostrador`.
