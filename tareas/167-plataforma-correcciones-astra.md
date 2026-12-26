# 167 · Plataforma: correcciones de la revisión de Astra

Rama `tarea/plataforma-correcciones`, encima de `tarea/plataforma-cruce` (163). Astra revisó las tareas de la plataforma una por una. Lo que marcó se corrige junto acá:
las ramas intermedias no se tocan y todo se mergea como una unidad.

## Qué se quiere
Resolver cada punto obligatorio con una prueba que falle sin el arreglo. Los números de las pantallas con datos reales no cambian, salvo donde el punto lo pide.
Las ingestas (`ingestas/`) no se tocan: son las que usan hoy los clientes.

## Archivos permitidos
`plataforma/` y esta consigna.

## Lo que marcó y cómo queda
**136 y 138 (pantallas).** Sin datos no se muestra $ 0 en los pases entre cajas. `usuario_finauto` no sigue si la terminal no puede ocultar la contraseña. «Datos hasta» separa oficial, MEP y blue.
El inicio cuenta bien los días con saldo repetido; compara ventas solo con los canales que tienen los dos tramos completos y dice cuál falta; marca las deudas con fecha de pago que siguen sin marcar como pagadas.

**140 (respaldo y claves).** Se restaura el mismo archivo que se comprobó, aunque alguien lo cambie en el medio. «Base vacía» incluye vistas, contadores, funciones y tipos. Se controlan los contadores automáticos.
Si lo restaurado no es igual, la base vuelve a quedar vacía. No arranca con claves repetidas. El registro de errores guarda qué pasó y en qué línea, nunca el texto de Postgres, que trae los valores de la fila.
La dirección de quien entra se toma salteando los proxies propios.

**141 (tanda y avisos).** Si falla al anotar, no queda un éxito que no existió. Pausar una fuente ya no dice «todo en orden». Va un mail por persona: si a una no le llega, se insiste solo con ella.
El candado va en su propia conexión. El programa que sale a internet recibe solo lo mínimo del entorno.
La señal de vida **sigue** sin marcar falla por una fuente caída: si quedara siempre en rojo, el servicio de afuera no avisaría cuando se caiga el servidor. Las fuentes caídas se avisan por mail.

**142 (Mercado Libre, Mercado Pago y Tiendanube).** Un reintento demorado no pisa un permiso más nuevo; si la base no vuelve, la llave nueva queda cifrada en el equipo y se recupera sola. Un rechazo viejo no vence un permiso nuevo.
Una cuenta no puede quedar en dos clientes, y lo guardado va atado a la cuenta. Si se corta la pasada larga, la próxima sigue desde ahí. Ampliar el período obliga a una pasada completa.
Si un reporte cambia un saldo que ya teníamos, se conserva el guardado y se avisa en amarillo. De los reportes de Mercado Pago se guardan solo las columnas que se usan.

## Qué hice
La programó Claude. Faltan sumar los puntos de las tareas 143 a 163 a medida que Astra las revise.

**Revisión propia (26/12), mientras Astra no tenía cupo.** Claude releyó stock, cuentas, estimación, caja, bancos, categorías, cruce, buscador y respaldo afuera buscando el mismo tipo de error. Cinco arreglos, cada uno con su prueba:
1. Si el respaldo del día fallaba por algo inesperado (disco lleno), la tanda se cortaba antes de mandar los avisos.
2. Stock avisa si las ventas de un canal están viejas (hay menos de lo que dice) y si un contenedor figura recibido sin fecha de llegada: esas unidades no se sumaban en ningún lado y no se decía.
3. «Cómo cerraría el mes» no se estima con un canal parado: usaba el ritmo de los otros solos.
4. Un mes terminado decía «cierra» aunque un banco hubiera quedado en el medio. Ahora dice hasta dónde llega.
5. Para estimar sueldos y demás, un mes cuenta como completo solo si llegaron bancos y cajas.

## Una cotización mal publicada (26/12/2026)
- La fuente pública publicó para el 24/12 un MEP con 20,8% entre compra y venta; en 450 días nunca había pasado de 3,6%. La caja en dólares salía mal.
- Si la diferencia pasa del 10%, se usa la última cotización creíble y la cinta lo dice. El dato queda guardado como vino.
