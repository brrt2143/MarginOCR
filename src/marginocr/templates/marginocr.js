"use strict";

const bookForm = document.querySelector("[data-autosubmit]");
if (bookForm && typeof bookForm.requestSubmit === "function") {
  const bookSelect = bookForm.querySelector("select");
  bookSelect.addEventListener("change", () => bookForm.requestSubmit());
  bookForm.querySelector("button").hidden = true;
}

const photos = document.querySelector("[data-photos-url]");
if (photos) {
  let updating = false;
  async function refreshPhotos() {
    if (updating || document.hidden || photos.contains(document.activeElement)) return;
    updating = true;
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 4000);
    try {
      const response = await fetch(photos.dataset.photosUrl, { signal: controller.signal });
      if (response.ok && !response.redirected) {
        const body = await response.text();
        if (photos.contains(document.activeElement)) return;
        const expanded = photos.querySelector("details[open]");
        if (photos.innerHTML.trim() !== body.trim()) {
          photos.innerHTML = body;
          if (expanded) photos.querySelector("details")?.setAttribute("open", "");
        }
      }
    } catch {
      // El enlace Actualizar permite volver a intentar sin perder otro formulario.
    } finally {
      window.clearTimeout(timeout);
      updating = false;
    }
  }
  window.setInterval(refreshPhotos, 6000);
  document.addEventListener("visibilitychange", refreshPhotos);
}
