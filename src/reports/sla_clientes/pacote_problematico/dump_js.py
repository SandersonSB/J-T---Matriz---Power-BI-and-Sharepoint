"""JS Selenium para dump da tela pacote problemático."""

DUMP_JS = r"""
var limpar = function(s) {
  return (s || '').replace(/\s+/g, ' ').trim();
};
var root = document.querySelector('.app-container')
  || document.querySelector('#app')
  || document.body;

var formItems = [];
var items = root.querySelectorAll('.el-form-item');
for (var i = 0; i < items.length; i++) {
  var it = items[i];
  var labEl = it.querySelector('.el-form-item__label');
  var lab = limpar(labEl ? labEl.innerText : '');
  var content = it.querySelector('.el-form-item__content') || it;
  var tags = [];
  var tagEls = content.querySelectorAll('.el-tag');
  for (var t = 0; t < tagEls.length; t++) tags.push(limpar(tagEls[t].innerText));

  var inputs = [];
  var inps = content.querySelectorAll('input, textarea');
  for (var k = 0; k < inps.length; k++) {
    var inp = inps[k];
    inputs.push({
      type: (inp.getAttribute('type') || inp.tagName || '').toLowerCase(),
      value: (inp.value || '').slice(0, 120),
      ph: limpar(inp.getAttribute('placeholder') || ''),
      role: limpar(inp.getAttribute('role') || ''),
      checked: !!inp.checked,
      disabled: !!inp.disabled,
      cls: (inp.className || '').toString().slice(0, 100)
    });
  }

  var radios = [];
  var radEls = content.querySelectorAll('label.el-radio, .el-radio');
  for (var r = 0; r < radEls.length; r++) {
    var rad = radEls[r];
    var rin = rad.querySelector('input');
    radios.push({
      text: limpar(rad.innerText).slice(0, 80),
      checked: rad.classList.contains('is-checked') || !!(rin && rin.checked),
      value: rin ? (rin.value || '') : ''
    });
  }

  var checks = [];
  var chkEls = content.querySelectorAll('label.el-checkbox, .el-checkbox');
  for (var c = 0; c < chkEls.length; c++) {
    var chk = chkEls[c];
    var cin = chk.querySelector('input');
    checks.push({
      text: limpar(chk.innerText).slice(0, 80),
      checked: chk.classList.contains('is-checked') || !!(cin && cin.checked),
      value: cin ? (cin.value || '') : ''
    });
  }

  var hasSelect = !!content.querySelector('.el-select, .el-select__tags');
  var hasDate = !!content.querySelector('.el-date-editor, .el-range-editor');
  var hasCascader = !!content.querySelector('.el-cascader');
  var kind = 'other';
  if (radios.length) kind = 'radio_group';
  else if (checks.length) kind = 'checkbox_group';
  else if (hasDate) kind = 'date';
  else if (hasCascader) kind = 'cascader';
  else if (hasSelect) kind = 'select';
  else if (inputs.length) {
    kind = 'text';
    for (var x = 0; x < inputs.length; x++) {
      if (inputs[x].type === 'textarea') { kind = 'textarea'; break; }
    }
  }

  var rect = it.getBoundingClientRect();
  var row = {
    i: i,
    label: lab,
    kind: kind,
    tags: tags,
    inputs: inputs,
    visible: rect.width > 2 && rect.height > 2,
    top: Math.round(rect.top),
    left: Math.round(rect.left)
  };
  if (radios.length) row.radios = radios;
  if (checks.length) row.checkboxes = checks;
  if (lab || kind !== 'other') formItems.push(row);
}

var botoes = [];
var btns = root.querySelectorAll('button, .el-button');
for (var bi = 0; bi < btns.length; bi++) {
  var b = btns[bi];
  var br = b.getBoundingClientRect();
  var btxt = limpar(b.innerText || b.getAttribute('title') || '').slice(0, 80);
  if (br.width > 2 && br.height > 2 && btxt) {
    botoes.push({
      i: bi,
      text: btxt,
      cls: (b.className || '').toString().slice(0, 120),
      disabled: !!b.disabled || b.classList.contains('is-disabled'),
      visible: true,
      top: Math.round(br.top),
      left: Math.round(br.left)
    });
  }
}

var abas = [];
var tabs = root.querySelectorAll('.el-tabs__item, [role=tab]');
for (var ti = 0; ti < tabs.length; ti++) {
  var tab = tabs[ti];
  var ttxt = limpar(tab.innerText).slice(0, 80);
  if (!ttxt) continue;
  abas.push({
    i: ti,
    text: ttxt,
    active: tab.classList.contains('is-active') || tab.getAttribute('aria-selected') === 'true',
    id: tab.id || tab.getAttribute('aria-controls') || ''
  });
}

var tableHeaders = [];
var seenH = {};
var ths = root.querySelectorAll('.el-table__header-wrapper th, .el-table__header th');
for (var hi = 0; hi < ths.length; hi++) {
  var ht = limpar(ths[hi].innerText);
  if (ht && !seenH[ht]) { seenH[ht] = 1; tableHeaders.push(ht); }
}

var titleEl = document.querySelector('.navbar-title, .main-title, .el-page-header__content, h1, h2');
var title = limpar((titleEl && titleEl.innerText) || document.title || '');
var form_labels = [];
for (var fi = 0; fi < formItems.length; fi++) {
  if (formItems[fi].label) form_labels.push(formItems[fi].label);
}

return {
  url: location.href,
  title: title,
  form_labels: form_labels,
  form_items: formItems,
  botoes: botoes,
  abas: abas,
  table_headers: tableHeaders,
  counts: {
    form_items: formItems.length,
    botoes: botoes.length,
    abas: abas.length,
    table_headers: tableHeaders.length
  }
};
"""
