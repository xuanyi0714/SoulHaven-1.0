(function () {
  'use strict';
  const speaker = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M11 5 6 9H3v6h3l5 4V5Z"/><path d="M15 8a6 6 0 0 1 0 8m3-11a10 10 0 0 1 0 14"/></svg>';
  window.SoulSpeech = {init};

  function init({notify}) {
    const toggle = document.getElementById('speechAutoToggle'), stopButton = document.getElementById('speechStop'), resumeButton = document.getElementById('speechResume');
    const status = document.getElementById('speechStatus'), player = new Audio();
    player.preload = 'auto';
    let context = null, version = 0, enabled = false, automatic = false, saving = false, settingsPromise = Promise.resolve();
    let active = null, queue = [], rows = new Map();
    toggle.innerHTML = speaker + '<span>自动朗读</span>';

    function endpoint(part) { return '/api/characters/' + encodeURIComponent(context.role) + '/' + part; }
    function render() {
      toggle.disabled = !enabled || saving;
      toggle.setAttribute('aria-pressed', String(enabled && automatic));
      toggle.title = !enabled ? '该角色未绑定声音，或朗读设置尚未就绪' : automatic ? '自动朗读已开启，点击关闭' : '自动朗读已关闭，点击开启';
      toggle.setAttribute('aria-label', toggle.title);
      stopButton.hidden = !active && !queue.length;
      resumeButton.hidden = !active || active.phase !== 'blocked';
      for (const [row, item] of rows) {
        // 分页加载会短暂把已有节点移入 DocumentFragment，保持按钮登记。
        if (!row.isConnected) continue;
        const current = active && active.item.id === item.id ? active : null, waiting = queue.some(job => job.item.id === item.id);
        item.button.disabled = !enabled || !item.id;
        item.button.classList.toggle('is-speaking', Boolean(current));
        item.button.setAttribute('aria-pressed', String(Boolean(current)));
        item.button.querySelector('span').textContent = current ? {fetching:'准备语音… · 停止等待', playing:'正在朗读 · 停止', blocked:'点击继续播放'}[current.phase] || '朗读' : waiting ? '等待朗读' : '朗读';
        item.button.title = !enabled ? '该角色尚未绑定可用声音' : !item.id ? '该消息尚未完成，请刷新会话后重试' : current ? '点击停止，浏览器阻止播放时可点击继续' : '朗读这条角色消息，优先使用已有自动朗读缓存';
      }
      status.textContent = active ? active.phase === 'blocked' ? '浏览器暂停了自动播放，点击继续播放。' : active.phase === 'fetching' ? '正在准备语音。' : '正在朗读角色回复。' : '';
    }

    function release(task) {
      if (task.url) { URL.revokeObjectURL(task.url); task.url = null; }
    }

    function stop() {
      queue = [];
      const task = active; active = null;
      if (task) {
        task.cancelled = true; task.controller.abort();
        player.onended = player.onerror = null; player.pause(); player.removeAttribute('src'); player.load();
        if (task.finish) task.finish();
        release(task);
      }
      render();
    }

    async function responseError(response) {
      const data = await response.json().catch(() => ({}));
      return new Error(data.error || '语音请求失败（HTTP ' + response.status + '）');
    }

    function play(task) {
      return new Promise((resolve, reject) => {
        task.finish = resolve;
        player.onended = resolve;
        player.onerror = () => reject(new Error('语音无法播放，请重试或检查浏览器音频支持。'));
        player.play().then(() => { if (active === task) { task.phase = 'playing'; render(); } }).catch(error => {
          if (active !== task || task.cancelled) return resolve();
          if (error.name === 'NotAllowedError') {
            task.phase = 'blocked'; render();
            notify('浏览器暂停了自动播放，点击消息下方或右上角的“继续播放”。');
          } else reject(new Error('语音播放失败，请重试。'));
        });
      });
    }

    async function pump() {
      if (active || !queue.length || !context) return;
      const task = queue.shift();
      if (task.version !== version || (task.mode === 'auto' && !automatic)) return pump();
      active = task; task.phase = 'fetching'; render();
      try {
        const response = await fetch(endpoint('speech'), {method:'POST', cache:'no-store', signal:task.controller.signal,
          headers:{'Content-Type':'application/json'}, body:JSON.stringify({session_id:context.session, message_id:task.item.id, mode:task.mode})});
        if (!response.ok) throw await responseError(response);
        const blob = await response.blob();
        if (active !== task || task.version !== version) return;
        if (!blob.size || !response.headers.get('content-type')?.startsWith('audio/')) throw new Error('声音服务没有返回可播放音频。');
        if (response.headers.get('X-Speech-Cache') === 'write-failed') notify('语音已生成，本次自动缓存保存失败。', true);
        task.url = URL.createObjectURL(blob); player.src = task.url;
        await play(task);
      } catch (error) {
        if (active === task && !task.cancelled && error.name !== 'AbortError') notify(error.message || '朗读失败，请重试。', true);
      } finally {
        release(task);
        if (active === task) {
          player.onended = player.onerror = null; player.pause(); player.removeAttribute('src'); player.load();
          active = null; render(); pump();
        }
      }
    }

    function resume() {
      const task = active;
      if (!task || task.phase !== 'blocked') return;
      // 直接在本次点击里播放已经准备好的音频，不重新合成。
      player.play().then(() => { if (active === task) { task.phase = 'playing'; render(); } }).catch(() => notify('浏览器仍无法播放，请检查声音权限。', true));
    }

    function enqueue(item, mode) {
      if (!enabled || !item.id || item.version !== version || !item.row.isConnected) return;
      if (active?.item.id === item.id || queue.some(task => task.item.id === item.id)) return;
      queue.push({item, mode, version, controller:new AbortController()}); render(); pump();
    }

    function bind(row, data = {}) {
      if (rows.has(row)) return rows.get(row);
      const button = document.createElement('button'); button.type = 'button'; button.className = 'speech-message';
      button.innerHTML = speaker + '<span>朗读</span>'; button.setAttribute('aria-label', '朗读这条角色消息');
      const controls = document.createElement('div'); controls.className = 'speech-message-controls'; controls.append(button);
      row.firstElementChild.append(controls);
      const item = {row, button, id:data.message_id || '', version}; rows.set(row, item);
      if (item.id) row.dataset.messageId = item.id;
      button.addEventListener('click', () => {
        if (item.version !== version) return;
        if (active?.item.id === item.id) { if (active.phase === 'blocked') resume(); else stop(); return; }
        stop(); enqueue(item, 'manual');
      });
      render(); return item;
    }

    function completed(row, data) {
      const item = bind(row, data), ticket = version;
      settingsPromise.then(() => { if (ticket === version && automatic) enqueue(item, 'auto'); });
    }

    async function setContext(role, session = 'default') {
      version += 1; stop(); rows = new Map(); enabled = automatic = saving = false;
      context = role ? {role:role.english_name, session} : null; render();
      if (!context) { settingsPromise = Promise.resolve(); return; }
      const ticket = version, url = endpoint('speech-settings') + '?session_id=' + encodeURIComponent(session);
      settingsPromise = (async () => {
        try {
          const response = await fetch(url, {cache:'no-store'});
          if (!response.ok) throw await responseError(response);
          const data = await response.json();
          if (ticket !== version) return;
          enabled = data.available === true; automatic = enabled && data.auto_read === true; render();
        } catch (error) { if (ticket === version) { render(); notify('朗读设置读取失败：' + error.message + '，可重新打开会话重试。', true); } }
      })();
      return settingsPromise;
    }

    toggle.addEventListener('click', () => {
      if (!context || !enabled || saving) return;
      const ticket = version, old = automatic, next = !automatic, body = {session_id:context.session, auto_read:next}, url = endpoint('speech-settings');
      automatic = next; saving = true; if (!next) stop(); render();
      // 等开关实际保存后再处理同时到达的回复，避免使用旧服务端偏好发请求。
      settingsPromise = (async () => { try {
        const response = await fetch(url, {method:'PUT', cache:'no-store', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
        if (!response.ok) throw await responseError(response);
        const data = await response.json();
        if (ticket === version) { automatic = data.auto_read === true; notify(automatic ? '自动朗读已开启，将朗读接下来完成的新回复。' : '自动朗读已关闭。'); }
      } catch (error) { if (ticket === version) { automatic = old; notify(error.message || '朗读设置保存失败。', true); } }
      finally { if (ticket === version) { saving = false; render(); } } })();
    });
    stopButton.addEventListener('click', stop); resumeButton.addEventListener('click', resume);
    window.addEventListener('pagehide', stop);
    render(); return {setContext, bind, completed, stop};
  }
}());
