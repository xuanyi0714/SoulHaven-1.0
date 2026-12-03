(function () {
  "use strict";

  window.SoulPhone = {
    init: function (options) {
      var chatApp = document.querySelector(".app");
      var chatView = document.getElementById("chatView");
      var phoneEntryButton = document.getElementById("phoneEntryButton");
      var phoneUnreadBadge = document.getElementById("phoneUnreadBadge");
      var phoneEntryTyping = document.getElementById("phoneEntryTyping");
      var phoneBackButton = document.getElementById("phoneBackButton");
      var offlineUnreadBadge = document.getElementById("offlineUnreadBadge");
      var phoneTitle = document.getElementById("phoneTitle");
      var phoneStatus = document.getElementById("phoneStatus");
      var phoneMenuToggle = document.getElementById("phoneMenuToggle");
      var phoneMenuPanel = document.getElementById("phoneMenuPanel");
      var phoneDistanceState = document.getElementById("phoneDistanceState");
      var phoneDistanceNear = document.getElementById("phoneDistanceNear");
      var phoneDistanceFar = document.getElementById("phoneDistanceFar");
      var phoneWallpaperPick = document.getElementById("phoneWallpaperPick");
      var phoneWallpaperReset = document.getElementById("phoneWallpaperReset");
      var phoneWallpaperInput = document.getElementById("phoneWallpaperInput");
      var phoneMessageList = document.getElementById("phoneMessageList");
      var phoneHistoryLoader = document.getElementById("phoneHistoryLoader");
      var loadOlderPhoneButton = document.getElementById("loadOlderPhoneMessages");
      var phoneHistoryStatus = document.getElementById("phoneHistoryStatus");
      var phoneChatEmpty = document.getElementById("phoneChatEmpty");
      var phoneTypingRow = document.getElementById("phoneTypingRow");

      var offlineBanner = document.getElementById("offlineUnheardBanner");
      var offlineSendPhoneBtn = document.getElementById("offlineSendViaPhone");
      var offlineMarkNearBtn = document.getElementById("offlineMarkNear");
      var offlineDismissBtn = document.getElementById("offlineUnheardDismiss");

      var activeChannel = "down";
      var context = null; // { role, sessionId, token }
      var distance = "near";
      var distanceMode = "manual";
      var distanceSaving = false;
      var wallpaperRequest = 0;
      var wallpaperBlobUrl = "";
      var hasWallpaper = false;
      var wallpaperBusy = false;

      var phoneLoaded = false;
      var phoneLoading = false;
      var phoneBefore = null;
      var phoneRenderedIds = new Set();
      var phoneUnread = 0;
      var offlineUnread = 0;
      var isTyping = false;
      var isNeutralPending = false;
      var blockedDraft = null;

      function setMenuOpen(open) {
        phoneMenuPanel.hidden = !open;
        phoneMenuToggle.setAttribute("aria-expanded", String(open));
      }

      function revokeWallpaperUrl() {
        if (wallpaperBlobUrl) {
          URL.revokeObjectURL(wallpaperBlobUrl);
          wallpaperBlobUrl = "";
        }
      }

      function applyWallpaper(url, present) {
        hasWallpaper = Boolean(present && url);
        if (hasWallpaper) {
          phoneMessageList.style.setProperty("--phone-wallpaper", 'url("' + url + '")');
          phoneMessageList.dataset.hasWallpaper = "true";
        } else {
          phoneMessageList.style.removeProperty("--phone-wallpaper");
          phoneMessageList.dataset.hasWallpaper = "false";
        }
        phoneWallpaperReset.disabled = wallpaperBusy || !hasWallpaper;
      }

      function renderIndicators() {
        phoneUnreadBadge.hidden = phoneUnread <= 0;
        phoneUnreadBadge.textContent = phoneUnread > 99 ? "99+" : String(phoneUnread);

        offlineUnreadBadge.hidden = offlineUnread <= 0;
        offlineUnreadBadge.textContent = offlineUnread > 99 ? "99+" : String(offlineUnread);

        phoneEntryTyping.hidden = !isTyping;
        phoneTypingRow.hidden = !isTyping || activeChannel !== "up";

        if (isTyping) {
          phoneStatus.textContent = "对方正在输入…";
        } else if (isNeutralPending && activeChannel === "up") {
          phoneStatus.textContent = "正在等待回应…";
        } else {
          phoneStatus.textContent = distance === "far" ? "已分开 · 仅手机可联系" : "在一起 · 可当面或手机联系";
        }

        phoneDistanceState.textContent =
          (distance === "far" ? "当前状态：已分开（仅手机联系）" : "当前状态：在一起（可当面/手机）") +
          (distanceMode === "auto" ? " · 自动判断已启用" : " · 手动模式");
        phoneDistanceNear.setAttribute("aria-pressed", String(distance === "near"));
        phoneDistanceFar.setAttribute("aria-pressed", String(distance === "far"));
        phoneDistanceNear.disabled = distanceSaving || !context;
        phoneDistanceFar.disabled = distanceSaving || !context;
        phoneWallpaperPick.disabled = wallpaperBusy || !context;
        phoneWallpaperReset.disabled = wallpaperBusy || !hasWallpaper || !context;
      }

      function setActiveDesktop(nextChannel) {
        activeChannel = nextChannel === "up" ? "up" : "down";
        chatApp.dataset.channel = activeChannel;
        chatView.dataset.channel = activeChannel;
        setMenuOpen(false);
        if (activeChannel === "up") {
          phoneUnread = 0;
          hideOfflineUnheard();
        } else {
          offlineUnread = 0;
        }
        renderIndicators();
        options.onSwitchChannel(activeChannel);
      }

      function formatSentTime(sentAt) {
        if (!sentAt || typeof sentAt !== "string") return "";
        var match = sentAt.match(/^(\d{4})-(\d{2})-(\d{2})T(\d{2}:\d{2})/);
        if (!match) return "";
        return match[2] + "-" + match[3] + " " + match[4];
      }

      function createMessageNode(role, content, msgOptions) {
        var opts = msgOptions || {};
        var messageId = opts.messageId || "";
        if (messageId && phoneRenderedIds.has(messageId)) {
          return null;
        }
        if (messageId) phoneRenderedIds.add(messageId);
        phoneChatEmpty.hidden = true;

        var row = document.createElement("div");
        row.className = "phone-message phone-message--" + role;
        if (messageId) row.dataset.messageId = messageId;

        var bubble = document.createElement("div");
        bubble.className = "phone-message__bubble";
        bubble.textContent = String(content == null ? "" : content);
        row.appendChild(bubble);

        var timeLabel = formatSentTime(opts.sentAt);
        if (timeLabel) {
          var meta = document.createElement("span");
          meta.className = "phone-message__meta";
          meta.textContent = timeLabel;
          row.appendChild(meta);
        }

        if (role === "assistant" && messageId && options.speechPlayback) {
          options.speechPlayback.bind(row, { message_id: messageId });
        }
        return row;
      }

      function scrollPhoneToBottom() {
        phoneMessageList.scrollTop = phoneMessageList.scrollHeight;
      }

      function appendMessage(role, content, msgOptions) {
        var node = createMessageNode(role, content, msgOptions);
        if (!node) return null;
        phoneMessageList.insertBefore(node, phoneTypingRow);
        if (!msgOptions || msgOptions.scroll !== false) {
          scrollPhoneToBottom();
        }
        return node;
      }

      function clearPhoneMessages() {
        phoneRenderedIds.clear();
        phoneBefore = null;
        phoneLoaded = false;
        phoneLoading = false;
        phoneHistoryLoader.hidden = true;
        loadOlderPhoneButton.disabled = false;
        loadOlderPhoneButton.textContent = "加载更早的手机消息";
        phoneHistoryStatus.textContent = "";
        phoneMessageList.querySelectorAll(".phone-message").forEach(function (el) { el.remove(); });
        phoneChatEmpty.hidden = false;
        phoneChatEmpty.textContent = "还没有手机消息，发一条试试吧";
      }

      function updatePhonePaging(data) {
        phoneBefore = data.has_more ? data.next_before : null;
        phoneHistoryLoader.hidden = phoneBefore === null;
      }

      function loadPhoneMessages() {
        if (!context || phoneLoading) return Promise.resolve();
        var ctx = context;
        phoneLoading = true;
        phoneChatEmpty.hidden = false;
        phoneChatEmpty.textContent = "正在读取手机消息…";
        var url = "/api/characters/" + encodeURIComponent(ctx.role.english_name) +
          "/messages?channel=up&limit=100&session_id=" + encodeURIComponent(ctx.sessionId);
        return options.apiRequest(url).then(function (data) {
          if (!context || context.token !== ctx.token || context.sessionId !== ctx.sessionId) return;
          clearPhoneMessages();
          var items = Array.isArray(data.messages) ? data.messages : [];
          if (!items.length) {
            phoneChatEmpty.hidden = false;
            phoneChatEmpty.textContent = "还没有手机消息，发一条试试吧";
          } else {
            items.forEach(function (msg) {
              if (msg.role === "user" || msg.role === "assistant") {
                appendMessage(msg.role, msg.content || "", {
                  messageId: msg.message_id,
                  sentAt: msg.sent_at,
                  scroll: false,
                });
              }
            });
            scrollPhoneToBottom();
          }
          updatePhonePaging(data);
          phoneLoaded = true;
        }).catch(function (err) {
          if (!context || context.token !== ctx.token) return;
          phoneChatEmpty.hidden = false;
          phoneChatEmpty.textContent = "手机消息读取失败，请重试";
          options.showToast(options.errorText(err), true);
        }).finally(function () {
          if (context && context.token === ctx.token) phoneLoading = false;
        });
      }

      function loadOlderPhoneMessages() {
        if (!context || phoneLoading || phoneBefore === null) return;
        var ctx = context;
        phoneLoading = true;
        loadOlderPhoneButton.disabled = true;
        loadOlderPhoneButton.textContent = "正在加载…";
        phoneHistoryStatus.textContent = "";
        var url = "/api/characters/" + encodeURIComponent(ctx.role.english_name) +
          "/messages?channel=up&limit=100&before=" + phoneBefore + "&session_id=" + encodeURIComponent(ctx.sessionId);
        options.apiRequest(url).then(function (data) {
          if (!context || context.token !== ctx.token || context.sessionId !== ctx.sessionId) return;
          var anchor = phoneMessageList.querySelector(".phone-message");
          var oldTop = anchor ? anchor.getBoundingClientRect().top : 0;
          var frag = document.createDocumentFragment();
          (data.messages || []).forEach(function (msg) {
            if (msg.role === "user" || msg.role === "assistant") {
              var node = createMessageNode(msg.role, msg.content || "", {
                messageId: msg.message_id,
                sentAt: msg.sent_at,
              });
              if (node) frag.appendChild(node);
            }
          });
          phoneMessageList.insertBefore(frag, anchor || phoneTypingRow);
          updatePhonePaging(data);
          if (anchor) phoneMessageList.scrollTop += anchor.getBoundingClientRect().top - oldTop;
        }).catch(function (err) {
          if (context && context.token === ctx.token) phoneHistoryStatus.textContent = options.errorText(err);
        }).finally(function () {
          if (!context || context.token !== ctx.token) return;
          phoneLoading = false;
          loadOlderPhoneButton.disabled = false;
          loadOlderPhoneButton.textContent = "加载更早的手机消息";
        });
      }

      function refreshDistance() {
        if (!context) return Promise.resolve();
        var ctx = context;
        var url = "/api/characters/" + encodeURIComponent(ctx.role.english_name) +
          "/interaction-distance?session_id=" + encodeURIComponent(ctx.sessionId);
        return options.apiRequest(url).then(function (data) {
          if (!context || context.token !== ctx.token || context.sessionId !== ctx.sessionId) return;
          distance = data.distance === "far" ? "far" : "near";
          distanceMode = data.mode === "auto" ? "auto" : "manual";
          renderIndicators();
        }).catch(function () {});
      }

      function updateManualDistance(targetDistance) {
        if (!context || distanceSaving || options.isBusy()) return;
        var ctx = context;
        distanceSaving = true;
        renderIndicators();
        var url = "/api/characters/" + encodeURIComponent(ctx.role.english_name) +
          "/interaction-distance?session_id=" + encodeURIComponent(ctx.sessionId);
        return options.apiRequest(url, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ distance: targetDistance, session_id: ctx.sessionId }),
        }).then(function (data) {
          if (!context || context.token !== ctx.token || context.sessionId !== ctx.sessionId) return;
          distance = data.distance === "far" ? "far" : "near";
          if (distance === "near") hideOfflineUnheard();
          renderIndicators();
          options.showToast(distance === "near" ? "已设为在一起，现在可以当面或用手机联系。" : "已设为已分开，接下来只能通过手机联系。");
          if (options.onDistanceChanged) options.onDistanceChanged(distance);
        }).catch(function (err) {
          if (context && context.token === ctx.token) options.showToast(options.errorText(err), true);
        }).finally(function () {
          if (context && context.token === ctx.token) {
            distanceSaving = false;
            renderIndicators();
          }
        });
      }

      function loadPhoneWallpaper() {
        if (!context) return;
        var ctx = context;
        var reqId = ++wallpaperRequest;
        revokeWallpaperUrl();
        applyWallpaper("", false);
        var url = "/api/characters/" + encodeURIComponent(ctx.role.english_name) +
          "/phone/wallpaper?session_id=" + encodeURIComponent(ctx.sessionId);
        fetch(url, { cache: "no-store" }).then(function (resp) {
          if (!context || context.token !== ctx.token || reqId !== wallpaperRequest) return null;
          if (resp.status === 204) {
            applyWallpaper("", false);
            return null;
          }
          if (!resp.ok) return null;
          return resp.blob();
        }).then(function (blob) {
          if (!blob || !context || context.token !== ctx.token || reqId !== wallpaperRequest) return;
          var objUrl = URL.createObjectURL(blob);
          var probe = new Image();
          probe.onload = function () {
            if (!context || context.token !== ctx.token || reqId !== wallpaperRequest) {
              URL.revokeObjectURL(objUrl);
              return;
            }
            revokeWallpaperUrl();
            wallpaperBlobUrl = objUrl;
            applyWallpaper(objUrl, true);
          };
          probe.onerror = function () { URL.revokeObjectURL(objUrl); };
          probe.src = objUrl;
        }).catch(function () {});
      }

      function uploadWallpaper(file) {
        if (!context || !file || wallpaperBusy) return;
        var ctx = context;
        wallpaperBusy = true;
        renderIndicators();
        var form = new FormData();
        form.append("file", file);
        var url = "/api/characters/" + encodeURIComponent(ctx.role.english_name) +
          "/phone/wallpaper?session_id=" + encodeURIComponent(ctx.sessionId);
        options.apiRequest(url, { method: "PUT", body: form }).then(function (data) {
          if (!context || context.token !== ctx.token || context.sessionId !== ctx.sessionId) return;
          wallpaperRequest += 1;
          revokeWallpaperUrl();
          applyWallpaper(data.url, data.has_wallpaper);
          options.showToast("已更换当前会话的手机壁纸");
        }).catch(function (err) {
          if (context && context.token === ctx.token) options.showToast(options.errorText(err), true);
        }).finally(function () {
          if (context && context.token === ctx.token) {
            wallpaperBusy = false;
            renderIndicators();
          }
        });
      }

      function resetWallpaper() {
        if (!context || wallpaperBusy || !hasWallpaper) return;
        var ctx = context;
        wallpaperBusy = true;
        renderIndicators();
        var url = "/api/characters/" + encodeURIComponent(ctx.role.english_name) +
          "/phone/wallpaper?session_id=" + encodeURIComponent(ctx.sessionId);
        options.apiRequest(url, { method: "DELETE" }).then(function () {
          if (!context || context.token !== ctx.token || context.sessionId !== ctx.sessionId) return;
          wallpaperRequest += 1;
          revokeWallpaperUrl();
          applyWallpaper("", false);
          options.showToast("已恢复默认白底");
        }).catch(function (err) {
          if (context && context.token === ctx.token) options.showToast(options.errorText(err), true);
        }).finally(function () {
          if (context && context.token === ctx.token) {
            wallpaperBusy = false;
            renderIndicators();
          }
        });
      }

      function showOfflineUnheard(draft) {
        blockedDraft = draft;
        offlineBanner.hidden = false;
      }

      function hideOfflineUnheard() {
        blockedDraft = null;
        offlineBanner.hidden = true;
      }

      phoneEntryButton.addEventListener("click", function () {
        if (!context) return;
        setActiveDesktop("up");
        if (!phoneLoaded) {
          loadPhoneMessages();
        } else {
          scrollPhoneToBottom();
        }
      });

      phoneBackButton.addEventListener("click", function () {
        if (!context) return;
        setActiveDesktop("down");
      });

      phoneMenuToggle.addEventListener("click", function () {
        setMenuOpen(phoneMenuPanel.hidden);
      });

      document.addEventListener("click", function (event) {
        if (!phoneMenuPanel.hidden && !phoneMenuPanel.contains(event.target) && !phoneMenuToggle.contains(event.target)) {
          setMenuOpen(false);
        }
      });

      document.addEventListener("keydown", function (event) {
        if (event.key === "Escape" && !phoneMenuPanel.hidden) {
          event.preventDefault();
          setMenuOpen(false);
          phoneMenuToggle.focus();
        }
      });

      phoneDistanceNear.addEventListener("click", function () { updateManualDistance("near"); });
      phoneDistanceFar.addEventListener("click", function () { updateManualDistance("far"); });
      phoneWallpaperPick.addEventListener("click", function () {
        if (context && !wallpaperBusy) phoneWallpaperInput.click();
      });
      phoneWallpaperInput.addEventListener("change", function () {
        var file = phoneWallpaperInput.files && phoneWallpaperInput.files[0];
        phoneWallpaperInput.value = "";
        if (file) uploadWallpaper(file);
      });
      phoneWallpaperReset.addEventListener("click", resetWallpaper);
      loadOlderPhoneButton.addEventListener("click", loadOlderPhoneMessages);

      offlineSendPhoneBtn.addEventListener("click", function () {
        var draft = blockedDraft;
        hideOfflineUnheard();
        setActiveDesktop("up");
        var runSend = function () {
          if (draft && options.onSendViaPhone) options.onSendViaPhone(draft);
        };
        if (!phoneLoaded) loadPhoneMessages().then(runSend);
        else runSend();
      });

      offlineMarkNearBtn.addEventListener("click", function () {
        updateManualDistance("near");
      });

      offlineDismissBtn.addEventListener("click", hideOfflineUnheard);

      return {
        setContext: function (role, sessionId, token) {
          context = role ? { role: role, sessionId: sessionId || "default", token: token } : null;
          distance = "near";
          distanceMode = "manual";
          distanceSaving = false;
          wallpaperBusy = false;
          isTyping = false;
          isNeutralPending = false;
          phoneUnread = 0;
          offlineUnread = 0;
          hideOfflineUnheard();
          setMenuOpen(false);
          clearPhoneMessages();
          wallpaperRequest += 1;
          revokeWallpaperUrl();
          applyWallpaper("", false);
          if (role) {
            phoneTitle.textContent = role.name + " · 手机";
            setActiveDesktop("down");
            refreshDistance();
            loadPhoneWallpaper();
          } else {
            chatApp.dataset.channel = "down";
            chatView.dataset.channel = "down";
            renderIndicators();
          }
        },
        clearContext: function () {
          this.setContext(null);
        },
        getChannel: function () { return activeChannel; },
        getDistance: function () { return distance; },
        setDistance: function (nextDistance) {
          if (nextDistance === "near" || nextDistance === "far") {
            distance = nextDistance;
            renderIndicators();
          }
        },
        refreshDistance: refreshDistance,
        setTyping: function (typing) {
          isTyping = Boolean(typing);
          if (isTyping) isNeutralPending = false;
          renderIndicators();
          if (isTyping && activeChannel === "up") scrollPhoneToBottom();
        },
        setNeutralPending: function (pending) {
          isNeutralPending = Boolean(pending);
          renderIndicators();
        },
        appendMessage: appendMessage,
        hasMessage: function (messageId) {
          return Boolean(messageId && phoneRenderedIds.has(messageId));
        },
        notifyIncoming: function (channel) {
          if (channel === "up" && activeChannel !== "up") {
            phoneUnread += 1;
            renderIndicators();
            options.showToast("手机收到一条新消息");
          } else if (channel === "down" && activeChannel !== "down") {
            offlineUnread += 1;
            renderIndicators();
            options.showToast("角色当面做出了回应");
          }
        },
        showOfflineUnheard: showOfflineUnheard,
        hideOfflineUnheard: hideOfflineUnheard,
        onSessionCleared: function () {
          clearPhoneMessages();
          phoneUnread = 0;
          offlineUnread = 0;
          isTyping = false;
          isNeutralPending = false;
          distance = "near";
          hideOfflineUnheard();
          renderIndicators();
        },
        isPhoneLoaded: function () { return phoneLoaded; },
        getMessageListElement: function () { return phoneMessageList; },
        scrollToBottom: scrollPhoneToBottom,
      };
    },
  };
}());
