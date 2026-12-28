// Trae lo nuevo cada tres segundos sin recargar la página. Sin JavaScript el panel funciona igual, recargando.
const zonas = () => [...document.querySelectorAll("[data-vivo]")];

// El token de los formularios cambia en cada petición: no cuenta como novedad
function huella(zona) {
  const copia = zona.cloneNode(true);
  for (const campo of copia.querySelectorAll("[name=csrf_token]")) campo.remove();
  for (const nueva of copia.querySelectorAll(".nueva")) nueva.removeAttribute("class");
  return copia.innerHTML;
}

async function mirar() {
  if (document.hidden) return;
  let r;
  try {
    r = await fetch(location.href);
  } catch {
    return;                                      // el CRM no contesta: se prueba en la siguiente vuelta
  }
  if (r.redirected) return location.reload();    // la sesión ha caducado
  if (!r.ok) return;
  const pagina = new DOMParser().parseFromString(await r.text(), "text/html");
  for (const zona of zonas()) {
    const otra = pagina.querySelector(`[data-vivo="${zona.dataset.vivo}"]`);
    // No se toca lo que alguien está usando: perdería lo escrito o el clic
    if (!otra || zona.contains(document.activeElement) || huella(zona) === huella(otra)) continue;
    const vistas = new Set([...zona.querySelectorAll("[data-id]")].map((e) => e.dataset.id));
    zona.replaceChildren(...otra.childNodes);
    for (const e of zona.querySelectorAll("[data-id]")) if (!vistas.has(e.dataset.id)) e.classList.add("nueva");
  }
}

if (zonas().length > 1) setInterval(mirar, 3000);
