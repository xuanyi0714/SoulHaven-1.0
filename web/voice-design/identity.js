(function () {
  'use strict';
  const prefix = document.getElementById('voicePrefix');
  if (!prefix) return;

  function validatePrefix() {
    const valid = /^[A-Za-z0-9]{1,10}$/.test(prefix.value);
    prefix.setCustomValidity(valid ? '' : '请输入 1–10 位英文字母或数字，不能包含中文、空格或符号。');
  }

  prefix.addEventListener('input', validatePrefix);
  prefix.form.addEventListener('reset', () => prefix.setCustomValidity(''));
}());
