// The stored report belongs to one revision. Filtering never reruns today's
// profile on yesterday's model or changes the denominators in the summary.
const number = new Intl.NumberFormat('it-IT', { maximumFractionDigits: 1 });
const fmt = n => number.format(n);
const pageSize = 30;

const symbols = {
  download: 'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
  close: 'M6 6l12 12M6 18 18 6',
  focus: 'M9 3H5a2 2 0 0 0-2 2v4m12-6h4a2 2 0 0 1 2 2v4M9 21H5a2 2 0 0 1-2-2v-4m12 6h4a2 2 0 0 0 2-2v-4M12 7l4.5 2.5v5L12 17l-4.5-2.5v-5zM7.5 9.5 12 12l4.5-2.5M12 12v5',
  search: 'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0m-2 5 6 6',
  next: 'M9 6l6 6-6 6',
  prev: 'M15 6l-6 6 6 6',
  warning: 'M12 3 2 20h20L12 3zm0 6v4m0 3v.3',
  check: 'M5 12l4.5 4.5 9-10',
};
const icon = name => `<svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="${symbols[name]}"/></svg>`;

function node(tag, cls, label) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (label != null) n.textContent = label;
  return n;
}

function meter(passed, total) {
  const bar = node('progress');
  bar.max = total || 1;
  bar.value = passed;
  bar.setAttribute('aria-hidden', 'true');
  return bar;
}

function renderReport(host, revision, report, focus) {
  const { rules, issues, total, passed, percent, failed, affected } = report;
  const get = selector => host.querySelector(selector);
  const byId = new Map(rules.map(r => [r.id, r]));
  const sources = new Map((revision.links || []).map(l => [l.key, l.name]));
  const sourceName = source => source ? sources.get(source) || source : 'Modello principale';
  host.innerHTML = `
    <div class="qc-summary">
      <div class="qc-grade"><strong></strong><div><span></span></div></div>
      <div class="qc-metric"><strong></strong>Campi mancanti</div>
      <div class="qc-metric"><strong></strong>Elementi da completare</div>
    </div>
    <div class="qc-note">
      <span></span>
      <span>Controllo dei dati acquisiti in questa versione. La conformità IFC richiede una verifica separata.</span>
    </div>
    <div class="qc-layout">
      <aside class="qc-rules" aria-label="Filtra per controllo">
        <h3>Controlli</h3>
        <div></div>
      </aside>
      <section class="qc-main" aria-label="Risultati">
        <div class="qc-filters">
          <label>${icon('search')}<input type="search" placeholder="Nome, piano, ID o modello" aria-label="Cerca per nome, piano, ID o modello"></label>
          <select class="qc-class" aria-label="Classe IFC"><option value="">Tutte le classi</option></select>
          <select class="qc-field" aria-label="Controllo"><option value="">Tutti i controlli</option></select>
          <button class="qc-reset" hidden>Azzera filtri</button>
        </div>
        <div class="qc-scroll" tabindex="0" aria-label="Elenco degli elementi">
          <table aria-label="Elementi con dati mancanti">
            <thead><tr><th>Elemento</th><th>Classe e piano</th><th>Campi mancanti</th><th aria-label="Mostra sul modello"></th></tr></thead>
            <tbody></tbody>
          </table>
          <div class="qc-empty"></div>
        </div>
        <div class="qc-pages">
          <span role="status"></span>
          <button aria-label="Pagina precedente">${icon('prev')}</button>
          <button aria-label="Pagina successiva">${icon('next')}</button>
        </div>
      </section>
    </div>`;
  get('.qc-grade strong').textContent = total ? fmt(percent) + '%' : '—';
  get('.qc-grade span').textContent = `${fmt(passed)} campi compilati su ${fmt(total)}`;
  get('.qc-grade div').append(meter(passed, total));
  get('.qc-metric strong').textContent = fmt(failed);
  const affectedCount = get('.qc-metric:last-child strong');
  affectedCount.textContent = fmt(affected);
  affectedCount.append(node('small', '', ' / ' + fmt(revision.count)));
  get('.qc-note span').textContent = 'Profilo · ' + report.profile;
  if (revision.warnings?.length || revision.links?.some(l => !l.loaded)) {
    const warning = node('div', 'qc-warning');
    warning.innerHTML = icon('warning');
    warning.append('I dati potrebbero essere parziali. Controlla gli avvisi della versione.');
    get('.qc-note').append(warning);
  }

  const search = get('input'), cls = get('.qc-class'), field = get('.qc-field');
  const clear = get('.qc-reset'), table = get('table'), empty = get('.qc-empty');
  const [prev, next] = host.querySelectorAll('.qc-pages button');
  for (const value of [...new Set(issues.map(i => i.ifcClass))].sort()) {
    cls.add(new Option(value, value));
  }
  const tabs = new Map();
  function ruleButton(id, title, missing) {
    const button = node('button', 'qc-rule');
    button.append(node('span', '', title), node('b', missing ? 'qc-count' : '', fmt(missing)));
    button.onclick = () => {
      field.value = field.value === id ? '' : id;
      filter();
    };
    get('.qc-rules div').append(button);
    tabs.set(id, button);
    return button;
  }
  ruleButton('', 'Tutti i controlli', failed);
  for (const rule of rules) {
    const missing = rule.total - rule.passed;
    const button = ruleButton(rule.id, rule.label, missing);
    const scope = rule.classes?.length ? rule.classes.join(', ') : 'Tutte le classi';
    button.title = `${rule.field} · ${scope}`;
    const status = rule.total ? `${fmt(rule.passed)} su ${fmt(rule.total)} compilati` : 'Nessun elemento applicabile';
    button.append(node('small', '', status), meter(rule.passed, rule.total));
    field.add(new Option(`${rule.label} · ${fmt(missing)} mancanti`, rule.id));
  }

  function row(item) {
    const tr = node('tr');
    const name = item.name || 'Senza nome';
    const identity = node('td');
    identity.append(node('strong', '', name), node('small', 'qc-guid', item.guid || item.uid));
    if (item.source) identity.append(node('small', 'qc-link', sourceName(item.source)));
    identity.title = [name, item.guid, item.uid, sourceName(item.source)].filter(Boolean).join('\n');
    const category = node('td');
    category.append(node('span', '', item.ifcClass || '—'), node('small', '', item.level || 'Piano assente'));
    const fields = node('td');
    for (const id of item.missing) {
      const rule = byId.get(id);
      const badge = node('span', 'qc-tag', rule?.label || id);
      badge.title = rule?.field || id;
      fields.append(badge);
    }
    const action = node('td'), button = node('button', 'qc-focus');
    button.innerHTML = icon('focus');
    button.disabled = !focus;
    button.title = focus ? 'Mostra nel modello' : 'Anteprima non disponibile';
    button.setAttribute('aria-label', button.title + ' · ' + name);
    button.onclick = () => {
      host.closest('dialog').close();
      focus(item.key);
    };
    action.append(button);
    tr.append(identity, category, fields, action);
    return tr;
  }

  let records, start, timeout;
  function page(offset) {
    start = offset;
    const visible = records.slice(start, start + pageSize);
    get('tbody').replaceChildren(...visible.map(row));
    get('.qc-scroll').scrollTop = 0;
    table.hidden = !records.length;
    empty.hidden = !!records.length;
    if (!records.length) {
      const text = !total ? 'Nessun controllo applicabile a questa versione.'
        : !issues.length ? 'Tutti i campi richiesti sono compilati.'
        : 'Nessun elemento da completare con questi filtri.';
      empty.innerHTML = icon(!total || issues.length ? 'search' : 'check');
      empty.append(text);
    }
    prev.disabled = !start;
    next.disabled = start + pageSize >= records.length;
    get('.qc-pages span').textContent = records.length
      ? `${fmt(start + 1)}–${fmt(start + visible.length)} di ${fmt(records.length)} ${records.length === 1 ? 'elemento' : 'elementi'}`
      : '0 elementi';
  }
  function filter() {
    clearTimeout(timeout);
    const query = search.value.trim().toLowerCase();
    for (const [id, button] of tabs) button.setAttribute('aria-pressed', String(id === field.value));
    const selected = field.value, category = cls.value;
    clear.hidden = !(query || selected || category);
    records = clear.hidden ? issues : issues.filter(i =>
      (!category || i.ifcClass === category) && (!selected || i.missing.includes(selected)) &&
      (!query || [i.name, i.uid, i.guid, i.level, sourceName(i.source)].join(' ').toLowerCase().includes(query)));
    page(0);
  }
  next.onclick = () => page(start + pageSize);
  prev.onclick = () => page(start - pageSize);
  search.oninput = () => {
    clearTimeout(timeout);
    timeout = setTimeout(filter, 130);
  };
  cls.onchange = field.onchange = filter;
  clear.onclick = () => {
    search.value = cls.value = field.value = '';
    filter();
    search.focus();
  };
  filter();
}

export function openScreener(revision, focus) {
  const url = '/api/exports/' + encodeURIComponent(revision.id) + '/quality';
  const dialog = node('dialog', 'qc-dialog');
  dialog.setAttribute('aria-labelledby', 'qc-title');
  dialog.innerHTML = `
    <div class="qc-head">
      <div><h2 id="qc-title">Completezza dei dati IFC</h2><p></p></div>
      <a download class="qc-csv" aria-label="Scarica report CSV" hidden>${icon('download')}<span>Scarica CSV</span></a>
      <button class="qc-close" aria-label="Chiudi" autofocus>${icon('close')}</button>
    </div>
    <div class="qc-body"></div>`;
  dialog.querySelector('.qc-head p').textContent = `${revision.name} · Versione ${revision.version}`;
  const csv = dialog.querySelector('.qc-csv'), host = dialog.querySelector('.qc-body');
  csv.href = url + '.csv';
  dialog.querySelector('.qc-close').onclick = () => dialog.close();
  dialog.onclick = event => {
    if (event.target === dialog) dialog.close();
  };
  const controller = new AbortController();
  dialog.onclose = () => {
    controller.abort();
    dialog.remove();
  };
  document.body.append(dialog);
  dialog.showModal();
  async function load() {
    const status = node('div', 'qc-empty', 'Caricamento dei controlli…');
    status.setAttribute('role', 'status');
    host.replaceChildren(status);
    try {
      const response = await fetch(url, { signal: controller.signal });
      if (!response.ok) throw Error(response.status);
      const data = await response.json();
      if (!dialog.open) return;
      renderReport(host, revision, data, focus);
      csv.hidden = false;
    } catch (error) {
      if (controller.signal.aborted) return;
      status.textContent = 'Impossibile caricare il report di questa versione.';
      const retry = node('button', 'qc-reset', 'Riprova');
      retry.onclick = load;
      status.append(retry);
      host.replaceChildren(status);
    }
  }
  load();
}
