// Redaktion: "Alle auswählen" und mitwachsende Textfelder. Ohne JavaScript bleibt alles nutzbar.
(function () {
  "use strict";

  // Textfelder an den Inhalt anpassen, damit nichts abgeschnitten wird
  var grow = function (el) {
    el.style.height = "auto";
    el.style.height = el.scrollHeight + 2 + "px";
  };
  document.querySelectorAll(".story-edit textarea").forEach(function (el) {
    grow(el);
    el.addEventListener("input", function () { grow(el); });
  });
  window.addEventListener("resize", function () {
    document.querySelectorAll(".story-edit textarea").forEach(grow);
  });

  var all = document.getElementById("pick-all");
  var label = document.getElementById("pick-all-label");
  if (!all) return;
  all.hidden = false;
  label.hidden = false;
  all.addEventListener("change", function () {
    document.querySelectorAll('input[name="ids"][form="bulk"]').forEach(function (b) { b.checked = all.checked; });
  });
})();
