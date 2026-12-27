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
