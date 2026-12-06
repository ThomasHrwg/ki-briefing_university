// Redaktion: "Alle auswählen" für die Sammelfreigabe. Ohne JavaScript bleibt die Einzelauswahl nutzbar.
(function () {
  "use strict";
  var all = document.getElementById("pick-all");
  var label = document.getElementById("pick-all-label");
  if (!all) return;
  all.hidden = false;
  label.hidden = false;
  var boxes = function () { return document.querySelectorAll('input[name="ids"][form="bulk"]'); };
  all.addEventListener("change", function () {
    boxes().forEach(function (b) { b.checked = all.checked; });
  });
})();
