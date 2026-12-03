/* 当前会话的命名导出与新会话导入；通过显式上下文锁定角色和会话。 */
(function () {
  "use strict";
  window.SoulSessionTransfer = {
    init: function (app) {
      var state = app.state;
      var exportDialog = document.getElementById("exportSessionDialog");
      var importDialog = document.getElementById("importSessionDialog");
      var exportInput = document.getElementById("exportSessionName");
      var fileInput = document.getElementById("importSessionFile");
      var exportError = document.getElementById("exportSessionError");
      var importError = document.getElementById("importSessionError");
      var exportSubmit = document.getElementById("confirmExportSession");
      var importSubmit = document.getElementById("confirmImportSession");
      var exportCancel = document.getElementById("cancelExportSession");
      var importCancel = document.getElementById("cancelImportSession");
      var exportContext, importContext, busy = false;
      var savedControls = [];

      function available() {
        if (!state.currentRole) { app.showToast("请先选择一个角色会话", true); return false; }
        if (state.loadingSession || state.creatingSession || state.sending || state.summarizing || state.clearing || state.savingReplySettings) {
          app.showToast("当前会话正在处理中，请稍候", true); return false;
        }
        return true;
      }
      function context() {
        return {role: state.currentRole, session: state.currentSessionId, name: app.currentSessionName(), token: state.viewToken};
      }
      function setBusy(value) {
        busy = value; state.creatingSession = value;
        exportDialog.setAttribute("aria-busy", String(value)); importDialog.setAttribute("aria-busy", String(value));
        if (value) {
          savedControls = Array.from(document.querySelectorAll("#chatView button, #chatInput, #segmentedReplyToggle, #newSessionButton, #importSessionButton")).map(function (element) {
            var entry = {element: element, disabled: element.disabled}; element.disabled = true; return entry;
          });
        } else {
          savedControls.forEach(function (entry) { entry.element.disabled = entry.disabled; }); savedControls = [];
        }
        [exportInput, fileInput, exportSubmit, importSubmit, exportCancel, importCancel].forEach(function (element) { element.disabled = value; });
        exportSubmit.textContent = value ? "正在导出…" : "导出会话";
        importSubmit.textContent = value ? "正在恢复会话…" : "导入为新会话";
      }
      [exportDialog, importDialog].forEach(function (dialog) {
        dialog.addEventListener("cancel", function (event) { if (busy) event.preventDefault(); });
      });
      exportCancel.addEventListener("click", function () { if (!busy) exportDialog.close(); });
      importCancel.addEventListener("click", function () { if (!busy) importDialog.close(); });

      document.getElementById("exportSessionButton").addEventListener("click", function () {
        if (!available()) return;
        exportContext = context(); exportInput.value = exportContext.name.slice(0, 80); exportError.textContent = "";
        document.getElementById("exportSessionContext").textContent = "当前会话：" + exportContext.name;
        document.getElementById("exportSessionFields").hidden = false;
        document.getElementById("exportSessionResult").hidden = true;
        exportSubmit.hidden = false; exportCancel.textContent = "取消";
        exportDialog.showModal(); exportInput.focus(); exportInput.select();
      });
      exportInput.addEventListener("input", function () { exportError.textContent = ""; });
      document.getElementById("exportSessionForm").addEventListener("submit", function (event) {
        event.preventDefault();
        if (busy || !exportContext || !exportInput.value.trim()) return;
        var selected = exportContext;
        setBusy(true); exportError.textContent = "";
        app.apiRequest(app.apiCharacters + "/" + encodeURIComponent(selected.role.english_name) + "/sessions/export", {
          method: "POST", headers: {"Content-Type": "application/json"},
          body: JSON.stringify({session_id: selected.session, name: exportInput.value.trim()})
        }).then(function (data) {
          document.getElementById("exportSessionFields").hidden = true;
          var result = document.getElementById("exportSessionResult");
          result.textContent = "已保存：\n" + data.path; result.hidden = false;
          exportSubmit.hidden = true; exportCancel.textContent = "完成";
        }).catch(function (error) {
          exportError.textContent = app.errorText(error); exportInput.focus(); exportInput.select();
        }).finally(function () {
          setBusy(false);
          if (exportError.textContent) { exportInput.focus(); exportInput.select(); }
        });
      });

      document.getElementById("importSessionButton").addEventListener("click", function () {
        if (!available()) return;
        importContext = context(); fileInput.value = ""; importError.textContent = "";
        document.getElementById("importSessionContext").textContent = "导入到角色：" + importContext.role.name;
        importDialog.showModal(); fileInput.focus();
      });
      fileInput.addEventListener("change", function () { importError.textContent = ""; });
      document.getElementById("importSessionForm").addEventListener("submit", function (event) {
        event.preventDefault();
        var file = fileInput.files[0];
        if (busy || !importContext || !file) return;
        if (!/\.md$/i.test(file.name) || !file.size || file.size > 64 * 1024 * 1024) {
          importError.textContent = "请选择不超过 64MB 的 Markdown 聊天记录文件。"; return;
        }
        var selected = importContext, data = new FormData(), imported = null;
        data.append("file", file); setBusy(true); importError.textContent = "";
        app.apiRequest(app.apiCharacters + "/" + encodeURIComponent(selected.role.english_name) + "/sessions/import", {
          method: "POST", body: data
        }).then(function (result) { imported = result; }).catch(function (error) {
          importError.textContent = app.errorText(error);
        }).finally(function () {
          setBusy(false);
          if (!imported) return;
          importDialog.close();
          if (selected.token === state.viewToken) {
            // 导入是新会话切换；旧会话已逐轮归档，避免额外总结改变导入前的快照。
            state.sessionDirty = false;
            app.showRole(selected.role, imported.session.id);
          }
          app.showToast(imported.warning || "聊天记录、摘要和状态已恢复为新会话", Boolean(imported.warning));
        });
      });
    }
  };
})();
