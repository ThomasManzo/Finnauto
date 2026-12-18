# Tarea 123 — Plataforma: panel de estado de las bajadas
Estado: revisada (falta el OK de Thomas para mergear)
Rama: tarea/plataforma-panel-bajadas

## Objetivo
Que Thomas vea **en un solo lugar y de un vistazo** si los datos de cada cliente están bajando bien. Hoy se entera de
que algo no bajó cuando ve un número raro en el tablero. Con esto lo ve antes.

Para cada cliente y cada fuente (banco, Mercado Pago, Mercado Libre, Tiendanube, publicidad, dólar, etc.) el panel
muestra:
1. **Lo que dice quien baja los datos**: si la última bajada salió bien o no, el motivo si falló, cuándo fue y hasta
   qué día trae datos.
2. **La última importación a la plataforma**: cuándo fue, si entró completa, parcial o falló, y cuántas filas nuevas o
   rechazadas tuvo.
3. **El último dato que hay en la base**: la fecha más nueva que hay de esa fuente.
4. **Un semáforo**: verde (está todo bien), amarillo (mirar) o rojo (no está bajando).

Es una herramienta **interna, para Thomas**. Ningún cliente la ve. Por ahora no manda mails ni corre sola.

## Contexto
- La plataforma está en `plataforma/`. Es la tarea 120, ya mergeada: Django 5.2 + Postgres local en
  `~/finauto-plataforma/pg/`. Leer `plataforma/LEEME.md` y `plataforma/datos/MAPEO.md` antes de empezar.
- Hoy el importador ya registra cada carga en `Corrida`:
  - una por archivo;
  - y una por fuente de `control.json`, con `es_control=True`.
- Del `control.json` hoy guarda solo `ok`, `filas` y la hora. El archivo trae más por fuente:
  `desde`, `hasta`, `motivo`, `actualizado` y, según la fuente, otros campos (`ultima_descarga`, `descuadradas`,
  `raras`). El panel los necesita. Para el formato, mirar el `control.json` real del piloto, solo leyendo, en la
  carpeta `Datos/` que menciona la consigna 120.
- **Regla de oro (igual que la 120): no se toca nada de lo que usan los clientes hoy.** El importador solo lee la carpeta
  de Drive. No se escribe nada fuera de `plataforma/` y de esta consigna.
- **El repo es público**: nada de datos reales en archivos versionados. Las pruebas usan datos inventados.
- Quien opera esto no programa. Comentarios y textos de pantalla en criollo.

## Archivos permitidos
Solo dentro de `plataforma/` y la sección "Qué hice" de esta consigna. Ningún otro archivo del repo.

## Resultado esperado

### 1. Guardar todo lo del control
- `importar_control` guarda también `desde`, `hasta` y `motivo`, y el resto de los campos de cada fuente tal como vienen.
  Por ejemplo, en un campo JSON de `Corrida`.
- Si hace falta, una migración nueva. Va commiteada.
- Una fuente que desaparece del `control.json` no se borra: queda su último estado conocido.

### 2. Reglas del semáforo
Escribirlas en **un solo lugar** del código, con comentarios, y copiarlas en `MAPEO.md` en criollo.
- **Rojo**:
  - quien baja dice que falló (`ok` en falso);
  - la última importación de ese archivo dio `fallo`;
  - la última bajada (`actualizado`) tiene más de 50 horas.
- **Amarillo**:
  - la última importación dio `parcial` o tuvo filas rechazadas;
  - la última bajada tiene entre 26 y 50 horas;
  - en las fuentes diarias (bancos, Mercado Pago, su saldo y el dólar), `hasta` quedó más de 2 días hábiles atrás de
    hoy. Los días hábiles van de lunes a viernes; los feriados todavía no se cuentan: puede dar una falsa alarma y se
    acepta.
- **Verde**: todo lo demás.
- En ventas y publicidad, que `hasta` sea viejo **no** es alarma: puede ser que no hubo ventas. Se muestra igual.
- Al lado de cada amarillo y cada rojo va el porqué, en una frase. Por ejemplo: "la bajada de anoche no corrió (última
  hace 3 días)".
- Las horas se calculan y se muestran en hora de Buenos Aires.
- Los umbrales (26 h, 50 h, 2 días hábiles) quedan como constantes con nombre, fáciles de cambiar.

### 3. Comando `estado_bajadas`
- `manage.py estado_bajadas [--cliente X]` imprime una tabla por cliente con estas columnas: fuente, semáforo, porqué,
  última bajada, hasta, última importación y último dato en la base.
- Sale con un código distinto de 0 si hay algún rojo. Sirve para que más adelante una tarea programada avise.

### 4. Página `/estado/`
- Una página web con lo mismo que el comando, con login de Django.
- Cada usuario ve solo los clientes que le corresponden. Se usa `datos.acceso.para_usuario`, como ya está armado, y el
  permiso `datos.ver_todos_los_clientes` permite ver todos.
- Sin login, la página manda al login. No se puede ver otro cliente cambiando la dirección.
- Arriba, una línea de resumen. Por ejemplo: "2 clientes · 14 fuentes · 12 bien, 1 para mirar, 1 sin bajar".
- Después, un bloque por cliente con sus fuentes ordenadas: primero rojo, después amarillo y al final verde.
- Estilo: el sistema visual de los tableros de Finauto, el de `dashboard/app.py`.
  - Tokens de color y letras: más o menos líneas 88-97.
  - Barra lateral oscura con "● finauto", papel cálido, líneas en vez de cajas.
  - Copiar los estilos que hagan falta, sin importar ese archivo ni tocarlo.
  - Sin colores de ningún cliente.
- Solo lectura: la página no cambia nada.

### 5. Pruebas (datos inventados)
- Un caso de cada regla del semáforo, con la hora "de hoy" fija en la prueba.
- Una fuente que desaparece del control conserva su último estado.
- El aislamiento: un usuario del cliente A no ve el B, ni en la página ni pidiendo la dirección. Sin login, manda al
  login.
- El código de salida del comando con y sin rojos.
- Las 10 pruebas de la 120 siguen pasando.

## Comprobaciones
(Todas con `FINAUTO_DEBUG=1`.)
1. `manage.py check` y `manage.py makemigrations --check` sin errores. `manage.py test` pasa completo sobre Postgres.
2. Contra la carpeta **real** del piloto, solo en tu máquina:
   - sacar el sha256 de cada archivo;
   - correr `importar_csv` y `estado_bajadas --cliente horizon-global`;
   - volver a sacar el sha256: tiene que dar igual.

   Pegar la salida del comando en "Qué hice" **sin montos**. Fuentes, horas y semáforos sí.
3. Levantar `runserver` en la Mac, entrar con un usuario de prueba y sacar capturas de `/estado/`:
   - una en computadora y una en celular;
   - por ejemplo con Playwright, del `.venv` del repo o del de `plataforma/`;
   - guardarlas en `~/finauto-plataforma/capturas/123/`, **fuera del repo**;
   - decir en "Qué hice" dónde quedaron.
4. `git diff main --stat`: solo `plataforma/` y esta consigna. `grep` de control: no hay montos reales, mails ni rutas
   con el mail de la cuenta. No queda Postgres ni `runserver` corriendo.

## Qué hice

- Amplié `Corrida` y el importador para guardar el informe completo de cada fuente de `control.json`. La migración 0003 deja disponibles las corridas anteriores. El informe anterior de una fuente se conserva si la fuente desaparece del control.
- Agregué el comando `estado_bajadas` y la página de solo lectura `/estado/` con login de Django y acceso por membresía o permiso explícito. Los dos consultan las mismas reglas y fechas en hora de Buenos Aires. Agrupé los movimientos y saldos de Galicia, y el saldo y las liberaciones de Mercado Pago, bajo sus respectivas bajadas, mostrando la importación y la fecha guardada de cada archivo. Documenté el uso en `plataforma/LEEME.md` y las reglas en `MAPEO.md`.
- Con `FINAUTO_DEBUG=1`, desde `plataforma/`, pasaron `manage.py check`, `manage.py makemigrations --check` y las 15 pruebas de `manage.py test` sobre Postgres, incluidas las 10 de la tarea 120. Instalé en `plataforma/.venv` las dependencias que ya estaban fijadas, sin agregar otras. Verifiqué en procesos de consola los códigos 1 con rojo y 0 sin rojos.
- Apliqué las migraciones y corrí `importar_csv` y `estado_bajadas` para el piloto. La importación terminó bien. Cotejé el control de las ocho fuentes y las fechas máximas de cada CSV contra la base. Los 11 archivos de Drive conservaron su SHA-256. El panel dio ocho verdes y el comando salió con código 0.
- Probé el login, el cierre de sesión y el aislamiento por cliente con usuarios y datos inventados. Las capturas quedaron en `~/finauto-plataforma/capturas/123/computadora.png` y `~/finauto-plataforma/capturas/123/celular.png`. Apagué Postgres y `runserver`.
- Revisé el diff contra `main`. Los cambios se limitan a `plataforma/` y esta consigna. La transcripción omite el nombre del cliente y las cantidades. Los ejemplos de las pruebas son inventados.
- Ajustes de la revisión de Claude. El semáforo mide el atraso desde la importación más nueva si falta el control y avisa en amarillo si solo hay datos guardados. Documenté la regla en `MAPEO.md`, estiré el fondo de la barra lateral hasta el pie y agregué `XFrameOptionsMiddleware`. Pasaron `check`, `makemigrations --check` y las 17 pruebas en Postgres. Rehice `~/finauto-plataforma/capturas/123/computadora.png` con datos inventados y apagué Postgres y `runserver`.

Salida de `estado_bajadas` para el piloto, con el encabezado del cliente y las cantidades omitidos.

```text
Fuente | Semáforo | Por qué | Última bajada (Buenos Aires) | Hasta | Última importación (Buenos Aires) | Último dato en la base
Dólar oficial | verde | — | 17/12/2026 06:48 · Bien | 16/12/2026 | dolar.csv · 18/12/2026 02:21 · Bien · [cantidades omitidas] | 16/12/2026
Galicia | verde | — | 17/12/2026 20:01 · Bien | 16/12/2026 | galicia_movimientos.csv · 18/12/2026 02:21 · Bien · [cantidades omitidas] | 16/12/2026
 |  |  |  |  | galicia_saldo.csv · 18/12/2026 02:21 · Bien · [cantidades omitidas] | 17/12/2026
Mercado Pago | verde | — | 17/12/2026 06:43 · Bien | 16/12/2026 | mp_movimientos.csv · 18/12/2026 02:21 · Bien · [cantidades omitidas] | 16/12/2026
Publicidad de Mercado Libre | verde | — | 17/12/2026 06:48 · Bien | 16/12/2026 | ml_publicidad.csv · 18/12/2026 02:21 · Bien · [cantidades omitidas] | 16/12/2026
Saldo de Mercado Pago | verde | — | 17/12/2026 09:30 · Bien | 16/12/2026 | mp_saldo.csv · 18/12/2026 02:21 · Bien · [cantidades omitidas] | 16/12/2026
 |  |  |  |  | mp_liberaciones.csv · 18/12/2026 02:21 · Bien · [cantidades omitidas] | 16/12/2026
Tipos de dólar | verde | — | 17/12/2026 06:48 · Bien | 16/12/2026 | dolar_tipos.csv · 18/12/2026 02:21 · Bien · [cantidades omitidas] | 16/12/2026
Ventas de Mercado Libre | verde | — | 18/12/2026 02:00 · Bien | 17/12/2026 | ml_ventas.csv · 18/12/2026 02:21 · Bien · [cantidades omitidas] | 17/12/2026
Ventas de Tiendanube | verde | — | 18/12/2026 02:00 · Bien | 26/11/2026 | tn_ordenes.csv · 18/12/2026 02:21 · Bien · [cantidades omitidas] | 26/11/2026
```

## Revisión
Claude, 18/12/2026. **Aprobable.**
- Corrí `check`, `makemigrations --check` y las 17 pruebas sobre Postgres: todo bien. No queda Postgres ni `runserver`
  corriendo. El diff contra `main` toca solo `plataforma/` y esta consigna, sin datos reales.
- Revisé el código:
  - el semáforo está en un solo lugar (`datos/estado_bajadas.py`), con los umbrales como constantes;
  - la página exige login, filtra por membresía con `para_usuario`, es solo lectura y sale del sistema con un formulario
    POST con CSRF.
- Miré las dos capturas: respetan el sistema visual de Finauto en computadora y en celular.
- Pedí tres ajustes y quedaron hechos en `34aff23`:
  1. una fuente sin control quedaba verde para siempre; ahora mira la edad de su última importación;
  2. la barra lateral se cortaba en páginas largas;
  3. se agregó la protección contra que la página se muestre metida dentro de otra (`X-Frame-Options`).
- Para cuando haya servidor: falta la configuración de producción (HTTPS, cookies seguras, hosts permitidos). Va en la
  etapa del servidor, no acá.
