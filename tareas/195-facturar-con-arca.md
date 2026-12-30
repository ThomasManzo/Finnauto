# Tarea 195: facturar con ARCA, en modo prueba

**Para qué:** que un cliente sin sistema de facturación pueda hacer facturas y notas desde la plataforma.

## Qué hace
- Facturas A, B y C, notas de crédito y de débito, en pesos. La letra sale sola de la condición de la empresa y del cliente. IVA por renglón, productos o servicios.
- Usa el servicio oficial de ARCA (WSFEv1, manual 4.8). Un solo certificado, el de finauto, guardado cifrado; cada empresa lo autoriza en ARCA y lo corta cuando quiera.
- **Solo ambiente de prueba.** La dirección del ambiente real no está en el código: no puede salir una factura verdadera. Lo impreso dice «Prueba, sin validez fiscal».
- **No sale dos veces:** el número se guarda antes de pedir la autorización. Si se corta, queda en «Falta confirmar» y primero se le pregunta a ARCA qué pasó con ese número.
- Autorizada no se cambia: se corrige con una nota de crédito, hasta el total de la factura.
- «Facturas» aparece en el menú solo para quien cargó los datos de su empresa. El que ya factura en otro sistema no la ve.

## Conectar (una sola vez)
1. `manage.py arca pedir --cuit <el de la persona> --salida pedido.csr` (crea la clave: con el OK de Thomas).
2. Con clave fiscal, en ARCA: servicio WSASS, «Nuevo certificado», pegar el pedido, y «Crear autorización a servicio» para `wsfe`.
3. `manage.py arca certificado certificado.crt` y `manage.py arca probar --cuit <empresa> --punto <n>`.

## Falta para facturar de verdad
Certificado del ambiente real; punto de venta de tipo web service de cada empresa; que un contador revise las leyendas; sumar la factura a «Por cobrar»; dólares; factura de crédito MiPyME (ventas a empresas grandes).
- **Después de la revisión:** el CUIT lo carga solo el equipo (el permiso de ARCA es uno para todos los clientes); si se corta, se vuelve a mandar con el mismo número, nunca con otro; una factura se reconoce como propia comparando también IVA, neto, concepto y tipo de documento; las notas de crédito se controlan de nuevo al guardar y al enviar; desde $ 10.000.000 pide nombre, domicilio y documento del consumidor final.
