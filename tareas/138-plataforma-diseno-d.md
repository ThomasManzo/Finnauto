# 138 — Plataforma: pantallas con el diseño D y la marca Finauto, y un Inicio nuevo
Estado: en curso (Claude; Codex y Astra sin cupo hasta el 26/12/2026)

## Contexto
Thomas eligió el diseño D el 22/12/2026, con la marca de la web: hueso, carbón y bordó, Fraunces y Libre Franklin. La maqueta y las reglas están en
`docs/diseno-sistema.md` (no versionado). Esta tarea lleva ese diseño a la pantalla interna de la 136 y suma la pantalla de **Inicio**.
Va encima de la rama de la 136: **no se mergea antes que ella**. No cambia nada de lo que ven los clientes ni sus tableros.

**Repo público: nada de datos reales.** Pruebas con datos inventados.

## Qué hacer
### 1. El aspecto, en todas las pantallas (Inicio, El mes, Tablas, Historial, Estado, Ingresar)
- Barra de arriba carbón con el logo y el cliente; menú claro a la izquierda con íconos; recuadros blancos sobre fondo hueso.
- Los estilos salen de `base.html` a un archivo propio. Letras guardadas en el proyecto con su licencia: la página no pide nada a internet.
- El bordó es solo para lo que hay que mirar (alerta, vencido, falla, diferencia). Ocre para lo que puede esperar; verde para lo que está bien. Nunca
  color solo: siempre con palabra o ícono.
- Se usa en el celular sin correr la página de costado. Foco visible con el teclado, contraste AA, respeta "menos movimiento".
- Un solo archivo chico de JavaScript, propio, para "Pausar" la cinta y "Ocultar importes" (que se recuerda en ese navegador y vale para todas las
  pantallas). Sin JavaScript se ve todo igual, sin esos dos botones.

### 2. Inicio (`/c/<codigo>/`), adonde lleva la portada
Mismas reglas de acceso y de registro que las otras rutas `/c/`. Solo datos que existen: nada de la maqueta que no se pueda calcular todavía.
- **Cinta:** dólar oficial, MEP y blue (venta, y cuánto cambió contra la cotización anterior), ventas del último día con datos, próximo vencimiento.
- **Caja, siempre a la vista:** Galicia (saldo) más Mercado Pago (disponible), por moneda y sin mezclar monedas. Debajo, cada cuenta con la fecha de su
  saldo; cuánto cambió contra 30 días antes; el día más bajo; las barras de los últimos 30 días; y el equivalente en dólares al MEP, diciendo cuál.
  Un día sin saldo informado repite el anterior de esa cuenta y se avisa. Si una cuenta todavía no tenía saldo, ese día no tiene total. Si a una
  cuenta le falta todo dato, el total dice cuál falta.
- **Para resolver:** fuentes en rojo o amarillo, deudas sin pagar vencidas o que vencen en 7 días, pagos de contenedores previstos en esa misma ventana,
  y contenedores con la llegada estimada pasada y sin llegada real. Lo más grave primero, cinco a la vista y cuántos más hay. Cada uno con su enlace.
- **Tarjetas:** ventas del mes contra los mismos días del mes anterior, neto de ventas, publicidad, por pagar, mercadería en camino, datos al día. Los
  números del mes son los mismos indicadores de "El mes".
- **"Quiero ver primero":** Caja, Ventas o Pagos. Ordena la página y se recuerda con una cookie propia, sin datos adentro.
- **Queda afuera** (no hay de dónde sacarlo): ¿Y si…?, cruce del banco, stock por terminarse, preguntas y buscador general.

## Archivos permitidos
`plataforma/datos/`: `inicio.py` (nuevo), `vistas.py`, `templates/`, `static/datos/` (nuevo), `pruebas/`. `plataforma/finauto/urls.py`,
`plataforma/finauto/settings.py` (solo archivos estáticos), `plataforma/LEEME.md` y esta consigna. Sin modelos, migraciones ni dependencias. Los cálculos
de `resumen*.py` no se tocan.

## Pruebas (datos inventados)
1. Permisos y registro de la ruta nueva, igual que las otras; dos clientes sin mezcla.
2. Caja: dos cuentas, días salteados, cuenta que empieza después, cuenta sin saldo, saldo negativo, dólares aparte, cero real.
3. Dólar sin cotización anterior; cliente sin ningún dato; mes sin mes anterior.
4. Vencimientos: ayer, hoy, en 7 y en 8 días, pagada, sin vencimiento. Contenedor atrasado y contenedor recibido.
5. Los números de ventas, neto y publicidad son iguales a los de "El mes".
6. La cookie solo acepta las tres opciones. Texto con HTML, escapado.
7. Ninguna pantalla pide nada a otro sitio. Las 197 pruebas anteriores siguen pasando.

## Qué hice

## Revisión
