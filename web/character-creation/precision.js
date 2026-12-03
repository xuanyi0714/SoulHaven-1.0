(function () {
  'use strict';
  let schemaPromise, sequence = 0;
  function loadSchema() {
    if (!schemaPromise) schemaPromise = fetch('/api/character-fields', {cache: 'no-store'}).then(async response => {
      const data = await response.json();
      if (!response.ok || !Array.isArray(data.precise_design)) throw new Error('精密设计字段未加载，请更新后端并刷新页面。');
      return data.precise_design;
    }).catch(error => { schemaPromise = null; throw error; });
    return schemaPromise;
  }
  function node(tag, className, text) {
    const el = document.createElement(tag); if (className) el.className = className;
    if (text !== undefined) el.textContent = text; return el;
  }
  function create(container, schema, initial = {}, {readOnly = false} = {}) {
    let readers = [];
    function fields(parent, definitions, value) {
      return definitions.filter(field => !readOnly || value[field.key]).map(field => {
        const existing = value[field.key];
        if (field.kind === 'object') {
          const group = node('details', 'precision-group'), summary = node('summary', '', field.label);
          const body = node('div', 'precision-group__body'); group.append(summary, body); parent.append(group);
          if (field.hint) body.append(node('p', 'precision-hint', field.hint));
          const children = fields(body, field.children, existing || {});
          return [field.key, () => collect(children)];
        }
        const wrapper = node('section', 'precision-field');
        const title = node('div', 'precision-field__title', field.label + (readOnly ? '' : ' · 可选')); wrapper.append(title);
        if (field.hint) wrapper.append(node('p', 'precision-hint', field.hint));
        parent.append(wrapper);
        if (field.kind === 'text') {
          const input = node('textarea', 'precision-input'); input.id = 'precision-' + (++sequence); input.rows = 2; input.maxLength = field.limit; input.placeholder = field.placeholder || '可留空'; input.value = existing || ''; input.readOnly = readOnly;
          const label = node('label', '', field.label); label.htmlFor = input.id; label.className = 'precision-sr-only'; wrapper.append(label, input);
          return [field.key, () => input.value.trim()];
        }
        const list = node('div', 'precision-list'), rows = [];
        const add = node('button', 'precision-add', '＋ 添加一项'); add.type = 'button';
        function append(value) {
          if (rows.length >= field.max_items) return;
          const row = node('div', 'precision-row'), body = node('div', 'precision-row__body'); row.append(body);
          let read;
          if (field.kind === 'rows') { const children = fields(body, field.children, value || {}); read = () => collect(children); }
          else {
            const input = node('textarea', 'precision-input'); input.rows = 2; input.maxLength = field.limit; input.value = value || ''; input.placeholder = '可留空'; input.readOnly = readOnly; input.setAttribute('aria-label', field.label + '条目'); body.append(input); read = () => input.value.trim();
          }
          const entry = {row, read}; rows.push(entry); list.append(row);
          if (!readOnly) {
            const remove = node('button', 'precision-remove', '移除'); remove.type = 'button'; remove.setAttribute('aria-label', '移除此项' + field.label);
            remove.addEventListener('click', () => { rows.splice(rows.indexOf(entry), 1); row.remove(); add.disabled = false; }); row.append(remove);
          }
          add.disabled = rows.length >= field.max_items;
        }
        wrapper.append(list); if (!readOnly) wrapper.append(add);
        (existing || []).forEach(append); add.addEventListener('click', () => append());
        return [field.key, () => rows.map(entry => entry.read()).filter(nonempty)];
      });
    }
    function nonempty(value) { return typeof value === 'string' ? Boolean(value) : Array.isArray(value) ? value.length > 0 : Object.keys(value).length > 0; }
    function collect(items) { return Object.fromEntries(items.map(([key, read]) => [key, read()]).filter(([, value]) => nonempty(value))); }
    function set(value = {}) { container.replaceChildren(); readers = fields(container, schema, value); }
    set(initial); return {read: () => collect(readers), set};
  }
  window.SoulPrecision = {loadSchema, create};
}());
