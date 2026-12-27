# 138 — Plataforma: pantallas con el diseño D y la marca Finauto, y un Inicio nuevo
Estado: lista en su rama; espera a Astra (sin cupo hasta el 26/12/2026) y que se mergee antes la 136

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
(Claude, 22/12/2026)
- `inicio.py` arma la pantalla nueva. Ventas, neto y publicidad salen de `pantalla_mes`, sin recalcular; la comparación con el mes anterior usa
  `resumen_ventas` con otro corte de días. Lo único que se calcula nuevo es la caja sumada por día.
- `base.html`, los estilos (`static/datos/estilo.css`), un JavaScript chico (`pantalla.js`), el ícono y las dos letras con su licencia. Se
  habilitaron los archivos estáticos de Django. **Para publicarla en un servidor falta decidir cómo se sirven** (hoy solo anda en la Mac).
- El Mes, Tablas, Historial, Estado e Ingresar conservan su contenido; cambió el aspecto y los importes se pueden tapar.
- Decisiones: las fuentes con el mismo problema van en un solo aviso; un pago de contenedor «previsto» que ya pasó pide que lo miren, no figura como
  vencido (puede estar pagado y sin marcar); una cotización que no es de hoy lleva su fecha; la caja dice hasta qué día llega.
- La comparación de ventas no incluye el día de hoy, y no aparece si el mes anterior no tiene ventas o no tiene ese día.
- Batería completa: **214 pruebas OK** (197 anteriores, tres con el texto esperado actualizado, y 17 nuevas).
- **Más color (pedido de Thomas, 22/12):** menú negro, bordó en lo elegido, los botones y «Para resolver», beige en tarjetas y encabezados, y verde para
  lo que viene bien. Cambia la regla anterior, que dejaba el bordó solo para lo que hay que mirar. En los números: verde = subió o está bien,
  bordó = bajó, resta o hay que mirarlo; siempre con flecha, signo o palabra al lado. Las barras de la caja se comparan con el día anterior.
  El verde de los gráficos (#4F9A5B) es más claro que el de los textos porque el otro se confundía con el bordó para quien no distingue rojo de verde.
- **Comprobado con una copia local de la base:** los 30 cierres de caja y el de 30 días antes coinciden con una cuenta hecha aparte; ventas, neto y
  publicidad son iguales a "El mes"; Inicio abre en 0,25 segundos. Mirada en navegador, en escritorio y celular (375 px, sin correrse de costado).
- **Tres textos (pedido de Thomas, 23/12):** «Sin ventas este mes» en vez de «Faltan datos de» cuando la bajada del canal está en verde y ya había
  ventas de antes; con la bajada vieja, caída o pausada, o en el mostrador (se carga a mano), sigue diciendo que faltan datos. «Falta 1 día» en
  singular. El Historial dice de qué cuenta y de qué día es cada fila. Se tocó `resumen.py` solo en los textos: ningún cálculo cambió. Cinco pruebas nuevas.

## Revisión
