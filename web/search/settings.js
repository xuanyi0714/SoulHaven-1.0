/* 智能搜索表单：原生联网默认开启，独立搜索凭据可选。 */
(function () {
  "use strict";
  function update() {
    var enabled = document.getElementById("searchEnabled").checked;
    var provider = document.getElementById("searchProvider");
    var key = document.getElementById("searchApiKey");
    var custom = enabled && provider.value === "custom";
    document.getElementById("searchFields").hidden = !enabled;
    provider.disabled = !enabled;
    key.disabled = !enabled;
    key.required = false;
    document.getElementById("searchBaseUrlField").hidden = !custom;
    var url = document.getElementById("searchBaseUrl");
    url.disabled = !custom;
    url.required = custom && Boolean(key.value.trim());
    document.getElementById("searchHeaderField").hidden = !custom;
    document.getElementById("searchHeader").disabled = !custom;
  }
  document.getElementById("searchApiKey").addEventListener("input", update);
  window.SoulSearchSettings = { update: update };
}());
