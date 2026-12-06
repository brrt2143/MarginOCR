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

const bracket = document.querySelector("[data-bracket]");
const review = document.querySelector("[data-review]");
if (review) {
  const initial = JSON.stringify([...new FormData(review)]);
  const notice = review.querySelector("[data-review-dirty]");
  const blocked = bracket?.querySelector("[data-review-blocked]");
  let dirty = false;

  function confirmLeave(event) {
    event.preventDefault();
    event.returnValue = "";
  }

  function updateDirty() {
    dirty = Boolean(review.dataset.unsaved) || JSON.stringify([...new FormData(review)]) !== initial;
    review.toggleAttribute("data-review-changed", dirty);
    notice.hidden = !dirty;
    const message = dirty ? "Hay cambios sin guardar." : "";
    if (notice.textContent !== message) notice.textContent = message;
    if (blocked) blocked.hidden = !dirty;
    if (dirty) window.addEventListener("beforeunload", confirmLeave);
    else window.removeEventListener("beforeunload", confirmLeave);
  }

  review.addEventListener("input", updateDirty);
  review.addEventListener("change", updateDirty);
  review.addEventListener("marginocr:check-review", updateDirty);
  window.addEventListener("pageshow", () => window.setTimeout(updateDirty, 0));
  const allowLeave = () => window.removeEventListener("beforeunload", confirmLeave);
  review.addEventListener("submit", allowLeave);
  review.addEventListener("marginocr:discard-review", allowLeave);
  bracket?.addEventListener("submit", event => {
    updateDirty();
    if (!dirty) return;
    event.preventDefault();
    blocked.hidden = false;
    blocked.querySelector("a").focus();
  });
  updateDirty();
}

if (bracket) {
  const words = JSON.parse(bracket.dataset.words);
  const byId = new Map(words.map(word => [String(word.id), word]));
  const first = bracket.elements.namedItem("first_word");
  const last = bracket.elements.namedItem("last_word");
  const endpoints = [...bracket.querySelectorAll("[data-endpoint]")];
  const modeButtons = [...bracket.querySelectorAll("[data-passage-mode]")];
  const suggestionBox = bracket.querySelector(".passage-suggestions");
  const suggestions = [...bracket.querySelectorAll("[data-suggestion]")];
  const figure = bracket.querySelector(".passage-preview");
  const image = figure.querySelector("img");
  const overlay = figure.querySelector("svg");
  const range = overlay.querySelector("[data-range]");
  const savedUnderlines = overlay.querySelector("[data-saved-underlines]");
  const stroke = overlay.querySelector("[data-stroke]");
  const { width, height } = overlay.viewBox.baseVal;
  const instruction = bracket.querySelector("#seleccion-ocr");
  const error = bracket.querySelector(".passage-error");
  const quote = bracket.querySelector(".passage-quote");
  const add = bracket.querySelector("[data-add-passage]");
  const reset = bracket.querySelector("[data-reset]");
  const zoom = bracket.querySelector("[data-zoom]");
  const pan = bracket.querySelector("[data-pan]");
  const svg = "http://www.w3.org/2000/svg";
  const bracketAction = bracket.action;
  let boundary = "first_word";
  let mode;
  let movingPhoto = false;
  let gesture;
  let previewRequest;

  function underline(wordId) {
    const line = document.createElementNS(svg, "line");
    const [x, y, w, h] = byId.get(wordId).bbox;
    const baseline = Math.min(height - 1, y + h * 1.08);
    line.setAttribute("x1", x);
    line.setAttribute("x2", x + w);
    line.setAttribute("y1", baseline);
    line.setAttribute("y2", baseline);
    return line;
  }

  function highlight(ids = []) {
    const selected = new Set(ids.map(String));
    if (first.value) selected.add(first.value);
    if (last.value) selected.add(last.value);
    range.replaceChildren(...Array.from(selected, id => {
      if (mode === "underline") return underline(id);
      const rect = document.createElementNS(svg, "rect");
      const [x, y, w, h] = byId.get(id).bbox;
      rect.setAttribute("x", x);
      rect.setAttribute("y", y);
      rect.setAttribute("width", w);
      rect.setAttribute("height", h);
      rect.setAttribute("class", id === first.value ? "passage-first"
        : id === last.value ? "passage-last" : "passage-word");
      return rect;
    }));
  }

  function describeSelection() {
    for (const button of endpoints) {
      const field = button.dataset.endpoint;
      const word = byId.get(bracket.elements.namedItem(field).value);
      button.querySelector("[data-label]").textContent = word ? word.text : "Por elegir";
      button.setAttribute("aria-pressed", String(field === boundary));
    }
    if (movingPhoto) {
      instruction.textContent = "Desliza para mover la foto. Desactiva Mover foto para subrayar.";
    } else if (boundary === "last_word") {
      instruction.textContent = "Ahora toca la última palabra.";
    } else if (mode === "underline") {
      instruction.textContent = boundary === "first_word"
        ? "Arrastra bajo las palabras o toca el inicio y el final."
        : "Ajusta el inicio o el fin, o añade la cita.";
    } else {
      instruction.textContent = boundary === "first_word" ? "Toca la primera palabra del pasaje."
        : "Ajusta el inicio o el fin, o añade la cita.";
    }
  }

  async function preview() {
    previewRequest?.abort();
    add.disabled = true;
    reset.disabled = !first.value && !last.value;
    quote.hidden = true;
    error.hidden = true;
    highlight();
    describeSelection();
    if (!first.value || !last.value) return;

    const controller = new AbortController();
    previewRequest = controller;
    const params = new URLSearchParams({ first_word: first.value, last_word: last.value });
    try {
      const url = mode === "underline" ? bracket.dataset.underlinePreview : bracket.dataset.previewUrl;
      const response = await fetch(url + "?" + params, {
        signal: controller.signal
      });
      const data = await response.json();
      if (controller.signal.aborted) return;
      if (!response.ok) throw new Error(data.error);
      if (mode === "underline") {
        first.value = String(data.words[0]);
        last.value = String(data.words.at(-1));
        describeSelection();
      }
      highlight(data.words);
      quote.textContent = data.text;
      quote.hidden = false;
      add.disabled = false;
    } catch (failure) {
      if (controller.signal.aborted) return;
      error.textContent = failure.message && failure.constructor === Error
        ? failure.message : "No se pudo cargar la vista previa. Vuelve a elegir un extremo.";
      error.hidden = false;
    }
  }

  function tappedWord(event, under = false) {
    const bounds = image.getBoundingClientRect();
    const x = event.clientX - bounds.left;
    const y = event.clientY - bounds.top;
    const scaleX = bounds.width / width;
    const scaleY = bounds.height / height;
    const candidates = [];
    for (const word of words) {
      const [left, top, w, h] = word.bbox;
      const dx = Math.max(left * scaleX - x, x - (left + w) * scaleX, 0);
      const dy = Math.max(top * scaleY - y, y - (top + h) * scaleY, 0);
      const size = h * scaleY;
      const tolerance = under && y >= top * scaleY
        ? Math.min(15, Math.max(6, size * .85))
        : Math.min(10, Math.max(3, size * .45));
      if (dx <= Math.min(12, Math.max(3, size * 0.6)) &&
          dy <= tolerance) {
        const baseline = under ? Math.abs(y - (top + h) * scaleY) * .15 : 0;
        candidates.push({ word, distance: Math.hypot(dx, dy * 1.25) + baseline });
      }
    }
    candidates.sort((a, b) => a.distance - b.distance);
    if (candidates.length > 1 && candidates[1].distance - candidates[0].distance < 0.7) {
      return null;
    }
    return candidates[0]?.word;
  }

  function keepEndpointVisible(word, center = false) {
    if (!word || !image.clientWidth || !image.clientHeight) return;
    const [x, y, w, h] = word.bbox;
    const left = x / width * image.clientWidth;
    const top = y / height * image.clientHeight;
    const right = (x + w) / width * image.clientWidth;
    const bottom = (y + h) / height * image.clientHeight;
    if (center || left < figure.scrollLeft || right > figure.scrollLeft + figure.clientWidth) {
      figure.scrollLeft = (left + right - figure.clientWidth) / 2;
    }
    if (center || top < figure.scrollTop || bottom > figure.scrollTop + figure.clientHeight) {
      figure.scrollTop = (top + bottom - figure.clientHeight) / 2;
    }
  }

  function chooseWord(word) {
    if (!boundary && mode !== "underline") return;
    if (!word) {
      instruction.textContent = "Toca cerca de una palabra o amplía la foto.";
      return;
    }
    if (!boundary) clearSelection();
    bracket.elements.namedItem(boundary).value = String(word.id);
    boundary = first.value && last.value ? "" : first.value ? "last_word" : "first_word";
    preview();
  }

  function strokePoint(event) {
    const box = image.getBoundingClientRect();
    const x = Math.min(width, Math.max(0, (event.clientX - box.left) * width / box.width));
    const y = Math.min(height, Math.max(0, (event.clientY - box.top) * height / box.height));
    return `${x.toFixed(1)} ${y.toFixed(1)}`;
  }

  function stopGesture() {
    gesture = null;
    stroke.removeAttribute("d");
  }

  image.addEventListener("click", event => {
    if (mode === "bracket") chooseWord(tappedWord(event));
  });
  image.addEventListener("pointerdown", event => {
    if (mode !== "underline" || !event.isPrimary || event.button !== 0 ||
        (movingPhoto && event.pointerType !== "mouse")) return;
    gesture = {
      id: event.pointerId, x: event.clientX, y: event.clientY,
      from: tappedWord(event, true), moved: false, path: "M" + strokePoint(event),
      left: figure.scrollLeft, top: figure.scrollTop,
    };
    image.setPointerCapture(event.pointerId);
  });
  image.addEventListener("pointermove", event => {
    if (gesture?.id !== event.pointerId) return;
    const dx = event.clientX - gesture.x;
    const dy = event.clientY - gesture.y;
    if (movingPhoto) {
      figure.scrollLeft = gesture.left - dx;
      figure.scrollTop = gesture.top - dy;
      return;
    }
    gesture.moved ||= Math.hypot(dx, dy) >= 6;
    if (gesture.moved && gesture.from) {
      gesture.path += " L" + strokePoint(event);
      stroke.setAttribute("d", gesture.path);
    }
  });
  image.addEventListener("pointerup", event => {
    if (gesture?.id !== event.pointerId) return;
    const { from, moved } = gesture;
    stopGesture();
    if (movingPhoto) return;
    const word = tappedWord(event, true);
    if (!moved) {
      chooseWord(word);
    } else if (from && word) {
      first.value = String(from.id);
      last.value = String(word.id);
      boundary = "";
      preview();
    } else {
      clearSelection();
      preview();
      instruction.textContent = "Empieza y termina sobre palabras reconocidas.";
    }
  });
  for (const type of ["pointercancel", "lostpointercapture"]) {
    image.addEventListener(type, event => {
      if (gesture?.id === event.pointerId) stopGesture();
    });
  }
  image.addEventListener("contextmenu", event => {
    if (mode === "underline" && !movingPhoto) event.preventDefault();
  });
  for (const button of endpoints) {
    button.addEventListener("click", () => {
      boundary = button.dataset.endpoint;
      const field = bracket.elements.namedItem(boundary);
      const previous = byId.get(field.value);
      field.value = "";
      preview();
      keepEndpointVisible(previous);
      const frame = figure.getBoundingClientRect();
      if (frame.bottom < 64 || frame.top > window.innerHeight - 80) {
        figure.scrollIntoView({ block: "nearest" });
      }
    });
  }
  for (const field of [first, last]) {
    field.addEventListener("change", () => {
      boundary = first.value && last.value ? "" : first.value ? "last_word" : "first_word";
      preview();
    });
  }
  function chooseSuggestion(button) {
    first.value = button.dataset.first;
    last.value = button.dataset.last;
    boundary = "";
    preview();
  }
  for (const button of suggestions) {
    button.addEventListener("click", () => chooseSuggestion(button));
  }
  function clearSelection() {
    first.value = "";
    last.value = "";
    boundary = "first_word";
  }
  reset.addEventListener("click", () => {
    clearSelection();
    preview();
  });
  function setPan(active) {
    stopGesture();
    movingPhoto = active;
    figure.toggleAttribute("data-pan", active);
    figure.toggleAttribute("data-draw", mode === "underline" && !active);
    pan.setAttribute("aria-pressed", String(active));
    describeSelection();
  }
  function changeMode(next) {
    if (next === mode) return;
    mode = next;
    clearSelection();
    for (const button of modeButtons) {
      button.setAttribute("aria-pressed", String(button.dataset.passageMode === mode));
    }
    bracket.action = mode === "underline" ? bracket.dataset.underlineUrl : bracketAction;
    pan.hidden = mode !== "underline";
    if (suggestionBox) suggestionBox.hidden = mode !== "bracket";
    setPan(false);
    if (mode === "bracket" && suggestions.length === 1) chooseSuggestion(suggestions[0]);
    else preview();
  }
  pan.addEventListener("click", () => setPan(!movingPhoto));
  for (const button of modeButtons) {
    button.addEventListener("click", () => changeMode(button.dataset.passageMode));
  }
  document.querySelector("[data-open-underline]")?.addEventListener("click", () => changeMode("underline"));
  zoom.addEventListener("click", () => {
    const expanded = figure.classList.toggle("passage-expanded");
    zoom.setAttribute("aria-pressed", String(expanded));
    zoom.textContent = expanded ? "Ajustar foto" : "Ampliar foto";
    const word = byId.get(bracket.elements.namedItem(boundary || "first_word").value);
    keepEndpointVisible(word, expanded);
  });
  window.addEventListener("resize", () => {
    keepEndpointVisible(byId.get(bracket.elements.namedItem(boundary || "first_word").value));
  });

  bracket.querySelector(".passage-picker").hidden = false;
  bracket.querySelector(".passage-summary").hidden = false;
  bracket.querySelector(".passage-lists").open = false;
  overlay.hidden = false;
  overlay.removeAttribute("hidden");
  reset.hidden = false;
  const savedIds = new Set(JSON.parse(bracket.dataset.underlines).flat().map(String));
  savedUnderlines.replaceChildren(...[...savedIds].filter(id => byId.has(id)).map(underline));
  const manualAnchor = location.hash === "#marcar-foto" || location.hash.startsWith("#underline-manual-");
  changeMode(manualAnchor ? "underline" : bracket.dataset.defaultMode);
}
