# Tarea 113 — Tablero web: calculadora de precosteo de importación
Estado: pendiente
Rama: tarea/calculadora-precosteo

## Objetivo
Una sección nueva del tablero web, **"Precosteo"**, que hace lo mismo que el Excel de presupuesto de importación que
usa el cliente con su despachante: se cargan los datos de una operación (FOB, flete, unidades, dólar, gastos) y
calcula lo que se paga en aduana, los gastos de importación, el total y **el costo por unidad**. Los precosteos se
**guardan**, se pueden abrir, duplicar, cambiar y borrar, y se pueden **atar a un contenedor**.

Lo usan socios de 60 a 80 años en compu, iPad y teléfono: tiene que **parecerse al Excel** (mismos renglones, mismo
orden, mismos nombres) para que lo reconozcan, con letra grande y los campos para cargar bien marcados.

## Contexto
- El Excel (copia en la carpeta de Drive que te pasa Claude; **tiene datos reales: no copiarlo al repo ni poner sus
  valores en el repo**) tiene una sola hoja "PRESUPUESTO". Columnas: Descripción · Condición (tasa) · USD · ARS ·
  IVA · TOTAL ARS. Leelo con openpyxl (fórmulas y, con `data_only=True`, los valores guardados) y replicalo.
- Modelo (fila del Excel entre paréntesis; TC = tipo de cambio; todo en USD salvo la columna ARS = USD × TC):
  - Bloque I (VEP, lo que se paga a la Aduana): FOB (29), Flete internacional (30), Seguro (31) = (FOB+Flete)×tasa;
    **CIF** (32) = suma. Derechos (33) = CIF×tasa; Tasa estadística (34) = CIF×tasa; IVA (35) = (CIF+Derechos+Tasa+
    Dumping)×tasa; IVA anticipo (36) y Anticipo Ganancias (37) con la misma base; Ingresos Brutos (38) y multa (39) =
    (CIF+Derechos+Tasa)×tasa; Dumping (40) importe; SIM (41) importe. **Subtotal I** (42) = suma 33..41.
  - Bloque II (gastos de importación, al despachante): cada renglón tiene USD, ARS, IVA y total. Terminal/depósito
    (44) = importe por contenedor × cantidad de contenedores × 2, con IVA a una tasa propia (24,5 %); Flete (45) sin
    IVA; Gastos agencia (46) = importe × contenedores; Seguro optativo (47); **Impuesto Ley 25.413** (48) = 1 % de la
    suma de los renglones marcados con asterisco; Senasa (49); Digitalización (50); Cargador (51); Acarreo interno
    optativo (52) = importe × contenedores; Gastos operativos (53); Honorarios (54) = CIF × tasa; Otros (55);
    Gastos adicionales optativos (56). Los demás con IVA 21 %. **Subtotal II** (57).
  - **Total** (58) = I + II. Abajo: impuestos a pagar en Aduana (VEP) en ARS, gastos a pagar al despachante en ARS, total.
  - Por unidad (64-66): FOB por unidad; **costo final sin IVA ni Ganancias** = (FOB + Derechos + Tasa + IIBB + SIM +
    Subtotal II + multa + Dumping) / unidades, y su % sobre el FOB; **costo final con IVA + Ganancias** =
    (FOB + Subtotal I + Subtotal II + IVA del bloque II / TC) / unidades, y su %.
  - Ojo: en el Excel, la fórmula de la Ley 25.413 suma **dos veces** el renglón "cargador". Replicarlo igual por
    defecto (para que dé lo mismo que el Excel) con una casilla en Configuración "Ley 25.413: contar el cargador una
    sola vez", apagada, y una nota. Es una pregunta abierta para el despachante.
- Lo que cambia en cada operación: las celdas grises del Excel (FOB, flete, tasas, importes) + empresa, productos,
  proveedor, dólar, unidades, contenedores, peso y bultos. Los importes fijos del despachante (terminal por
  contenedor, agencia, acarreo, operativos, digitalización, tasas de IVA) van como **valores por defecto editables**
  en una solapa de parámetros, tomados del Excel. Va a llegar otra versión del Excel con marcas en rojo de lo que
  cambia: el diseño tiene que permitir cambiar qué es editable y los valores por defecto **sin tocar código**
  (los parámetros en la planilla).
- El tablero web es un Apps Script ligado a la planilla Tablero, con `@OnlyCurrentDoc` (no se quita) y "ejecutar
  como el usuario que accede": **guarda en solapas de Tablero**, con el patrón de gastos futuros de
  `hg_tablero_datos.gs` (lock, verificación de acceso, validación, mensajes en criollo). Pueden guardar los editores de
  Tablero; los demás ven y calculan pero no guardan (aviso claro).
- Para atar a un contenedor: los contenedores y sus productos ya llegan a la página (ver `webDatos` y la sección Stock).
  Si el precosteo está atado a un contenedor con productos y FOB unitario cargados, mostrar debajo **costo estimado por
  producto** = FOB unitario × (costo final sin IVA / FOB por unidad). Solo se muestra, no se escribe en ningún lado.
- Para el cashflow que viene después (otra tarea), cada precosteo guarda también **fecha estimada de pago del VEP** y
  **fecha estimada de pago al despachante** (opcionales).
- En paralelo corre la tarea 112 (contenedores editables en Stock), que también parte de la página 116.

## Archivos permitidos
Todo en la carpeta de Drive que te pasa Claude al lanzarte (Scripts del cliente). **Carpeta nueva `correcciones_118/`**:
- `aplicar_118.py`: arma `pagina2.html` desde `correcciones_116/pagina2.html` (exigir huella SHA-256 16
  `5fe8bc23bee0525b`) con **inserciones por ancla** (nada de reescribir la página: después se combina con la 112).
  Sección nueva en el menú de secciones, después de Simulador.
- `precosteo_web.gs` (archivo nuevo del proyecto del Tablero): leer parámetros, listar, guardar, borrar precosteos.
  Las solapas nuevas de Tablero (`Precosteos`: una fila por precosteo con id, nombre, contenedor, fechas, quién,
  actualizado, los datos cargados en JSON y los resultados principales en columnas legibles; `Precosteo_parametros`:
  valores por defecto) las crea una función de una sola vez que corre Claude.
- Pruebas, capturas e `INSTALAR.md` (qué va dónde, huellas, qué corre Claude y en qué orden; **no debería** aparecer un
  permiso nuevo de Google: si aparece, frenar y anotarlo).
- Repo: solo esta consigna ("Qué hice").

## Resultado esperado
1. La cuenta vive en **una función pura de JavaScript** (`calcularPrecosteo(datos, parametros)`) que devuelve todos los
   renglones; la página la usa al instante mientras se escribe (sin ir al servidor).
2. **Con los datos del Excel da exactamente lo mismo que el Excel** (todos los renglones USD/ARS/IVA/total y los costos
   por unidad, a 2 decimales).
3. Pantalla: arriba los datos de la operación; después los dos bloques como en el Excel (en teléfono, cada renglón
   como tarjeta: nombre, tasa, USD, ARS); abajo, destacados: **Pagar en Aduana (VEP)**, **Pagar al despachante**,
   **Total**, **Costo por unidad sin IVA** y **con IVA**, en pesos y dólares. Optativos con una casilla "incluir".
4. Guardar / Guardar como nuevo / Abrir / Borrar (con confirmación). Lista de precosteos guardados con nombre, fecha,
   contenedor y total.
5. Imprimir / PDF de un precosteo en una hoja A4, legible, con el mismo orden del Excel.

## Comprobaciones
- Prueba de la cuenta contra el Excel real (solo local, en la carpeta de Drive; no al repo): todos los renglones iguales.
  Más casos inventados: 2 contenedores, sin seguro, con optativos, dumping, unidades = 1, tasas en 0.
- Backend en node (`/Applications/ChatGPT.app/Contents/Resources/cua_node/bin/node`) con planilla simulada: guardar,
  abrir, cambiar, borrar; usuario sin edición; parámetros con columnas en otro orden.
- Playwright (`/Users/thomasmanzo/Documents/Finnauto/.venv/bin/python`): cargar, ver el resultado, guardar, abrir.
  Sin desbordes ni superposiciones a 390, 768, 1024, 1180, 1456 px, letra Grande y Normal; capturas a 390 y 1024; A4.
- `correcciones_116/prueba_dispositivos_116.py` sigue pasando (adaptada si hace falta).
- No instalar ni publicar. No correr nada contra las planillas reales. Comentarios en criollo. Nada de datos reales en
  el repo. Al terminar, "Qué hice" al final de esta consigna, commiteado en tu rama.

## Qué hice

## Revisión
