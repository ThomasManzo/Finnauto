# Tarea 128 — Plataforma: permisos por rol, registro de accesos, secretos cifrados y pruebas de aislamiento
Estado: aprobada y mergeada (21/12/2026)
Rama: tarea/plataforma-seguridad-base

## Objetivo
Dejar la plataforma segura en todo lo que no depende del servidor (bloque B4 del plan), antes de sumar conectores:
1. **Permisos reales por rol**: hoy cualquier persona con acceso a un cliente puede guardar. Separar Finauto, dueño y operativo.
2. **Registro de accesos**: quién entró, quién falló, quién miró o cambió qué. No se puede editar ni borrar.
3. **Frenos al ingreso y sesiones**: bloqueo después de varios intentos fallidos, sesiones que vencen y ajustes seguros para producción.
4. **Secretos cifrados**: un lugar para guardar los tokens de los conectores cifrados en la base, sin que el valor aparezca nunca en
   pantalla, en el historial ni en los errores.
5. **Pruebas de aislamiento**: pruebas automáticas que intentan ver o cambiar datos de otro cliente y tienen que fallar, incluida una
   que obliga a clasificar cada tabla nueva.

## Contexto
- Leer `plataforma/LEEME.md`, `plataforma/datos/MAPEO.md`, `datos/acceso.py`, `datos/models.py`, `datos/vistas.py`,
  `finauto/settings.py`, `finauto/urls.py` y las migraciones 0008 y 0009 (cómo se protegen tablas con triggers de Postgres).
- Hoy no hay pantallas para el cliente: solo el panel `/estado/` y los comandos de consola, que opera quien administra la base. Esta tarea
  prepara las reglas para cuando haya pantallas; no arma pantallas nuevas.
- El ingreso con código por mail y el segundo factor de los administradores van en el servidor (B5, Cloudflare Access o similar):
  **fuera de alcance**. También quedan afuera las copias de seguridad, los dos ambientes y el usuario de base sin permiso de TRUNCATE.
- Ningún token real se carga en esta tarea. Los de Mercado Libre, Mercado Pago y Tiendanube siguen donde están hoy: no tocar las bajadas
  ni nada de lo que hoy usan los clientes.
- **El repo es público**: en código, pruebas y documentación, solo ejemplos inventados. Codex prueba **solo con datos inventados**; la
  prueba con una copia de los datos del piloto la hace Claude en la revisión.

## Archivos permitidos
Solo dentro de `plataforma/` (código, migraciones nuevas, comandos, pruebas existentes que haya que adaptar, `finauto/settings.py`,
`requirements.txt`, `LEEME.md` y `datos/MAPEO.md`) y la sección "Qué hice" de esta consigna. Si hace falta tocar otro, se anota en
"Qué hice" y se pregunta.

## Qué hacer

### 1. Permisos por rol, en un solo lugar
- Una tabla de reglas en `datos/acceso.py` que diga, por cada modelo con datos de cliente, qué rol puede **ver** y cuál puede **guardar**:
  - **Finauto**: grupo de Django `Finauto` (lo crea una migración de datos, con los permisos de abajo; como Django crea los permisos
    después de migrar, la migración crea o recupera explícitamente los dos permisos antes de asignarlos. Probar desde una base vacía). Ve todos los clientes
    (`ver_todos_los_clientes`, que ya existe). Para guardar en cualquier cliente sin membresía necesita un permiso nuevo explícito,
    `administrar_todos_los_clientes`. Ver todos no alcanza para escribir (como hoy).
  - **Dueño**: ve todo lo de su cliente y guarda cuentas y parámetros. Es el único rol de cliente que ve las membresías (quién tiene acceso).
  - **Operativo**: ve los datos de su cliente, pero no las membresías, y hoy no guarda nada. Cuando existan cargas manuales desde la web,
    se suman a la tabla como guardables por operativo.
  - Originales, secretos y el registro de accesos **no se exponen** por esta entrada a nadie: solo por consola.
  - Los clientes inactivos no se ven ni se guardan, **tampoco para Finauto**. Por esta entrada solo se guardan cuentas y parámetros.
    Ser superusuario de Django no reemplaza los permisos explícitos: un superusuario sin membresía ni permisos no ve ni guarda nada.
- `consultar` y `guardar` aplican la tabla. Un usuario con membresía de operativo que intenta guardar recibe `PermissionDenied`, igual que
  hoy alguien sin membresía. Mantener lo que ya está: cliente inactivo o usuario inactivo no ve ni guarda; no se cambia el cliente de una
  fila existente; pedir algo de otro cliente da lo mismo que algo que no existe.
- Una persona con membresía en dos clientes ve cada uno con su rol: ser dueño en uno no da permisos en el otro.
- `pruebas/test_plataforma.py` hoy exige que un operativo pueda guardar: adaptarla al criterio nuevo, conservar todas las comprobaciones
  de aislamiento que ya tiene y sumar los casos en que el dueño sí guarda.

### 2. Registro de accesos
- Modelo nuevo `RegistroAcceso` (no depende de un solo cliente, así que no hereda `DatoCliente`): momento, usuario (opcional, con
  `PROTECT`; las personas se desactivan, no se borran) y una copia del nombre de usuario como texto, origen (`web` o `consola`), acción,
  cliente (opcional, `PROTECT`), modelo, cuántas filas, IP (opcional) y un `detalle` JSON. Las acciones de consola sin persona
  identificada (secretos, auditoría) se registran con origen `consola` y el usuario del sistema operativo como texto.
- Acciones: ingreso correcto, ingreso fallido (con el nombre que se escribió, aunque no exista), ingreso bloqueado, salida, consulta,
  consulta de un cliente sin permiso (rechazada), guardado (en `detalle`, los campos que cambiaron con su valor anterior y el nuevo),
  guardado rechazado, secreto guardado, secreto rotado, secreto borrado. **Nunca** se guarda una contraseña ni el valor de un secreto.
- El guardado correcto se registra dentro de la misma transacción que el cambio: si el cambio se deshace, el registro también. Los
  **rechazos** (guardado rechazado, consulta rechazada, ingreso fallido o bloqueado) se escriben **fuera** de la transacción que se
  deshace, y una prueba comprueba que sobreviven al error.
- El panel `/estado/` registra qué clientes se consultaron, aunque se muestren varios juntos. Los ingresos se toman de las señales de Django (`user_logged_in`, `user_logged_out`, `user_login_failed`).
- Inmutable en la aplicación (como `Original` y `Cambio`) y en Postgres: trigger que rechaza UPDATE y DELETE, y también TRUNCATE
  (trigger de sentencia). La migración que lo crea tiene su reversa.
- Ojo: la limpieza de `TransactionTestCase` de Django usa TRUNCATE, y hay una prueba de migración que vuelve la base hasta la 0009.
  Adaptar **solo la limpieza de la base de pruebas** (sin debilitar la protección real) y que esa prueba deje siempre la base en la
  última migración.
- Comando `auditoria` para leerlo por consola: filtros `--cliente`, `--usuario`, `--accion`, `--desde`, `--hasta` (fechas de Buenos Aires,
  incluidas) y `--limite` (50 por defecto; si hay más, lo dice). Del más nuevo al más viejo, en criollo.

### 3. Frenos al ingreso y sesiones
- Bloqueo: después de 3 ingresos fallidos (Thomas, 21/12; antes decía 5) en 15 minutos para el mismo nombre de usuario, **o** 20 desde la misma IP, se rechaza todo intento
  (aunque la contraseña sea correcta) hasta que pasen 15 minutos desde el último fallo. Se cuenta con `RegistroAcceso`. El mensaje es
  el mismo exista o no el usuario y no dice cuánto falta. Los números van como constantes con nombre, fáciles de cambiar.
- El bloqueo se comprueba **antes** de autenticar (en un backend de autenticación o en el formulario de ingreso, no solo en las señales).
  Los intentos rechazados por bloqueo quedan registrados pero **no** reinician los 15 minutos. Contemplar intentos simultáneos: varios
  pedidos a la vez no tienen que poder pasar el límite (por ejemplo, con un bloqueo de fila o consultivo de Postgres por usuario e IP).
- La IP sale de `REMOTE_ADDR`. Solo si `FINAUTO_DETRAS_DE_PROXY=1` **y** el pedido llega desde una dirección de la lista
  `FINAUTO_PROXIES_CONFIABLES` (direcciones o redes, separadas por comas), se toma del encabezado que escribe el proxy (el último valor,
  el que agrega el proxy, no el primero que manda el navegador). Con `FINAUTO_DETRAS_DE_PROXY=1` y la lista vacía, no arranca. Sin eso,
  o desde otra dirección, un encabezado falso no cambia la IP registrada. Lo mismo para `SECURE_PROXY_SSL_HEADER`: solo con el proxy
  habilitado (los valores reales del servidor se definen en B5).
- Sesiones: vencen a las 8 horas **contadas desde el ingreso**, aunque haya actividad (no se renuevan con cada pedido), y al cerrar el
  navegador. La cookie de sesión y la de CSRF son seguras (solo HTTPS) cuando el modo de
  desarrollo está apagado. Al entrar, Django rota la sesión (comprobarlo con una prueba).
- Fuera del modo de desarrollo: `ALLOWED_HOSTS` y `CSRF_TRUSTED_ORIGINS` salen de variables de entorno (sin valor, no arranca), redirección
  a HTTPS, HSTS de un año **sin** subdominios ni preload, `SECURE_PROXY_SSL_HEADER` solo con `FINAUTO_DETRAS_DE_PROXY=1`, contenido
  sin "sniffing" y `Referrer-Policy` estricta. En desarrollo, `ALLOWED_HOSTS` acepta solo `127.0.0.1` y `localhost`.
- Contraseñas: validadores de Django con mínimo de 12 caracteres, comunes, parecidas al usuario y solo números.
- Con un entorno de producción de prueba (variables inventadas), `manage.py check --deploy` solo puede dar `security.W005` y
  `security.W021`, que salen por haber elegido HSTS sin subdominios ni preload (a propósito: no afectar otros subdominios). Se dejan
  visibles y se documentan en el LEEME. **No silenciar ninguna advertencia de seguridad**: si aparece otra, anotarla en "Qué hice" y
  dejarla para que decidan Claude y Thomas.

### 4. Secretos cifrados
- Modelo `Secreto`: cliente (opcional; sin cliente = secreto general de Finauto, como la cuenta de la Sheet), nombre (slug), valor
  cifrado, versión de la clave con que se cifró, creado y actualizado. Único por cliente y nombre (cuidar que el único funcione también
  cuando el cliente es nulo).
- Cifrado con Fernet de la librería `cryptography` (sumarla fijada en `requirements.txt`, con la versión exacta). Las claves salen de
  `FINAUTO_CLAVES_CIFRADO` (lista separada por comas: la primera cifra, todas descifran, para poder rotar). Sin la variable, cualquier
  operación con secretos falla con un mensaje claro; el resto de la plataforma arranca igual. **Nunca** una clave por defecto, ni siquiera
  en desarrollo; las pruebas generan la suya.
- Funciones `guardar_secreto(cliente, nombre, valor)` y `leer_secreto(cliente, nombre)` para que las usen los conectores. El valor nunca
  aparece en `repr`, `str`, mensajes de error, el historial (`Cambio`), el registro de accesos ni los avisos. Si una clave no descifra,
  el error dice cuál secreto falló, no el contenido.
- Comando `secreto`:
  - `guardar --cliente CODIGO --nombre NOMBRE` (o `--general`): pide el valor por teclado sin mostrarlo (`getpass`), o lo lee de la entrada
    estándar si no es una terminal. **Nunca** como argumento, porque quedaría en el historial de la consola.
  - `listar`: nombres, cliente, versión de clave y fechas. Sin valores.
  - `rotar`: vuelve a cifrar todos con la primera clave, en una sola transacción: o rota todos o ninguno. Idempotente. Una prueba
    comprueba que, después de rotar, todo se lee con la clave nueva sola (sacando la vieja de la variable).
  - `borrar --cliente CODIGO --nombre NOMBRE --confirmar`: sin `--confirmar` no hace nada y dice qué borraría.
  - No hay subcomando para mostrar un valor.

### 5. Pruebas de aislamiento
- Dos clientes inventados, cada uno con un dueño y un operativo, datos en todos los modelos, más una persona de Finauto, una con
  `ver_todos` y sin `administrar_todos`, una inactiva y un cliente inactivo.
- Para **cada** modelo de la tabla de reglas: nadie de un cliente ve ni guarda datos del otro, ni por `cliente_id`, ni por `pk`, ni
  cambiando el cliente de una fila. El operativo no guarda. Lo rechazado queda en el registro.
- **Prueba guardiana**: recorre **todos** los modelos de la app `datos` (con datos de cliente o generales, como `RegistroAcceso`) y falla
  si alguno no está en la tabla de reglas ni en la lista explícita de "solo consola". Así una tabla nueva no puede quedar sin clasificar.
- El panel `/estado/`: sin sesión redirige al ingreso; cada usuario ve solo sus clientes; después de 8 horas la sesión venció.
- Bloqueo: 3 fallos bloquean, el cuarto intento con la contraseña correcta también falla, a los 15 minutos vuelve a entrar; los intentos
  durante el bloqueo no lo estiran; un encabezado de IP falso sin `FINAUTO_DETRAS_DE_PROXY` no esquiva el límite por IP.
- Con el proxy habilitado, un encabezado de IP que llega desde una dirección fuera de `FINAUTO_PROXIES_CONFIABLES` se ignora.
- Superusuario sin membresía ni permisos: no ve ni guarda. Finauto no ve clientes inactivos.
- Registro: UPDATE, DELETE y TRUNCATE por SQL directo fallan. Ningún valor de secreto ni contraseña aparece en ninguna fila del registro
  ni del historial (buscar el texto exacto del secreto y de la contraseña de prueba en todas las columnas de texto y JSON).
- Secretos: ida y vuelta; rotación con dos claves; clave equivocada da error sin el valor; sin la variable falla claro; `guardar` no acepta
  el valor como argumento; `listar` no lo muestra.

### 6. Documentación
- `plataforma/LEEME.md`: sección "Seguridad" en criollo: qué ve y qué guarda cada rol, cómo dar acceso a una persona (membresía o grupo
  Finauto), cómo leer el registro, cómo guardar y rotar secretos, qué variables de entorno hacen falta en producción y qué quedó para el
  servidor (código por mail, segundo factor, copias, usuario sin TRUNCATE).
- Ejemplos inventados en todo.

## Comprobaciones
- `manage.py check`, `makemigrations --check` y todas las pruebas (`test --noinput`) en verde. Las 100 que ya había siguen pasando.
- `check --deploy` con el entorno de producción de prueba: solo `security.W005` y `security.W021`.
- Las migraciones nuevas van hacia adelante y hacia atrás en una base de prueba.
- `git diff --check` limpio. Buscar en el diff datos reales (nombres de clientes, montos, mails): nada.
- Todo con datos inventados. No usar la base local del piloto (`~/finauto-plataforma/pg/`) ni archivos de clientes: la prueba con una
  copia de los datos del piloto la hace Claude en la revisión.

## Qué hice
Implementación terminada, sólo dentro de `plataforma/` y esta consigna.

- `datos/acceso.py`: tabla central por modelo y rol, lista de tablas de consola, permisos explícitos
  de lectura y administración, clientes activos y guardados limitados a cuentas/parámetros. Se
  conserva el aislamiento por cliente, por ID y al intentar cambiar el cliente de una fila.
- `models.py` y migraciones 0010/0011: registro de accesos inmutable en aplicación y Postgres
  (UPDATE, DELETE y TRUNCATE), secretos únicos también sin cliente, permiso de administración
  y grupo Finauto. La migración crea explícitamente los permisos antes de asignarlos.
- `auditoria.py`, `seguridad.py`, `apps.py` y la vista: señales de ingreso/salida, consultas por
  cliente, antes/después de guardados, rechazos persistentes, bloqueo por usuario/IP con candados
  de Postgres y vencimiento fijo de sesión. Los rechazos usan conexión independiente en UTC;
  sus referencias se guardan en el detalle, sin FK a filas que podrían estar sin confirmar o
  bloqueadas por la operación rechazada. Los guardados correctos comparten transacción con el dato.
- `settings.py`: cookies seguras, HTTPS, HSTS, validadores de contraseña, entorno obligatorio y
  confianza explícita en el proxy. Se valida el entorno antes de iniciar una base local.
- `secretos.py` y comandos `secreto`/`auditoria`: Fernet/MultiFernet, rotación completa e idempotente,
  valores sólo por teclado oculto o stdin, listado sin valores, borrado confirmado y filtros de
  auditoría con fechas de Buenos Aires. La versión es la huella de la clave, estable aunque se
  retire otra clave de la lista. Los errores de argumentos del comando tampoco repiten valores.
- Instalé en `plataforma/.venv` y fijé en `requirements.txt`: `cryptography==51.0.1`, más sus
  dependencias `cffi==2.1.1` y `pycparser==3.12`. No se cargaron claves ni tokens reales.
- Adapté la prueba existente del operativo, conservando los controles anteriores. Sumé pruebas
  de todos los modelos en ambas direcciones, roles distintos por cliente, grupo Finauto,
  superusuario sin permisos, clientes/usuarios inactivos, registro, sesiones, proxy, bloqueos
  simultáneos por usuario y por IP, secretos, comandos y migraciones.
- El runner permite limpiar con TRUNCATE únicamente durante la limpieza de bases `test_`, en
  una transacción; la protección normal sigue activa. La prueba de migración anterior restaura
  la última migración. `LEEME.md` y `MAPEO.md` explican el funcionamiento en criollo.

Comprobaciones realizadas con datos inventados y un Postgres temporal aislado, indicando
siempre `FINAUTO_DB_URL`. No se abrió la base del piloto ni archivos de clientes:

- `manage.py test --noinput`: **119 pruebas en verde**, incluidas las 100 anteriores.
- `manage.py check`: sin problemas.
- `manage.py makemigrations --check`: sin cambios pendientes.
- `manage.py check --deploy` con entorno ficticio: sólo **security.W005 y security.W021**,
  visibles y documentadas, sin silenciar advertencias.
- Arranque sin hosts, sin orígenes CSRF y con proxy habilitado sin lista confiable: los tres
  casos se rechazan antes de abrir la base.
- Migraciones desde base vacía y reversa/avance 0011 → 0009 → 0011 comprobados por las pruebas;
  se verifica el grupo incluso borrando previamente sus permisos. También pasan las pruebas
  anteriores que retroceden a 0004.
- `pip check`: sin dependencias rotas. `git diff --check`: limpio.
- Postgres temporal apagado y carpeta temporal eliminada; no se apagó ningún otro servidor.
- Revisión del diff: ejemplos inventados, sin datos de clientes, claves, valores de secretos
  ni correos reales. Los archivos temporales de prueba no forman parte del commit.

## Dudas

No quedan dudas que impidan revisar la tarea. Las referencias de los rechazos están en JSON
para que el registro sobreviva incluso si las filas referenciadas todavía no fueron confirmadas;
la identidad textual queda conservada. La prueba con copia del piloto corresponde a la revisión.
Lo de B5 sigue fuera de alcance: código por mail, segundo factor, copias, dos ambientes y usuario
de base sin TRUNCATE.

## Revisión
**Claude (21/12/2026):** revisé el diff completo. 119 pruebas, `check`, `makemigrations --check` y `check --deploy` (solo W005 y
W021) OK. Con una copia de los datos del piloto: las dos importaciones y los dos modos de verificación dan igual que antes; el grupo
Finauto tiene los dos permisos; un dueño de prueba ve solo su cliente y Finauto ve los dos; tras 5 fallos no entra ni con la clave
buena; el secreto no queda en claro en la base. Copia borrada y base original apagada.
Corregí dos detalles, con pruebas: un secreto vacío (stdin vacío o un Enter de más) pisaba el anterior; una consulta sin sesión quedaba
registrada con el usuario de la computadora en vez de "sin sesión".
Para B5: `nulls_distinct` del único de secretos necesita Postgres 15 o más. Bloquear por usuario permite que alguien deje a otro afuera
15 minutos a propósito: es lo normal en este tipo de freno y se revisa con el código por mail.

**Astra, primer control (21/12/2026): no mergear todavía.** 4 bloqueantes, corregidos por Claude con pruebas: `secreto --cliente ""`
caía en el secreto general; si la terminal no oculta lo escrito, `getpass` mostraba el valor (ahora cancela); volver a entrar con la
sesión abierta renovaba las 8 horas sin cambiar el identificador (ahora siempre lo cambia); la pantalla de error de desarrollo no tapaba
`FINAUTO_CLAVES_CIFRADO` ni `FINAUTO_DB_URL` (filtro propio). Mejoras tomadas: el ingreso asincrónico pasa por el mismo freno; la
limpieza de pruebas mira también la base conectada de verdad; una consulta sin ningún cliente habilitado queda como rechazada;
`auditoria` escapa saltos de línea. Queda para B5: exigir `FINAUTO_DB_URL` fuera del modo de desarrollo (hoy cambiaría el uso local).

**Astra, segundo control:** los tres primeros resueltos; el cuarto a medias: una variable local con los datos de conexión todavía podía
mostrar la contraseña de la base en la pantalla de error. Corregido: el filtro tapa cualquier variable cuyo contenido incluya la
contraseña de la base, una clave de cifrado o la clave de Django. Probado renderizando la pantalla de error completa (la prueba falla
sin el arreglo).

**Astra, tercer control:** dos detalles más, corregidos: las contraseñas de menos de 4 caracteres quedaban visibles (ahora se tapa
cualquier valor no vacío) y el control usaba `repr()`, que podía disparar consultas o romper la pantalla; ahora usa el mismo `pprint`
de Django que la pantalla ya usa, que no falla. Prueba con contraseña corta y una variable que falla al mostrarse (falla sin el arreglo).

**Astra, cuarto control:** el `pprint` se corría una vez por cada clave y Django lo volvía a correr: una consulta pendiente en una
variable se ejecutaba de más. Corregido: se formatea una sola vez y la pantalla recibe ese texto ya armado. Prueba que cuenta consultas
contra el filtro normal de Django: iguales (sin el arreglo, el doble).

**Claude y Astra (21/12/2026): aprobada** (quinto control de Astra: "Sí, se puede mergear"). 120 pruebas OK. Thomas dio el OK y pidió
bloquear a la tercera clave equivocada (no a la quinta): cambiado en `FALLOS_USUARIO`, con las pruebas atadas a esa constante (120
OK). Mergeada a main y subida a GitHub el 21/12/2026.
