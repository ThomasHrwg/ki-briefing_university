// Barrierefreiheit: Schriftgröße, hoher Kontrast, Vorlesen. Einstellungen bleiben nur im Browser (localStorage).
(function () {
  "use strict";
  var root = document.documentElement;
  var KEY_FONT = "kib-font", KEY_CONTRAST = "kib-contrast";
  var steps = [0.9, 1, 1.15, 1.3, 1.5, 1.75];

  function store(key, value) { try { localStorage.setItem(key, value); } catch (e) { /* privat-Modus */ } }
  function load(key) { try { return localStorage.getItem(key); } catch (e) { return null; } }

  function applyFont(i) {
    i = Math.max(0, Math.min(steps.length - 1, i));
    root.style.setProperty("--font-scale", steps[i]);
    store(KEY_FONT, String(i));
    return i;
  }
  var fontIndex = applyFont(parseInt(load(KEY_FONT) || "1", 10));

  function applyContrast(on) {
    root.classList.toggle("high-contrast", on);
    store(KEY_CONTRAST, on ? "1" : "0");
    var btn = document.querySelector('[data-a11y="contrast"]');
    if (btn) btn.setAttribute("aria-pressed", on ? "true" : "false");
  }

  document.addEventListener("DOMContentLoaded", function () {
    var bar = document.querySelector(".a11y-bar");
    if (bar) bar.hidden = false;
    applyContrast(load(KEY_CONTRAST) === "1");
    document.querySelectorAll("[data-a11y]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var action = btn.getAttribute("data-a11y");
        if (action === "font-up") fontIndex = applyFont(fontIndex + 1);
        if (action === "font-down") fontIndex = applyFont(fontIndex - 1);
        if (action === "font-reset") fontIndex = applyFont(1);
        if (action === "contrast") applyContrast(!root.classList.contains("high-contrast"));
      });
    });

    if (!("speechSynthesis" in window)) return;
    var current = null;
    document.querySelectorAll(".read-aloud").forEach(function (btn) {
      btn.hidden = false;
      btn.addEventListener("click", function () {
        var synth = window.speechSynthesis;
        if (current === btn) { synth.cancel(); return; }
        synth.cancel();
        var article = document.getElementById(btn.getAttribute("data-target"));
        if (!article) return;
        var parts = [];
        article.querySelectorAll("h3, .story-text p:not(details p), .story-text details[open] p").forEach(function (el) {
          parts.push(el.textContent.trim());
        });
        var utter = new SpeechSynthesisUtterance(parts.join(". "));
        utter.lang = article.getAttribute("lang") || root.lang || "de";
        utter.onend = utter.onerror = function () {
          btn.textContent = btn.getAttribute("data-label-start");
          if (current === btn) current = null;
        };
        current = btn;
        btn.textContent = btn.getAttribute("data-label-stop");
        synth.speak(utter);
      });
    });
  });
})();
