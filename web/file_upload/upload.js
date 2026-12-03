(function () {
  "use strict";
  var MAX_BYTES = 20 * 1024 * 1024;
  var MAX_FILES = 10;

  window.SoulFileUpload = {
    init: function (options) {
      var picker = document.getElementById("chatFilePicker");
      var addButton = document.getElementById("addChatFile");
      var region = document.getElementById("chatAttachments");
      var list = document.getElementById("chatAttachmentList");
      var count = document.getElementById("chatAttachmentCount");
      var dropZone = document.getElementById("chatFileDropZone");
      var chat = document.getElementById("chatView");
      var buckets = new Map();
      var active = null;
      var currentChannel = "down";
      var dragDepth = 0;
      var sequence = 0;

      function busy() { return !active || options.isBusy(); }
      function visibleEntries(bucket) {
        if (!bucket) return [];
        return bucket.entries.filter(function (entry) { return (entry.channel || "down") === currentChannel; });
      }
      function endpoint(bucket, id, channel) {
        return "/api/characters/" + encodeURIComponent(bucket.englishName) + "/attachments" +
          (id ? "/" + encodeURIComponent(id) : "") + "?session_id=" + encodeURIComponent(bucket.sessionId) +
          (!id && channel ? "&channel=" + encodeURIComponent(channel) : "");
      }
      function sizeLabel(size) {
        if (size < 1024) return size + " B";
        if (size < 1024 * 1024) return (size / 1024).toFixed(1) + " KB";
        return (size / (1024 * 1024)).toFixed(1) + " MB";
      }
      function statusLabel(entry) {
        if (entry.status === "uploading") return entry.progress >= 100 ? "正在保存…" : "上传中 " + entry.progress + "%";
        if (entry.status === "queued") return "等待上传";
        if (entry.status === "failed") return entry.error || "上传失败";
        if (entry.status === "deleting") return "正在移除…";
        if (entry.status === "unrecognized") return "未识别，可下次重试";
        return "待发送";
      }
      function render() {
        var visible = visibleEntries(active);
        var disabled = busy() || active.loading || !!active.error || active.entries.length >= MAX_FILES;
        if (addButton.disabled !== disabled) addButton.disabled = disabled;
        region.hidden = !active || !visible.length && !active.error;
        list.replaceChildren();
        if (!active) return;
        count.textContent = visible.length === active.entries.length
          ? "附件 " + visible.length + "/" + MAX_FILES
          : "本桌面 " + visible.length + " · 总暂存 " + active.entries.length + "/" + MAX_FILES;
        document.getElementById("chatAttachmentError").textContent = active.error || "";
        document.getElementById("retryAttachmentList").hidden = !active.error;
        visible.forEach(function (entry) {
          var card = document.createElement("li");
          card.className = "file-upload-card";
          card.dataset.status = entry.status;
          var icon = document.createElement("span");
          icon.className = "file-upload-card__icon";
          icon.textContent = /\.(png|jpe?g|gif|webp|bmp|avif)$/i.test(entry.name) ? "IMG" :
            (entry.name.includes(".") ? entry.name.split(".").pop().slice(0, 4).toUpperCase() : "FILE");
          icon.setAttribute("aria-hidden", "true");
          var details = document.createElement("div");
          details.className = "file-upload-card__details";
          var name = document.createElement("span");
          name.className = "file-upload-card__name";
          name.textContent = (entry.label ? entry.label + " · " : "") + entry.name;
          name.title = entry.name;
          var status = document.createElement("span");
          status.className = "file-upload-card__status";
          status.textContent = sizeLabel(entry.size) + " · " + statusLabel(entry);
          details.append(name, status);
          if (entry.status === "uploading") {
            var progress = document.createElement("progress");
            progress.max = 100;
            progress.value = entry.progress;
            progress.setAttribute("aria-label", entry.name + " 上传进度");
            details.appendChild(progress);
          }
          card.append(icon, details);
          if (entry.status === "failed" && entry.file) {
            var retry = document.createElement("button");
            retry.type = "button";
            retry.className = "file-upload-card__action";
            retry.textContent = "重试";
            retry.disabled = busy() || active.loading;
            retry.addEventListener("click", function () { entry.status = "queued"; render(); pump(active); });
            card.appendChild(retry);
          }
          if (entry.status === "unrecognized") {
            var retryReading = document.createElement("button");
            retryReading.type = "button"; retryReading.className = "file-upload-card__action";
            retryReading.textContent = "下次重试"; retryReading.disabled = busy() || active.loading;
            retryReading.addEventListener("click", function () { entry.status = "ready"; render(); });
            card.appendChild(retryReading);
          }
          var remove = document.createElement("button");
          remove.type = "button";
          remove.className = "file-upload-card__remove";
          remove.textContent = "×";
          remove.setAttribute("aria-label", "移除附件 " + entry.name);
          remove.disabled = busy() || active.loading || entry.status === "uploading" || entry.status === "deleting";
          remove.addEventListener("click", function () { removeEntry(active, entry); });
          card.appendChild(remove);
          list.appendChild(card);
        });
      }
      function requestJson(url, options) {
        return fetch(url, options).then(function (response) {
          return response.json().catch(function () { return {}; }).then(function (data) {
            if (!response.ok) throw new Error(data.error || "请求失败，请稍后重试");
            return data;
          });
        });
      }
      function notify(bucket, message) { if (active === bucket) options.showToast(message, true); }
      function load(bucket) {
        if (bucket.loading) return;
        bucket.loading = true;
        bucket.error = "";
        if (active === bucket) render();
        requestJson(endpoint(bucket), { cache: "no-store" }).then(function (data) {
          var remote = Array.isArray(data.files) ? data.files : [];
          var local = bucket.entries.filter(function (entry) { return !entry.serverId; });
          bucket.entries = remote.map(function (file) {
            return { key: file.id, serverId: file.id, label: file.label, name: file.name, size: file.size, channel: file.channel === "up" ? "up" : "down", status: file.status === "unrecognized" ? "unrecognized" : "ready" };
          }).concat(local);
        }).catch(function (error) {
          bucket.error = "暂存附件未能加载，请重试。";
          notify(bucket, error.message);
        }).finally(function () {
          bucket.loading = false;
          if (active === bucket) render();
          pump(bucket);
        });
      }
      function upload(bucket, entry) {
        return new Promise(function (resolve) {
          entry.status = "uploading";
          entry.progress = 0;
          var xhr = new XMLHttpRequest();
          xhr.open("POST", endpoint(bucket, null, entry.channel || currentChannel));
          xhr.timeout = 120000;
          xhr.upload.onprogress = function (event) {
            if (!event.lengthComputable) return;
            entry.progress = Math.min(100, Math.round(event.loaded / event.total * 100));
            if (active === bucket) render();
          };
          function fail(message) {
            entry.status = "failed";
            entry.error = message;
            notify(bucket, entry.name + "：" + message);
          }
          xhr.onload = function () {
            var data;
            try { data = JSON.parse(xhr.responseText); } catch (_) { data = {}; }
            if (xhr.status >= 200 && xhr.status < 300 && data.file && data.file.id) {
              entry.serverId = data.file.id;
              entry.label = data.file.label;
              entry.name = data.file.name;
              entry.size = data.file.size;
              entry.status = "ready";
              entry.file = null;
            } else fail(data.error || "上传失败，请重试");
            resolve();
          };
          xhr.onerror = function () { fail("连接中断，请重试"); resolve(); };
          xhr.ontimeout = function () { fail("上传超时，请检查附件列表后重试"); resolve(); };
          var form = new FormData();
          form.append("file", entry.file, entry.name);
          xhr.send(form);
          if (active === bucket) render();
        });
      }
      async function pump(bucket) {
        if (bucket.running || bucket.loading || bucket.error) return;
        bucket.running = true;
        try {
          var entry;
          while ((entry = bucket.entries.find(function (item) { return item.status === "queued"; }))) {
            await upload(bucket, entry);
            if (active === bucket) render();
          }
        } finally { bucket.running = false; }
      }
      function addFiles(files) {
        if (busy()) { options.showToast("请等待当前对话操作完成后添加文件。"); return; }
        if (active.loading || active.error) { options.showToast("请先等待或重新加载暂存附件列表。"); return; }
        var bucket = active;
        Array.from(files).forEach(function (file) {
          if (bucket.entries.length >= MAX_FILES) { options.showToast("每个会话最多暂存 10 个文件。", true); return; }
          if (file.size > MAX_BYTES) { options.showToast(file.name + " 超过 20MB，未添加。", true); return; }
          if (!file.name || file.name.length > 255) { options.showToast("文件名为空或过长，未添加。", true); return; }
          bucket.entries.push({ key: "local-" + (++sequence), name: file.name, size: file.size, file: file, channel: currentChannel, status: "queued", progress: 0 });
        });
        render();
        pump(bucket);
      }
      async function removeEntry(bucket, entry) {
        if (entry.status === "uploading" || entry.status === "deleting") return;
        if (entry.serverId) {
          entry.status = "deleting";
          render();
          try { await requestJson(endpoint(bucket, entry.serverId), { method: "DELETE" }); }
          catch (error) { entry.status = "ready"; notify(bucket, error.message); if (active === bucket) render(); return; }
        }
        bucket.entries = bucket.entries.filter(function (item) { return item !== entry; });
        if (active === bucket) render();
      }
      function hasFiles(transfer) {
        return transfer && (transfer.files.length > 0 || Array.from(transfer.types || []).includes("Files") ||
          Array.from(transfer.items || []).some(function (item) { return item.kind === "file"; }));
      }
      addButton.addEventListener("click", function () { if (!busy()) picker.click(); });
      picker.addEventListener("change", function () { addFiles(picker.files); picker.value = ""; });
      document.getElementById("retryAttachmentList").addEventListener("click", function () { if (active) load(active); });
      options.input.addEventListener("paste", function (event) {
        var clipboard = event.clipboardData;
        if (!hasFiles(clipboard)) return;
        if (!clipboard.getData("text/plain")) event.preventDefault();
        var files = Array.from(clipboard.files);
        if (!files.length) files = Array.from(clipboard.items).filter(function (item) { return item.kind === "file"; }).map(function (item) { return item.getAsFile(); }).filter(Boolean);
        addFiles(files);
      });
      chat.addEventListener("dragenter", function (event) {
        if (!hasFiles(event.dataTransfer)) return;
        event.preventDefault();
        dragDepth += 1;
        if (!busy()) dropZone.hidden = false;
      });
      chat.addEventListener("dragover", function (event) {
        if (!hasFiles(event.dataTransfer)) return;
        event.preventDefault();
        event.dataTransfer.dropEffect = busy() ? "none" : "copy";
      });
      chat.addEventListener("dragleave", function () { dragDepth = Math.max(0, dragDepth - 1); if (!dragDepth) dropZone.hidden = true; });
      chat.addEventListener("drop", function (event) {
        if (!hasFiles(event.dataTransfer)) return;
        event.preventDefault();
        dragDepth = 0; dropZone.hidden = true;
        addFiles(event.dataTransfer.files);
      });
      ["dragover", "drop"].forEach(function (type) {
        document.addEventListener(type, function (event) { if (active && hasFiles(event.dataTransfer)) event.preventDefault(); });
      });
      window.addEventListener("blur", function () { dragDepth = 0; dropZone.hidden = true; });
      new MutationObserver(render).observe(options.form, { subtree: true, attributes: true, attributeFilter: ["disabled"] });
      render();
      return {
        prepareSend: function () {
          if (!active) return [];
          var visible = visibleEntries(active);
          if (active.loading || active.error || visible.some(function (entry) { return ["queued", "uploading", "deleting", "failed"].includes(entry.status); })) {
            options.showToast("请先等待附件上传完成；失败的文件请重试或移除。", true);
            return null;
          }
          return visible.filter(function (entry) { return entry.status === "ready" && entry.serverId; }).map(function (entry) { return entry.serverId; });
        },
        handleReport: function (report, finished) {
          if (!report) return;
          window.SoulAttachmentFeedback.show(report);
          if (!active || !finished) return;
          var accepted = new Set((report.accepted || []).map(function (file) { return file.id; }));
          var rejected = new Set((report.rejected || []).map(function (file) { return file.id; }));
          active.entries = active.entries.filter(function (entry) { return !accepted.has(entry.serverId); });
          active.entries.forEach(function (entry) { if (rejected.has(entry.serverId)) entry.status = "unrecognized"; });
          render();
        },
        setChannel: function (nextChannel) {
          currentChannel = nextChannel === "up" ? "up" : "down";
          render();
        },
        moveEntriesToChannel: function (ids, targetChannel) {
          if (!active || !Array.isArray(ids)) return;
          var idSet = new Set(ids);
          var target = targetChannel === "up" ? "up" : "down";
          active.entries.forEach(function (entry) {
            if (idSet.has(entry.serverId)) entry.channel = target;
          });
          render();
        },
        setContext: function (englishName, sessionId) {
          dragDepth = 0; dropZone.hidden = true;
          active = null;
          if (englishName) {
            var key = englishName + "/" + sessionId;
            if (!buckets.has(key)) buckets.set(key, { englishName: englishName, sessionId: sessionId, entries: [], loading: false, running: false, error: "" });
            active = buckets.get(key);
            if (!active.running && !active.entries.some(function (entry) { return entry.status === "deleting"; })) load(active);
          }
          render();
        },
      };
    },
  };
})();
