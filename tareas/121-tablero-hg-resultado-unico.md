# 121 — Tablero HG: un solo resultado del mes en todo el tablero
Estado: consigna (17/12/2026)

## Contexto
Tablero web de Horizon (Apps Script). Desde la tarea 116, **Rentabilidad** calcula el resultado del mes
sin IVA y restando impuestos (el criterio bueno). Pero **Inicio** ("Último mes cerrado"), **Cierre**
(resumen y resultado del período) y **Simulador** (venta, margen y resultado del mes; "resultado mensual
por volumen") siguen con el cálculo viejo, con IVA y sin impuestos. Por eso, para el mismo mes, el tablero
muestra dos resultados muy distintos, y el cliente no sabe cuál creer.

Trabajar sobre **`correcciones_125/`** en Drive (`Clientes/Horizon Global/04 Sistema/Scripts/`), que es
copia exacta de lo publicado (versión 57; base = huellas de `correcciones_124/INSTALAR.md`).
No tocar `hg_datos.instalado.gs` ni ningún proyecto de Apps Script ni planillas (lo instala Claude).
Nada de datos reales en este archivo ni en commits. Ningún permiso nuevo de Google.

## Qué hacer
1. **Una sola fuente del resultado mensual**: el que arma Rentabilidad (backend, sin IVA y con
   impuestos). Inicio, Cierre y Simulador lo toman de ahí, sin recalcularlo por su lado. Si hace falta,
   exponer desde el backend el resultado por mes ya calculado y reusarlo.
2. **Inicio → "Último mes cerrado"**: mismo número y mismo % que Rentabilidad para ese mes, con la marca
   de provisorio o definitivo.
3. **Cierre**: el resultado del período y sus porcentajes salen sin IVA y con impuestos, igual que en
   Rentabilidad. Si el período no es un mes entero (rango), usar el mismo criterio de Rentabilidad
   aplicado al rango. Lo de caja (cuánto se cobró, saldos, aportes) **no cambia**: no es resultado. Que
   cada bloque diga en una línea si está "sin IVA" (resultado) o si es "plata que entró" (caja).
   "Cuánto facturamos" puede seguir con IVA, pero tiene que decirlo.
4. **Simulador → Precio y Ventas proyectadas**: venta, margen y resultado del mes base sin IVA y con
   impuestos (iguales a Rentabilidad para el último mes cerrado). Con 0 % la diferencia sigue siendo 0.
   El saldo de caja del plan no cambia (es caja).
5. **Presentación y PDF del Cierre**: los mismos números que el tablero.
6. Revisar si queda algún otro lugar con "resultado del mes" calculado aparte (buscar en `pagina2.html`
   y en los `.gs`) y alinearlo, o listarlo en "Qué hice" si no corresponde.

## Cómo
- Prueba nueva `prueba_resultado_121.py` (o `.cjs`) con datos inventados: para cada mes cerrado, Inicio
  = Cierre (mes entero) = Simulador base = Rentabilidad, al centavo, en $ y en USD; un mes provisorio y
  uno definitivo; un rango que no es mes entero; Simulador con 0 % → diferencia 0.
- Pasar las pruebas existentes: `prueba_backend.cjs`, `prueba_pantalla.py`, `prueba_dispositivos_116.py`,
  `prueba_menu_123.py`, `prueba_rentabilidad_pantalla.py`, `prueba_revision_124.py`. Capturas en
  `correcciones_125/capturas` (escritorio y 390 px) de Inicio, Cierre, Simulador y Rentabilidad.
- `correcciones_125/INSTALAR.md`: tabla de archivos cambiados con huellas SHA-256 (16 primeros),
  base 124 → entrega 125. Completar "Qué hice" en esta consigna, punto por punto.

## Qué hice

## Revisión
