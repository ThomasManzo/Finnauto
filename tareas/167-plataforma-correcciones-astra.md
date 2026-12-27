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

**143 (respaldo afuera y usuario de la base).** Solo cuenta un respaldo probado, sellado con la clave que hoy lo abre y sin fecha futura. No se pisa ni se borra ningún archivo, ni afuera ni al bajar.
Con el nombre se recupera sin permiso para ver la lista; al hacerlo se comprueba que aparezca. Va la huella que exigen los almacenamientos protegidos. El almacenamiento de las pruebas verifica la firma.
El usuario limitado borra solo en seis tablas, y se rechaza si tiene permisos de más por cualquier camino. Una importación queda atada a su original (migración 0019). Se probó el camino completo: respaldo, base nueva y permisos.
Las pruebas usan un usuario propio y no ven la configuración real.

**145 (El mes).** Control cuenta por cuenta: dos errores opuestos ya no se tapan. Un pase que cruza de mes tiene su renglón. Un mes sin bajada termina «sin dato» en vez de repetir el saldo viejo.

**146, 148 y 152 (Inicio).** Los avisos urgentes se ven todos. Un saldo es viejo contra hoy, no contra los otros. Los tramos repetidos van **punteados**: se eligió eso en vez de cortar la línea, para que se siga leyendo la tendencia. «Por liberar» distingue cuentas, cero y sin dato.
La cinta queda quieta y se puede recorrer si no hay programa en la página o si se pidió menos movimiento.

**147 (Stock).** Lo reintegrado vuelve al stock, lo reintegrado a medias no. Un contenedor que no está en la lista no suma y se avisa. La cuenta de cuánto pedir no redondea. Nuevo estado «Sin stock». Se avisa de lo contado sin ficha.
Las ventas viejas sin estado por producto no frenan la bajada: la siguiente las completa con su historial.

**149, 151 y 155 (importación).** Una foto equivocada o vacía no reemplaza lo que había; una fila con importe y sin fecha o cuenta se rechaza y se dice. Tesorería y descubiertos con identidad propia.
Si un banco entra por dos caminos, se usa uno solo cuando el número o los saldos dicen que es la misma cuenta; si no se puede saber, se avisa.

**151, 152 y 154 a 157 (Caja y estimaciones).** Dejó de decir «caja cierta»: es una proyección y dice arriba qué no incluye. No se cuenta dos veces la factura y su cheque. Un pago detectado es «posible» y sigue sumando como pendiente hasta que alguien lo marque.
La estimación dice que lo peor que ya pasó no es un mínimo asegurado.

**156 (Cuentas).** «Débito sin confirmar» en vez de «casi seguro»; las listas que nunca llegaron no suman cero en silencio.

**158 (El mes por categoría).** El sentido de cada rubro sale de toda su historia. Banco y caja con el mismo nombre no se mezclan. «Cierra» solo si todas las cuentas se pudieron controlar.

**159 (menú).** Stock no reaparece por entrar con la dirección.

**162 (buscador).** Lo que se busca no viaja en la dirección. Importes largos, tope de letras en todas las tablas, y se dice de qué columna es cada número.

**163 (cruce).** Lo muy nuevo no cuenta como diferencia, tampoco en las comisiones.

## Qué hice
La programó Claude, con una prueba por cada caso. 964 pruebas bien. Una base armada de cero con los dos clientes da «Todo coincide», y se compararon 47 pantallas antes y después: lo que cambió es por datos nuevos o por un punto de esta lista.

**Revisión propia (26/12), mientras Astra no tenía cupo.** Claude releyó stock, cuentas, estimación, caja, bancos, categorías, cruce, buscador y respaldo afuera buscando el mismo tipo de error. Cinco arreglos, cada uno con su prueba:
1. Si el respaldo del día fallaba por algo inesperado (disco lleno), la tanda se cortaba antes de mandar los avisos.
2. Stock avisa si las ventas de un canal están viejas (hay menos de lo que dice) y si un contenedor figura recibido sin fecha de llegada: esas unidades no se sumaban en ningún lado y no se decía.
3. «Cómo cerraría el mes» no se estima con un canal parado: usaba el ritmo de los otros solos.
4. Un mes terminado decía «cierra» aunque un banco hubiera quedado en el medio. Ahora dice hasta dónde llega.
5. Para estimar sueldos y demás, un mes cuenta como completo solo si llegaron bancos y cajas.

## Una cotización mal publicada (26/12/2026)
- La fuente pública publicó para el 24/12 un MEP con 20,8% entre compra y venta; en 450 días nunca había pasado de 3,6%. La caja en dólares salía mal.
- Si la diferencia pasa del 10%, se usa la última cotización creíble y la cinta lo dice. El dato queda guardado como vino.

**Segunda vuelta de Astra (26/12).** Diez puntos corregidos, cada uno con su prueba. 1.003 pruebas bien, y 59 pantallas comparadas antes y después con datos de ensayo.
1. El mes dice «cierra» solo si se pudieron controlar todas las cuentas; un banco que quedó antes del mes se avisa.
2. Comparar con el mes anterior exige que lo importado cubra los días, no que se haya importado hace poco. El mostrador, que se carga a mano, no puede tener más de 7 días seguidos vacíos.
3. Dos cuentas con las mismas últimas cifras no se confunden: con cuatro cifras hace falta que coincida un saldo.
4. Un cheque más nuevo que la lista de facturas se descuenta de ellas: es la misma plata. Y una deuda a mano solo se toma por repetida con el mismo nombre, importe y fecha cercana.
5. Lo cargado a mano que también está en una lista se descuenta una vez de lo estimado.
6. En el cruce, lo de la última semana espera también del lado de Tango, y en los gastos.
7. Si el permiso de Mercado Pago o Mercado Libre pasa a ser de otra cuenta, la bajada frena sin tocar nada.
8. Dos copias distintas de la planilla con la misma hora frenan la importación.
9. El usuario limitado de la base se controla también columna por columna.
10. Una búsqueda vencida lo dice; antes mostraba todo. Los enlaces por categoría no llevan el texto en la dirección.

Además, una cotización en cero o con la compra más cara que la venta no se usa.

## Tercera vuelta de Astra
- Cuentas de banco con las mismas cuatro cifras: se juntan solo si un día tienen el mismo saldo. Sin días en común quedan las dos y se avisa.
- Una bajada de ayer a la mañana ya no da por completo el día de ayer: tiene que ser de hoy.
- El mostrador se compara solo si tiene ventas cargadas en los dos tramos.
- Cruce: una cuenta sin movimientos nuevos, pero con el saldo leído después, ya cuenta como leída hasta ese día.
- Caja: un cheque que ya estaba el día de la lista de facturas no se descuenta otra vez, y un saldo cargado a mano después de un cheque no se suma a la factura.
- «El mes»: una cotización del dólar con compra en cero no se usa.
