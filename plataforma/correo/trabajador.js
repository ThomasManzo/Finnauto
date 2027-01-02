// Corre en Cloudflare. Recibe los mails de facturas@finauto.com.ar y se los pasa enteros a la plataforma, que decide.
// PLATAFORMA es la dirección de la plataforma, sin barra al final. No lleva claves: lo que vale es el código de la dirección a la que escribieron.
export default {
  async email(mensaje, entorno) {
    const cuerpo = await new Response(mensaje.raw).arrayBuffer();
    const respuesta = await fetch(entorno.PLATAFORMA + '/recibir-mail/', {
      method: 'POST',
      headers: { 'Content-Type': 'message/rfc822', 'X-Finauto-Para': mensaje.to },
      body: cuerpo,
      redirect: 'manual',
    });
    if (respuesta.status === 200) return;
    // Un «no» de la plataforma trae el motivo y vuelve a quien mandó el mail. Cualquier otra cosa (está caída, se está actualizando)
    // no lo trae: con un error, Cloudflare le pide a quien lo mandó que pruebe más tarde, y el mail no se pierde.
    if (respuesta.status === 400 || respuesta.status === 404) {
      const motivo = await respuesta.json().then((r) => r.motivo, () => null);
      if (motivo) {
        mensaje.setReject(motivo.normalize('NFD').replace(/[^\x20-\x7e]/g, ''));
        return;
      }
    }
    throw new Error('La plataforma contesto ' + respuesta.status);
  },
};
