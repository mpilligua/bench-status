// Magnifier: hover any image (including animated WebP clips) to see it enlarged under a round lens.
// Shift + mouse wheel changes the zoom; press "z" (or the button bottom-right) to switch the lens on / off.
(() => {
  let zoom = 3, on = true;
  try { zoom = +localStorage.getItem("lensZoom") || 3; on = localStorage.getItem("lensOn") !== "0"; } catch (e) {}
  const lens = document.createElement("div");
  lens.style.cssText = "position:fixed;pointer-events:none;z-index:9999;width:320px;height:320px;border-radius:50%;border:3px solid #fff;" +
    "box-shadow:0 0 0 1px #0006,0 8px 28px #0008;background-repeat:no-repeat;display:none;";
  const tag = document.createElement("div");
  tag.style.cssText = "position:absolute;bottom:10px;left:50%;transform:translateX(-50%);background:#000a;color:#fff;font:600 12px system-ui;padding:2px 8px;border-radius:9px";
  lens.append(tag); document.body.append(lens);
  const btn = document.createElement("button");
  btn.style.cssText = "position:fixed;right:16px;bottom:16px;z-index:9999;padding:8px 14px;border-radius:20px;border:1px solid #8886;background:#fff;color:#111;font:600 13px system-ui;cursor:pointer;box-shadow:0 2px 8px #0003";
  const label = () => (btn.textContent = on ? `Lens on · ${zoom.toFixed(1)}× (Shift+wheel, z)` : "Lens off (z)");
  const save = () => { try { localStorage.setItem("lensZoom", zoom); localStorage.setItem("lensOn", on ? "1" : "0"); } catch (e) {} };
  const toggle = () => { on = !on; if (!on) lens.style.display = "none"; label(); save(); };
  btn.onclick = toggle; label(); document.body.append(btn);
  document.addEventListener("keydown", (e) => { if (e.key === "z" && !/INPUT|TEXTAREA/.test(document.activeElement.tagName)) toggle(); });
  let cur = null, last = null;
  const draw = (e) => {
    const img = cur, r = img.getBoundingClientRect();
    const x = e.clientX - r.left, y = e.clientY - r.top;
    if (x < 0 || y < 0 || x > r.width || y > r.height) { lens.style.display = "none"; return; }
    const L = 320;
    lens.style.display = "block";
    lens.style.left = e.clientX - L / 2 + "px"; lens.style.top = e.clientY - L / 2 + "px";
    if (lens.dataset.src !== img.currentSrc) { lens.style.backgroundImage = `url("${img.currentSrc}")`; lens.dataset.src = img.currentSrc; }
    lens.style.backgroundSize = `${r.width * zoom}px ${r.height * zoom}px`;
    lens.style.backgroundPosition = `${L / 2 - x * zoom}px ${L / 2 - y * zoom}px`;
    tag.textContent = `${zoom.toFixed(1)}×`;
  };
  document.addEventListener("mousemove", (e) => {
    last = e;
    if (!on) return;
    const t = e.target;
    if (t.tagName === "IMG" && t.naturalWidth) { cur = t; draw(e); } else { cur = null; lens.style.display = "none"; }
  });
  document.addEventListener("wheel", (e) => {
    if (!on || !cur || !e.shiftKey) return;
    e.preventDefault();
    zoom = Math.min(10, Math.max(1.5, zoom * ((e.deltaY || e.deltaX) < 0 ? 1.15 : 1 / 1.15)));
    label(); save(); if (last) draw(last);
  }, { passive: false });
  document.addEventListener("mouseleave", () => (lens.style.display = "none"));
})();
