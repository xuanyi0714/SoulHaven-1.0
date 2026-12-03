(function () {
  'use strict';
  window.SoulCharacterCreation = {init};
  function init() {
    const $ = id => document.getElementById(id), select = $('characterVoice');
    let editor, previous = '', version = 0;
    window.SoulPrecision.loadSchema().then(schema => { editor = window.SoulPrecision.create($('precisionFields'), schema); $('precisionStatus').textContent = ''; }).catch(error => { $('precisionStatus').textContent = error.message; });
    async function refresh() {
      const ticket = ++version, chosen = select.value === '__create__' ? previous : select.value;
      $('characterVoiceStatus').textContent = '正在读取已保留的声音…';
      try {
        const response = await fetch('/api/voices', {cache: 'no-store'}), data = await response.json();
        if (!response.ok || !Array.isArray(data.voices)) throw new Error(data.error || '声音列表读取失败');
        if (ticket !== version) return;
        const voices = data.voices.filter(voice => voice.state === 'kept' && voice.has_preview);
        select.replaceChildren(new Option('不绑定声音', ''));
        voices.forEach(voice => select.append(new Option(voice.name + ' · ' + voice.model, voice.id)));
        select.append(new Option('＋ 现在创建…', '__create__'));
        select.value = voices.some(voice => voice.id === chosen) ? chosen : ''; previous = select.value;
        $('characterVoiceStatus').textContent = voices.length ? '可选 ' + voices.length + ' 个已试听并保留的声音。绑定后默认自动朗读新回复，可在聊天右上角关闭；消息下方可手动朗读。' : '还没有已保留的声音。可选择“现在创建”，试听并保留后回来刷新；不绑定也能创建。';
        if (chosen && !select.value) $('characterVoiceStatus').textContent += ' 先前选择已不可用，请重新选择。';
      } catch (error) {
        if (ticket !== version) return;
        select.replaceChildren(new Option('不绑定声音', ''), new Option('＋ 现在创建…', '__create__')); previous = '';
        $('characterVoiceStatus').textContent = error.message + '；可刷新重试，或不绑定声音继续创建。';
      }
    }
    select.addEventListener('change', () => {
      if (select.value === '__create__') { select.value = previous; window.open('/static/html/voice-design.html?create=1', '_blank', 'noopener'); }
      else previous = select.value;
    });
    $('refreshCharacterVoices').addEventListener('click', refresh);
    window.addEventListener('focus', () => { if (!$('createRoleModal').hidden) refresh(); });
    return {refresh, reset() {version += 1; previous = ''; select.value = ''; if (editor) editor.set({}); $('preciseDesign').open = false;}, voiceId: () => select.value === '__create__' ? '' : select.value, precision: () => editor ? editor.read() : {}};
  }
}());
