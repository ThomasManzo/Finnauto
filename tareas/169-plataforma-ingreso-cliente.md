# 169 · Plataforma: que la gente de un cliente pueda entrar a ver lo suyo

Rama `tarea/plataforma-ingreso-cliente`, apilada sobre la 168. Programada por Claude (Codex sin cupo). Espera a Astra.

## Por qué
Hoy todas las pantallas son del equipo de finauto. Para ofrecer la plataforma, el cliente tiene que poder entrar y ver solo su empresa.

## Qué tiene que hacer
- Usuario y contraseña, nada más (decisión de Thomas, 23/12/2026). La contraseña la elige cada persona con un link que sirve una vez.
- Cerrado por defecto: no entra nadie hasta que finauto lo habilita. La baja corta en el momento.
- Dos roles: `dueno` ve Inicio, Caja, Cuentas, Cruce, El mes, Stock y Conexiones; `operativo` ve Cuentas, Cruce, Stock y Conexiones.
- Tablas, Historial, Buscar y las descargas siguen siendo internas. A un cliente no se le ofrece ningún enlace que no pueda abrir.
- Conexiones, para el cliente, dice qué cuenta, hasta qué día y si anda. Sin nombres de archivos ni motivos internos.

## Aceptación
- Prueba que recorra todos los enlaces que ve cada rol: todos abren y ninguno muestra algo de otro cliente.
- Lo mismo con una copia de los datos reales.

## Qué hice
- `PANTALLAS`, `pantallas` y `cliente_en_pantalla` en `datos/acceso.py`; decorador `pantalla` en `vistas.py`; `ElegirClave` en `seguridad.py`; comando
  `usuario_cliente`; `estado_cliente.html` y `clave.html`. No agrega tablas a la base.
- Los datos del link van después del «?» para que no queden en el registro de pedidos, y pasan enseguida a la sesión.
- Con la copia real: dueño y operativo de los dos clientes, todos los enlaces abren y no aparece nada del otro.
- Para que decida Thomas: si el operativo tiene que ver algo más o algo menos.

**Segunda vuelta, con Astra (26/12).** Seis puntos corregidos, cada uno con su prueba:
1. Dar de alta a alguien que ya existe en otro cliente frena y pregunta si es la misma persona.
2. Dos links abiertos en el mismo navegador ya no se mezclan: cada pestaña cambia la contraseña de quien dice.
3. Un link confirmado dos veces a la vez vale una sola.
4. Si falla una importación, el dueño ve hasta qué día llegan los datos, no el archivo ni el motivo.
5. El código del link no queda escrito en la consola de desarrollo.
6. En Conexiones, cada cuenta de banco dice hasta qué día llega.

Además, no se generan links para usuarios del equipo. Falta que Thomas decida qué ve el operativo.

**Tercera vuelta, con Astra (26/12).** Cuatro puntos:
1. Un usuario del equipo no recibe links, y un link viejo deja de servir si la persona pasa a ser del equipo.
2. El código del link tampoco se escribe en la consola con el desarrollo apagado.
3. Si lo bajado no se pudo importar, el cliente ve hasta qué día llega la base y no la bajada.
4. Confirmar un link no arruina el que está abierto en otra pestaña.
