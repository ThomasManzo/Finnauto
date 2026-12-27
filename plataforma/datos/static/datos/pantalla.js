// Tres ayudas: tapar los importes, frenar la cinta y cambiar de mes al elegirlo. Sin este archivo todo se ve igual y el mes se cambia con un botón.
(function () {
  var clave = 'finauto-ocultar', raiz = document.documentElement;
  function leer() { try { return localStorage.getItem(clave) === '1'; } catch (e) { return false; } }
  function guardar(si) { try { localStorage.setItem(clave, si ? '1' : '0'); } catch (e) { /* navegador sin memoria: dura hasta cambiar de pantalla */ } }
  // Se aplica antes de dibujar, para que los importes no aparezcan ni un instante.
  raiz.classList.toggle('oculto', leer());

  document.addEventListener('DOMContentLoaded', function () {
    var ocultar = document.getElementById('ocultar'), pausar = document.getElementById('pausar');
    if (ocultar) {
      var pintar = function () {
        var tapado = raiz.classList.contains('oculto');
        ocultar.setAttribute('aria-pressed', tapado);
        ocultar.title = tapado ? 'Mostrar importes' : 'Ocultar importes';
        // También para quien usa un lector de pantalla: tapado con color, igual se lo leería.
        document.querySelectorAll('.plata, td.num, .dato').forEach(function (e) {
          if (tapado) e.setAttribute('aria-hidden', 'true'); else e.removeAttribute('aria-hidden');
        });
      };
      ocultar.hidden = false;
      pintar();
      ocultar.addEventListener('click', function () { guardar(raiz.classList.toggle('oculto')); pintar(); });
    }
    var mes = document.getElementById('mes'), ver = document.getElementById('ver-mes');
    if (mes && ver) {
      ver.hidden = true;
      mes.addEventListener('change', function () { mes.form.submit(); });
    }
    // Los formularios de una sola elección se mandan solos; sin este archivo tienen su botón.
    document.querySelectorAll('form.sola').forEach(function (f) {
      f.querySelector('button').hidden = true;
      f.addEventListener('change', function () { f.submit(); });
    });
    if (pausar) {
      // Corre sola, salvo que el equipo pida menos movimiento: ahí arranca con el botón.
      var cinta = document.querySelector('.cinta'), corre = !matchMedia('(prefers-reduced-motion: reduce)').matches;
      var mover = function () {
        cinta.classList.toggle('quieta', !corre);
        // Una vez que arrancó queda en su lugar: frenarla no la vuelve al principio.
        if (corre) cinta.classList.add('andando');
        pausar.textContent = corre ? 'Pausar' : 'Mover';
      };
      // Siempre a la misma velocidad, tenga pocas o muchas cosas. Las noticias se leen: 55 puntos por segundo.
      cinta.style.animationDuration = Math.max(20, Math.round(cinta.querySelector('ul').scrollWidth / 55)) + 's';
      pausar.hidden = false;
      mover();
      pausar.addEventListener('click', function () { corre = !corre; mover(); });
      // Al recorrerla con el teclado queda quieta y se ve entera la noticia elegida: si no, seguiría de largo. Al salir, vuelve a andar.
      cinta.parentNode.addEventListener('focusin', function (e) {
        if (!e.target.matches(':focus-visible')) return;
        cinta.classList.remove('andando');
        if (e.target !== this) e.target.scrollIntoView({ block: 'nearest', inline: 'center' });
      });
      cinta.parentNode.addEventListener('focusout', function () { this.scrollLeft = 0; mover(); });
    }
  });
})();
