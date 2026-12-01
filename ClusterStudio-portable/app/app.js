'use strict';
const $ = id => document.getElementById(id);
const state = {cards: [], anomalies: [], si: [], anomalyReport: {exists: false}};
function element(tag, className = '', text = '') {
  const node = document.createElement(tag);
  node.className = className;
  node.textContent = text;
  return node;
}
function page(name) {
  const names = {overview: '\u6982\u89c8', csd: 'CSD / CCDC', literature: '\u6587\u732e\u4e0e\u5361\u7247', review: '\u5ba1\u6838\u4e0e\u53d1\u5e03', 'card-manager': '\u67e5\u770b / \u4fee\u6539 card', guide: '\u4f7f\u7528\u8bf4\u660e'};
  if (!names[name]) return;
  document.querySelectorAll('.page').forEach(node => node.classList.toggle('active', node.id === name));
  document.querySelectorAll('.nav-item').forEach(node => node.classList.toggle('active', node.dataset.page === name));
  $('crumb').textContent = names[name];
  if (name === 'guide') loadGuide();
  window.scrollTo(0, 0);
}
function closeDrawer() {
  $('drawer').classList.remove('open');
  $('drawer').setAttribute('aria-hidden', 'true');
  $('drawer-overlay').hidden = true;
}
function openDrawer(title, fields, raw) {
  $('drawer-title').textContent = title;
  const body = $('drawer-body'); body.replaceChildren();
  const dl = element('dl', 'detail-grid');
  for (const [label, value] of fields) {
    dl.append(element('dt', '', label), element('dd', '', value || '—'));
  }
  body.append(dl, element('h3', '', '原始数据'), element('pre', '', JSON.stringify(raw, null, 2)));
  $('drawer-overlay').hidden = false;
  $('drawer').classList.add('open');
  $('drawer').setAttribute('aria-hidden', 'false');
}
function makeRow(title, subtitle, tag, icon, warning, click) {
  const row = element('button', 'list-row'); row.type = 'button';
  const content = element('span', 'row-content');
  content.append(element('strong', '', title), element('small', '', subtitle));
  row.append(element('span', 'row-icon', icon), content,
    element('span', warning ? 'row-type warning' : 'row-type', tag), element('span', 'row-chevron', '›'));
  row.addEventListener('click', click);
  return row;
}
function renderManagedCards() {
  const query = $('manager-card-search').value.trim().toLowerCase();
  const kind = $('manager-card-filter').value;
  const matches = state.cards.filter(card => (kind === 'all' || card.kind === kind) &&
    [card.id.split('/').pop(), card.id, card.doi, card.title].some(value => String(value || '').toLowerCase().includes(query)));
  const list = $('manager-card-list'); list.replaceChildren();
  $('manager-card-total').textContent = `${matches.length} \u6761\u8bb0\u5f55`;
  if (!matches.length) { list.append(element('div', 'empty', '\u6ca1\u6709\u627e\u5230\u5339\u914d\u7684 card\uff1b\u8bf7\u6838\u5bf9\u6587\u4ef6\u540d\u6216\u5237\u65b0\u6570\u636e\u3002')); return; }
  for (const card of matches.slice(0, 300)) {
    const filename = card.id.split('/').pop();
    list.append(makeRow(filename, [card.title, card.doi, card.id].filter(Boolean).join(' \u00b7 '),
      card.kindLabel, '\u25a3', false, () => openCardEditor(card)));
  }
  if (matches.length > 300) list.append(element('div', 'empty', '\u4ec5\u5c55\u793a\u524d 300 \u6761\uff0c\u8bf7\u8f93\u5165\u66f4\u5177\u4f53\u7684\u6587\u4ef6\u540d\u3002'));
}
async function openCardEditor(card) {
  try {
    const res = await fetch('/api/card-edit/' + encodeURI(card.id), {cache: 'no-store'});
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const source = await res.json();
    $('drawer-title').textContent = card.title;
    const body = $('drawer-body'); body.replaceChildren();
    body.append(element('p', 'review-help', `\u539f\u59cb\u5361\u7247\uff1a ${card.id}. \u53ef\u76f4\u63a5\u7f16\u8f91 JSON\uff1b\u4fdd\u5b58\u524d\u5907\u4efd\u539f\u6587\u4ef6\u3002\u4fee\u6539\u540e\u8bf7\u91cd\u65b0\u76d8\u70b9\u5e76\u751f\u6210\u5f02\u5e38\u5217\u8868\u3002`));
    const editor = element('textarea', 'card-json-editor'); editor.value = source.content;
    editor.setAttribute('aria-label', '\u5361\u7247\u539f\u59cb JSON'); editor.spellcheck = false;
    const actions = element('div', 'download-actions');
    const save = element('button', 'primary', '\u4fdd\u5b58\u5361\u7247'); save.type = 'button';
    const status = element('span', 'card-edit-status'); status.setAttribute('role', 'status');
    save.addEventListener('click', async () => {
      try {
        const value = JSON.parse(editor.value);
        if (!value || Array.isArray(value) || typeof value !== 'object') throw new Error('\u5361\u7247\u5fc5\u987b\u662f JSON \u5bf9\u8c61');
        if (!confirm('\u786e\u8ba4\u4fee\u6539\u539f\u59cb card\uff1f\u5c06\u5148\u5907\u4efd\uff0c\u4e4b\u540e\u9700\u91cd\u65b0\u76d8\u70b9\u5e76\u751f\u6210\u5f02\u5e38\u5217\u8868\u3002')) return;
        save.disabled = true;
        const result = await apiPost('/api/card/save', {id: card.id, content: editor.value, token: source.token});
        source.token = result.token;
        status.textContent = result.saved ? '\u5df2\u4fdd\u5b58\uff1b\u539f\u5361\u7247\u5907\u4efd\uff1a' + result.backup : '\u6ca1\u6709\u5185\u5bb9\u53d8\u5316\u3002';
        await refresh();
      } catch (error) { status.textContent = '\u4fdd\u5b58\u5931\u8d25\uff1a' + error.message; }
      finally { save.disabled = false; }
    });
    actions.append(save, status); body.append(editor, actions);
    $('drawer-overlay').hidden = false; $('drawer').classList.add('open'); $('drawer').setAttribute('aria-hidden', 'false');
  } catch (error) { openDrawer('\u65e0\u6cd5\u8bfb\u53d6\u5361\u7247', [['\u9519\u8bef', error.message]], {}); }
}
const issueLabels = {
  missing_reagent_amounts:'缺少试剂用量', missing_named_reagents:'缺少试剂名称', missing_preparation_procedure:'缺少制备步骤',
  reagent_amounts:'试剂用量', named_reagents:'试剂名称', preparation_procedure:'制备步骤',
  missing_article_card:'缺少正文卡片', missing_pdf:'缺少 PDF 原文', missing_md:'缺少 Markdown 正文',
  card_number_without_cif:'卡片中的 CCDC 编号缺少对应 CIF', cif_without_card:'CIF 缺少对应卡片',
  cif_without_structure_card:'CIF 缺少结构卡片', structure_card_without_cif:'结构卡片缺少 CIF',
  reported_ccdc_without_local_cif:'有 CCDC 编号但缺少本地 CIF', reported_refcode_without_local_cif:'有 refcode 但缺少本地 CIF',
  article_missing_refcode:'\u6b63\u6587\u5361\u7247\u7f3a\u5c11 refcode',
  cif_card_without_doi_link:'CIF \u5361\u7247\u7f3a\u5c11 DOI \u5173\u8054', cif_card_without_compound_match:'CIF \u5361\u7247\u672a\u5339\u914d\u5230\u6587\u732e\u5316\u5408\u7269',
  linked:'\u5df2\u5173\u8054', complete:'\u5b8c\u6574',
  missing:'缺失', unmatched:'未匹配', no_match:'未找到匹配', ambiguous:'存在歧义',
  no_local_cif:'缺少本地 CIF', no_refcode:'缺少 refcode',
  keep:'保留', investigate:'继续核查', files_corrected:'已修正本地文件',
  confirmed_missing:'确认缺失', excluded:'排除', keep_as_is:'保持现状', other:'其他'
};
function chineseIssue(value) {
  return String(value || '').replace(/missing reagent amounts|missing named reagents|missing preparation procedure|reagent amounts|named reagents|preparation procedure|[a-z]+(?:_[a-z]+)+/gi, token => {
    const key = token.toLowerCase().replaceAll(' ', '_');
    return issueLabels[key] || token;
  });
}
function reviewed(row) { return Boolean((row.human_decision || '').trim() || (row.human_note || '').trim()); }
function reviewForm(row, kind) {
  const box = element('div', 'review-editor');
  const choices = kind === 'si'
    ? [['','未审核'],['keep','保留原样'],['no_si','无 SI'],['insufficient','SI 信息不足'],['other','其他']]
    : [['','未处理'],['investigate','继续核查'],['files_corrected','已修改本地文件'],['no_csd_entry','确认 CSD 无记录'],['excluded_article','多余文献（不符合要求或空卡片）'],['extra_cif','多余 CIF'],['accepted_shared_link','确认共享结构'],['other_exception','其他例外'],['keep_as_is','保持现状']];
  const select = element('select'); select.setAttribute('aria-label', '审核决定');
  choices.forEach(([value,label]) => select.add(new Option(label,value)));
  select.value = kind === 'si' ? (row.decision || '') : (row.human_decision || '');
  const note = element('textarea'); note.maxLength = 4000; note.rows = 2;
  note.placeholder = '输入核查依据或其他原因（最多 4000 字）'; note.value = kind === 'si' ? (row.note || '') : (row.human_note || '');
  const save = element('button', 'secondary', '保存意见'); save.type = 'button';
  const status = element('span', 'review-save-status'); status.setAttribute('role','status');
  save.addEventListener('click', async () => {
    if ((kind === 'si' && select.value === 'other' || kind !== 'si' && select.value === 'keep_as_is') && !note.value.trim()) { status.textContent = '此决定需要填写核查依据'; return; }
    save.disabled = true; status.textContent = '保存中…';
    try {
      const endpoint = kind === 'si' ? '/api/review/si-decision' : '/api/review/ledger-decision';
      const payload = kind === 'si' ? {doi:row.doi, decision:select.value, note:note.value} :
        {row:{review_id:row.review_id, identity:row.review_id}, decision:select.value, note:note.value};
      await apiPost(endpoint, payload);
      status.textContent = '已保存'; await refresh();
    } catch(error) { status.textContent = `保存失败：${error.message}`; }
    finally { save.disabled = false; }
  });
  if (kind === 'si') {
    let initial = [select.value, note.value];
    box.bulkDirty = () => select.value !== initial[0] || note.value !== initial[1];
    box.bulkValidate = () => select.value === 'other' && !note.value.trim() ? '“其他”需要填写核查依据' : '';
    box.bulkSave = async () => {
      await apiPost('/api/review/si-decision', {doi:row.doi, decision:select.value, note:note.value});
      initial = [select.value, note.value]; status.textContent = '已保存';
    };
  }
  if (kind === 'si') box.append(select, note, status);
  else box.append(select, note, save, status);
  return box;
}
function excludeDoiButton(row) {
  const box = element('div', 'review-item-actions');
  const button = element('button', 'primary', '\u9884\u89c8\u5e76\u6392\u9664\u8be5 DOI'); button.type = 'button';
  const status = element('span', 'review-save-status'); status.setAttribute('role', 'status');
  button.addEventListener('click', async () => {
    button.disabled = true;
    try {
      const payload = {doi:row.doi};
      const plan = await apiPost('/api/review/exclude-preview', payload);
      if (!window.confirm('\u5c06 DOI ' + plan.doi + ' \u52a0\u5165 excluded_dois.csv\u3002\n\n\u4ee5\u4e0b\u73b0\u6709\u6587\u4ef6\u4e0d\u4f1a\u88ab\u5220\u9664\uff1a\n' + (plan.files_kept.join('\n') || '\u65e0') + '\n\n' + plan.message + '\n\n\u786e\u8ba4\u6392\u9664\uff1f')) return;
      const result = await apiPost('/api/review/exclude-run', {...payload, token:plan.token});
      status.textContent = '\u5df2\u6392\u9664\uff1a' + result.doi + '\uff1b\u8bf7\u91cd\u65b0\u76d8\u70b9\u5e76\u751f\u6210\u5f02\u5e38\u5217\u8868';
      button.remove();
    } catch (error) { status.textContent = '\u6392\u9664\u5931\u8d25\uff1a' + error.message; }
    finally { button.disabled = false; }
  });
  box.append(button, status); return box;
}
function cleanupButton(kind, row) {
  const button = element('button', 'primary', '\u9884\u89c8\u5e76\u9694\u79bb\u591a\u4f59\u6587\u4ef6');
  button.type = 'button';
  const status = element('span', 'review-save-status'); status.setAttribute('role', 'status');
  button.addEventListener('click', async () => {
    button.disabled = true;
    try {
      const payload = {kind, id: kind === 'anomaly' ? row.review_id : row.inventory_id};
      const plan = await apiPost('/api/review/cleanup-preview', payload);
      const approved = window.confirm('\u4ee5\u4e0b\u6587\u4ef6\u5c06\u79fb\u5230\u9694\u79bb\u76ee\u5f55\uff08\u4e0d\u662f\u6c38\u4e45\u5220\u9664\uff09\uff1a\n\n' + plan.files.join('\n') + '\n\n' + plan.message + '\n\n\u786e\u8ba4\u9694\u79bb\uff1f');
      if (!approved) return;
      const result = await apiPost('/api/review/cleanup-run', {...payload, token:plan.token});
      status.textContent = '\u5df2\u9694\u79bb\u5230\uff1a' + result.folder + '\uff1b\u8bf7\u91cd\u65b0\u76d8\u70b9\u3001\u751f\u6210\u5f02\u5e38\u5217\u8868';
      button.remove();
    } catch (error) { status.textContent = '\u9694\u79bb\u5931\u8d25\uff1a' + error.message; }
    finally { button.disabled = false; }
  });
  const box = element('div', 'review-item-actions'); box.append(button, status); return box;
}
function reviewCsdButton(row) {
  const button = element('button', 'secondary', '前往 CSD 查询 / 导入 / 回填'); button.type = 'button';
  button.addEventListener('click', async () => {
    page('csd'); $('query-workspace').scrollIntoView({behavior:'smooth'});
    await loadQueryQueue();
    try {
      const rows = await missingQueue();
      const match = rows.find(item => item.id === row.review_id && (item.doi || '') === (row.doi || ''));
      if (!match) { queryMessage('当前异常不在 CSD 待查队列中，请刷新审核报告；也可手动输入 CCDC 编号或 refcode。',true); return; }
      $('query-form').elements.kind.value = match.kind; $('query-form').elements.token.value = match.token; queryContextId = match.id;
      queryMessage('已关联 ' + match.token + '（' + (match.doi || '无 DOI') + '），点击“查询结构”核对候选。');
    } catch (error) { queryMessage('读取待查队列失败：' + error.message,true); }
  });
  return button;
}
const anomalyActions = {
  reported_ccdc_without_local_cif:'核对文献或 SI 的 CCDC 编号及本地 CIF；去 CSD 查候选、选定并导出。如 CSD 无对应条目，记录确切的人工审核例外。',
  reported_refcode_without_local_cif:'核对文献或 SI 的 refcode 和本地 CIF；去 CSD 查询并导出，若源信息有误则更正，或记录人工审核例外。',
  cif_card_without_doi_link:'核对 CIF card 与文献 DOI 的文件级关联，修正后同步 DOI 映射。',
  cif_doi_without_article_card:'确认文献是否应纳入及是否需要正文合成卡片；否则清理多余的 CIF card。',
  cif_card_doi_disagrees_with_link:'比较 CIF 沉积 DOI、正文文献 DOI 与文件映射，修正源映射。',
  cif_card_without_compound_match:'核对 CCDC/refcode 与文献化合物名称，修正卡片或记录明确的例外。',
  multiple_cif_cards_for_identifier:'核对 refcode 与结构变体，必要时人工确认化合物到 CIF 的覆盖关系。',
  multiple_compounds_for_cif_card:'核对是否共享结构或标识符混淆，并记录人工覆盖关系。'
};
function anomalyAction(row) {
  return anomalyActions[row.reason] || row.suggested_action || '修复源卡片、DOI 映射或人工关联后，重新生成总账异常报告。';
}
function updateReviewReasons() {
  const select = $('review-reason'), previous = select.value;
  const reasons = new Map();
  for (const row of state.anomalies) reasons.set(row.reason || '', (reasons.get(row.reason || '') || 0) + 1);
  select.replaceChildren(new Option('全部异常原因', 'all'));
  for (const [reason, count] of [...reasons].sort((a,b) => chineseIssue(a[0]).localeCompare(chineseIssue(b[0]), 'zh')))
    select.add(new Option((chineseIssue(reason) || '未注明原因') + '（' + count + '）', reason || '__empty__'));
  select.value = [...select.options].some(option => option.value === previous) ? previous : 'all';
}
function renderReviews() {
  const report = state.anomalyReport || {};
  const query = $('review-search').value.trim().toLowerCase(), filter = $('review-filter').value, reason = $('review-reason').value;
  const matches = state.anomalies.filter(row => (reason === 'all' || (reason === '__empty__' ? !row.reason : row.reason === reason)) && (filter === 'all' || (filter === 'reviewed') === reviewed(row)) &&
    [row.doi,row.reason,chineseIssue(row.reason),row.details,chineseIssue(row.details),row.compound_label].some(v => String(v || '').toLowerCase().includes(query)));
  $('review-total').textContent = report.exists ? String(state.anomalies.length) + ' \u6761\u5f02\u5e38' : '\u5c1a\u672a\u751f\u6210';
  const status = $('review-report-status');
  const outdated = report.exists && report.inventoryUpdatedAt && report.updatedAt < report.inventoryUpdatedAt;
  status.textContent = !report.exists ? '\u5c1a\u65e0\u5f02\u5e38\u62a5\u544a\uff1b\u8bf7\u5148\u751f\u6210\u5f02\u5e38\u5217\u8868\u3002' :
    (outdated ? '\u26a0 \u62a5\u544a\u65e9\u4e8e\u6700\u8fd1\u7684\u672c\u5730\u76d8\u70b9\uff0c\u8bf7\u91cd\u65b0\u751f\u6210\u5f02\u5e38\u5217\u8868\u3002 ' : '') +
    '\u62a5\u544a\u66f4\u65b0\uff1a' + new Date(report.updatedAt * 1000).toLocaleString() + ' \u00b7 ' + report.path;
  const list = $('review-list'); list.replaceChildren();
  if (!matches.length) {
    const message = !report.exists ? '\u6682\u65e0\u5f02\u5e38\u62a5\u544a\uff0c\u8bf7\u70b9\u51fb\u201c\u751f\u6210\u5f02\u5e38\u5217\u8868\u201d\u3002' :
      !state.anomalies.length ? '\u5f53\u524d\u62a5\u544a\u4e3a 0 \u6761\u5f02\u5e38\uff1b\u82e5\u521a\u5b8c\u6210\u76d8\u70b9\uff0c\u8bf7\u91cd\u65b0\u751f\u6210\u5f02\u5e38\u5217\u8868\u3002' :
      '\u5f53\u524d\u641c\u7d22\u6216\u72b6\u6001\u7b5b\u9009\u65e0\u5339\u914d\uff1b\u8bf7\u6e05\u7a7a\u6761\u4ef6\u3002';
    list.append(element('div','empty',message)); return;
  }
  for (const row of matches.slice(0,300)) {
    const item = element('div','review-item');
    item.append(makeRow(row.doi || row.compound_key || '\u672a\u6807\u6ce8 DOI', [chineseIssue(row.reason),row.compound_label,chineseIssue(row.details)].filter(Boolean).join(' \u00b7 '),
      reviewed(row) ? '\u5df2\u6709\u610f\u89c1' : '\u5f85\u5ba1\u6838','\u25c6',!reviewed(row), () => { const card = state.cards.find(item => item.id === row.cif_card); if (card) return openCardEditor(card); openDrawer(row.doi || '\u5f02\u5e38\u8be6\u60c5',
        [['\u539f\u56e0',chineseIssue(row.reason)],['DOI',row.doi],['\u5316\u5408\u7269',row.compound_label || row.compound_key],['CCDC \u7f16\u53f7',row.ccdc_number],['refcode',row.refcode],['\u8be6\u60c5',row.details],['\u5efa\u8bae',anomalyAction(row)]],row); }));
    const actions = element('div','review-item-actions');
    actions.append(element('p','review-help','处理建议：' + anomalyAction(row)));
    if (['reported_ccdc_without_local_cif','reported_refcode_without_local_cif'].includes(row.reason)) actions.append(reviewCsdButton(row));
    const linkedCards = state.cards.filter(card =>
      (row.cif_card && row.cif_card === card.id) ||
      (row.doi && card.doi && card.doi.toLowerCase() === row.doi.toLowerCase()) ||
      (row.refcode && card.kind === 'cif_card' && card.title.toUpperCase() === row.refcode.toUpperCase()));
    for (const card of linkedCards.slice(0, 12)) {
      const view = element('button', 'secondary', '\u67e5\u770b/\u7f16\u8f91\u539f\u59cb card\uff1a' + card.id);
      view.type = 'button'; view.addEventListener('click', () => openCardEditor(card)); actions.append(view);
    }
    if (row.reason === 'cif_card_without_compound_match') actions.append(compoundMatchControl(row));
    if (row.human_decision === 'extra_cif' && ['cif_card_without_compound_match','cif_doi_without_article_card'].includes(row.reason)) actions.append(cleanupButton('anomaly', row));
    actions.append(reviewForm(row,'ledger')); item.append(actions); list.append(item);
  }
  if (matches.length > 300) list.append(element('div','empty','\u4ec5\u5c55\u793a\u524d 300 \u6761\uff0c\u8bf7\u7f29\u5c0f\u641c\u7d22\u8303\u56f4'));
}
function compoundMatchControl(row) {
  const box = element('div', 'compound-match-control');
  const button = element('button', 'secondary', '选择正文 card 化合物匹配');
  button.type = 'button';
  const panel = element('div', 'compound-match-panel'); panel.hidden = true;
  button.addEventListener('click', async () => {
    if (!panel.hidden) { panel.hidden = true; return; }
    button.disabled = true; panel.hidden = false;
    panel.replaceChildren(element('p', 'review-help', '正在读取同 DOI 未匹配化合物…'));
    try {
      const response = await fetch('/api/review/compound-options?' + new URLSearchParams({review_id: row.review_id}), {cache:'no-store'});
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || '读取失败');
      panel.replaceChildren();
      const cif = data.cif;
      panel.append(element('p', 'review-help', `CIF card：${data.cif_card} · CCDC ${cif.ccdc_number || '未记录'} · refcode ${cif.refcode || '未记录'} · formula_moiety ${cif.formula_moiety || '未记录'}`));
      panel.append(element('p', 'review-help', '以下仅按化学式中的金属元素及数量排序；不会自动确认。晶胞化学式、溶剂和化学式书写差异可能影响推荐，请人工核对。'));
      if (!data.compounds.length) { panel.append(element('p', 'empty', '该 DOI 的正文 card 中没有可选的未匹配化合物。')); return; }
      const select = element('select'); select.setAttribute('aria-label', '选择正文 card 化合物');
      select.add(new Option('请选择化合物（推荐仅供参考）', ''));
      for (const candidate of data.compounds) {
        const label = `${candidate.rank === 2 ? '★ 推荐' : candidate.rank === 1 ? '△ 可能' : '— 待核对'} · ${candidate.compound_label || candidate.compound_key} · ${candidate.compound_name || '无名称'} · ${candidate.formula || '无化学式'} · ${candidate.hint}`;
        select.add(new Option(label, candidate.compound_key));
      }
      panel.append(select);
      const detail = element('p', 'review-help'); panel.append(detail);
      select.addEventListener('change', () => {
        const candidate = data.compounds.find(c => c.compound_key === select.value);
        detail.textContent = candidate ? `compound_name：${candidate.compound_name || '未记录'}；formula：${candidate.formula || '未记录'}；${candidate.hint}` : '';
      });
      const confirmMatch = element('button', 'primary', '确认并保存人工匹配'); confirmMatch.type = 'button';
      const status = element('span', 'review-save-status'); status.setAttribute('role','status');
      confirmMatch.addEventListener('click', async () => {
        if (!select.value) { status.textContent = '请先选择化合物'; return; }
        if (!confirm('请确认已核对正文与 CIF 的金属元素、数量及结构标识。保存人工匹配后仍需重新生成异常列表。')) return;
        confirmMatch.disabled = true;
        try {
          const result = await apiPost('/api/review/compound-choose', {review_id:row.review_id, compound_key:select.value, confirmed:true});
          status.textContent = result.message || '已保存，请重新生成异常列表';
        } catch (error) { status.textContent = '保存失败：' + error.message; }
        finally { confirmMatch.disabled = false; }
      });
      panel.append(confirmMatch, status);
    } catch (error) { panel.replaceChildren(element('p', 'empty', '读取候选失败：' + error.message)); }
    finally { button.disabled = false; }
  });
  box.append(button, panel); return box;
}
function renderSi() {
  const query = $('si-search').value.trim().toLowerCase(), filter = $('si-filter').value;
  const matches = state.si.filter(row => (filter === 'all' || (filter === 'reviewed') === Boolean(row.decision)) &&
    [row.doi,row.reason,chineseIssue(row.reason),row.decision,row.note].some(v => String(v || '').toLowerCase().includes(query)));
  const list = $('si-list'); list.replaceChildren(); $('si-total').textContent = `${matches.length} 条记录`;
  if (!matches.length) { list.append(element('div','empty','当前没有匹配的 SI 缺项')); return; }
  for (const row of matches.slice(0,300)) {
    const item = element('div','review-item');
    item.append(makeRow(row.doi || '未标注 DOI',chineseIssue(row.reason) || '未填写缺项原因',row.decision ? '已有决定' : '待审核','≋',!row.decision,
      () => openDrawer(row.doi || 'SI 缺项详情', [['DOI',row.doi],['缺项原因',chineseIssue(row.reason)],['文献 card',row.card_path],['SI 文件',row.si_paths],['人工决定',row.decision],['人工说明',row.note]],row)));
    item.append(reviewForm(row,'si')); list.append(item);
  }
  if (matches.length > 300) list.append(element('div','empty','仅展示前 300 条，请缩小搜索范围'));
}

let inventoryRequest = 0;
function inventoryCardButtons(kind, row) {
  const actions = element('div', 'review-item-actions inventory-sources');
  const fields = kind === 'linked'
    ? [['article_card', '\u6b63\u6587 card'], ['cif_card', 'CIF card']]
    : ['article_card', 'document_card', 'cif_card'].includes(row.file_type)
      ? [['path', row.file_type === 'cif_card' ? 'CIF card' : '\u6b63\u6587 card']]
      : [];
  for (const [field, label] of fields) {
    const paths = String(row[field] || '').split('|').filter(Boolean);
    paths.forEach((path, index) => {
      if (!/\.json$/i.test(path)) return;
      const edit = element('button', 'secondary', '\u4fee\u6539' + label + '\uff1a' + path.split(/[\\/]/).pop());
      edit.type = 'button';
      edit.addEventListener('click', async () => {
        try {
          const response = await fetch('/api/review/card-target?' + new URLSearchParams({kind, id: row.inventory_id, field, index: String(index)}), {cache: 'no-store'});
          const target = await response.json();
          if (!response.ok) throw new Error(target.error || '\u6b64\u76d8\u70b9\u8bb0\u5f55\u6ca1\u6709\u53ef\u7f16\u8f91\u7684 card');
          await openCardEditor({id: target.id, title: target.title});
        } catch (error) { alert('\u65e0\u6cd5\u4fee\u6539 card\uff1a' + error.message); }
      });
      actions.append(edit);
    });
  }
  return actions;
}

async function refreshInventory() {
  const request = ++inventoryRequest;
  const kind = $('inventory-filter').value;
  const query = $('inventory-search').value.trim();
  const list = $('inventory-list');
  try {
    const response = await fetch('/api/review/inventory?' + new URLSearchParams({kind, q: query, hide_linked: $('inventory-hide-linked').checked ? '1' : '0'}), {cache: 'no-store'});
    if (!response.ok) throw new Error('HTTP ' + response.status);
    const data = await response.json();
    if (request !== inventoryRequest) return;
    list.replaceChildren();
    $('inventory-total').textContent = data.exists ? `${data.matched} / ${data.total} 条记录` : '尚无盘点文件';
    if (!data.exists) {
      list.append(element('div', 'empty', '请先运行本地文件盘点；未关联文件也可在这里切换查看。'));
      return;
    }
    if (!data.rows.length) {
      list.append(element('div', 'empty', '当前没有匹配的盘点记录'));
      return;
    }
         for (const row of data.rows) {
       const linked = kind === 'linked';
       const title = linked ? (row.doi || '未标注 DOI') : (row.path || row.identifier || '未关联文件');
       const subtitle = linked ? [chineseIssue(row.status), chineseIssue(row.notes), row.pdf && 'PDF', row.md && 'MD', row.article_card && '正文 card', row.cif && 'CIF'].filter(Boolean).join(' · ') : [row.file_type, row.identifier, chineseIssue(row.reason)].filter(Boolean).join(' · ');
       const fields = Object.entries(row).map(([key, value]) => [key, ['status','reason','notes','human_decision'].includes(key) ? chineseIssue(value) : value]);
       const item = element('div', 'review-item');
       item.append(makeRow(title, subtitle, linked ? (chineseIssue(row.status) || '已关联') : (row.file_type || '未关联'), '◆', linked ? Boolean(row.status && row.status !== 'linked' && !row.human_decision && !row.human_note) : !row.human_decision && !row.human_note, () => openDrawer(title, fields, row)));
       item.append(inventoryCardButtons(kind, row));
       const editor = element('div', 'review-editor inventory-editor');
       const decision = element('select'); decision.setAttribute('aria-label', '盘点人工意见');
       [['','未处理'],['investigate','继续核查'],['files_corrected','已修正本地文件'],['confirmed_missing','确认缺失'],['excluded','排除该记录'],['excluded_article','多余文献（不符合要求或空卡片）'],['extra_cif','多余 CIF'],['keep_as_is','保持现状'],['other','其他']].forEach(([value,label]) => decision.add(new Option(label,value)));
       decision.value = row.human_decision || '';
       const note = element('textarea'); note.rows = 2; note.maxLength = 4000; note.placeholder = '填写盘点核查依据或人工说明（最多 4000 字）'; note.value = row.human_note || '';
       const save = element('button', 'secondary', '保存意见'); save.type = 'button';
       const status = element('span', 'review-save-status'); status.setAttribute('role','status');
       save.addEventListener('click', async () => {
         if (['keep_as_is','other'].includes(decision.value) && !note.value.trim()) { status.textContent = '此意见需要填写核查依据'; return; }
         save.disabled = true; status.textContent = '保存中…';
         try {
           await apiPost('/api/review/inventory-decision', {kind, inventory_id:row.inventory_id, decision:decision.value, note:note.value});
           status.textContent = '已保存'; await refreshInventory();
         } catch (error) { status.textContent = '保存失败：' + error.message; }
         finally { save.disabled = false; }
       });
       let initial = [decision.value, note.value];
       editor.bulkDirty = () => decision.value !== initial[0] || note.value !== initial[1];
       editor.bulkValidate = () => ['keep_as_is','other'].includes(decision.value) && !note.value.trim() ? '保持现状/其他需要填写核查依据' : '';
       editor.bulkSave = async () => {
         await apiPost('/api/review/inventory-decision', {kind, inventory_id:row.inventory_id, decision:decision.value, note:note.value});
         initial = [decision.value, note.value]; status.textContent = '已保存';
       };
       editor.append(decision, note, status); item.append(editor);
       if (linked && row.human_decision === 'excluded_article' && row.doi) item.append(excludeDoiButton(row));
       if (!linked && ((row.human_decision === 'extra_cif' && ['cif','cif_card'].includes(row.file_type)) ||
           (row.human_decision === 'excluded_article' && ['pdf','md','article_card'].includes(row.file_type)))) item.append(cleanupButton('inventory', row));
       list.append(item);
     }
    if (data.matched > data.rows.length) list.append(element('div', 'empty', '仅显示前 300 条；可搜索缩小范围。'));
  } catch (error) {
    if (request === inventoryRequest) { list.replaceChildren(element('div', 'empty', '读取盘点失败：' + error.message)); $('inventory-total').textContent = '读取失败'; }
  }
}

async function refresh() {
  $('refresh').disabled = true;
  try {
    const response = await fetch('/api/snapshot', { cache: 'no-store' });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    state.cards = data.cards; state.anomalies = data.anomalies; state.si = data.si; state.anomalyReport = data.anomalyReport || {exists: false};
    for (const [key, id] of [['documents','stat-docs'],['cifs','stat-cifs'],['reviews','stat-reviews'],['anomalies','stat-anomalies'],['anomalies','review-count'],['si','si-count']]) {
      $(id).textContent = data.counts[key];
    }
    $('workspace').textContent = `工作区  ${data.workspace}`;
    renderManagedCards(); updateReviewReasons(); renderReviews(); renderSi();
    await refreshInventory();
  } catch (error) {
    $('workspace').textContent = `读取工作区失败：${error.message}`;
  } finally { $('refresh').disabled = false; }
}
let selectedGcd = null;
const drop = $('gcd-drop');
function chooseGcd(file) {
  if (!file) return;
  if (!file.name.toLowerCase().endsWith('.gcd') || file.size > 1_000_000 || file.size === 0) {
    selectedGcd = null;
    $('gcd-filename').textContent = '拖入 .gcd 文件，或点击选择';
    $('filter-results').hidden = true;
    filterMessage('请选择非空的 .gcd 文件，且不超过 1 MB。', true); return;
  }
  selectedGcd = file;
  $('gcd-filename').textContent = `${file.name} · ${(file.size / 1024).toFixed(1)} KB`;
  $('filter-message').hidden = true;
  $('filter-results').hidden = true;
}
function filterMessage(text, error = false) {
  const node = $('filter-message'); node.textContent = text;
  node.classList.toggle('error', error); node.hidden = false;
}
drop.addEventListener('click', () => $('gcd-file').click());
drop.addEventListener('keydown', event => {
  if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); $('gcd-file').click(); }
});
$('gcd-file').addEventListener('change', event => chooseGcd(event.target.files[0]));
for (const type of ['dragenter', 'dragover']) drop.addEventListener(type, event => {
  event.preventDefault(); drop.classList.add('dragging');
});
for (const type of ['dragleave', 'drop']) drop.addEventListener(type, event => {
  event.preventDefault(); drop.classList.remove('dragging');
});
drop.addEventListener('drop', event => chooseGcd(event.dataTransfer.files[0]));
$('open-filter').addEventListener('click', () => $('filter-workspace').scrollIntoView({ behavior: 'smooth', block: 'start' }));
$('filter-form').addEventListener('submit', async event => {
  event.preventDefault();
  if (!selectedGcd) { filterMessage('请先选择或拖入 .gcd 文件。', true); return; }
  const form = event.currentTarget;
  const options = Object.fromEntries(['must_contain', 'forbid', 'element', 'metals'].map(key => [key, form.elements[key].value.trim()]));
  for (const key of ['ignore_solvents', 'exclude_formula_n', 'exclude_missing_doi']) options[key] = form.elements[key].checked;
  const button = $('filter-run'); button.disabled = true;
  $('filter-results').hidden = true;
  filterMessage('正在查询 CSD 数据库并筛选，请稍候…');
  try {
    const content = await selectedGcd.text();
    const response = await fetch('/api/filter-gcd', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ filename: selectedGcd.name, content, options }),
    });
    const contentType = response.headers.get('content-type') || '';
    if (!contentType.includes('application/json')) {
      throw new Error(`当前页面 ${window.location.origin} 的 /api/filter-gcd 返回 HTTP ${response.status}（非 JSON）。${response.status === 405 ? "这个页面所在的服务不支持筛选接口；请关闭旧页面，直接打开由 app/server.py 启动时打印的地址。" : "请确认页面由 app/server.py 提供，并检查服务终端的日志。"}`);
    }
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || `HTTP ${response.status}`);
    for (const [key, id] of [['input_count','filter-input-count'],['output_count','filter-output-count'],
      ['unique_dois','filter-doi-count'],['run_id','filter-run-id'],['source','filter-source'],
      ['output','filter-output'],['report','filter-report']]) $(id).textContent = result[key];
    $('filter-results').hidden = false;
    $('merge-run-id').value = result.run_id;
    $('merge-file-path').textContent = result.output;
    filterMessage('筛选完成，结果已保存。');
  } catch (error) { filterMessage(`筛选未完成：${error.message}`, true); }
  finally { button.disabled = false; }
});
let mergePreview = null;
function mergeMessage(text, error = false) {
  const node = $('merge-message'); node.textContent = text;
  node.classList.toggle('error', error); node.hidden = false;
}
function resetMerge() {
  mergePreview = null;
  $('merge-details').hidden = true;
  $('merge-confirm').checked = false;
  $('merge-run').disabled = true;
  $('merge-message').hidden = true;
}
$('merge-preview').addEventListener('click', async () => {
  const button = $('merge-preview'); button.disabled = true;
  resetMerge(); mergeMessage('正在核对 metadata、累计表与人工排除清单…');
  try {
    const result = await apiPost('/api/filter-gcd/merge-preview', { run_id: $('merge-run-id').value.trim() });
    mergePreview = result;
    $('merge-existing').textContent = result.existing_count;
    $('merge-additions').textContent = result.addition_count;
    $('merge-skipped').textContent = result.skipped_count;
    $('merge-scope').textContent = `${result.scope_count} / ${result.doi_count}`;
    $('merge-excluded-file').textContent = result.excluded_file;
    const rows = $('merge-rows'); rows.replaceChildren();
    for (const record of result.additions) {
      const tr = document.createElement('tr');
      for (const field of ['refcode', 'doi', 'formula', 'ccdc_number']) {
        const td = document.createElement('td'); td.textContent = record[field] || '—'; tr.append(td);
      }
      rows.append(tr);
    }
    $('merge-skipped-rows').textContent = result.skipped.length
      ? result.skipped.map(row => `${row.refcode} · ${row.doi}`).join('\n') : '无';
    $('merge-details').hidden = false;
    mergeMessage('预览完成。请核对所有拟新增行及排除情况，再勾选确认。');
  } catch (error) { mergeMessage(`预览失败：${error.message}`, true); }
  finally { button.disabled = false; }
});
$('merge-browse').addEventListener('click', async event => {
  const button = event.currentTarget; button.disabled = true; resetMerge();
  mergeMessage('正在打开本机文件选择窗口…');
  try {
    const result = await apiPost('/api/batch-file/browse', { purpose: 'merge' });
    if (result.run_id) {
      $('merge-run-id').value = result.run_id;
      $('merge-file-path').textContent = result.path;
      mergeMessage('已选择筛选批次；请预览后核对。');
    } else mergeMessage('已取消选择；原批次保持不变。');
  } catch (error) { mergeMessage(`选择失败：${error.message}`, true); }
  finally { button.disabled = false; }
});
$('merge-confirm').addEventListener('change', () => {
  $('merge-run').disabled = !mergePreview || !$('merge-confirm').checked;
});
$('merge-run').addEventListener('click', async () => {
  if (!mergePreview || !$('merge-confirm').checked) return;
  const button = $('merge-run'); button.disabled = true;
  mergeMessage('正在备份并合并累计总表…');
  try {
    const result = await apiPost('/api/filter-gcd/merge',
      { run_id: mergePreview.run_id, token: mergePreview.token });
    mergeMessage(`合并完成：新增 ${result.added_count} 行；本批下游范围 ${result.scope_count} 行。总表：${result.catalog}`);
    mergePreview = null;
    $('merge-confirm').checked = false;
  } catch (error) {
    resetMerge();
    mergeMessage(`合并未完成：${error.message}；请重新预览后核对。`, true);
  }
});
document.querySelectorAll('[data-page]').forEach(node => node.addEventListener('click', () => page(node.dataset.page)));
document.querySelectorAll('[data-jump]').forEach(node => node.addEventListener('click', () => page(node.dataset.jump)));
$('manager-card-search').addEventListener('input', renderManagedCards);
$('manager-card-filter').addEventListener('change', renderManagedCards);
for (const [id,route,label] of [['review-inventory','/api/review/inventory','\u672c\u5730\u6587\u4ef6\u76d8\u70b9'],['review-generate','/api/review/anomalies','\u751f\u6210\u5f02\u5e38\u5217\u8868'],['review-si-refresh','/api/review/si-refresh','\u5237\u65b0 SI \u7f3a\u9879']]) {
  $(id).addEventListener('click', async event => {
    const button = event.currentTarget; button.disabled = true;
    $('review-action-message').textContent = label + '\u8fd0\u884c\u4e2d\u2026';
    try {
      const result = await apiPost(route, {});
      await refresh();
      $('review-action-message').textContent = label + '\u5b8c\u6210\uff1a' +
        (result.count == null ? '' : result.count + ' \u6761\u8bb0\u5f55\u3002') +
        (result.output || '') + ' ' + (result.log || '');
    } catch (error) { $('review-action-message').textContent = label + '\u5931\u8d25\uff1a' + error.message; }
    finally { button.disabled = false; }
  });
}
async function saveEditedOpinions(listId, buttonId, statusId, label, reload) {
  const button = $(buttonId), status = $(statusId);
  const editors = [...$(listId).querySelectorAll('.review-editor')].filter(editor => editor.bulkDirty?.());
  if (!editors.length) { status.textContent = '当前列表没有尚未保存的修改'; return; }
  const invalid = editors.find(editor => editor.bulkValidate?.());
  if (invalid) { status.textContent = invalid.bulkValidate(); invalid.scrollIntoView({block:'center'}); return; }
  if (!confirm(`将保存当前列表中 ${editors.length} 条已编辑的${label}。确定继续吗？`)) return;
  button.disabled = true;
  let saved = 0;
  for (const editor of editors) {
    status.textContent = `正在保存 ${saved + 1}/${editors.length}…`;
    try { await editor.bulkSave(); saved++; }
    catch (error) {
      status.textContent = `已保存 ${saved}/${editors.length} 条；第 ${saved + 1} 条失败：${error.message}。请检查并重试未保存项。`;
      button.disabled = false; return;
    }
  }
  status.textContent = `已保存 ${saved} 条意见`;
  try { await reload(); } catch (error) { status.textContent += `；刷新失败：${error.message}`; }
  finally { button.disabled = false; }
}
$('si-save-all').addEventListener('click', () => saveEditedOpinions('si-list','si-save-all','si-save-all-status','SI 审核意见',refresh));
$('inventory-save-all').addEventListener('click', () => saveEditedOpinions('inventory-list','inventory-save-all','inventory-save-all-status','盘点意见',refreshInventory));let inventorySearchTimer;
$('inventory-search').addEventListener('input', () => { clearTimeout(inventorySearchTimer); inventorySearchTimer = setTimeout(refreshInventory, 250); });
$('inventory-filter').addEventListener('change', refreshInventory);
$('inventory-hide-linked').addEventListener('change', refreshInventory);
$('inventory-refresh').addEventListener('click', async event => {
  if ([...$('inventory-list').querySelectorAll('.review-editor')].some(editor => editor.bulkDirty?.()) &&
      !confirm('当前盘点列表有未保存的意见，刷新会丢弃这些编辑。仍要刷新吗？')) return;
  const button = event.currentTarget; button.disabled = true;
  try { await refreshInventory(); } finally { button.disabled = false; }
});
$('review-refresh').addEventListener('click', async () => {
  await refresh(); $('review-action-message').textContent = '已重新读取现有异常和 SI 列表；未重新生成文件。';
});

$('review-publish').addEventListener('click', async event => {
  const button = event.currentTarget, message = $('review-action-message');
  button.disabled = true;
  message.textContent = '\u6b63\u5728\u6821\u9a8c\u5e76\u53d1\u5e03\u603b\u8d26\u2026';
  try {
    let result = await apiPost('/api/review/publish', {force: false});
    if (result.blocked) {
      if (result.stale) { message.textContent = result.message; return; }
      const count = result.anomalies == null ? '?' : result.anomalies;
      message.textContent = result.message;
      if (!window.confirm('\u5f53\u524d\u8fd8\u6709 ' + count + ' \u6761\u603b\u8d26\u5f02\u5e38\uff0c\u8bf7\u5148\u5ba1\u6838\u3002\n\u786e\u5b9a\u4ecd\u8981\u5f3a\u5236\u53d1\u5e03\u5417\uff1f')) return;
      result = await apiPost('/api/review/publish', {force: true});
    }
    message.textContent = (result.forced ? '\u5df2\u5f3a\u5236\u53d1\u5e03\u603b\u8d26\u3002' : '\u5df2\u53d1\u5e03\u603b\u8d26\u3002') + ' ' + (result.log || '');
    await refresh();
  } catch (error) { message.textContent = '\u53d1\u5e03\u5931\u8d25\uff1a' + error.message; }
  finally { button.disabled = false; }
});
$('review-export-skill').addEventListener('click', async event => {
  const button = event.currentTarget, message = $('review-action-message');
  button.disabled = true; message.textContent = '\u6b63\u5728\u6253\u5305 skill\u2026';
  try {
    const response = await fetch('/api/export-skill.zip', {cache: 'no-store'});
    if (!response.ok) throw new Error('HTTP ' + response.status);
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a'); link.href = url; link.download = 'rare-earth-cluster-skill.zip';
    document.body.append(link); link.click(); link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
    message.textContent = '\u5df2\u751f\u6210\u4e0b\u8f7d\uff1arare-earth-cluster-skill.zip';
  } catch (error) { message.textContent = '\u5bfc\u51fa\u5931\u8d25\uff1a' + error.message; }
  finally { button.disabled = false; }
});
$('si-search').addEventListener('input', renderSi);
$('si-filter').addEventListener('change', renderSi);
$('review-search').addEventListener('input', renderReviews);
$('review-filter').addEventListener('change', renderReviews);
$('review-reason').addEventListener('change', renderReviews);
$('refresh').addEventListener('click', refresh);
$('drawer-close').addEventListener('click', closeDrawer);
$('drawer-overlay').addEventListener('click', closeDrawer);
document.addEventListener('keydown', event => { if (event.key === 'Escape') closeDrawer(); });
refresh();









let queryContextId = '';
let queryResult = null;
async function apiPost(route, payload) {
  const response = await fetch(route, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
  if (!(response.headers.get('content-type') || '').includes('application/json')) throw new Error(`HTTP ${response.status} 非 JSON：请确认页面由 app/server.py 提供`);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
  return data;
}
function queryMessage(text, error = false) {
  $('query-message').textContent = text;
  $('query-message').classList.toggle('error', error);
}
async function loadQueryQueue() {
  const list = $('query-queue-list'); list.replaceChildren();
  try {
    const response = await fetch('/api/query-queue', {cache:'no-store'});
    if (!response.ok) throw new Error('HTTP ' + response.status);
    const {rows} = await response.json();
    if (!rows.length) list.append(element('p','subtle','当前没有待查记录；请先生成总账异常列表。'));
    for (const row of rows) {
      const button = element('button','query-item'); button.type = 'button';
      button.append(element('strong','',(row.kind === 'ccdc' ? 'CCDC ' : 'refcode ') + row.token + ' · ' + chineseIssue(row.reason)));
      button.append(element('span','',(row.doi || '无 DOI') + ' · ' + (row.card || row.compound_key || '')));
      button.addEventListener('click', () => {
        const form = $('query-form'); form.elements.kind.value = row.kind; form.elements.token.value = row.token; queryContextId = row.id;
        queryMessage('已选 ' + row.token + '（' + (row.doi || '无 DOI') + '），点击“查询结构”查看候选。');
        form.scrollIntoView({behavior:'smooth',block:'center'});
      }); list.append(button);
    }
  } catch (error) { queryMessage('加载待查列表失败：' + error.message,true); }
}
$('open-query').addEventListener('click', () => { $('query-workspace').scrollIntoView({behavior:'smooth'}); loadQueryQueue(); });
$('query-queue-refresh').addEventListener('click', loadQueryQueue);
$('query-form').elements.token.addEventListener('input', () => { queryContextId = ''; });
$('query-form').elements.kind.addEventListener('change', () => { queryContextId = ''; });
$('query-form').addEventListener('submit', async event => {
  event.preventDefault();
  const form = event.currentTarget, button = form.querySelector('button[type=submit]');
  const kind = form.elements.kind.value, token = form.elements.token.value.trim();
  button.disabled = true; $('query-results').replaceChildren(); queryMessage('正在查询 CSD…');
  try {
    queryResult = await apiPost('/api/query-csd',{kind,token,context_id:queryContextId});
    const result = queryResult;
    queryMessage(result.status + '：找到 ' + result.candidates.length + ' 个候选。' + (result.truncated ? '结果超过 30 项，请缩小查询范围。' : ''));
    for (const candidate of result.candidates) {
      const card = element('div','query-candidate'), info = element('div');
      info.append(element('strong','',candidate.refcode + ' · CCDC ' + (candidate.ccdc_number || '无')));
      info.append(element('small',candidate.doi_match ? 'doi-match' : '', 'DOI ' + (candidate.doi || '无') + (candidate.doi_match ? ' · 与文献 DOI 一致' : ' · 请人工核对 DOI')));
      info.append(element('small','',(candidate.formula || '无化学式') + ' · 导出键 refcode: ' + candidate.export_key + ' · ' + (candidate.local_cif ? '已有本地 CIF：' + candidate.local_cif : '无本地 CIF')));
      const choose = element('button','primary','选定并加入清单'); choose.type = 'button';
      choose.addEventListener('click', async () => {
        choose.disabled = true;
        try {
          const saved = await apiPost('/api/query-csd/import',{kind:result.kind,token:result.token,context_id:result.context?.id || '',refcode:candidate.refcode,ccdc_number:candidate.ccdc_number});
          queryMessage(saved.message + '。位置：' + saved.selection + '。可在下方“导出 CIF”批量导出。');
          choose.textContent = '已加入清单'; await loadExportSelections();
          if (result.context?.reason === 'article_missing_refcode') {
            const fill = element('button','primary','回填此文献 card'); fill.type = 'button';
            fill.addEventListener('click', async () => {
              const warning = candidate.doi_match ? '' : '注意：候选 DOI 与文献 DOI 不一致或缺失，请先人工核实。';
              if (!window.confirm('将 ' + candidate.refcode + ' 写入 ' + result.context.card + ' 对应化合物；原文件会备份。' + warning + '确定继续吗？')) return;
              fill.disabled = true;
              try {
                const done = await apiPost('/api/query-csd/backfill',{run_id:saved.run_id});
                queryMessage(done.message + '。备份：' + done.backup); fill.textContent = '已回填'; loadQueryQueue();
              } catch (error) { queryMessage('回填失败：' + error.message,true); fill.disabled = false; }
            }); card.append(fill);
          }
        } catch (error) { queryMessage('导入候选失败：' + error.message,true); choose.disabled = false; }
      }); card.append(info,choose); $('query-results').append(card);
    }
  } catch (error) { queryMessage('查询失败：' + error.message,true); }
  finally { button.disabled = false; }
});

const missingReasons = new Set(['reported_ccdc_without_local_cif','reported_refcode_without_local_cif','article_missing_refcode']);
let batchCancelled = false, batchRunning = false;
let autoSelectedMissing = [];
let missingExportRunning = false;
async function missingQueue() {
  const response = await fetch('/api/query-queue', {cache:'no-store'});
  if (!response.ok) throw new Error('HTTP ' + response.status);
  const data = await response.json();
  return data.rows.filter(row => missingReasons.has(row.reason) && row.token);
}

async function runMissingBatch(rows) {
  if (missingExportRunning) return;
  if (batchRunning) { batchCancelled = true; return; }
  if (!rows) rows = await missingQueue();
  const results = $('query-batch-results'), progress = $('query-batch-progress'), button = $('query-batch-run');
  results.replaceChildren(); autoSelectedMissing = []; $('query-batch-export').disabled = true;
  if (!rows.length) { progress.textContent = '没有可查询的缺失项；请先生成总账异常列表。'; return; }
  batchRunning = true; batchCancelled = false; button.textContent = '停止批量查询';
  let done = 0;
  try {
    for (const row of rows) {
      if (batchCancelled) break;
      progress.textContent = '正在查询 ' + (done+1) + ' / ' + rows.length + '：' + row.token;
      const item = element('div','query-batch-item');
      try {
        const result = await apiPost('/api/query-csd',{kind:row.kind,token:row.token,context_id:row.id});
        item.append(element('strong','',row.token + ' · ' + (row.doi || '无 DOI') + ' · ' + chineseIssue(row.reason)));
        item.append(element('span','',result.candidates.length ? result.candidates.map(hit => hit.refcode + (hit.doi_match ? '（DOI 一致）' : '（请核查 DOI）') + (hit.local_cif ? ' 已有 CIF' : '')).join('；') : '未找到候选；请核查标识符并记录人工意见'));
        const only = !result.truncated && result.candidates.length === 1 ? result.candidates[0] : null;
        const safe = only && only.ccdc_number && (!row.doi || only.doi_match) && !(row.doi && !only.doi);
        if (safe) {
          try {
            const saved = await apiPost('/api/query-csd/import', {
              kind: result.kind, token: result.token, context_id: row.id,
              refcode: only.refcode, ccdc_number: only.ccdc_number
            });
            autoSelectedMissing.push({run_id:saved.run_id, row, candidate:only});
            item.append(element('span','', '唯一候选已自动加入导出清单' + (row.reason === 'article_missing_refcode' ? '及回填名单' : '')));
            $('query-batch-export').disabled = false;
          } catch (error) { item.append(element('span','error','自动加入失败：' + error.message)); }
        } else if (result.candidates.length) {
          const view = element('button','secondary','查看候选并选定'); view.type = 'button';
          view.addEventListener('click', () => {
            $('query-form').elements.kind.value = row.kind; $('query-form').elements.token.value = row.token; queryContextId = row.id;
            $('query-form').requestSubmit(); $('query-form').scrollIntoView({behavior:'smooth'});
          }); item.append(view);
          item.append(element('span','', result.candidates.length > 1 || result.truncated ? '多候选，需人工选择' : '候选 DOI 缺失或不一致，需人工核对'));
        }
      } catch (error) { item.classList.add('error'); item.textContent = row.token + ' · 查询失败：' + error.message; }
      results.append(item); done++; progress.textContent = '已查询 ' + done + ' / ' + rows.length;
      if (done % 10 === 0) await new Promise(resolve => setTimeout(resolve,0));
    }
    progress.textContent = (batchCancelled ? '已停止，' : '查询完成，') + '已处理 ' + done + ' / ' + rows.length + '；自动加入 ' + autoSelectedMissing.length + ' 项。歧义项请人工选定，然后一键导出或在下方处理。';
    await loadExportSelections();
  } finally { batchRunning = false; button.textContent = '批量查询缺失项'; }
}
$('query-batch-run').addEventListener('click', () => { runMissingBatch().catch(error => queryMessage('批量查询失败：'+error.message,true)); });
$('query-batch-export').addEventListener('click', async event => {
  if (batchRunning || missingExportRunning || !autoSelectedMissing.length) return;
  const button = event.currentTarget, rows = [...autoSelectedMissing];
  if (!window.confirm('导出 ' + rows.length + ' 条自动选定的 CIF（已有文件跳过），并对成功导出或已有 CIF 的 DOI 一致正文 card 回填 refcode？')) return;
  button.disabled = true; missingExportRunning = true; $('query-batch-run').disabled = true;
  const progress = $('query-batch-progress'), results = $('query-batch-results');
  let exported = 0, filled = 0, failed = 0;
  try {
    for (let offset = 0; offset < rows.length; offset += 100) {
      const group = rows.slice(offset, offset + 100);
      const unique = [...new Map(group.map(entry => [entry.candidate.refcode + '/' + entry.candidate.ccdc_number, entry])).values()];
      progress.textContent = '正在导出 ' + (offset + 1) + '–' + (offset + group.length) + ' / ' + rows.length + '；请保持页面打开';
      let timer = window.setInterval(async () => {
        try {
          const response = await fetch('/api/export-progress', {cache:'no-store'});
          const state = await response.json();
          if (state.kind === 'selected' && state.phase === 'running')
            progress.textContent = '查询清单导出 ' + (offset + state.processed) + ' / ' + rows.length + (state.current ? ' · 当前 ' + state.current : '');
        } catch (_) { /* Export continues even if progress polling fails. */ }
      }, 800);
      try {
        const output = await apiPost('/api/export-cifs', {run_ids: unique.map(entry => entry.run_id)});
        results.append(element('div','query-batch-item','查询清单导出批次 ' + output.run_id + ' · 日志 ' + output.log));
        const byKey = new Map(output.rows.map(item => [item.refcode + '/' + item.ccdc_number, item]));
        for (const entry of group) {
          const result = byKey.get(entry.candidate.refcode + '/' + entry.candidate.ccdc_number), ok = result && ['exported','skipped'].includes(result.status) && result.file;
          if (ok) exported++; else failed++;
          results.append(element('div','query-batch-item',entry.row.token + ' · ' + (result?.status || '未返回') + ' · ' + (result?.detail || result?.file || '')));
          if (ok && entry.row.reason === 'article_missing_refcode' && entry.candidate.doi_match) {
            try {
              const done = await apiPost('/api/query-csd/backfill',{run_id:entry.run_id}); filled++;
              results.append(element('div','query-batch-item',entry.row.token + ' · 已回填 card · 备份 ' + done.backup));
            } catch (error) { failed++; results.append(element('div','query-batch-item error',entry.row.token + ' · 回填失败：' + error.message)); }
          }
        }
      } catch (error) {
        failed += group.length;
        results.append(element('div','query-batch-item error','导出受阻：' + error.message + '；这一组未自动回填，请查看日志后重试。'));
        break;
      } finally { window.clearInterval(timer); }
    }
    progress.textContent = '完成：CIF 导出/跳过 ' + exported + '，card 回填 ' + filled + '，失败 ' + failed + '。请查看上方逐项结果，随后重新盘点并生成异常列表。';
    await loadExportSelections(); await loadQueryQueue();
  } catch(error) { progress.textContent = '处理失败：' + error.message; }
  finally { missingExportRunning = false; button.disabled = false; $('query-batch-run').disabled = false; }
});
$('review-missing-toggle').addEventListener('click', () => {
  const list = $('review-missing-preview'), toggle = $('review-missing-toggle');
  list.hidden = !list.hidden;
  toggle.setAttribute('aria-expanded', String(!list.hidden));
  toggle.textContent = list.hidden ? '展开缺失标识符 / CIF 列表' : '收起缺失标识符 / CIF 列表';
});
$('review-export-missing').addEventListener('click', async event => {
  const button = event.currentTarget, message = $('review-export-message'); button.disabled = true;
  try {
    const rows = await missingQueue();
    if (!rows.length) { $('review-missing-toggle').hidden = true; $('review-missing-preview').hidden = true; $('review-missing-preview').replaceChildren(); $('query-missing-preview').replaceChildren(); message.textContent = '没有待查的缺失 refcode / 本地 CIF 项；请先生成异常列表。'; return; }
    const list = $('review-missing-preview'); list.replaceChildren(); list.hidden = false; $('review-missing-toggle').hidden = false; $('review-missing-toggle').textContent = '收起缺失标识符 / CIF 列表'; $('review-missing-toggle').setAttribute('aria-expanded','true');
    const reasons = new Map();
    rows.forEach(row => reasons.set(row.reason, (reasons.get(row.reason) || 0) + 1));
    list.append(element('strong', '', '待查 ' + rows.length + ' 项：' + [...reasons].map(([reason, count]) => chineseIssue(reason) + ' ' + count).join('；')));
    for (const row of rows.slice(0, 20))
      list.append(element('div', 'query-batch-item', (row.doi || '无 DOI') + ' · ' + row.token + ' · ' + chineseIssue(row.reason)));
    if (rows.length > 20) list.append(element('div', 'review-help', '其余 ' + (rows.length - 20) + ' 项请到 CSD 批量查询结果中查看。'));
    $('query-missing-preview').replaceChildren(...[...list.children].map(node => node.cloneNode(true)));
    message.textContent = '已将 ' + rows.length + ' 条目标送往 CSD 批量查询，不会下载 CSV。批量查询会将无歧义候选自动加入导出与回填名单；查询完成后点击“一键导出并回填无歧义项”。有歧义的候选须人工选定。完成后请提取 CIF card，再重新盘点、生成异常列表。';
    page('csd'); $('query-workspace').scrollIntoView({behavior:'smooth'}); await loadQueryQueue();
    await runMissingBatch(rows);
  } catch (error) { message.textContent = '读取/查询失败：' + error.message; }
  finally { button.disabled = false; }
});
async function loadCsdEnvironment() {
  try {
    const response = await fetch('/api/csd-env', { cache: 'no-store' });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const config = await response.json();
    $('csd-env-home').value = config.home;
    $('csd-env-message').textContent = `${config.message} 当前 Python：${config.python}；CSD 数据库：${config.csd_data_dir}（找到 ${config.database_count} 个 SQLite 文件）`;
  } catch (error) { $('csd-env-message').textContent = `读取环境失败：${error.message}`; }
}
$('csd-env-browse').addEventListener('click', async event => {
  const button = event.currentTarget; button.disabled = true;
  $('csd-env-message').textContent = '正在打开本机文件夹选择窗口…';
  try {
    const result = await apiPost('/api/csd-env/browse', {});
    if (result.home) { $('csd-env-home').value = result.home; $('csd-env-message').textContent = '已选择目录，请点击“保存路径”。'; }
    else $('csd-env-message').textContent = '已取消选择。';
  } catch (error) { $('csd-env-message').textContent = `选择失败：${error.message}；也可以手动输入完整路径。`; }
  finally { button.disabled = false; }
});
$('csd-env-save').addEventListener('click', async event => {
  const button = event.currentTarget; button.disabled = true;
  try {
    const result = await apiPost('/api/csd-env/save', { home: $('csd-env-home').value.trim() });
    $('csd-env-home').value = result.home;
    $('csd-env-message').textContent = `${result.message} 当前 Python：${result.python}；CSD 数据库：${result.csd_data_dir}（找到 ${result.database_count} 个 SQLite 文件）`;
  } catch (error) { $('csd-env-message').textContent = `保存失败：${error.message}`; }
  finally { button.disabled = false; }
});
async function loadExportSelections() {
  const list = $('export-list'); list.replaceChildren();
  try {
    const response = await fetch('/api/export-selections', { cache: 'no-store' });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const { rows } = await response.json();
    const pendingRows = rows.filter(row => !row.exists);
    const existingCount = rows.length - pendingRows.length;
    if (!pendingRows.length) list.append(element('p', 'subtle', rows.length ? '已选定结构的目标 CIF 均已存在，暂无待导出项。' : '暂无已选定结构，请先在结构查询中选定候选。'));
    for (const row of pendingRows) {
      const label = element('label', 'export-item'); label.dataset.exists = String(row.exists); label.dataset.structureKey = row.refcode + '/' + row.ccdc_number;
      const box = document.createElement('input'); box.type = 'checkbox'; box.value = row.run_id;
      const text = element('span'); text.append(element('strong', '', `${row.refcode} · CCDC ${row.ccdc_number} · DOI ${row.doi || '无'}`));
      text.append(element('small', '', `待导出 · ${row.target} · 批次 ${row.run_id}`));
      label.append(box, text); list.append(label);
    }
    $('export-message').textContent = `待导出 ${pendingRows.length} 条；已存在 ${existingCount} 条已从清单隐藏（未删除文件或选择记录）。`;
  } catch (error) { $('export-message').textContent = `读取清单失败：${error.message}`; }
}
$('open-export').addEventListener('click', () => { $('export-workspace').scrollIntoView({ behavior: 'smooth' }); loadExportSelections(); });
$('export-refresh').addEventListener('click', loadExportSelections);
function startExportProgress(kind, id, expected) {
  const panel = $(id), bar = panel.querySelector('progress'), label = panel.querySelector('.export-progress-label');
  panel.hidden = false; bar.removeAttribute('value'); bar.max = expected || 1;
  label.textContent = `正在启动导出（预计 ${expected} 条），等待首条结果…`;
  let busy = false;
  const update = async () => {
    if (busy) return;
    busy = true;
    try {
      const response = await fetch('/api/export-progress', { cache: 'no-store' });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const state = await response.json();
      if (state.kind !== kind || state.phase === 'idle') return;
      const total = state.total || expected;
      bar.max = Math.max(1, total);
      bar.value = Math.min(state.processed, bar.max);
      const counts = state.counts || {};
      const statusNames = { exported: '成功', skipped: '跳过', failed: '失败', blocked: '受阻', crashed: '子进程异常', interrupted: '中断' };
      const breakdown = Object.entries(counts).filter(([key]) => key !== 'processing' && key !== 'pending')
        .map(([key, value]) => `${statusNames[key] || key} ${value}`).join(' · ');
      label.textContent = `${state.phase === 'complete' ? '已完成' : state.phase === 'failed' ? '导出受阻' : '正在导出'} ${state.processed}/${total}`
        + `${state.current ? ` · 当前 ${state.current}` : ''}`
        + `${breakdown ? ` · ${breakdown}` : ''}`
        + `${state.error ? ` · ${state.error}` : ''}`;
    } catch (error) { label.textContent = `进度读取失败：${error.message}；导出仍在后台执行。`; }
    finally { busy = false; }
  };
  const timer = window.setInterval(update, 800);
  return async () => { window.clearInterval(timer); await update(); };
}
$('export-select-pending').addEventListener('click', () => {
  const boxes = [...$('export-list').querySelectorAll('input[type=checkbox]')];
  const seen = new Set(); let selected = 0;
  for (const box of boxes) {
    const row = box.closest('.export-item');
    const key = row?.dataset.structureKey || box.value;
    box.checked = row?.dataset.exists === 'false' && !seen.has(key) && selected < 100;
    if (box.checked) { seen.add(key); selected++; }
  }
  $('export-message').textContent = '已勾选 ' + selected + ' 条待导出结构；请核对 DOI 和候选后点击“导出选中 CIF”。';
});
$('export-run').addEventListener('click', async event => {
  const runIds = [...$('export-list').querySelectorAll('input:checked')].map(input => input.value);
  if (!runIds.length) { $('export-message').textContent = '请先勾选至少一条已确认结构。'; return; }
  if (!window.confirm(`将导出 ${runIds.length} 条结构到项目 cifs 目录；已有文件会跳过，不覆盖。确定执行吗？`)) return;
  const button = event.currentTarget; button.disabled = true;
  $('export-message').textContent = '正在逐条使用 CCDC API 导出；每条最多等待 120 秒，请保持页面打开…';
  $('export-results').replaceChildren();
  const stopProgress = startExportProgress('selected', 'export-progress', runIds.length);
  try {
    const result = await apiPost('/api/export-cifs', { run_ids: runIds });
    for (const row of result.rows) $('export-results').append(element('div', 'export-result',
      `${row.refcode} · CCDC ${row.ccdc_number} · ${row.status} · ${row.file || ''} ${row.detail || ''}`));
    await loadExportSelections();
    $('export-message').textContent = `导出批次：${result.run_id}；日志：${result.log}`;
  } catch (error) { $('export-message').textContent = `导出失败：${error.message}`; }
  finally { await stopProgress(); button.disabled = false; }
});



loadCsdEnvironment();




let batchExportPreview = null;
$('batch-export-browse').addEventListener('click', async event => {
  const button = event.currentTarget; button.disabled = true;
  batchExportPreview = null; $('batch-export-run').disabled = true;
  try {
    const result = await apiPost('/api/batch-file/browse', { purpose: 'export' });
    if (result.run_id) {
      $('batch-export-file').value = result.path;
      $('batch-export-file').dataset.runId = result.run_id;
      $('batch-export-message').textContent = '已选择本批 CSV；请先预览。';
    } else $('batch-export-message').textContent = '已取消选择；原文件保持不变。';
  } catch (error) { $('batch-export-message').textContent = `选择失败：${error.message}`; }
  finally { button.disabled = false; }
});
$('batch-export-preview').addEventListener('click', async event => {
  const button = event.currentTarget; button.disabled = true;
  batchExportPreview = null; $('batch-export-run').disabled = true;
  try {
    const result = await apiPost('/api/export-cifs/batch-preview', { run_id: $('batch-export-file').dataset.runId || '' });
    batchExportPreview = result; $('batch-export-run').disabled = false;
    $('batch-export-message').textContent = `批次 ${result.run_id}：${result.count} 个唯一 refcode；来源 ${result.scope}。已存在 CIF 将跳过，不覆盖。`;
  } catch (error) { $('batch-export-message').textContent = `预览失败：${error.message}`; }
  finally { button.disabled = false; }
});
$('batch-export-run').addEventListener('click', async event => {
  if (!batchExportPreview) return;
  if (!window.confirm(`将从 ${batchExportPreview.scope} 批量导出 ${batchExportPreview.count} 个 refcode；已有 CIF 跳过，不覆盖。确定吗？`)) return;
  const button = event.currentTarget; button.disabled = true;
  $('batch-export-message').textContent = '正在逐条导出；请保持页面打开…';
  $('batch-export-results').replaceChildren();
  const stopProgress = startExportProgress('batch', 'batch-export-progress', batchExportPreview.count);
  try {
    const result = await apiPost('/api/export-cifs/batch', { run_id: batchExportPreview.run_id, token: batchExportPreview.token });
    for (const row of result.rows) $('batch-export-results').append(element('div', 'export-result',
      `${row.refcode} · CCDC ${row.ccdc_number} · ${row.status} · ${row.file || ''} ${row.detail || ''}`));
    lastDownloadRunId = result.run_id;
    $('download-failures-message').textContent = '';
    $('download-failures-list').replaceChildren();
    const counts = result.rows.reduce((acc, row) => (acc[row.status] = (acc[row.status] || 0) + 1, acc), {});
    $('batch-export-message').textContent = `批量导出结束：${JSON.stringify(counts)}；日志 ${result.log}`;
    batchExportPreview = null;
  } catch (error) { $('batch-export-message').textContent = `批量导出失败：${error.message}；如已启动，请查看本批日志。`; }
  finally { await stopProgress(); button.disabled = !batchExportPreview; }
});

// Main-article downloads: one reviewed input, one immutable CSV snapshot per run.
let downloadPreview = null;
function downloadSource() { return document.querySelector('input[name="download-source"]:checked').value; }
function downloadPayload() {
  const batch_size = Number($('download-batch-size').value);
  const timeout = Number($('download-timeout').value);
  return downloadSource() === 'si_queue'
    ? {kind: 'si', source: 'si_queue', batch_size, timeout}
    : downloadSource() === 'scope'
    ? {kind: $('download-kind').value, source: 'scope', run_id: $('download-scope-path').dataset.runId || '', batch_size, timeout }
    : { kind: $('download-kind').value, source: 'text', text: $('download-dois').value, batch_size, timeout };
}
function invalidateDownload() {
  downloadPreview = null;
  $('download-run').disabled = true;
  $('download-file-preview').hidden = true;
}
document.querySelectorAll('input[name="download-source"]').forEach(radio => radio.addEventListener('change', () => {
  const scope = downloadSource() === 'scope';
  $('download-text-source').hidden = scope || downloadSource() === 'si_queue';
  $('download-si-queue').hidden = downloadSource() !== 'si_queue';
  if (downloadSource() === 'si_queue') $('download-kind').value = 'si';
  $('download-kind').disabled = downloadSource() === 'si_queue';
  $('download-scope-source').hidden = !scope;
  $('download-message').textContent = '';
  invalidateDownload();
}));
$('download-kind').addEventListener('change', invalidateDownload);
$('download-dois').addEventListener('input', invalidateDownload);
$('download-batch-size').addEventListener('input', invalidateDownload);
$('download-timeout').addEventListener('input', invalidateDownload);
$('download-txt').addEventListener('change', async event => {
  const file = event.target.files[0];
  if (!file) return;
  $('download-txt-name').textContent = file.name;
  invalidateDownload();
  if (!file.name.toLowerCase().endsWith('.txt') || file.size > 50000) {
    $('download-message').textContent = '请选择不超过 50 KB 的 .txt 文件。'; return;
  }
  $('download-dois').value = (await file.text()).replace(/^\uFEFF/, '');
  $('download-message').textContent = `已读取 ${file.name}，请先检查来源与本地文件。`;
} );
$('download-scope-browse').addEventListener('click', async () => {
  try {
    const result = await apiPost('/api/batch-file/browse', { purpose: 'download' });
    if (!result.path) return;
    $('download-scope-path').value = result.path;
    $('download-scope-path').dataset.runId = result.run_id;
    $('download-message').textContent = '';
    invalidateDownload();
  } catch (error) { $('download-message').textContent = `选择 CSV 失败：${error.message}`; }
});
$('download-preview').addEventListener('click', async event => {
  const button = event.currentTarget; button.disabled = true; invalidateDownload();
  try {
    const result = await apiPost('/api/download/preview', downloadPayload());
    downloadPreview = result;
    $('download-doi-list').replaceChildren(...result.dois.map(doi => element('li', '', `${doi}${result.existing.includes(doi) ? ` · 已有：${(result.existing_files[doi] || []).join(', ') || 'PDF'}` : ' · 待下载'}`)));
    $('download-file-preview').hidden = false;
    if (result.pending_count) {
      const browserResponse = await fetch('/api/download-browser', {cache: 'no-store'});
      if (!browserResponse.ok) throw new Error('无法检测本地浏览器');
      const browserInfo = await browserResponse.json();
      if (!browserInfo.browser) {
        $('download-browser-status').textContent = '未检测到浏览器';
        throw new Error('未检测到支持的浏览器。请安装 Microsoft Edge 或 Google Chrome 后重新检查');
      }
      $('download-browser-status').textContent = `检测到 ${browserInfo.label}，将用于本次下载`;
    } else {
      $('download-browser-status').textContent = '本地文件均已存在，无需浏览器';
    }
    $('download-run').disabled = false;
    $('download-message').textContent = `来源：${result.origin}；唯一 DOI ${result.total_count}；本次处理前 ${result.count} 篇（挑战超时 ${result.timeout} 秒）；本地有效 PDF ${result.existing_count}；需尝试下载 ${result.pending_count}。`;
  } catch (error) { $('download-message').textContent = `检查未通过：${error.message}`; }
  finally { button.disabled = false; }
});
function startDownloadProgress(total) {
  const panel = $('download-progress'), bar = panel.querySelector('progress'), label = panel.querySelector('span');
  panel.hidden = false; bar.max = total; bar.value = 0;
  label.textContent = `正在下载 0/${total}`;
  const update = async () => {
    try {
      const response = await fetch('/api/download-progress', { cache: 'no-store' });
      if (!response.ok) return;
      const state = await response.json();
      if (state.phase === 'idle') return;
      bar.value = Math.min(state.processed, total);
      const c = state.counts || {};
      label.textContent = `${state.phase === 'running' ? '正在下载' : '下载任务结束'} ${state.processed}/${total} · 新下载 ${(c.ok || 0) + (c.downloaded || 0)} · 已有 ${(c.skipped || 0) + (c.existing || 0)} · 失败 ${c.failed || 0} · 未尝试 ${c.blocked || 0}`;
    } catch (_) { /* the next poll will retry */ }
  };
  const timer = setInterval(update, 1000);
  return async () => { clearInterval(timer); await update(); };
}
let lastDownloadRunId = '';
$('download-failures-show').addEventListener('click', async event => {
  const button = event.currentTarget; button.disabled = true;
  const message = $('download-failures-message'), list = $('download-failures-list');
  message.textContent = '正在读取下载日志…'; list.replaceChildren();
  try {
    const route = '/api/download/failures' + (lastDownloadRunId ? `?run_id=${encodeURIComponent(lastDownloadRunId)}` : '');
    const response = await fetch(route, {cache: 'no-store'});
    if (!(response.headers.get('content-type') || '').includes('application/json')) throw new Error(`HTTP ${response.status} 非 JSON 响应`);
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
    if (!data.exists) { message.textContent = '还没有可查看的下载批次日志。'; return; }
    const kind = data.kind === 'si' ? 'SI' : '正文';
    const counts = data.rows.reduce((acc, row) => (acc[row.status] = (acc[row.status] || 0) + 1, acc), {});
    message.textContent = `${lastDownloadRunId ? '本次' : '最近'}${kind}下载批次 ${data.run_id}：失败 ${counts.failed || 0}，待人工检查 ${counts.review || 0}，未尝试 ${counts.blocked || 0}。`;
    if (!data.rows.length) list.append(element('div', 'export-result', '这批没有下载失败的 DOI。'));
    for (const row of data.rows) {
      const label = {failed: '下载失败', review: '待人工检查', blocked: '未尝试'}[row.status];
      list.append(element('div', 'export-result', `${row.doi} · ${label}${row.detail ? ' · ' + row.detail : ''}`));
    }
  } catch (error) { message.textContent = `读取失败案例失败：${error.message}`; }
  finally { button.disabled = false; }
});
$('download-run').addEventListener('click', async event => {
  if (!downloadPreview) return;
  const preview = downloadPreview;
  if (!confirm(`确认处理 ${preview.count} 个 DOI？本地已有 ${preview.existing_count} 个有效 PDF 将跳过；其余会尝试下载。`)) return;
  const button = event.currentTarget; button.disabled = true;
  $('download-message').textContent = '正在生成并检查本批 DOI CSV，然后启动下载…';
  $('download-results').replaceChildren();
  const stop = startDownloadProgress(preview.count);
  try {
    const result = await apiPost('/api/download/run', { ...downloadPayload(), token: preview.token });
    lastDownloadRunId = result.run_id;
    $('download-failures-message').textContent = '';
    $('download-failures-list').replaceChildren();
    const counts = result.rows.reduce((acc, row) => (acc[row.status] = (acc[row.status] || 0) + 1, acc), {});
    $('download-message').textContent = `处理结束：新下载 ${(counts.ok || 0) + (counts.downloaded || 0)}、已有 ${(counts.skipped || 0) + (counts.existing || 0)}、失败 ${counts.failed || 0}、待人工检查 ${counts.review || 0}、未尝试 ${counts.blocked || 0}。来源 CSV：${result.source_csv}；失败清单：${result.failed_csv}；日志：${result.log}`;
    for (const row of result.rows) $('download-results').append(element('div', 'export-result', `${row.doi} · ${row.status} · ${row.file || row.files || row.detail}`));
    invalidateDownload();
  } catch (error) { $('download-message').textContent = `下载未完成：${error.message}；如已生成批次，请检查日志。`; }
  finally { await stop(); button.disabled = !downloadPreview; }
});

$('merge-latest').addEventListener('click', async () => {
  resetMerge();
  try {
    const result = await apiPost('/api/batch-file/latest', { purpose: 'merge' });
    $('merge-run-id').value = result.run_id;
    $('merge-file-path').textContent = result.path;
    mergeMessage('已选最近筛选批次；请预览核对。');
  } catch (error) { mergeMessage(`选择失败：${error.message}`, true); }
});
$('batch-export-latest').addEventListener('click', async () => {
  batchExportPreview = null; $('batch-export-run').disabled = true;
  try {
    const result = await apiPost('/api/batch-file/latest', { purpose: 'export' });
    $('batch-export-file').value = result.path;
    $('batch-export-file').dataset.runId = result.run_id;
    $('batch-export-message').textContent = '已选最近可导出批次；请预览。';
  } catch (error) { $('batch-export-message').textContent = `选择失败：${error.message}`; }
});
$('download-scope-latest').addEventListener('click', async () => {
  invalidateDownload();
  try {
    const result = await apiPost('/api/batch-file/latest', { purpose: 'download' });
    $('download-scope-path').value = result.path;
    $('download-scope-path').dataset.runId = result.run_id;
    $('download-message').textContent = '已选最近可下载批次；请先检查。';
  } catch (error) { $('download-message').textContent = `选择失败：${error.message}`; }
});

// Credential is never stored in browser storage or returned by the status endpoint.
async function loadMineruKeyStatus() {
  try {
    const response = await fetch('/api/mineru-key/status', { cache: 'no-store' });
    if (!response.ok) throw new Error('状态读取失败');
    const result = await response.json();
    $('mineru-key-status').textContent = result.configured ? '已配置密钥（不显示内容）' : '尚未配置密钥';
  } catch (_) { $('mineru-key-status').textContent = '无法读取密钥配置状态'; }
}
$('mineru-key-save').addEventListener('click', async event => {
  const input = $('mineru-key');
  const button = event.currentTarget;
  const key = input.value;
  if (!key) { $('mineru-key-status').textContent = '请输入密钥后保存'; return; }
  button.disabled = true;
  try {
    await apiPost('/api/mineru-key/save', { key });
    input.value = '';
    $('mineru-key-status').textContent = '密钥已保存（不显示内容），可立即用于转换';
  } catch (_) {
    input.value = '';
    $('mineru-key-status').textContent = '保存失败，请重新输入并检查密钥格式或文件权限';
  } finally { button.disabled = false; }
});
loadMineruKeyStatus();
let cifSplitToken = null;
function showCifSplitRows(rows) {
  const list = $('cif-split-results'); list.replaceChildren();
  const labels = {preview:'待分离',saved:'已分离',existing:'已有相同文件',conflict:'文件冲突',failed:'失败',single_block:'单 block，跳过'};
  for (const row of rows.filter(item => item.status !== 'single_block')) {
    list.append(element('div','export-result',
      row.source_cif + ' · ' + (row.data_block || '') + ' · ' + (labels[row.status] || row.status)
      + (row.output_cif ? ' · ' + row.output_cif : '') + (row.detail ? ' · ' + row.detail : '')));
  }
}
$('cif-split-preview').addEventListener('click', async event => {
  cifSplitToken = null; $('cif-split-run').disabled = true;
  const button = event.currentTarget; button.disabled = true;
  $('cif-split-message').textContent = '正在读取 CIF card 的多 block 错误清单…';
  try {
    const result = await apiPost('/api/cif-split/preview', {});
    cifSplitToken = result.token; showCifSplitRows(result.rows);
    $('cif-split-run').disabled = !result.counts.multi_blocks;
    $('cif-split-message').textContent = '错误清单有效文件 ' + result.counts.source_files + ' 个，待分离结构 block ' + result.counts.multi_blocks + '；失效记录 ' + result.counts.stale + '。清单：' + result.errors + '；输出：' + result.output + (result.counts.source_files ? '' : '。请先在下方扫描 CIF card');
  } catch(error) { $('cif-split-message').textContent = '预览失败：' + error.message; }
  finally { button.disabled = false; }
});
$('cif-split-run').addEventListener('click', async event => {
  if (!cifSplitToken || !window.confirm('确认分离多 block CIF？原始 CIF 不会被修改，已有不同内容的目标文件不会覆盖。')) return;
  const button = event.currentTarget; button.disabled = true;
  $('cif-split-message').textContent = '正在分离 CIF，请保持页面打开…';
  try {
    const result = await apiPost('/api/cif-split/run', {token:cifSplitToken});
    showCifSplitRows(result.rows);
    $('cif-split-message').textContent = '分离完成：新增 ' + result.saved + '，冲突/失败 ' + result.conflicts + '；日志 ' + result.log + '。请在下方重新扫描 CIF card。';
    cifSplitToken = null;
  } catch(error) { $('cif-split-message').textContent = '分离失败：' + error.message; cifSplitToken = null; }
  finally { button.disabled = true; }
});
// Each extraction panel has its own selection, preview and progress state.
for (const kind of ['document', 'review', 'cif']) {
  const id = suffix => $(`${kind}-card-${suffix}`);
  let preview = null, source = 'scan', names = [];
  const payload = () => ({kind, source, names,
    run_id: kind === 'review' ? '' : id('scope-path').dataset.runId || '',
    timeout: Number(id('timeout').value)});
  const invalidate = () => { preview = null; id('run').disabled = true; id('file-preview').hidden = true; };
  const extras = () => [...id('outside-files').querySelectorAll('input:checked')].map(input => input.value);
  const update = () => {
    id('run').disabled = !preview || !(preview.pending.length + extras().length);
    if (kind === 'cif') {
      const boxes = [...id('outside-files').querySelectorAll('input[type=checkbox]')];
      const all = boxes.length > 0 && boxes.every(box => box.checked);
      const toggle = id('outside-select-all');
      toggle.textContent = all ? '\u53d6\u6d88\u5168\u9009' : '\u5168\u9009\u8303\u56f4\u5916';
      toggle.setAttribute('aria-pressed', String(all));
    }
  };
  if (kind === 'cif') id('outside-select-all').addEventListener('click', () => {
    const boxes = [...id('outside-files').querySelectorAll('input[type=checkbox]')];
    const select = boxes.some(box => !box.checked);
    boxes.forEach(box => { box.checked = select; });
    update();
  });
  async function check() {
    invalidate();
    const result = await apiPost('/api/cards/preview', payload());
    preview = result;
    id('message').textContent = `共 ${result.total} 个文件；范围内待提取 ${result.pending.length}；范围外可选 ${result.out_of_scope.length}；已有 card ${result.existing.length}；不适用 ${result.invalid.length}。`;
    id('pending-files').replaceChildren(...result.pending.map(name => element('li', '', name)));
    id('existing-files').replaceChildren(...result.existing.map(name => element('li', '', name)));
    id('existing-count').textContent = result.existing.length;
    id('existing-details').hidden = !result.existing.length;
    id('invalid-files').replaceChildren(...result.invalid.map(name => element('li', '', name + (result.invalid_reasons?.[name] ? ': ' + result.invalid_reasons[name] : ''))));
    id('invalid-details').hidden = !result.invalid.length;
    id('outside-files').replaceChildren(...result.out_of_scope.map(name => {
      const label = document.createElement('label');
      const check = document.createElement('input'); check.type = 'checkbox'; check.value = name;
      check.addEventListener('change', update);
      label.append(check, document.createTextNode(name)); return label;
    }));
    id('outside-count').textContent = result.out_of_scope.length;
    id('outside-details').hidden = !result.out_of_scope.length;
    id('file-preview').hidden = false; update();
  }
  async function setScope(mode) {
    invalidate();
    try {
      const result = await apiPost('/api/batch-file/' + mode, {purpose: 'cards'});
      if (!result.run_id) { id('message').textContent = '未选择批次范围'; return false; }
      id('scope-path').value = result.path;
      id('scope-path').dataset.runId = result.run_id;
      id('message').textContent = `已选择批次 ${result.run_id}，请扫描。`;
      return true;
    } catch (error) { id('message').textContent = `选择批次失败：${error.message}`; return false; }
  }
  if (kind !== 'review') {
    id('scope-latest').addEventListener('click', () => setScope('latest'));
    id('scope-browse').addEventListener('click', () => setScope('browse'));
    setScope('latest');
    id('scan').addEventListener('click', async () => {
      source = 'scan'; names = [];
      if (!id('scope-path').dataset.runId && !(await setScope('latest'))) return;
      try { await check(); } catch (error) { id('message').textContent = `扫描失败：${error.message}`; }
    });
  }
  if (kind === 'review') {
    id('scan').addEventListener('click', async () => {
      source = 'scan'; names = [];
      try { await check(); } catch (error) { id('message').textContent = `扫描失败：${error.message}`; }
    });
  }
  const drop = id('drop'), input = id('files');
  drop.addEventListener('click', event => { if (event.target !== input) input.click(); });
  drop.addEventListener('keydown', event => {
    if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); input.click(); }
  });
  drop.addEventListener('dragover', event => { event.preventDefault(); drop.classList.add('dragging'); });
  drop.addEventListener('dragleave', () => drop.classList.remove('dragging'));
  async function handleFiles(fileList) {
    const ext = kind === 'cif' ? '.cif' : '.md', files = [...fileList];
    if (!files.length || files.some(file => !file.name.toLowerCase().endsWith(ext))) {
      id('message').textContent = `请选择 ${ext} 文件`; return;
    }
    source = 'selected'; names = []; invalidate();
    for (const file of files) {
      id('message').textContent = `正在导入 ${file.name}…`;
      try {
        const response = await fetch('/api/cards/upload', {method: 'PUT', headers: {
          'Content-Type': 'application/octet-stream', 'X-Card-Kind': kind,
          'X-Card-Name': encodeURIComponent(file.name)}, body: file});
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || 'Upload failed');
        if (!names.includes(data.name)) names.push(data.name);
      } catch (error) { id('message').textContent = `${file.name}：${error.message}`; }
    }
    if (names.length) {
      try { await check(); } catch (error) { id('message').textContent = `检查失败：${error.message}`; }
    }
  }
  input.addEventListener('change', event => { handleFiles(event.target.files); event.target.value = ''; });
  drop.addEventListener('drop', event => {
    event.preventDefault(); drop.classList.remove('dragging'); handleFiles(event.dataTransfer.files);
  });
  id('run').addEventListener('click', async event => {
    if (!preview) return;
    const selectedExtras = extras(), selected = [...preview.pending, ...selectedExtras];
    if (!selected.length || !confirm(`确认提取 ${selected.length} 个文件？\n\n${selected.join('\n')}\n\n范围外只执行已勾选的 ${selectedExtras.length} 个。`)) return;
    const button = event.currentTarget; button.disabled = true;
    const panel = id('progress'), bar = panel.querySelector('progress'), label = panel.querySelector('span');
    panel.hidden = false; bar.max = selected.length; bar.value = 0;
    label.textContent = `准备提取 0/${selected.length} · 等待提取器启动`;
    const poll = async () => {
      try {
        const response = await fetch(`/api/card-progress?kind=${kind}`, {cache: 'no-store'});
        if (!response.ok) return;
        const state = await response.json();
        bar.max = state.total || selected.length; bar.value = Math.min(state.processed, bar.max);
        label.textContent = `${state.phase === 'running' ? '正在提取' : '提取结束'} ${state.processed}/${bar.max} · ${state.current || (state.phase === 'running' ? '正在准备下一篇' : '')}`;
      } catch (_) { /* retry next poll */ }
    };
    const timer = setInterval(poll, 1000);
    id('message').textContent = '正在提取，请保持页面打开…';
    try {
      const result = await apiPost('/api/cards/run', {...payload(), token: preview.token, extra_names: selectedExtras});
      id('message').textContent = `提取结束：成功 ${result.succeeded || 0}，失败 ${result.failed || 0}。`;
      id('results').textContent = JSON.stringify(result.rows?.length ? result.rows : result, null, 2);
      invalidate(); refresh();
      if (kind === 'document') {
        renderDocumentSiQueue(result.si_queue || [], result.needs_si || [], result.new_needs_si || []);
      }
    } catch (error) { id('message').textContent = `提取未完成：${error.message}`; }
    finally { clearInterval(timer); await poll(); button.disabled = !preview; }
  });
}
let cifRepairToken = null;
$('cif-link-preview').addEventListener('click', async () => {
  cifRepairToken = null; $('cif-link-run').disabled = true;
  try {
    const result = await apiPost('/api/cards/cif-links/preview', {});
    cifRepairToken = result.token;
    $('cif-link-message').textContent = `可补齐 ${result.ready}，跳过 ${result.skipped}。`;
    $('cif-link-results').textContent = JSON.stringify(result.rows, null, 2);
    $('cif-link-run').disabled = !result.ready;
  } catch (error) { $('cif-link-message').textContent = `预览失败：${error.message}`; }
});
$('cif-link-run').addEventListener('click', async () => {
  if (!cifRepairToken || !confirm('确认补齐预览中的 CIF card 关联？执行前会备份原卡片。')) return;
  $('cif-link-run').disabled = true;
  try {
    const result = await apiPost('/api/cards/cif-links/run', {token: cifRepairToken});
    $('cif-link-message').textContent = `已补齐 ${result.updated}，跳过 ${result.skipped}。`;
    $('cif-link-results').textContent = JSON.stringify(result.rows, null, 2);
    refresh();
  } catch (error) { $('cif-link-message').textContent = `补齐失败：${error.message}，请重新预览。`; }
  finally { cifRepairToken = null; }
});
// PDF ? Markdown: uploads are explicit; folder scanning never traverses subfolders.
let mdSource = 'scan', mdNames = [], mdPreview = null;
// A format hint only: the actual DOI cannot be verified from a PDF name.
function mdNonDoiNames(names, kind) {
  if (kind === 'si') return [];
  return names.filter(name => !/^10\.\d{4,9}_.+\.pdf$/i.test(name));
}
function invalidateMd() { mdPreview = null; $('md-run').disabled = true; $('md-file-preview').hidden = true; }
async function checkMd() {
  invalidateMd();
  const result = await apiPost('/api/md/preview', {kind: $('md-kind').value, source: mdSource, names: mdNames });
  mdPreview = result;
  const nonDoi = mdNonDoiNames(result.pending, result.kind);
  $('md-message').textContent = `共 ${result.total} 个文件；已有 MD ${result.existing.length}；待转换 ${result.pending.length}。输出：${result.md_dir}`
    + (nonDoi.length ? ` 注意：${nonDoi.length} 个待转换 PDF 不符合 DOI 命名格式（${nonDoi.join('、')}）。可转换 MD，但后续 card 提取无法按文件名识别 DOI；建议先在项目 PDF 文件夹中改名并重新检查。` : '');
  $('md-pending-files').replaceChildren(...result.pending.map(name => element('li', '', name)));
  $('md-existing-files').replaceChildren(...result.existing.map(name => element('li', '', name)));
  $('md-existing-count').textContent = result.existing.length;
  $('md-existing-details').hidden = result.existing.length === 0;
  $('md-existing-details').open = false;
  $('md-file-preview').hidden = false;
  $('md-run').disabled = result.pending.length === 0;
}
async function uploadMdFiles(files) {
  const kind = $('md-kind').value;
  const pdfs = [...files].filter(file => /\.pdf$/i.test(file.name) || (kind === 'si' && /\.docx$/i.test(file.name)));
  if (!pdfs.length || pdfs.length !== files.length) { $('md-message').textContent = kind === 'si' ? '请选择 PDF 或 DOCX 文件。' : '请选择 PDF 文件。'; return; }
  const nonDoi = mdNonDoiNames(pdfs.map(file => file.name), $('md-kind').value);
  if (nonDoi.length && !confirm(`以下 PDF 未按 DOI 命名：\n${nonDoi.join('\n')}\n\n建议先在本地改名再导入，否则后续 card 提取无法按文件名识别 DOI。仍要按原名导入并转换 Markdown 吗？`)) return;
  invalidateMd(); mdSource = 'selected'; mdNames = []; $('md-preview').disabled = true;
  $('md-kind').disabled = true;
  $('md-results').replaceChildren();
  for (const file of pdfs) {
    $('md-message').textContent = `正在导入 ${file.name}…`;
    try {
      if (file.size > (file.name.toLowerCase().endsWith('.docx') ? 50 : 200) * 1024 * 1024) throw new Error('文件超过大小上限');
      const response = await fetch('/api/md/upload', {
        method: 'PUT', headers: { 'Content-Type': file.name.toLowerCase().endsWith('.docx') ? 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' : 'application/pdf', 'X-PDF-Name': encodeURIComponent(file.name), 'X-Md-Kind': kind }, body: file
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || '上传失败');
      if (!mdNames.includes(result.name)) mdNames.push(result.name);
    } catch (error) {
      const line = document.createElement('p'); line.textContent = `${file.name}：${error.message}`;
      $('md-results').append(line);
    }
  }
  $('md-selection').textContent = `已导入 ${mdNames.length} 个文件：${mdNames.join('、') || '无'}`;
  $('md-kind').disabled = false;
  $('md-preview').disabled = !mdNames.length;
  if (mdNames.length) {
    try { await checkMd(); } catch (error) { $('md-message').textContent = `检查失败：${error.message}`; }
  } else $('md-message').textContent = '未成功导入 PDF；请检查提示。';
}
$('md-files').addEventListener('change', event => {
  if (event.target.files.length) uploadMdFiles(event.target.files);
  event.target.value = '';
});
$('md-drop').addEventListener('click', event => { if (event.target !== $('md-files')) $('md-files').click(); });
$('md-drop').addEventListener('keydown', event => {
  if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); $('md-files').click(); }
});
$('md-drop').addEventListener('dragover', event => { event.preventDefault(); $('md-drop').classList.add('dragging'); });
$('md-drop').addEventListener('dragleave', () => $('md-drop').classList.remove('dragging'));
$('md-drop').addEventListener('drop', event => {
  event.preventDefault(); $('md-drop').classList.remove('dragging');
  uploadMdFiles(event.dataTransfer.files);
});
$('md-audit-run').addEventListener('click', async () => {
  const threshold = Number($('md-audit-threshold').value);
  if (!Number.isInteger(threshold) || threshold < 0 || threshold > 10000000) {
    $('md-audit-message').textContent = '请输入 0～10000000 字节的整数阈值'; return;
  }
  $('md-audit-message').textContent = '正在扫描…';
  $('md-audit-detail').hidden = true;
  try {
    const response = await fetch(`/api/md/audit?threshold=${threshold}`, {cache:'no-store'});
    const data = await response.json(); if (!response.ok) throw new Error(data.error || '检测失败');
    $('md-audit-message').textContent = `共 ${data.total} 个 MD，低于 ${threshold} 字节的有 ${data.failed} 个。`;
    const panel = $('md-audit-results'); panel.replaceChildren(); panel.hidden = false;
    if (!data.failed) { panel.textContent = '没有低于阈值的文件。'; return; }
    for (const row of data.rows.filter(row => row.failed)) {
      const button = element('button', 'secondary', `${row.path}（${row.bytes} 字节） · 查看内容`);
      button.type = 'button'; button.addEventListener('click', async () => {
        try {
          const response = await fetch(`/api/md/content?path=${encodeURIComponent(row.path)}`, {cache:'no-store'});
          const result = await response.json(); if (!response.ok) throw new Error(result.error || '读取失败');
          $('md-audit-detail-title').textContent = result.path;
          $('md-audit-detail-note').textContent = result.truncated ? '仅显示前 16000 字节，请到本地打开原文件查看全文。' : `文件大小：${result.bytes} 字节`;
          $('md-audit-content').textContent = result.content || '（空文件）';
          $('md-audit-detail').hidden = false;
        } catch (error) { $('md-audit-message').textContent = `查看失败：${error.message}`; }
      });
      panel.append(button);
    }
  } catch (error) { $('md-audit-message').textContent = `检测失败：${error.message}`; }
});
$('md-kind').addEventListener('change', () => {
  const kind = $('md-kind').value;
  mdSource = 'selected'; mdNames = []; invalidateMd(); $('md-preview').disabled = true;
  $('md-scan').hidden = kind !== 'article';
  $('md-si-queue').hidden = kind !== 'si';
  $('md-kind-hint').textContent = kind === 'review'
    ? '综述不属于结构批次；请拖入或选择一批综述 PDF，输出到 documents/review/md/。'
    : kind === 'si' ? '按待补 SI 名单批量选取 documents/si/ 下未转换的 PDF / DOCX；DOCX 本地转换，图片请核对原件。'
    : '正文可扫描未转换的 PDF，也可拖入或选择文件。';
  $('md-selection').textContent = '尚未指定 PDF；请先选择输入方式。';
});
$('md-si-queue').addEventListener('click', async () => {
  mdSource = 'si_queue'; mdNames = []; $('md-preview').disabled = false;
  $('md-selection').textContent = '按当前待补 SI 名单扫描本地 SI PDF / DOCX（仅顶层）';
  try { await checkMd(); } catch (error) { $('md-message').textContent = `SI 扫描失败：${error.message}`; }
});
$('md-scan').addEventListener('click', async () => {
  mdSource = 'scan'; mdNames = []; $('md-preview').disabled = false;
  $('md-selection').textContent = '扫描正文 PDF 文件夹（仅顶层）';
  try { await checkMd(); } catch (error) { $('md-message').textContent = `扫描失败：${error.message}`; }
});
$('md-preview').addEventListener('click', async () => {
  try { await checkMd(); } catch (error) { $('md-message').textContent = `检查失败：${error.message}`; }
});
$('md-run').addEventListener('click', async event => {
  if (!mdPreview) return;
  const nonDoi = mdNonDoiNames(mdPreview.pending, $('md-kind').value);
  const namingWarning = nonDoi.length ? `\n\n命名提醒：以下文件不符合 DOI 命名格式：\n${nonDoi.join('\n')}\n转换可以继续，但后续 card 提取无法按文件名识别 DOI；建议取消并先改名。` : '';
  if (!confirm(`确认将以下 ${mdPreview.pending.length} 个文件逐个转换？PDF 上传至 MinerU，DOCX 在本地处理。` + `\n\n${mdPreview.pending.join("\n")}` + `\n\n已有 MD 的 ${mdPreview.existing.length} 个文件将跳过，不覆盖。` + namingWarning)) return;
  const button = event.currentTarget; button.disabled = true;
  const panel = $('md-progress'), bar = panel.querySelector('progress'), label = panel.querySelector('span');
  panel.hidden = false; bar.max = mdPreview.pending.length; bar.value = 0;
  $('md-message').textContent = '正在转换…';
  const poll = async () => {
    try {
      const response = await fetch('/api/md-progress', { cache: 'no-store' });
      if (!response.ok) return;
      const state = await response.json();
      bar.value = state.processed;
      label.textContent = `${state.phase === 'running' ? '正在转换' : '转换结束'} ${state.processed}/${state.total || mdPreview.pending.length} · ${state.current}`;
    } catch (_) { /* retry next poll */ }
  };
  const timer = setInterval(poll, 1000);
  try {
    const result = await apiPost('/api/md/run', { kind: $('md-kind').value, source: mdSource, names: mdNames, token: mdPreview.token });
    const success = result.rows.filter(row => row.status === 'success').length;
    const failed = result.rows.filter(row => row.status === 'failed').length;
    $('md-message').textContent = `转换结束：成功 ${success}，失败 ${failed}，已存在 ${result.skipped.length}；日志 ${result.log || '无（全部已有 MD）'}`;
    $('md-results').replaceChildren();
    for (const row of result.rows) {
      const line = document.createElement('p');
      line.textContent = `${row.status === 'success' ? '✓' : row.status === 'skipped' ? '跳过' : '✗'} ${row.pdf_path} → ${row.md_path || row.error}`;
      $('md-results').append(line);
    }
    invalidateMd();
  } catch (error) { $('md-message').textContent = `转换未完成：${error.message}`; }
  finally { clearInterval(timer); await poll(); button.disabled = !mdPreview; }
});

function renderDocumentSiQueue(queue, current = null, newly = []) {
  $('document-card-si-list').replaceChildren(...queue.map(doi => element('li', '', doi)));
  const currentPanel = $('document-card-si-current');
  currentPanel.hidden = current === null;
  if (current !== null) $('document-card-si-current-list').replaceChildren(...current.map(doi => element('li', '', doi)));
  $('document-card-si-message').textContent = current === null
    ? `当前待补 SI：${queue.length} 篇${queue.length ? '，名单如下。' : '。'}`
    : `本次提取需要 SI：${current.length} 篇（其中新加入待补名单 ${newly.length} 篇）；当前待补共 ${queue.length} 篇。`;
  $('document-card-to-si').disabled = !queue.length;
}
$('document-card-si-refresh').addEventListener('click', async () => {
  try { await refreshSiQueue(); }
  catch (error) { $('document-card-si-message').textContent = `刷新名单失败：${error.message}`; }
});
async function refreshSiQueue() {
  const data = await apiPost('/api/si/queue', {});
  $('download-si-list').replaceChildren(...data.dois.map(doi => element('li', '', doi)));
  renderDocumentSiQueue(data.dois);
  return data.dois;
}
$('download-si-refresh').addEventListener('click', async () => {
  try { const dois = await refreshSiQueue(); $('download-message').textContent = `待补 SI：${dois.length} 篇，请检查后预览。`; }
  catch (error) { $('download-message').textContent = error.message; }
});
$('document-card-to-si').addEventListener('click', async () => {
  document.querySelector('input[name="download-source"][value="si_queue"]').click();
  await refreshSiQueue();
  $('literature-download').scrollIntoView({behavior: 'smooth'});
});
let siPreview = null;
$('si-preview').addEventListener('click', async () => {
  siPreview = null; $('si-run').disabled = true;
  try {
    const data = await apiPost('/api/si/preview', {});
    siPreview = data;
    $('si-extraction-list').replaceChildren(...data.rows.map(row => element('div', 'export-result', `${row.doi} · ${row.si_paths.join(', ')} · ${row.card_path}`)));
    $('si-message').textContent = `找到 ${data.count} 篇已有 SI、仍需补充的正文 card。`;
    $('si-run').disabled = !data.count;
  } catch (error) { $('si-message').textContent = `扫描失败：${error.message}`; }
});
$('si-run').addEventListener('click', async () => {
  if (!siPreview) return;
  const dois = siPreview.rows.map(row => row.doi);
  if (!confirm(`确认逐个补充提取 ${dois.length} 篇？原 card 将先备份。\n${dois.join('\n')}`)) return;
  $('si-run').disabled = true; $('si-message').textContent = '正在补充提取；请保持页面打开…';
  const panel = $('si-progress'), bar = panel.querySelector('progress'), label = panel.querySelector('span');
  panel.hidden = false; bar.max = dois.length || 1; bar.value = 0;
  label.textContent = `\u51c6\u5907\u8865\u5145 0/${dois.length}`;
  const poll = async () => {
    try {
      const response = await fetch('/api/card-progress?kind=si', {cache: 'no-store'});
      if (!response.ok) return;
      const state = await response.json();
      bar.max = state.total || dois.length || 1;
      bar.value = Math.min(state.processed, bar.max);
      label.textContent = `${state.phase === 'running' ? '\u6b63\u5728\u8865\u5145' : '\u8865\u5145\u7ed3\u675f'} ${state.processed}/${state.total || dois.length} \u00b7 ${state.current || (state.phase === 'running' ? '\u6b63\u5728\u51c6\u5907\u4e0b\u4e00\u7bc7' : state.error || '')}`;
    } catch (_) { /* retry next poll */ }
  };
  const timer = setInterval(poll, 1000);
  try {
    const result = await apiPost('/api/si/run', {token: siPreview.token, dois, timeout: Number($('si-timeout').value)});
    $('si-message').textContent = `完成：成功 ${result.succeeded}，失败 ${result.failed}；日志与备份：${result.log_dir}`;
    $('si-extraction-list').replaceChildren(...result.rows.map(row => element('div', 'export-result', `${row.doi} · ${row.status} · ${row.detail || row.backup}`)));
    siPreview = null; refresh();
  } catch (error) { $('si-message').textContent = `补充提取失败：${error.message}`; $('si-run').disabled = false; }
  finally { clearInterval(timer); await poll(); }
});

// Model configuration is shared by document, review and SI extraction.
async function refreshModelSettings() {
  try {
    const response = await fetch('/api/model/status', {cache: 'no-store'});
    const data = await response.json();
    $('model-provider').value = data.provider;
    $('model-url').value = data.base_url || '';
    $('model-name').value = data.model || '';
    $('model-message').textContent = data.provider === 'api'
      ? `API 模式：${data.model}；密钥${data.key_configured ? '已保存（不回显）' : '未保存（本地服务可留空）'}`
      : '当前使用 Codex CLI；不需要配置 API。';
  } catch (_) { $('model-message').textContent = '无法读取模型配置'; }
}
$('model-save').addEventListener('click', async () => {
  try {
    const data = await apiPost('/api/model/save', {provider: $('model-provider').value,
      base_url: $('model-url').value, model: $('model-name').value, key: $('model-key').value});
    $('model-key').value = '';
    $('model-message').textContent = `已保存：${data.provider === 'api' ? `API / ${data.model}` : 'Codex CLI'}。更换模型可能导致提取效果变化。`;
  } catch (error) { $('model-key').value = ''; $('model-message').textContent = `保存失败：${error.message}`; }
});
$('model-test').addEventListener('click', async () => {
  $('model-message').textContent = '正在测试连接…';
  try { const data = await apiPost('/api/model/test', {}); $('model-message').textContent = `连接成功：${data.model}；仍需以真实卡片测试提取质量。`; }
  catch (error) { $('model-message').textContent = `连接失败：${error.message}`; }
});
refreshModelSettings();

// Render an offline Markdown subset. Raw HTML is always displayed as text.
function renderGuideMarkdown(markdown, target) {
  target.replaceChildren();
  let list = null, listType = '', code = null, paragraph = null;
  const appendText = (parent, text) => {
    for (const part of text.split(/(`[^`]+`|\*\*[^*]+\*\*)/g)) {
      if (!part) continue;
      if (part.startsWith('`') && part.endsWith('`')) parent.append(element('code', '', part.slice(1, -1)));
      else if (part.startsWith('**') && part.endsWith('**')) parent.append(element('strong', '', part.slice(2, -2)));
      else parent.append(document.createTextNode(part));
    }
  };
  for (const line of markdown.replace(/\r\n?/g, '\n').split('\n')) {
    const trimmed = line.trim();
    if (trimmed.startsWith('```')) {
      if (code) code = null;
      else { list = null; listType = ''; paragraph = null; const pre = element('pre'); code = element('code'); pre.append(code); target.append(pre); }
      continue;
    }
    if (code) { code.textContent += line + '\n'; continue; }
    if (!trimmed) { list = null; listType = ''; paragraph = null; continue; }
    const heading = /^(#{1,6})\s+(.+)$/.exec(trimmed);
    if (heading) {
      list = null; listType = ''; paragraph = null;
      const title = element('h' + heading[1].length); appendText(title, heading[2]); target.append(title);
      continue;
    }
    const item = /^(\d+\.|[-*])\s+(.+)$/.exec(trimmed);
    if (item) {
      paragraph = null;
      const tag = item[1] === '-' || item[1] === '*' ? 'ul' : 'ol';
      if (!list || listType !== tag) { list = element(tag); listType = tag; target.append(list); }
      const li = element('li'); appendText(li, item[2]); list.append(li);
      continue;
    }
    if (list && /^\s+\S/.test(line)) {
      const li = list.lastElementChild;
      li.append(document.createElement('br'));
      appendText(li, trimmed);
    } else {
      list = null; listType = '';
      if (!paragraph) { paragraph = element('p'); target.append(paragraph); }
      else paragraph.append(document.createElement('br'));
      appendText(paragraph, trimmed);
    }
  }
}

async function loadGuide() {
  const name = 'manual_web.md';
  $('guide-title').textContent = '使用说明';
  $('guide-path').textContent = 'docs/' + name;
  $('guide-message').textContent = '正在读取…';
  $('guide-content').textContent = '';
  try {
    const response = await fetch('/api/docs/' + name, {cache: 'no-store'});
    if (!response.ok) throw new Error('HTTP ' + response.status);
    const text = await response.text();
    renderGuideMarkdown(text, $('guide-content'));
    $('guide-message').textContent = '';
  } catch (error) {
    $('guide-message').textContent = '读取失败：' + error.message + '。请重启 app/server.py 后再试。';
  }
}
$('guide-refresh').addEventListener('click', loadGuide);











