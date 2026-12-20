// IFSee dashboard. Everything comes from the local service, including the viewer.
const $ = id => document.getElementById('if-' + id);
const icons = {
  layers: '<path d="m2 7 10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5"/>',
  down: '<path d="m6 9 6 6 6-6"/>',
  right: '<path d="m9 6 6 6-6 6"/>',
  close: '<path d="m6 6 12 12M18 6 6 18"/>',
  help: '<circle cx="12" cy="12" r="9.5"/><path d="M9.4 9a2.6 2.6 0 1 1 3.6 2.4c-.8.4-1 1-1 2.4M12 17h.01"/>',
  reload: '<path d="M21 10a9 9 0 0 0-15.1-4.7L3 8m0-5v5h5M3 14a9 9 0 0 0 15.1 4.7L21 16m0 5v-5h-5"/>',
  history: '<path d="M3 10a9 9 0 1 1 1 7M2 5v5h5m5-3v5l3 2"/>',
  box: '<path d="M3 7 12 2l9 5v10l-9 5-9-5zM3 7l9 5 9-5M12 12v10"/>',
  database:'<ellipse cx="12" cy="5" rx="8.5" ry="3"/><path d="M3.5 5v14c0 4 17 4 17 0V5M3.5 12c0 4 17 4 17 0"/>',
  download: '<path d="M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5"/>',
  file: '<path d="M6 2h8l5 5v15H5V2zm7 0v6h6M9 13h6M9 17h4"/>',
  links: '<path d="m9 15 6-6m-1 6-3.7 3.7a4.95 4.95 0 0 1-7-7L7 8m10 8 3.7-3.7a4.95 4.95 0 0 0-7-7L10 9"/>',
  people: '<circle cx="9" cy="7.5" r="3.5"/><path d="M2 20v-1a6 5 0 0 1 6-5h2a6 5 0 0 1 6 5v1M16 4.5a3.5 3.5 0 0 1 0 6.5m2 3.5a6 5 0 0 1 4 5.5"/>',
  timer: '<circle cx="12" cy="14" r="7.8"/><path d="M10 2h4M12 6V2m6 6 2-2M12 14l3-3"/>',
  warning: '<path d="M10.4 4a1.8 1.8 0 0 1 3.2 0l8 14a1.8 1.8 0 0 1-1.6 2.7H4A1.8 1.8 0 0 1 2.4 18zM12 9v4m0 4h.01"/>',
  checklist: '<rect x="3" y="3" width="18" height="18" rx="3"/><path d="m6.4 9 1.2 1.3 2.5-2.8M14 9h3.5m-11 6 1.2 1.3 2.5-2.8M14 15h3.5"/>',
  spinner: '<path d="M21 12a9 9 0 1 1-9-9"/>'
};
const icon = key => `<svg class="if-ico${key === 'spinner' ? ' if-spin' : ''}" aria-hidden="true" viewBox="0 0 24 24">${icons[key]}</svg>`;
for (const node of document.querySelectorAll('[data-icon]')) node.outerHTML = icon(node.dataset.icon);
const esc = text => String(text ?? '').replaceAll('&', '&amp;').replaceAll('<', '&lt;')
  .replaceAll('>', '&gt;').replaceAll('"', '&quot;').replaceAll("'", '&#39;');
const num = n => Number(n ?? 0).toLocaleString('it-IT');
const duration = seconds => {
  if (seconds == null) return '—';
  return Number(seconds).toLocaleString('it-IT', { minimumFractionDigits:2, maximumFractionDigits:seconds < 0.1 ? 3 : 2 });
};
const sec = seconds => seconds == null ? '—' : duration(seconds) + ' s';
const size = bytes => {
  if (bytes == null) return '—';
  const i = Math.min(3, Math.floor(Math.log(Math.max(bytes, 1)) / Math.log(1024)));
  return num(+(bytes / 1024 ** i).toFixed(2)) + ' ' + ['B','KiB','MiB','GiB'][i];
};
const dateTime = iso => new Date(iso).toLocaleString('it-IT',{dateStyle:'medium',timeStyle:'medium'});
const clock = iso => new Date(iso).toLocaleTimeString('it-IT',{timeStyle:'medium'});
function day(iso){
  const parse = value => value.toLocaleDateString('it-IT');
  const value = new Date(iso), today = new Date();
  if (parse(value) === parse(today)) return 'Oggi';
  today.setDate(today.getDate()-1);
  if (parse(value) === parse(today)) return 'Ieri';
  return value.toLocaleDateString('it-IT',{day:'numeric',month:'short',year:'numeric'});
}
const revision = r => `V${String(Number(r.version)).padStart(2,'0')}`;
const links = r => r.links || [];
const loaded = r => links(r).filter(l => l.loaded).length;
const partial = r => Boolean(r.warnings?.length || links(r).length !== loaded(r));
const mode = {
  full:'Completa', incremental:'Incrementale',
  reused:'Versione invariata', rebuilt:'Ricostruzione di sicurezza'
};
const endpoint = (r, name) => '/api/exports/' + encodeURIComponent(r.id) + '/' + name;
let items = [], errors = [], active = [], selectedId, modelId = '', activeAt = 0;
let pendingPoll = false, timer, lastData = '', toastTimer;
let preview = null, previewRequest = null;
const downloads = new Map();
const current = () => items.find(r => r.id === selectedId);
const filtered = () => modelId ? items.filter(r => r.modelId === modelId) : items;

async function fetchOK(url, options = {}){
  const res = await fetch(url,{cache:'no-store',...options});
  if (!res.ok){
    let message;
    if (res.headers.get('content-type')?.includes('application/json')){
      const body = await res.json();
      message = body.message || body.error || body.detail;
    }
    throw new Error(message || `Errore HTTP ${res.status}`);
  }
  return res;
}
function notify(text, error=false){
  const toast = $('toast');
  clearTimeout(toastTimer);
  toast.hidden = false;
  toast.classList.toggle('error', error);
  toast.textContent = text;
  toastTimer = setTimeout(() => toast.hidden = true, error ? 8000 : 3500);
}
function models(){
  const grouped = new Map();
  for (const item of items) if (!grouped.has(item.modelId)) grouped.set(item.modelId, item.name);
  $('model-count').textContent = `${num(grouped.size)} ${grouped.size === 1 ? 'modello' : 'modelli'}`;
  if (!grouped.has(modelId)) modelId = '';
  const entries = [...grouped].sort((a,b) => a[1].localeCompare(b[1], 'it'));
  const seen = new Map();
  const options = entries.map(([id,name]) => {
    const idx = (seen.get(name) || 0) + 1;
    seen.set(name, idx);
    return new Option(idx === 1 ? name : name + ' (' + idx + ')', id);
  });
  $('model').replaceChildren(new Option('Tutti i modelli',''), ...options);
  $('model').value = modelId;
}
function list(){
  const records = filtered();
  const focused = document.activeElement?.dataset?.record;
  $('count').textContent = num(records.length);
  let prev = '';
  const html = records.map(r => {
    const title = day(r.createdAt);
    const heading = title === prev ? '' : `<h3 class="if-day">${title}</h3>`;
    prev = title;
    return `${heading}<button class="if-item" data-record="${esc(r.id)}" title="${esc(r.name)} · ${dateTime(r.createdAt)}">
      <span class="if-list-name"><span>${esc(r.name)}</span><span class="if-version">${revision(r)}</span></span>
      <span class="if-list-info"><time>${clock(r.createdAt)}</time>
      ${r.workshared ? '<span title="Worksharing" aria-label="Worksharing">'+icon('people')+'</span>' : ''}
      ${links(r).length ? '<span title="Link Revit" aria-label="Con collegamenti">'+icon('links')+'</span>' : ''}
      ${partial(r) ? '<span class="if-warn-dot" title="Modello con avvisi" aria-label="Con avvisi">'+icon('warning')+'</span>' : ''}
      <span class="if-timing" title="Revit → DB">${icon('timer')}${sec(r.seconds)}</span></span>
    </button>`;
  }).join('');
  $('list').innerHTML = html || '<p class="if-placeholder">Nessuna versione esportata.</p>';
  for (const el of $('list').querySelectorAll('[data-record]')) {
    if (el.dataset.record === focused) el.focus({preventScroll:true});
  }
}
// Each stage has its own denominator. Only the clocks advance between server samples.
const jobAreas = [$('active'), $('mobile-active')];
const jobTemplate = $('job').content;
jobTemplate.querySelector('[data-icon]').outerHTML = icon('timer');
function stopwatch(seconds){
  const s = Math.max(0, Math.floor(seconds));
  const pad = n => String(n).padStart(2,'0');
  return (s >= 3600 ? Math.floor(s/3600) + ':' : '') + pad(Math.floor(s/60)%60) + ':' + pad(s%60);
}
function jobCard(card, job){
  const {done, total, detail, idleSeconds} = job;
  const phase = job.phase || 'Sincronizzazione';
  const hasDone = Number.isSafeInteger(done) && done >= 0;
  const known = hasDone && Number.isSafeInteger(total) && total > 0 && done <= total;
  const name = card.querySelector('strong');
  name.textContent = name.title = job.name || '';
  const label = card.querySelector('.if-stage span');
  if (label.textContent !== phase) label.textContent = phase;
  card.querySelector('.if-stage b').textContent = known ? Math.floor(100 * done / total) + '%' : '';
  const track = card.querySelector('.if-track');
  track.setAttribute('aria-label', name.textContent + ' · ' + phase);
  const counts = card.querySelector('.if-counts');
  counts.hidden = !known && !(hasDone && done > 0);
  if (known){
    const left = total - done;
    counts.firstElementChild.textContent = `${num(done)} di ${num(total)} ${total === 1 ? 'elemento' : 'elementi'}`;
    counts.lastElementChild.textContent = left === 1 ? '1 rimanente' : num(left) + ' rimanenti';
    track.setAttribute('aria-valuemax', total);
    track.setAttribute('aria-valuenow', done);
    track.setAttribute('aria-valuetext', `${counts.firstElementChild.textContent}, ${counts.lastElementChild.textContent} in questa fase`);
    track.firstElementChild.style.width = (100 * done / total) + '%';
  } else {
    counts.firstElementChild.textContent = counts.hidden ? '' : done === 1 ? '1 elemento elaborato' : num(done) + ' elementi elaborati';
    counts.lastElementChild.textContent = '';
    for (const attr of ['aria-valuemax', 'aria-valuenow', 'aria-valuetext']) track.removeAttribute(attr);
    track.firstElementChild.style.width = '';
  }
  const info = card.querySelector('.if-detail');
  info.hidden = !detail;
  info.textContent = info.title = detail || '';
  const last = card.querySelector('.if-last-update');
  last.hidden = !Number.isFinite(idleSeconds) || idleSeconds <= 30;
  last.textContent = last.hidden ? '' : 'Ultimo aggiornamento ' + num(Math.floor(idleSeconds)) + ' s fa';
  track.classList.toggle('is-stale', !last.hidden);
}
function renderJobs(jobs){
  active = jobs;
  activeAt = performance.now();
  for (const area of jobAreas){
    area.hidden = !active.length;
    while (area.childElementCount > active.length) area.lastElementChild.remove();
    active.forEach((job, index) => {
      if (!area.children[index]) area.append(jobTemplate.cloneNode(true));
      jobCard(area.children[index], job);
    });
  }
  $('empty-title').textContent = active.length ? 'Sincronizzazione in corso' : 'Prima sincronizzazione';
  $('empty-desc').hidden = active.length > 0;
}
function status(data){
  renderJobs(data.active || []);
  const nextErrors = data.errors || [];
  if (JSON.stringify(errors) !== JSON.stringify(nextErrors)){
    errors = nextErrors;
    const buttons = errors.map((err,i) => `<button class="if-fail" data-error="${i}">
      <strong>${esc(err.name)}</strong><span>${err.createdAt ? clock(err.createdAt) + ' · ' : ''}Esportazione fallita · Dettagli</span></button>`).join('');
    $('errors').innerHTML = errors.length < 2 ? buttons :
      `<details><summary>${num(errors.length)} esportazioni fallite</summary>${buttons}</details>`;
  }
  $('mobile-status').textContent = !errors.length ? '' :
    errors.length === 1 ? '1 errore nel registro' : `${num(errors.length)} errori nel registro`;
  tick();
}
function tick(){
  const delta = (performance.now() - activeAt) / 1000;
  active.forEach((job, index) => {
    const total = 'Totale ' + stopwatch(Number(job.elapsed || 0) + delta);
    const stage = Number.isFinite(job.stageSeconds) ? 'Fase ' + stopwatch(job.stageSeconds + delta) : '';
    for (const area of jobAreas){
      const clocks = area.children[index].querySelector('.if-clocks');
      if (clocks.children[1].textContent !== total) clocks.children[1].textContent = total;
      if (clocks.children[2].textContent !== stage) clocks.children[2].textContent = stage;
    }
  });
  if (downloads.has(selectedId)){
    const run = (performance.now() - downloads.get(selectedId)) / 1000;
    $('download').lastElementChild.textContent = `IFC · ${run.toFixed(1).replace('.',',')} s`;
  }
}
function connected(online){
  $('server').className = 'if-server ' + (online ? 'online' : 'offline');
  $('server').lastElementChild.textContent = online ? 'Server locale' : 'Server offline';
  $('alert').hidden = online;
  if (!online){
    $('alert').textContent = 'Nessuna connessione al servizio IFSee. Avvia il server locale per aggiornare il registro.';
    renderJobs([]);
    $('mobile-status').textContent = '';
  }
}
async function poll(manual=false){
  clearTimeout(timer);
  if (pendingPoll) return;
  pendingPoll = true;
  if (manual) $('refresh').innerHTML = icon('spinner');
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 30000);
  try {
    const data = await (await fetchOK('/api/exports',{signal:controller.signal})).json();
    connected(true);
    status(data);
    const raw = JSON.stringify(data.exports);
    if (raw !== lastData || manual){
      const followed = !selectedId || (filtered()[0]?.id === selectedId &&
        !document.querySelector('dialog[open]') && !downloads.size && !document.fullscreenElement);
      items = data.exports;
      models();
      list();
      const available = filtered();
      const pick = !followed && available.find(item => item.id === selectedId) || available[0];
      if (pick) select(pick);
      else clearSelection();
      lastData = raw;
    }
    if (manual) notify('Cronologia aggiornata');
  } catch (error) {
    connected(false);
    console.error(error);
  } finally {
    clearTimeout(timeout);
    pendingPoll = false;
    $('refresh').innerHTML = icon('reload');
    timer = setTimeout(poll, active.length || downloads.size ? 1200 : (document.hidden ? 15000 : 4000));
  }
}

function releasePreview(){
  previewRequest?.abort();
  preview?.destroy();
  preview = null;
}
function clearSelection(){
  releasePreview();
  selectedId = undefined;
  $('empty').hidden = false;
  $('selected').hidden = true;
}
async function showPreview(r){
  releasePreview();
  const controller = previewRequest = new AbortController();
  const host = document.getElementById('viewer');
  host.innerHTML = '<div class="if-view-message">'+icon('spinner')+'Caricamento anteprima…</div>';
  try {
    const [{createViewer}, data] = await Promise.all([
      import('./viewer.js'),
      fetchOK(endpoint(r,'preview'),{signal:controller.signal}).then(res => res.json())
    ]);
    if (controller.signal.aborted) return;
    preview = createViewer(host, data);
  } catch (e) {
    if (controller.signal.aborted) return;
    host.innerHTML = `<div class="if-view-message">${icon('warning')}<b>Anteprima non disponibile</b>
      <span>${esc(e.message)}</span><button class="if-btn if-secondary">Riprova</button></div>`;
    host.querySelector('button').onclick = () => showPreview(r);
  }
}
function metric(glyph, label, value, compact=false){
  return `<span class="if-metric"><span>${icon(glyph)}</span><span>
    <span class="if-label">${label}</span><strong class="if-bignum${compact?' if-soon':''}">${value}</strong></span></span>`;
}
function select(r){
  const changed = selectedId !== r.id;
  selectedId = r.id;
  $('empty').hidden = true;
  $('selected').hidden = false;
  for (const el of $('list').querySelectorAll('[data-record]')){
    const on = el.dataset.record === selectedId;
    el.classList.toggle('selected', on);
    el.setAttribute('aria-current', on ? 'true' : 'false');
  }
  $('meta').innerHTML = `<span class="if-version">${revision(r)}</span>
    <time>${dateTime(r.createdAt)}</time>
    <span class="if-dot"></span><span class="if-tag">${r.workshared ? icon('people')+'Worksharing' : icon('file')+'Non condiviso'}</span>
    ${r.demo ? '<span class="if-demo">Demo</span>' : ''}`;
  $('name').textContent = r.name;
  $('name').title = r.name;
  document.title = `${r.name} · ${revision(r)} · IFSee`;
  const q = r.quality || {};
  $('score').className = q.total ? (q.failed ? 'gaps' : 'good') : '';
  $('score').textContent = q.total ? num(q.percent)+'%' : '—';
  $('check').title = q.total ? `Completezza IFC · ${num(q.passed)} di ${num(q.total)} campi compilati` : 'Completezza IFC';
  $('warning').hidden = !partial(r);
  if (partial(r)){
    $('warning').innerHTML = icon('warning') +
      (links(r).length > loaded(r) ? 'Esportazione parziale. Alcuni link Revit non sono caricati.' : 'Controlla gli avvisi prima di utilizzare questa versione.') + icon('right');
  }
  $('metrics').innerHTML =
    metric('timer','Revit → DB', duration(r.seconds)+' <small>s</small>') +
    metric('file','Pubblicazione IFC', r.ifcSeconds == null ? 'Su richiesta' : duration(r.ifcSeconds)+' <small>s</small>',r.ifcSeconds == null) +
    metric('box','Elementi', num(r.count)) +
    metric('links','Link caricati',links(r).length ? num(loaded(r))+' <small>/ '+num(links(r).length)+'</small>' : '0');
  $('changes').innerHTML = [['added','Nuovi'],['modified','Modificati'],['removed','Esclusi'],['unchanged','Invariati']]
    .map(([k,label]) => `<span class="if-change is-${k}"><i></i><strong>${num(r[k])}</strong>${label}</span>`).join('');
  updateDownload();
  if (changed) showPreview(r);
}
function modal(title, html){
  $('dialog-title').textContent = title;
  $('dialog-content').innerHTML = html;
  $('dialog').showModal();
  $('dialog').scrollTop = 0;
}
const rows = entries => '<dl>' + entries.map(([key,v]) =>
  `<div><dt>${esc(key)}</dt><dd>${esc(v)}</dd></div>`).join('') + '</dl>';
function details(){
  const r = current();
  if (!r) return;
  const pk = links(r);
  modal('Dettagli · ' + revision(r),
    `<h3>${esc(r.name)}</h3>
     ${r.warnings?.length ? '<ul class="if-notes">'+r.warnings.map(msg => '<li>'+esc(msg)+'</li>').join('')+'</ul>' : ''}
     ${rows([['Inizio',dateTime(r.startedAt)],['Completamento',dateTime(r.createdAt)],
       ...(r.mode ? [['Scrittura RocksDB',mode[r.mode] || r.mode]] : []),
       ...(r.revitVersion ? [['Revit',r.revitVersion]] : []),
       ['Worksharing',r.detached?'Scollegato dal centrale':r.workshared?'Attivo':'Non attivo'],
       ...(r.unsaved != null ? [['Modifiche non salvate',r.unsaved?'Sì':'No']] : []),
       ['Revisione Revit',r.revision || '—'],
       ['Identificativo modello',r.modelId]])}
     <h3>Durata e dimensioni</h3>
     ${rows([['Acquisizione Revit',sec(r.captureSeconds)],['Scrittura nel database',sec(r.dbSeconds)],
         ['Totale Revit → DB',sec(r.seconds)],['Pubblicazione IFC',r.ifcSeconds == null ? 'Su richiesta' : sec(r.ifcSeconds)],
         ['Dimensione IFC',size(r.ifcBytes)]])}
     <p>${r.demo ? 'La demo usa dati sintetici e non misura il lavoro in Revit. ' : ''}La pubblicazione avviene al primo download della versione e ha un tempo separato.</p>
     ${Array.isArray(r.stages) && r.stages.length ? '<h3>Tempi per fase dopo Revit</h3>' +
       rows(r.stages.map(s => [s.phase,sec(s.seconds)])) : ''}
     <h3>Link Revit · ${num(loaded(r))} / ${num(pk.length)}</h3>
     ${pk.length ? rows(pk.map((link,i) => [`${i+1}. ${link.name || link.key}`, link.loaded ?
        (link.workshared ? 'Caricato · Condiviso' : 'Caricato') : 'Non caricato'])) : '<p>Nessun modello collegato.</p>'}
     <h3>Variazioni rispetto alla versione precedente</h3>
     ${rows([['Nuovi',num(r.added)],['Modificati',num(r.modified)],['Esclusi',num(r.removed)],['Invariati',num(r.unchanged)]])}
     <p>Gli elementi esclusi non sono più presenti nell’esportazione. Possono appartenere a link o workset non caricati.</p>`);
}
function guide(){
  modal('Come sincronizzare',
    `<ol><li>Avvia il servizio IFSee sul computer in cui usi Revit.</li>
    <li>Apri il progetto in Revit e carica i workset e i modelli collegati da includere.</li>
    <li>Per includere le ultime modifiche del team in un modello condiviso, ricarica le ultime modifiche dal centrale.</li>
    <li>In Revit scegli <b>Add-Ins → External Tools → IFSee Sync</b>.</li>
    <li>Attendi la nuova versione in Cronologia. Controlla i dati con <b>Screener</b>, poi seleziona <b>Scarica IFC</b>.</li></ol>
    <h3>Quale versione viene salvata?</h3>
    <p>IFSee legge il modello aperto e i link caricati, senza scrivere sul centrale. Ogni sincronizzazione completata crea una versione distinta in RocksDB sul computer locale.</p>
    <p>Usa il registro di lavoro su <a href="http://127.0.0.1:8741/">127.0.0.1:8741</a>. La demo mostra un modello di esempio in un archivio separato.</p>
    <h3>Come leggere l’avanzamento</h3>
    <p>La barra e gli elementi rimanenti si riferiscono alla fase in corso. Il conteggio riparte a ogni fase, per esempio quando inizia la verifica. Se il totale è ancora sconosciuto, la barra resta senza percentuale.</p>
    <p>Il tempo Revit → DB include l’acquisizione e il salvataggio. La generazione del file IFC viene misurata separatamente.</p>`);
}
function updateDownload(){
  const busy = downloads.has(selectedId);
  const button = $('download');
  button.disabled = busy;
  button.innerHTML = icon(busy ? 'spinner' : 'download') + '<span>Scarica IFC</span>';
  button.title = busy ? 'Pubblicazione in corso' : 'Scarica questo modello in formato IFC';
  tick();
}
async function download(){
  const r = current();
  if (!r || downloads.has(r.id)) return;
  downloads.set(r.id,performance.now());
  updateDownload();
  try {
    const response = await fetchOK(endpoint(r,'model.ifc'));
    const filename = (response.headers.get('content-disposition') || '').match(/filename="?([^";]+)"?/i)?.[1]
      || (r.name.replace(/\.rvt$/i,'')+'-'+revision(r)+'.ifc');
    // Keep the revision captured by the click even when another export becomes active.
    const blob = await response.blob();
    if (!blob.size) throw new Error('File vuoto');
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename.replace(/[\\/<>:"|?*\x00-\x1f]/g,'_');
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
    notify(`Download avviato · ${revision(r)} · ${size(blob.size)}`);
  } catch (error){
    notify(`Download IFC non riuscito. ${error.message}. Riprova.`,true);
  } finally {
    downloads.delete(r.id);
    updateDownload();
    poll();
  }
}
function toggleHistory(open){
  document.body.classList.toggle('if-show-history',open);
  $('history-open').setAttribute('aria-expanded',String(open));
  document.querySelector('.if-main').inert = open;
  document.querySelector('.if-header').inert = open;
  if (open) $('history-close').focus();
  else $('history-open').focus({preventScroll:true});
}
$('history-open').onclick = () => toggleHistory(true);
$('history-close').onclick = $('shade').onclick = () => toggleHistory(false);
matchMedia('(max-width: 960px)').addEventListener('change', () => {
  if (document.body.classList.contains('if-show-history')) toggleHistory(false);
});
$('model').onchange = event => {
  modelId = event.target.value;
  list();
  $('history-body').scrollTop = 0;
  const results = filtered();
  const pick = results.find(item=>item.id===selectedId) || results[0];
  if (pick) select(pick);
};
$('list').onclick = event => {
  const el = event.target.closest('[data-record]');
  if (!el) return;
  const r = items.find(item => item.id === el.dataset.record);
  if (r) select(r);
  if (document.body.classList.contains('if-show-history')) {
    toggleHistory(false);
    window.scrollTo(0,0);
  }
};
$('errors').onclick = event => {
  const el = event.target.closest('[data-error]');
  if (!el) return;
  const err = errors[el.dataset.error];
  modal('Esportazione fallita',`<h3>${esc(err.name)}</h3><p>${esc(err.message)}</p>
    <p>Controlla il modello e ripeti la sincronizzazione da Revit.</p>`);
};
$('refresh').onclick = () => poll(true);
$('download').onclick = download;
$('details').onclick = $('warning').onclick = $('metrics').onclick = details;
$('close').onclick = () => $('dialog').close();
$('dialog').onclick = e => { if (e.target === $('dialog')) $('dialog').close(); };
for (const button of document.querySelectorAll('[data-guide]')) button.onclick = guide;
$('check').onclick = async () => {
  const r = current();
  if (!r) return;
  try {
    const {openScreener} = await import('./screener.js');
    if (current()?.id !== r.id) return;
    openScreener(r, preview ? key => {
      if (current()?.id !== r.id || !preview?.focus(key)) notify('Elemento non disponibile in questa vista.', true);
    } : null);
  } catch(e){
    notify('Screener non disponibile. Riprova.', true);
    console.error(e);
  }
};
window.addEventListener('keydown', e => {
  if (e.key === 'Escape' && document.body.classList.contains('if-show-history') && !document.querySelector('dialog[open]')){
    toggleHistory(false);
  }
});
document.addEventListener('visibilitychange', () => {if (!document.hidden) poll();});
setInterval(tick, 150);
poll();

