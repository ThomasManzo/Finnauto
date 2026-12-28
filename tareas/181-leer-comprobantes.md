# Tarea 181: leer solos los datos del comprobante

Pedido de Thomas (27/12): «que se puedan cargar comprobantes, que se pueda gestionar desde la propia plataforma». Hoy se carga el archivo y los datos se escriben a mano.

## Qué hace
- En **Cargar comprobante** (Por pagar y Por cobrar), al elegir el archivo se completan solos: a quién, concepto, importe, moneda, fecha y vencimiento. La persona mira y aprieta **Cargar**.
- Lo principal sale del código QR de ARCA: fecha, CUIT, tipo, número, importe y moneda. Sirve en PDF y en foto. Sin IA y sin mandar nada afuera.
- El vencimiento y el nombre salen del texto del PDF. El nombre, antes que nada, de cómo se cargó la última vez ese CUIT o de cómo está en Tango.

## Reglas
- Nunca carga solo. Lo que no se lee con seguridad queda vacío: es mejor un campo en blanco que uno equivocado.
- Si el importe del QR no está escrito en el PDF, no se completa.
- Avisa, sin completar, si es una nota de crédito, si va del otro lado (la hizo el propio cliente) o si trae varias facturas. Avisa y completa si está a nombre de otro CUIT.
- La misma factura en otro archivo (la foto y el PDF) se reconoce por CUIT y número. Contra Tango, por número e importe aunque el nombre no coincida.
- El archivo se abre en un proceso aparte, sin la base ni las claves, con tiempo máximo, como los extractos. Si falla, el formulario sigue igual que antes.
- Lo escrito a mano en nombre y concepto no se pisa.
