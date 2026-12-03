(function () {
  "use strict";
  var panel = null;
  window.SoulAttachmentFeedback = {
    show: function (report) {
      var rejected = report && Array.isArray(report.rejected) ? report.rejected : [];
      var warnings = report && Array.isArray(report.warnings) ? report.warnings : [];
      if (!rejected.length && !warnings.length) return;
      if (!panel) {
        panel = document.createElement("aside");
        panel.className = "file-upload-feedback";
        panel.setAttribute("role", "status");
        panel.setAttribute("aria-live", "polite");
        panel.setAttribute("aria-label", "附件识别反馈");
        document.body.appendChild(panel);
      }
      panel.replaceChildren();
      var close = document.createElement("button");
      close.type = "button"; close.className = "file-upload-feedback__close";
      close.textContent = "×"; close.setAttribute("aria-label", "关闭附件识别提示");
      close.addEventListener("click", function () { panel.hidden = true; });
      var title = document.createElement("strong");
      title.textContent = rejected.length ? "部分附件无法识别" : "附件保存提醒";
      var description = document.createElement("p");
      description.textContent = rejected.length ? "当前模型或读取流程无法识别以下附件，已排除并继续处理其余内容。你可以继续操作页面。" : "回复已完成，请留意以下文件保存情况。";
      var list = document.createElement("ul");
      rejected.forEach(function (file) {
        var item = document.createElement("li"), label = document.createElement("b"), name = document.createElement("span"), reason = document.createElement("small");
        label.textContent = file.label; name.textContent = file.name; reason.textContent = file.reason || "模型报告无法识别";
        item.append(label, name, reason); list.appendChild(item);
      });
      warnings.forEach(function (warning) { var item = document.createElement("li"); item.textContent = warning; list.appendChild(item); });
      panel.append(close, title, description, list);
      panel.hidden = false;
    },
  };
})();
