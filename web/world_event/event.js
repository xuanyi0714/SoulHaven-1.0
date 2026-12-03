(function () {
  "use strict";
  window.SoulWorldEvent = {
    init: function (options) {
      var input = document.getElementById("worldEventToggle");
      var context = null, cursor = 0, timer = null, serial = 0, polling = null, pollVersion = 0;
      function endpoint(ctx, suffix) {
        return "/api/characters/" + encodeURIComponent(ctx.character) + "/world-events" + suffix +
          (suffix.indexOf("?") < 0 ? "?" : "&") + "session_id=" + encodeURIComponent(ctx.session);
      }
      function poll() {
        var ctx = context, version = pollVersion;
        if (!ctx || options.busy() || polling === ctx) return;
        polling = ctx;
        options.request(endpoint(ctx, "?after=" + cursor)).then(function (data) {
          if (ctx !== context || version !== pollVersion || options.busy()) return;
          (data.events || []).forEach(options.onEvent);
          cursor = data.cursor;
        }).catch(function () {}).finally(function () { if (polling === ctx) polling = null; });
      }
      input.addEventListener("change", function () {
        var ctx = context, expected = input.checked, version = ++serial;
        if (!ctx) return;
        input.disabled = true;
        options.request(endpoint(ctx, "/settings"), {method: "PUT", headers: {"Content-Type": "application/json"},
          body: JSON.stringify({enabled: expected})}).then(function (data) {
            if (ctx === context && version === serial) input.checked = data.enabled;
          }).catch(function () {
            if (ctx === context && version === serial) { input.checked = !expected; options.notify("事件开关保存失败，请重试", true); }
          }).finally(function () { if (ctx === context && version === serial) input.disabled = false; });
      });
      return {
        setContext: function (character, session) {
          if (timer) clearInterval(timer);
          context = character ? {character: character, session: session} : null;
          cursor = 0; ++serial; ++pollVersion; input.checked = false; input.disabled = true;
          var ctx = context;
          if (!ctx) return;
          options.request(endpoint(ctx, "/settings")).then(function (data) {
            if (ctx === context) { input.checked = data.enabled; input.disabled = false; }
          }).catch(function () { if (ctx === context) options.notify("事件开关读取失败", true); });
        },
        beginPolling: function (initialCursor) {
          ++pollVersion;
          cursor = Number.isInteger(initialCursor) ? initialCursor : 0;
          if (timer) clearInterval(timer);
          timer = setInterval(poll, 2000);
          poll();
        },
        enabled: function () { return !input.disabled && input.checked; }
      };
    }
  };
}());
