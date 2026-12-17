# 116 — Tablero HG: Rentabilidad sin IVA y con impuestos
Estado: lista para revisión (15/12/2026)
Rama: tarea/rentabilidad-impuestos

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

## Qué hice

- Dejé la entrega en Drive, `04 Sistema/Scripts/correcciones_122/`, partiendo de la 121.
  Verifiqué las cuatro huellas de la base contra su `INSTALAR.md`; la base quedó intacta.
  Cambié `hg_tablero_datos.gs`, `pagina2.html`, `hg_tablero.gs` y copié/modifiqué también
  `hg_datos.gs`. Incluí `proformas_web.gs` idéntico, sin necesidad de reemplazarlo.
- Rentabilidad calcula ventas, cargos, neto, Flex, publicidad y fijos sin IVA. El neto se
  reconstruye con tasas separadas para ventas y cargos. Los cargos incluyen los ajustes que
  ya integraban la diferencia entre venta y neto; el criterio está explicado en pantalla
  y en la instalación. Sueldos sin IVA; los demás fijos con IVA por defecto, a confirmar.
- Agregué la preparación repetible de `Impuestos_parametros`, `DDJJ`, `con_iva` e
  `iva_revision`, conservando valores existentes. Funciones: `prepararImpuestos122` en HG
  Datos y `prepararRentabilidad122` en HG Tablero. La segunda actualiza sólo los tres
  espejos indicados en la instalación.
- Impuestos resta IIBB sobre ventas sin IVA y Ley 25.413 identificada en los movimientos
  de ambas cuentas, con reintegros descontados. Ganancias queda en cero hasta tener dato.
  DDJJ presentada marca el mes definitivo e informa IVA a pagar por separado, sin volver
  a restarlo del resultado. Empresa muestra los dos saldos fiscales de la última DDJJ,
  fuera de caja y separados de la valuación de la foto para evitar duplicarlos.
- Conservé las fuentes originales y sus controles; la nueva cuenta viaja en el objeto
  `rentabilidad`. La historia manual sin desglose queda señalada y sin resultado comparable.
  Fuentes faltantes, tasas inválidas o DDJJ duplicadas/incompletas generan un aviso y
  control fallido, sin impedir consultar las otras vistas.
- El control cero compara los rubros contra la cuenta anterior con tasas cero y sin Ley
  25.413. También probé tasas cero con movimientos bancarios: la diferencia es exactamente
  ese impuesto real, que no desaparece al poner una alícuota en cero.
- Resolví Cashflow A4 apaisado: tres períodos por tabla, continuaciones con encabezados
  repetidos y todas las celdas conservadas, incluidos los detalles abiertos. Caja e
  Importaciones siguen imprimiendo sin desbordes.
- Pruebas con datos inventados: `prueba_backend.cjs`, 383 controles anteriores + 58 nuevos
  (441); `prueba_pantalla.py`, 70 combinaciones anteriores más Rentabilidad/Empresa en
  cinco anchos y A4 mes/semana × base/pesimista; `prueba_dispositivos_116.py`, 55 vistas
  sin errores ni desbordes. La impresión se compara celda por celda contra la pantalla.
  Capturas y muestras quedaron en Drive. No instalé dependencias.
- `INSTALAR.md` detalla huellas SHA-256, proyectos de destino, funciones y comprobaciones.
  Queda para Claude la instalación y conciliación productiva: confirmar tasas, tratamiento
  de cargos/ajustes, marcas de fijos y descripciones de Ley 25.413 contra ambas fuentes.
  No abrí planillas reales, no toqué Apps Script, no publiqué ni envié mensajes.
- En esta rama se commitea únicamente esta consigna. El código y las pruebas quedan en
  Drive, como pidió Thomas; no se incorporaron datos reales al repositorio.

## Revisión

Pendiente de Claude.
