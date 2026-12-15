# 116 — Tablero HG: Rentabilidad sin IVA y con impuestos
Estado: consigna (15/12/2026)

## Contexto
Tablero web de Horizon (Apps Script). Versión publicada 55 = entrega `correcciones_121/` en Drive
(`Clientes/Horizon Global/04 Sistema/Scripts/`). Trabajar sobre una copia en `correcciones_122/`.
Leer `correcciones_121/INSTALAR.md`. No tocar el proyecto de Apps Script (lo instala Claude). Nada de
datos reales en este archivo ni en commits.

## Problema
En "Margen mes a mes" / Rentabilidad, las ventas y el neto cobrado vienen de ML **con IVA adentro**, pero
la mercadería está **sin IVA**. El resultado queda inflado más o menos por el IVA de las ventas, menos el
IVA de los cargos de ML, Flex, publicidad y gastos con factura. Además no resta ningún impuesto.

## Qué hacer
1. **Todo sin IVA en Rentabilidad**: ventas, neto, cargos de ML, Flex, publicidad y gastos fijos. Tasa por
   línea en una lista nueva `Impuestos_parametros` en HG Datos (valores iniciales: ventas 21 %, cargos ML
   21 %, Flex 21 %, publicidad ML 21 %, publicidad Meta 21 %). Gastos fijos: columna nueva `con_iva`
   (sí/no) en `Gastos_fijos`; sueldos = no; el resto = sí por defecto, marcado "a confirmar".
2. **Renglón "Impuestos"** antes del resultado: Ingresos Brutos (alícuota en `Impuestos_parametros`,
   valor inicial 0 y nota "a confirmar con la contadora") sobre ventas sin IVA; impuesto a los débitos y
   créditos (Ley 25.413) real de los movimientos de Galicia y de MP del mes; Ganancias: 0 hasta que haya dato.
3. **Lista `DDJJ` en HG Datos** (naranja, la cargan ellos o Claude): período, impuesto, débito, crédito,
   a pagar, saldo a favor técnico, saldo de libre disponibilidad, fecha de presentación. Si el mes tiene
   DDJJ de IVA, Rentabilidad lo marca **definitivo** y muestra el IVA a pagar real; si no, **provisorio**.
4. **Empresa**: mostrar el saldo a favor de IVA y el de libre disponibilidad de la última DDJJ, como algo
   que la empresa tiene a favor (no es caja).
5. **Impresión A4 del bloque Cashflow** (pendiente de la 115): que entre (partir la tabla por meses o
   apaisado), sin romper Caja ni Importaciones.
6. Textos en criollo, al pie de Rentabilidad: "Resultado sin IVA y después de impuestos. Provisorio
   hasta que la contadora presenta la DDJJ del mes."

## Cómo
- Reutilizar funciones existentes. Los controles actuales tienen que seguir cerrando; agregar uno:
  con todas las tasas en 0, Rentabilidad da igual que hoy.
- Pasar `prueba_backend.cjs`, `prueba_pantalla.py` y `prueba_dispositivos_116.py`.
- `correcciones_122/INSTALAR.md`: archivos cambiados, huellas SHA-256 (16 primeros), funciones a correr
  para crear las listas nuevas en HG Datos y pasos. Sección "Qué hice" en esta consigna.
