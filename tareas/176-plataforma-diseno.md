# 176 — Plataforma: pasar todas las pantallas al diseño nuevo

**Rama:** `tarea/plataforma-diseno`. **Quién:** Claude. No toca a ningún cliente ni sus tableros.

## Para qué
Thomas vio la plataforma andando y el diseño no le gustó. Aprobó una maqueta con el estilo de los tableros web: papel hueso, líneas finas, números
grandes con serif, panel negro que se achica solo y activo en bordó. Hay que pasar toda la plataforma a ese diseño, sin cambiar ninguna cuenta.

## Reglas
1. **Sin aclaraciones.** Cada número con un nombre corto que se entienda solo. Cómo se calcula va plegado al pie, para quien lo quiera leer.
2. Lo que avisa que **falta un dato o está viejo** no es una aclaración: se sigue viendo, corto y con color.
3. Nombres elegidos por Thomas: «Venta bruta», «Ventas menos gastos operativos», «Ingresos menos egresos», «Por liberar», «Cash flow», «Pagos y cobros».
4. No se muestra la estimación de ventas futuras: se equivocaba demasiado para decidir algo con ella.
5. Botones solo de lo que ya funciona. Cargar comprobantes y marcar pagado vienen en las tareas siguientes.
6. Todo tiene que andar sin JavaScript, con teclado, en el teléfono y con los importes tapados.
7. Nada sale a otro sitio: letras y logos de bancos van con el programa. El logo de cada cliente NO va al repo (es público): se lee de una carpeta de la máquina.

## Qué cambia
- **Base:** panel de 72 px que se abre al pasar el mouse y la pantalla se acomoda; se puede dejar abierto. Cinta fina en todas las pantallas.
- **Inicio:** números principales, «Para resolver» en tarjetas con un botón a donde se arregla, un solo gráfico de caja (lo que pasó y lo previsto) y «Dónde
  está la plata» con logo, número de cuenta, descubierto usado y qué cuentas ver.
- **Cash flow:** saldo e ingresos y egresos por semana, y la tabla con los renglones que se abren.
- **El resto:** mismas cuentas, mismo estilo, y las explicaciones plegadas.

## Cómo se controla
Los números de cada pantalla tienen que ser iguales a los de antes, con las dos bases de ensayo. Batería completa. Fotos en computadora y teléfono.

## Qué hice (27/12/2026, Claude)
- Todas las pantallas con el diseño de la maqueta: panel que se achica, cinta, números grandes, «Para resolver» en tarjetas, un solo gráfico de caja y cuentas con logo y número.
- Saqué la estimación de ventas futuras (`estimacion.py`) y su prueba. También «más alto / más bajo», el equivalente en dólares y la publicidad de Inicio: publicidad sigue en «El mes».
- **Controles:** 59 pantallas de dos bases de ensayo comparadas antes y después: los importes que faltan son los sacados a propósito, y los de la tabla por semana van sin centavos (el exacto está en «Día por día»).
- Batería completa bien. Las pruebas viejas buscaban los textos anteriores: cambié los textos y dejé los controles de números. Sumé que la tabla por semana sume los totales, que el gráfico de Inicio termine
  donde termina Cash flow y que los números de arriba sean los de «El mes».
- Probado con el navegador: panel con mouse, teclado y fijo; elegir cuentas; tapar importes; cambiar de cliente; sin JavaScript; teléfono.
- **Al instalar:** sumar `FINAUTO_LOGOS` en `abrir.py`. No hay cambios en la base.
- **Revisión de Astra 6.3 (27/12), una sola:** sin sumas cambiadas ni datos cruzados entre clientes. Corregido lo que marcó: la fecha del saldo cuando no es de hoy, el período de las ventas y de «Por liberar», el aviso si a lo
  vencido le falta la lista de una empresa, «A revisar» en la fila «Otras», y el importe completo también en el teléfono (tocándolo). El código de cliente ya no admite barras (`SlugField`), así que el logo no puede leer otra carpeta.
  No se cambió el nombre «Ventas menos gastos operativos», que eligió Thomas: no descuenta publicidad ni mercadería, y lo dice «Cómo se calcula» de «El mes».
