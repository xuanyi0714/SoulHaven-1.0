(function () {
  'use strict';
  window.SoulVoiceApp = { start };

  function start() {
    const $ = id => document.getElementById(id);
    const form = $('voiceDesignForm'), designer = $('voiceDesigner'), detail = $('voiceDetail');
    if (!form || form.dataset.connected) return;
    form.dataset.connected = 'true';
    const previewText = '你好，我是你创建的专属声音';
    let voices = [], filter = 'all', candidate = null, selected = null, creating = false, busy = false;
    let timer = 0, previewVersion = 0, presetVersion = 0, presets = [], previousPresetName = '';
    let connection = { provider: 'aliyun', base_url: '' };
    let providerSettings = {};
    let protocolSettings = {};
    const providerDialog = $('voiceProviderDialog'), providerForm = $('voiceProviderForm');
    const consoleCleanup = voice => !['builtin', 'existing'].includes(voice.method) && voice.can_delete_cloud === false;
    const localOnly = voice => voice.method === 'builtin' || voice.method === 'existing' || consoleCleanup(voice);
    const protocol = () => connection.provider === 'custom' ? connection.protocol || 'aliyun' : connection.provider;
    const info = () => connection.provider === 'custom' && protocolSettings[protocol()] ? { ...protocolSettings[protocol()], name: '自定义 · ' + protocolSettings[protocol()].name + '兼容' } : providerSettings[connection.provider] || { methods: ['design', 'clone'], extensions: ['wav', 'mp3', 'm4a'], tuning: {} };
    const inspirations = {
      gentle: '温柔自然的年轻女性，声线清透柔和，语气亲切，语速舒缓，吐字清晰。',
      steady: '沉稳温润的年轻男性，中低音，语速平缓，停顿从容，叙事时温和而自然。',
      bright: '清亮灵动的年轻女性，音色干净明亮，语气轻快自然，带一点笑意，避免过度尖细。',
    };

    async function api(url, options) {
      let response;
      try { response = await fetch(url, { cache: 'no-store', ...options }); }
      catch (_) { throw new Error('无法连接声音服务，请确认后端仍在运行。'); }
      const data = await response.json().catch(() => null);
      if (!response.ok) {
        if ((response.status === 404 || response.status === 405) && !data?.error) throw new Error('后端尚未加载最新声音接口，请重启后端后再试。');
        const message = data?.error || (response.status === 413 ? '上传内容过大，请选择不超过 10MB 的参考音频。' : '声音服务后端出现错误（HTTP ' + response.status + '），请查看后端运行窗口。');
        throw new Error(message + (data?.voice_id ? '\n云端 ID：' + data.voice_id : ''));
      }
      if (!data || typeof data !== 'object' || Array.isArray(data)) throw new Error('声音服务返回格式异常，请重启后端并刷新页面。');
      return { ...data, httpStatus: response.status };
    }

    function element(tag, className, text) {
      const node = document.createElement(tag);
      if (className) node.className = className;
      if (text !== undefined) node.textContent = text;
      return node;
    }

    function methodLabel(voice) { return voice.method === 'builtin' ? '官方已有声线' : voice.method === 'existing' ? '账号已有声线' : voice.method === 'clone' ? '声音克隆' : '文字设计'; }

    function wave(seed) {
      const node = element('div', 'voice-wave'); node.setAttribute('aria-hidden', 'true');
      for (let i = 0; i < 23; i += 1) {
        const bar = element('i'); bar.style.setProperty('--bar-height', (10 + Math.round(Math.abs(Math.sin(i * 1.45 + seed) * Math.cos(i * .31)) * 40)) + 'px'); node.appendChild(bar);
      }
      return node;
    }

    function render() {
      document.querySelectorAll('.voice-card').forEach(card => card.remove());
      const query = $('voiceSearch').value.trim().toLocaleLowerCase();
      const shown = voices.filter(v => (filter === 'all' || v.category === filter) && [v.name, v.description, v.prefix, v.voice_id, v.model].join(' ').toLocaleLowerCase().includes(query));
      shown.forEach((voice, index) => {
        const card = element('article', 'voice-card voice-card--' + ['gentle', 'steady', 'bright'][index % 3]);
        const cover = element('div', 'voice-card__cover');
        cover.append(element('span', 'voice-card__number', 'VOICE / ' + String(index + 1).padStart(2, '0')), element('span', 'voice-card__example', voice.state === 'kept' ? '已保留' : '待试听 / 保留'), wave(index));
        const body = element('div', 'voice-card__body');
        body.append(element('h3', 'voice-card__name', voice.name), element('span', 'voice-card__style', methodLabel(voice) + ' · ' + (voice.category === 'female' ? '女声' : voice.category === 'male' ? '男声' : '不区分声线')), element('p', 'voice-card__description', voice.description || '从参考音频中提取的独特声线。'), element('code', 'voice-card__id', voice.voice_id));
        const footer = element('div', 'voice-card__footer'); footer.appendChild(element('span', 'voice-card__tag', voice.prefix || (voice.method === 'existing' ? '账号音色' : '官方声线')));
        const open = element('button', 'voice-card__open', '试听与档案 ↗'); open.type = 'button'; open.addEventListener('click', () => openDetail(voice)); footer.appendChild(open); body.appendChild(footer); card.append(cover, body); $('voiceGrid').appendChild(card);
      });
      $('voiceCount').textContent = shown.length + ' 个音色';
      $('voiceEmpty').hidden = shown.length !== 0;
      $('voiceEmptyText').textContent = voices.length ? '试试其他名字或标识，或创建一个新声音。' : '创建一个新声音，试听后决定保留或删除。';
    }

    async function load() {
      try {
        const [data, capabilities] = await Promise.all([api('/api/voices'), api('/api/voices/capabilities')]);
        if (capabilities.version < 4 || !capabilities.protocols) throw new Error('后端尚未加载最新声音接口，请重启后端后再试。');
        providerSettings = capabilities.provider_settings;
        protocolSettings = capabilities.protocols;
        voices = data.voices; render();
      }
      catch (error) { $('voiceCount').textContent = '暂不可用'; $('voiceLibraryStatus').textContent = error.message + ' 如果刚更新代码，请重启后端。'; }
    }

    function updateMode() {
      const method = form.elements.method.value, clone = method === 'clone', builtin = method === 'existing';
      const settings = info(), volcano = protocol() === 'volcengine';
      if (volcano && !builtin && $('voiceModel').value === 'seed-tts-2.0') $('voiceModel').value = 'seed-icl-2.0';
      $('voiceDescriptionFields').hidden = method !== 'design'; $('voicePrompt').disabled = method !== 'design'; $('voicePrompt').required = method === 'design';
      $('voiceCloneFields').hidden = !clone; $('voiceReferenceAudio').disabled = !clone; $('voiceReferenceAudio').required = clone;
      $('voiceIdentityFields').hidden = builtin; $('voicePrefix').disabled = builtin; $('voicePrefix').required = !builtin;
      $('voiceBuiltinFields').hidden = !builtin; $('voicePreset').disabled = !builtin; $('voicePreset').required = builtin;
      $('voiceName').required = !builtin; $('submitVoiceCreate').textContent = builtin ? '选择并试听' : '创建并试听';
      $('voiceExistingLookupField').hidden = !builtin || !settings.lookup; $('voiceExistingId').disabled = !builtin || !settings.lookup;
      $('voiceSpeakerIdField').hidden = !volcano || builtin; $('voiceSpeakerId').disabled = !volcano || builtin; $('voiceSpeakerId').required = volcano && method === 'design';
      const transcript = clone && ['siliconflow', 'zhipu', 'volcengine'].includes(protocol());
      $('voiceReferenceTextField').hidden = !transcript; $('voiceReferenceText').disabled = !transcript; $('voiceReferenceText').required = transcript && Boolean(settings.reference_text_required);
      $('voiceReferenceTextLabel').textContent = '参考音频原文' + (settings.reference_text_required ? '（必填）' : '（可选）');
      $('voiceReferenceAudio').accept = (settings.extensions || []).map(ext => '.' + ext).join(',');
      $('voiceCloneHelp').textContent = '上传你有权使用的清晰单人语音，支持 ' + (settings.extensions || []).join(' / ').toUpperCase() + '，最多 10MB。建议 8–20 秒，避免背景音乐与其他人声。';
      $('voicePrompt').maxLength = settings.prompt_limit || 500;
      $('voiceTuning').hidden = !builtin || !Object.keys(settings.tuning || {}).length;
      $('voiceTuningControls').querySelectorAll('input').forEach(input => { input.disabled = !builtin; });
      $('voicePrefixHelp').textContent = volcano ? '填写 1–10 位英文字母或数字。使用空槽位时完整云端 ID 以槽位 ID 为准；新建后付费克隆时，这份标识会参与生成完整 ID。' : '填写 1–10 位英文字母或数字，作为云端音色标识的一部分；完整 ID 创建后展示。';
      presetVersion += 1;
      if (builtin) loadPresets(Boolean($('voiceApiKey').value.trim()));
    }

    function renderPresets() {
      $('voicePreset').replaceChildren(new Option('请选择声线', ''));
      [['builtin', '官方内置声线'], ['account', '此账号已有音色']].forEach(([source, label]) => {
        const items = presets.filter(v => v.source === source);
        if (!items.length) return;
        const group = document.createElement('optgroup'); group.label = label;
        items.forEach(v => group.appendChild(new Option(v.name + ' · ' + v.voice_id + (v.status === 'DEPLOYING' ? '（审核中）' : ''), source + ':' + v.voice_id)));
        $('voicePreset').appendChild(group);
      });
    }

    async function loadPresets(includeAccount = false) {
      if (form.elements.method.value !== 'existing') return;
      const version = ++presetVersion;
      const model = $('voiceModel').value.trim(), key = $('voiceApiKey').value.trim(), provider = connection.provider, lookupId = $('voiceExistingId').value.trim(), settings = info();
      if (!model) { $('voicePresetStatus').textContent = '请先填写 TTS 模型。'; return; }
      presets = [];
      $('voicePreset').replaceChildren(new Option('正在读取…', ''));
      $('voicePresetStatus').textContent = '正在读取已有声线…';
      const requests = [api('/api/voices/presets?provider=' + encodeURIComponent(provider) + '&protocol=' + encodeURIComponent(connection.protocol || '') + '&model=' + encodeURIComponent(model))];
      if (includeAccount && key && (settings.account_voices || (settings.lookup && lookupId))) requests.push(api('/api/voices/existing', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ...connection, model, api_key: key, voice_id: lookupId }) }));
      const results = await Promise.allSettled(requests);
      if (version !== presetVersion || form.elements.method.value !== 'existing' || connection.provider !== provider || key !== $('voiceApiKey').value.trim() || model !== $('voiceModel').value.trim() || lookupId !== $('voiceExistingId').value.trim()) return;
      const messages = [];
      results.forEach((result, index) => {
        const label = index === 0 ? '官方声线' : '账号已有音色';
        if (result.status === 'fulfilled') {
          const items = result.value.voices || []; presets.push(...items.map(v => ({ ...v, source: index === 0 ? 'builtin' : 'account' })));
          messages.push(label + ' ' + items.length + ' 个');
        } else messages.push(label + '读取失败：' + result.reason.message);
      });
      if (requests.length === 1 && settings.account_voices) messages.push('填写 API Key 后点击读取，可加载此账号已有音色');
      if (settings.lookup) messages.push('账号音色需填写完整 ID 后点击读取，不能批量列出');
      $('voicePresetStatus').textContent = messages.join('；') + '。仅列出可核对为当前模型的声线。';
      renderPresets();
    }

    function pauseAudio() { [$('voiceCandidateAudio'), $('voiceDetailAudio')].forEach(audio => audio.pause()); }
    function stopPreview() { clearTimeout(timer); previewVersion += 1; pauseAudio(); }

    function openProviderSelection(fresh = false) {
      if (creating || busy) return;
      presetVersion += 1; stopPreview();
      if (fresh) { providerForm.reset(); $('voiceBaseUrl').value = ''; }
      else { $('voiceProvider').value = connection.provider; $('voiceBaseUrl').value = connection.base_url; $('voiceProtocol').value = connection.protocol || 'aliyun'; }
      designer.close(); updateProviderFields(); providerDialog.showModal(); $('voiceProvider').focus();
    }

    function updateProviderFields() {
      const custom = $('voiceProvider').value === 'custom';
      $('voiceBaseUrlField').hidden = !custom; $('voiceBaseUrl').disabled = !custom; $('voiceBaseUrl').required = custom;
      $('voiceProtocolField').hidden = !custom; $('voiceProtocol').disabled = !custom;
      $('voiceProviderStatus').textContent = '';
      const selected = custom ? protocolSettings[$('voiceProtocol').value] : providerSettings[$('voiceProvider').value];
      $('voiceBaseUrl').placeholder = selected?.base_url_example || 'https://example.com/api/v1/services';
      $('voiceBaseUrlHelp').textContent = '填写所选协议的共同前缀，程序会追加接口路径。内置目录仅作协议参考，实际可用性以兼容服务为准。';
      $('voiceProviderHelp').textContent = selected?.note || '下一步仅展示此协议支持的创建方式与调音项。';
    }

    function renderTuning() {
      $('voiceTuningControls').replaceChildren();
      Object.entries(info().tuning || {}).forEach(([key, spec]) => {
        const [min, max, value, step, name] = spec;
        const label = element('label'), caption = element('span'), output = element('output', '', String(value));
        caption.append(document.createTextNode(name + '：'), output);
        const input = element('input'); input.type = 'range'; input.min = min; input.max = max; input.step = step; input.value = value; input.dataset.tuning = key; input.dataset.default = value;
        input.addEventListener('input', () => { output.value = input.value; }); label.append(caption, input); $('voiceTuningControls').appendChild(label);
      });
    }

    function openDesigner(nextConnection) {
      connection = nextConnection;
      stopPreview(); candidate = null; form.reset();
      const settings = info(), custom = connection.provider === 'custom', label = settings.name;
      $('voiceModel').value = settings.model;
      $('voiceModel').placeholder = custom ? '填写该服务支持的 TTS 模型' : '';
      $('voiceModelLabel').textContent = label + ' TTS 模型'; $('voiceApiKeyLabel').textContent = label + ' API Key';
      form.querySelectorAll('[name="method"]').forEach(radio => { const allowed = settings.methods.includes(radio.value); radio.disabled = !allowed; radio.closest('label').hidden = !allowed; });
      const initial = settings.methods.includes('existing') && protocol() !== 'aliyun' ? 'existing' : settings.methods[0];
      form.querySelector('[name="method"][value="' + initial + '"]').checked = true;
      renderTuning(); updateMode();
      $('voiceProviderSummary').textContent = label + (custom ? ' · ' + connection.base_url : '');
      $('designerIntro').textContent = '选择这家服务提供的声线与创作方式，先试听，再决定留下。';
      $('voiceCapabilityNotice').hidden = !settings.note; $('voiceCapabilityNotice').textContent = settings.note || '';
      $('voiceCloudNotice').textContent = '点击创建会在此 API Key 对应的' + label + '服务账号中创建音色，可能产生服务费用。完整 ID 创建后展示；' + (settings.cloud_delete ? '删除会影响云端音色。' : '这里仅可移出本机记录，云端音色请到服务商控制台管理。');
      $('voiceCreationFields').hidden = false; $('voiceCandidatePanel').hidden = true;
      $('voiceCreateActions').hidden = false; $('voiceCandidateActions').hidden = true;
      $('voiceDesignStatus').textContent = ''; $('promptCount').textContent = '0 / ' + (settings.prompt_limit || 500);
      $('submitVoiceCreate').disabled = false; designer.showModal(); $('voiceModel').focus({ preventScroll: true });
      designer.querySelector('.voice-dialog__body').scrollTop = 0;
    }

    function attachAudio(audio, voice, keepButton) {
      audio.pause(); audio.hidden = !voice.has_preview;
      if (voice.has_preview) audio.src = voice.audio_url;
      else audio.removeAttribute('src');
      keepButton.disabled = true;
    }

    function showCandidate(voice) {
      candidate = voice; $('voiceCreationFields').hidden = true; $('voiceCandidatePanel').hidden = false;
      $('voiceCreateActions').hidden = true; $('voiceCandidateActions').hidden = false;
      $('voiceCandidateName').textContent = voice.name; $('voiceCandidateId').textContent = voice.voice_id;
      $('voiceCandidateNotice').textContent = consoleCleanup(voice) ? '豆包音色已注册。这里使用统一原句的注册试听，保留不会调用正式合成或转正；以后正式使用后付费音色可能收取槽位费。移出仅清理本机记录，云端需到语音控制台管理，未转正后付费音色 7 天后由服务方清理。' : localOnly(voice) ? '已选择已有声线，调音设置保存在本机，没有创建新云端音色。试听后保留，或仅移出本机列表。' : '这份声音已在云端创建。试听后可以保留，或直接删除云端音色。关闭窗口后仍可从列表继续处理。';
      $('deleteCandidateVoice').textContent = localOnly(voice) ? '移出我的音色' : '删除云端音色';
      attachAudio($('voiceCandidateAudio'), voice, $('keepCandidateVoice'));
      designer.querySelector('.voice-dialog__body').scrollTop = 0;
    }

    function openDetail(voice) {
      stopPreview(); selected = voice;
      $('detailVoiceName').textContent = voice.name;
      $('detailVoiceStyle').textContent = methodLabel(voice) + ' · ' + voice.model;
      $('voiceDetailNotice').textContent = consoleCleanup(voice) ? '豆包语音音色。移出只清理本机，云端请到语音控制台管理。后付费音色首次正式合成可能收取槽位费；未转正音色 7 天后由服务方清理。' : localOnly(voice) ? '已有声线。移出只删除本机选择与调音预设，不会删除服务方或账号里的原音色。' : voice.state === 'kept' ? '已保留的云端音色。删除会影响对应服务账号中的这份音色。' : '云端已创建，尚待试听与保留；也可以直接删除。';
      $('deleteDetailVoice').textContent = localOnly(voice) ? '移出我的音色' : '删除云端音色';
      const tuning = Object.entries(voice.synthesis || {}).map(([key, value]) => (providerSettings[voice.provider]?.tuning?.[key]?.[4] || key) + ' ' + value).join('、');
      $('detailVoicePrompt').textContent = (voice.description || '使用参考音频创建的克隆音色。') + (tuning ? ' 调音：' + tuning : '');
      $('detailVoiceId').textContent = voice.voice_id; $('detailPreviewText').textContent = previewText;
      $('voiceDetailStatus').textContent = ''; $('keepDetailVoice').hidden = voice.state === 'kept';
      detail.querySelector('.voice-detail__wave').replaceChildren(wave(1));
      attachAudio($('voiceDetailAudio'), voice, $('keepDetailVoice')); detail.showModal();
    }

    async function preparePreview(isDetail, attempt = 0) {
      const voice = isDetail ? selected : candidate;
      const modal = isDetail ? detail : designer;
      if (!voice || !modal.open) return;
      const version = ++previewVersion;
      const status = isDetail ? $('voiceDetailStatus') : $('voiceDesignStatus');
      const button = isDetail ? $('previewDetailVoice') : $('retryVoicePreview');
      button.disabled = true; status.textContent = '正在准备试听，请稍候…';
      try {
        const data = await api('/api/voices/' + voice.id + '/preview', { method: 'POST' });
        if (version !== previewVersion || !modal.open) return;
        if (data.pending) {
          status.textContent = data.message;
          if (attempt < 10) timer = setTimeout(() => preparePreview(isDetail, attempt + 1), 3000);
          return;
        }
        if (isDetail) selected = data.voice; else candidate = data.voice;
        attachAudio(isDetail ? $('voiceDetailAudio') : $('voiceCandidateAudio'), data.voice, isDetail ? $('keepDetailVoice') : $('keepCandidateVoice'));
        status.textContent = '试听已准备好。点击播放，听过后再决定是否保留。';
        await load();
      } catch (error) { if (version === previewVersion && modal.open) status.textContent = error.message + ' 音色记录已保留，可重试试听或删除。'; }
      finally { button.disabled = false; }
    }

    async function decision(isDetail, keep) {
      if (busy) return;
      const voice = isDetail ? selected : candidate;
      if (!voice) return;
      const status = isDetail ? $('voiceDetailStatus') : $('voiceDesignStatus');
      const buttons = isDetail ? [$('keepDetailVoice'), $('deleteDetailVoice')] : [$('keepCandidateVoice'), $('deleteCandidateVoice')];
      busy = true; buttons.forEach(b => { b.disabled = true; }); stopPreview();
      status.textContent = keep ? '正在保留音色…' : localOnly(voice) ? '正在移出本机列表…' : '正在删除云端音色…';
      try {
        const result = await api('/api/voices/' + voice.id + (keep ? '/keep' : ''), { method: keep ? 'POST' : 'DELETE' });
        (isDetail ? detail : designer).close();
        $('voiceLibraryStatus').textContent = result.message || (keep ? '声音已保留，可以在列表中继续试听。' : localOnly(voice) ? '已移出本机列表，服务方和账号里的原音色不受影响。' : '该音色已从云端删除。');
        await load();
      } catch (error) { status.textContent = error.message; }
      finally { busy = false; buttons.forEach(b => { b.disabled = false; }); }
    }

    $('openVoiceDesigner').addEventListener('click', () => openProviderSelection(true));
    $('changeVoiceProvider').addEventListener('click', () => openProviderSelection(false));
    $('voiceProvider').addEventListener('change', updateProviderFields);
    $('voiceProtocol').addEventListener('change', updateProviderFields);
    providerForm.addEventListener('submit', event => {
      event.preventDefault(); if (!providerForm.reportValidity()) return;
      const provider = $('voiceProvider').value, base_url = provider === 'custom' ? $('voiceBaseUrl').value.trim().replace(/\/+$/, '') : '';
      if (!providerSettings[provider]) { $('voiceProviderStatus').textContent = '服务能力尚未加载，请刷新页面并确认已重启最新后端。'; return; }
      if (provider === 'custom') {
        try { const url = new URL(base_url); if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || url.search || url.hash || /[^\x21-\x7e]|\\/.test(base_url)) throw new Error(); }
        catch { $('voiceProviderStatus').textContent = '请输入不含账号、查询参数或片段的 HTTP(S) Base URL。'; return; }
      }
      providerDialog.close(); openDesigner({ provider, base_url, protocol: provider === 'custom' ? $('voiceProtocol').value : '' });
    });
    form.querySelectorAll('[name="method"]').forEach(radio => radio.addEventListener('change', updateMode));
    function invalidatePresets() { presetVersion += 1; presets = []; renderPresets(); if (form.elements.method.value === 'existing') $('voicePresetStatus').textContent = '模型或 Key 已变化，请重新读取已有声线。'; }
    $('voiceModel').addEventListener('input', invalidatePresets);
    $('voiceApiKey').addEventListener('input', invalidatePresets);
    $('voiceExistingId').addEventListener('input', invalidatePresets);
    $('resetVoiceTuning').addEventListener('click', () => { $('voiceTuningControls').querySelectorAll('input').forEach(input => { input.value = input.dataset.default; input.dispatchEvent(new Event('input')); }); });
    $('loadExistingVoices').addEventListener('click', () => loadPresets(true));
    $('voicePreset').addEventListener('change', () => {
      const voice = presets.find(v => v.source + ':' + v.voice_id === $('voicePreset').value);
      if (voice) { if (!$('voiceName').value || $('voiceName').value === previousPresetName) $('voiceName').value = voice.name; previousPresetName = voice.name; $('voiceCategory').value = voice.category; }
    });
    $('voicePrompt').addEventListener('input', () => { $('promptCount').textContent = Array.from($('voicePrompt').value).length + ' / ' + $('voicePrompt').maxLength; });
    document.querySelectorAll('[data-inspiration]').forEach(button => button.addEventListener('click', () => { $('voicePrompt').value = inspirations[button.dataset.inspiration]; $('voicePrompt').dispatchEvent(new Event('input')); }));
    document.querySelectorAll('[data-close-dialog]').forEach(button => button.addEventListener('click', () => { if (!creating && !busy) button.closest('dialog').close(); }));
    [designer, detail, providerDialog].forEach(modal => {
      modal.addEventListener('cancel', event => { if (creating || busy) event.preventDefault(); });
      modal.addEventListener('close', stopPreview);
    });
    designer.addEventListener('close', () => { presetVersion += 1; $('voiceApiKey').value = ''; });
    $('voiceCandidateAudio').addEventListener('play', () => { $('keepCandidateVoice').disabled = false; });
    $('voiceDetailAudio').addEventListener('play', () => { $('keepDetailVoice').disabled = false; });
    $('retryVoicePreview').addEventListener('click', () => preparePreview(false));
    $('previewDetailVoice').addEventListener('click', () => preparePreview(true));
    $('keepCandidateVoice').addEventListener('click', () => decision(false, true));
    $('deleteCandidateVoice').addEventListener('click', () => decision(false, false));
    $('keepDetailVoice').addEventListener('click', () => decision(true, true));
    $('deleteDetailVoice').addEventListener('click', () => decision(true, false));
    $('voiceSearch').addEventListener('input', render);
    document.querySelectorAll('[data-filter]').forEach(button => button.addEventListener('click', () => { filter = button.dataset.filter; document.querySelectorAll('[data-filter]').forEach(b => b.setAttribute('aria-pressed', String(b === button))); render(); }));
    $('clearVoiceFilters').addEventListener('click', () => { $('voiceSearch').value = ''; document.querySelector('[data-filter="all"]').click(); });
    form.addEventListener('submit', async event => {
      event.preventDefault(); if (creating || candidate || !form.reportValidity()) return;
      const method = form.elements.method.value, clone = method === 'clone', builtin = method === 'existing', file = $('voiceReferenceAudio').files[0];
      if (clone && (!file || !file.size || file.size > 10 * 1024 * 1024 || !info().extensions.includes(file.name.split('.').pop().toLowerCase()))) { $('voiceDesignStatus').textContent = '请选择不超过 10MB 的 ' + info().extensions.join(' / ').toUpperCase() + ' 参考音频。'; return; }
      const preset = presets.find(v => v.source + ':' + v.voice_id === $('voicePreset').value);
      const data = { method, ...connection, name: $('voiceName').value.trim(), prefix: builtin ? '' : $('voicePrefix').value, model: $('voiceModel').value.trim(), api_key: $('voiceApiKey').value.trim(), category: $('voiceCategory').value, voice_prompt: method === 'design' ? $('voicePrompt').value.trim() : '', voice_id: builtin && preset ? preset.voice_id : '', voice_source: builtin && preset ? preset.source : '' };
      data.speaker_id = protocol() === 'volcengine' && !builtin ? $('voiceSpeakerId').value.trim() : '';
      data.reference_text = clone && !$('voiceReferenceText').disabled ? $('voiceReferenceText').value.trim() : '';
      data.synthesis = builtin ? Object.fromEntries(Array.from($('voiceTuningControls').querySelectorAll('input')).map(input => [input.dataset.tuning, Number(input.value)])) : {};
      if ((!builtin && !data.name) || !data.api_key || !data.model || (method === 'design' && !data.voice_prompt) || (builtin && !data.voice_id)) { $('voiceDesignStatus').textContent = '请完整填写必要信息，内容不能只有空格。'; return; }
      let options = { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) };
      if (clone) { const body = new FormData(); body.append('data', JSON.stringify(data)); body.append('audio', file); options = { method: 'POST', body }; }
      creating = true; $('submitVoiceCreate').disabled = true; $('voiceDesignStatus').textContent = builtin ? '正在保存已有声线选择…' : clone ? '正在创建克隆音色，请稍候…' : '正在根据描述创建音色，请稍候…';
      try { const result = await api('/api/voices', options); $('voiceApiKey').value = ''; showCandidate(result.voice); await load(); }
      catch (error) { $('voiceDesignStatus').textContent = error.message + ' 若请求中断，请先核对账号里的音色标识，避免重复创建。'; }
      finally { creating = false; $('submitVoiceCreate').disabled = false; }
      if (candidate) preparePreview(false);
    });
    document.addEventListener('visibilitychange', () => { if (document.hidden) pauseAudio(); });
    updateMode(); load().then(() => { if (new URLSearchParams(location.search).get('create') === '1') openProviderSelection(true); });
  }
}());
