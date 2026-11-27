# Tarea 100 — Sección "Cierre" del tablero web: el cierre de mes para cualquier período, con "a confirmar" editable

Cliente importador (ML + Tiendanube + MP + un banco). Tablero web en Apps Script que corre como quien entra (`@OnlyCurrentDoc`, solo
HG Tablero; NO se pueden sumar permisos). Datos reales solo en Drive; acá, ejemplos inventados.

## Partes (en este orden; cada una se prueba antes de pasar a la siguiente)
1. **Bajada (repo, `ingestas/mp_saldo.py`):** además de `mp_saldo.csv`, escribir `mp_liberaciones.csv` con TODAS las líneas del reporte de
   liberaciones (`release_report`, el que cierra con el saldo): fecha, id, descripcion (payment, payout, mediation, refund, shipping,
   asset_management, reserve_*…), credito, debito, medio, unidad, saldo. Sin duplicar al rebajar períodos. Pruebas con un reporte inventado.
   Ojo: `mp_movimientos.csv` (liquidaciones) NO trae los retiros (payout): no sirve para la caja.
2. **Importador (Apps Script del cliente):** llevar `mp_liberaciones.csv` a HG Datos y al tablero (`_mp_lib`), como las demás listas.
3. **Clasificación (tablero):**
   - Solapa `Cierre_reglas`: fuente, texto o CUIT a buscar, categoría, entrada/salida. Precargar las categorías aprobadas:
     - Entradas: ventas ML (neto), ventas Tiendanube (BIND PSP), ventas de mostrador (transferencias de personas y efectivo),
       devolución de IIBB, rendimientos de MP, reintegros de envíos.
     - Salidas: importación y fletes, proveedores, personal y honorarios, contadora, socios, tarjeta empresa, impuestos, comisiones,
       reclamos y devoluciones ML, suscripciones, compras con MP, retiros de MP.
   - Solapa `Cierre_manual`: id del movimiento, categoría, nota, quién, cuándo. Gana sobre las reglas.
   - Lo que no cae en ninguna regla queda "a confirmar".
   - **Pase entre cuentas:** un retiro de MP que entra al banco por el mismo importe en ±3 días se marca y no cuenta ni como entrada ni como
     salida (nunca dos veces).
4. **Backend web (`cierre_web.gs`):**
   - `webCierre(desde, hasta)` devuelve:
     - saldos inicial y final por fuente y el control (inicial + movimientos = final, al centavo);
     - entradas y salidas por categoría;
     - la lista "a confirmar";
     - ventas, margen y resultado del período (desde lo que ya calcula el tablero);
     - por producto: stock inicial (conteo o estimado), entró/ajuste, vendidas, stock final, rotación = vendidas ÷ (inicial + entró),
       margen, plata en stock;
     - comparación contra el período anterior de igual largo.
   - `webClasificar(id, categoria, nota, crearRegla)`: escribe en `Cierre_manual` (y en `Cierre_reglas` si se pide), con candado, valida
     todo y guarda con apóstrofo lo que empiece con `= + - @`. Mismo mensaje de permiso que gastos futuros.
5. **Página: solapa "Cierre"** con elegir período (mes, quincena, desde/hasta) y vista "Presentación" (láminas grandes, imprimible en
   A4 apaisado y PDF):
   - resumen ejecutivo con comparación;
   - 3 decisiones del mes, armadas con reglas simples: productos que pierden plata, stock parado, reponer el que más vende;
   - mapa de productos (rotación × margen; burbuja = plata en stock);
   - ventas de 13 meses;
   - resultado en cascada;
   - producto estrella;
   - ranking;
   - los que pierden plata;
   - los que más y menos rotan;
   - stock valuado;
   - tránsito;
   - caja (entradas, salidas y dónde está la plata);
   - la foto;
   - "a confirmar" con lista desplegable que recalcula al elegir.

   Estilo finauto (hueso, negro, bordó), selector Normal/Grande, sin scroll lateral en 390/768/1024/1440, `esc` en todo texto, ejemplo
   inventado en `esDemo`.

## Referencia
El cierre de octubre armado a mano (presentación de 18 láminas) es el modelo visual y numérico: generador y estilos en la carpeta
Scripts del cliente (`armar_cierre_presentacion.py`, `deck2.css`); clasificación en `clasificar_cierre_mes.py`. Con octubre, la sección
tiene que dar los mismos números: los dos saldos al centavo, margen igual a "Margen mes a mes", stock y tránsito iguales a la Foto.
