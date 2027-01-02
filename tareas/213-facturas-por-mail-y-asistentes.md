# 213 · Facturas por mail, preguntar desde Claude o ChatGPT, y NAVAR desde su notebook

**Pedido (Thomas, 02/01/2027):** «Arranca con eso y con todo lo que puedas programar, cuando termines mandale a Astra revisión completa de TODO desde 0».

## Qué se hace
1. **Facturas por mail.** Cada cliente tiene una dirección. Lo que llega espera en Por pagar, «Por mail», ya leído. Una persona lo carga o lo descarta: nunca se carga solo.
2. **Preguntar desde Claude o ChatGPT.** El dueño conecta su propia cuenta y pregunta. Solo lee, lo mismo que ve en sus pantallas. La IA la paga esa persona.
3. **NAVAR desde su notebook.** `clientes/navar/herramientas/instalar_envio.ps1` deja el envío cada 4 horas, sin la Mac. Los comandos de allá los corre Thomas.
4. **Descubiertos en el servidor.** El envío lleva también los saldos que ve el bot en cada banco (15 días).

## Lo que no se hace
- No se le da acceso ni se le avisa a ningún cliente. No se conecta ninguna cuenta de IA por otra persona.
- No se lee el cuerpo de los mails ni se guarda el mail: solo los archivos que son facturas.

## Qué hice (Claude, 02/01/2027)
- Pruebas: 17 del mail, 13 de la conexión con las IA y una del envío, con datos inventados. Pantallas miradas en compu y en teléfono.
- En Cloudflare, con el OK de Thomas: el programa `finauto-facturas`, la regla de `facturas@` y las subdirecciones. `contacto@` quedó igual.
- El protocolo y las direcciones de Claude y ChatGPT salieron de su documentación de ese día. Falta la prueba con una cuenta de verdad, que la tiene que conectar Thomas.
- **Revisión completa de la plataforma (Astra, cinco partes, 02/01/2027).** No encontró que un cliente pueda ver datos de otro. Corregido, con prueba en `test_revision.py` y en las de cada tema:
  - Seguridad: pedidos muy pesados se cortan antes de leerlos; Excel que dice ser gigante; permiso de cada archivo según la pantalla de donde es; extracto de otro cliente.
  - Datos: control con una fecha rota, libro de ARCA sin total o sin moneda, extracto que termina en otro saldo, descubierto con la fecha mal escrita, proforma cortada, dos códigos QR que no coinciden.
  - Cuentas: pases propios, qué conviene comprar con lo que hay hoy, dólares ya pagados, gastos fijos en otra moneda, cuotas pagadas en parte, cobros en partes, pago de algo que cambió mientras se miraba.
  - Impuestos y cierre: retenciones de IVA aparte del IVA, hasta qué día llega cada cuenta, carpeta del cierre muy pesada, mes fijo al guardar presupuesto y cierre, «Provisorio» en IVA.
  - Pantallas: el aviso de lo hecho queda en su empresa, el ticket no se pierde al confirmar, precio unitario con más decimales, unidad en los gráficos del teléfono.
- Quedaron como mejora, con su motivo, en `docs/astra_pendiente.md` (solo en la Mac).
- En Render, las dos opciones nuevas vienen prendidas por defecto (`EN_RENDER`): no son secretas y no hay que cargarlas a mano.
- **Falla encontrada al probar en el servidor y corregida:** el usuario limitado de la base no podía borrar borradores viejos, y por eso fallaba cargar un comprobante, un ticket o un extracto, y recibir una factura por mail. En la Mac no se veía porque ahí se entra con el usuario dueño. Ahora cada pedido de las pruebas se atiende con el usuario limitado (`runner.py`).
