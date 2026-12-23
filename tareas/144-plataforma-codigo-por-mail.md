# 144 — Plataforma: código por mail para ingresar
Estado: **no va** (23/12/2026: Thomas prefiere entrar solo con usuario y contraseña). Quedó programada en su rama, sin mergear.

## Contexto
Va encima de la 143. Thomas aprobó el ingreso con código por mail el 17/12/2026 y el bloqueo a la tercera clave equivocada el 21/12. Se suman: primero
usuario y contraseña, después el código. **Repo público: nada de datos reales.**

## Qué hacer
- Con la contraseña bien, la plataforma manda un código de 6 números. Vence a los 10 minutos, sirve una vez y se anula al tercer error. Hasta 5 por
  hora por persona. Se guarda solo una huella.
- Hasta poner el código no hay sesión: ninguna página se abre, aunque se llegue por otro camino.
- En un servidor es obligatorio: sin mail configurado no arranca. En la Mac queda apagado.
- Si el mail no funciona, quien administra el servidor puede generar un código por consola. Queda registrado.
- Todo queda en el registro de accesos, sin el código.

## Pruebas
Camino bueno; vencido, usado, de otra persona, de otro navegador, tres errores, seis pedidos; dos intentos a la vez; mail caído; persona sin mail o
desactivada en el medio; código por consola; con el ajuste apagado nada cambia.

## Qué hice
(pendiente)
