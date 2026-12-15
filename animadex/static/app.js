/* ===== ANIMADEX frontend ============================================ */
'use strict';

const MODES = {
  characters: {
    noun: 'character',
    facets: ['character', 'copyright', 'hair_color', 'hair_length',
             'eye_color', 'gender'],
    placeholder: n => `Search ${n} characters — names, series, tags…`,
    countLabel: 'Image Count',
  },
  artists: {
    noun: 'artist',
    facets: ['artist'],
    placeholder: n => `Search ${n} artists by name…`,
    countLabel: 'Image Count',
  },
  copyrights: {
    noun: 'copyright',
    facets: [],                         // browse view -- no filter sidebar
    placeholder: n => `Search ${n} copyrights by name…`,
    countLabel: 'Character Count',
  },
  favourites: {
    noun: 'favourite',
    // Not real columns -- the API synthesises these three from the
    // favourited set so the sidebar can come back on this page.
    facets: ['copyright', 'rating', 'collection'],
    placeholder: n => `Search your ${n} favourites…`,
    countLabel: 'Image Count',
  },
  collections: {
    noun: 'filed card',
    facets: ['col'],                    // the folder being viewed
    placeholder: n => `Search your ${n} filed cards…`,
    countLabel: 'Image Count',
  },
};
const DEFAULT_OPEN = new Set();   // every facet group starts collapsed
const FACET_LABELS = {
  character:'Character', copyright:'Series', hair_color:'Hair',
  hair_length:'Length', eye_color:'Eyes', gender:'Gender', artist:'Artist',
};

function freshFilters(mode){
  return Object.fromEntries(MODES[mode].facets.map(f => [f, new Set()]));
}

const state = {
  mode: 'characters',
  q: '',
  sort: 'count',
  seed: null,                 // random-sort shuffle key
  filters: freshFilters('characters'),
  labels: {},                 // value -> human label (for active chips)
  page: 1,
  total: 0,
  pages: 1,
  // favourites: which datasets to show. Both by default; empty means the
  // user unticked both, which really does mean "show nothing".
  favKinds: new Set(['characters', 'artists']),
  // multi-select: cards ticked for a bulk action such as filing
  selecting: false,
  selected: {},             // kind -> Set of slugs
};

const $ = s => document.querySelector(s);
const gallery    = $('#gallery');
const statusEl   = $('#status');
const pagerEl    = $('#pager');
const facetsEl   = $('#facets');
const chipsEl    = $('#chips');
const resultEl   = $('#resultcount');
const clearBtn   = $('#clearall');

const facetOf = () => MODES[state.mode].facets;
const apiURL  = path => '/api/' + state.mode + path;

/* ---- helpers -------------------------------------------------------- */
function esc(s){
  return String(s).replace(/[&<>"']/g, c => ({
    '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
function fmt(n){
  if (n >= 1e6) return (n/1e6).toFixed(1).replace(/\.0$/,'') + 'M';
  if (n >= 1e3) return (n/1e3).toFixed(1).replace(/\.0$/,'') + 'K';
  return '' + n;
}
function debounce(fn, ms){
  let t;
  return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}
function hueOf(s){
  let h = 0;
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) % 360;
  return h;
}

/* ---- clipboard + toast --------------------------------------------- */
let toastTimer;
function toast(msg){
  const el = $('#toast');
  el.innerHTML = `<b>✦</b> ${esc(msg)}`;
  el.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove('show'), 1700);
}
/* Stable Diffusion / ComfyUI prompts treat unescaped parens as weight
   modifiers (e.g. `(red eyes)` = 1.1x emphasis), so a character like
   `ram (re:zero)` would silently boost "re:zero" instead of staying
   literal. Backslash-escape both `(` and `)` so the copied prompt
   pastes 1:1 into a generator. */
function escParens(s){
  return String(s).replace(/[()]/g, '\\$&');
}

async function copyText(text, note){
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const ta = document.createElement('textarea');
    ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
    document.body.appendChild(ta); ta.select();
    document.execCommand('copy'); ta.remove();
  }
  toast(note);
}

/* ===== favourites =================================================== */
/* Hearted entries live in SQLite (so they outlive the browser), but the
   whole list is mirrored in memory on page load. Tiles are stamped from
   that copy, which keeps /api/<mode>/search -- a cacheable, shared
   response -- free of anything personal. */
const favs = { characters: new Set(), artists: new Set() };
let favTotal = 0;

/* On the favourites page a tile can be either dataset, so the payload
   carries `kind`; everywhere else the current mode IS the kind. */
const favKindOf = c => (c.kind === 'artists' ? 'artists' : 'characters');
const tileKind = c => (state.mode === 'favourites' ? favKindOf(c) : state.mode);

const HEART_PATH =
  'M20.84 4.61a5.5 5.5 0 00-7.78 0L12 5.67l-1.06-1.06a5.5 5.5 0 00-7.78 ' +
  '7.78l1.06 1.06L12 21.23l7.78-7.78 1.06-1.06a5.5 5.5 0 000-7.78z';

/* Hearted = a solid heart; unhearted = the same outline. Same path, so
   the icon never shifts position. */
/* The type filter, mirrored onto the two checkboxes in the toolbar. */
function syncFavKindBoxes(){
  document.querySelectorAll('[data-favkind]').forEach(cb => {
    cb.checked = state.favKinds.has(cb.dataset.favkind);
    const opt = cb.closest('.fopt');
    if (opt) opt.classList.toggle('on', cb.checked);
  });
}

function renderFavCounts(){
  for (const kind of ['characters', 'artists']){
    const el = document.querySelector(
      `[data-favkind-count="${kind}"]`);
    if (el) el.textContent = favs[kind] ? favs[kind].size : 0;
  }
}

/* Both ticked is the default, so it writes nothing to the address bar.
   One ticked writes that one. Neither writes an empty `kind`, which the
   server reads as "nothing" rather than "no filter". */
function appendFavKinds(p){
  if (state.mode !== 'favourites') return p;
  const k = state.favKinds;
  if (k.size === 2) return p;
  if (k.size === 0){ p.append('kind', ''); return p; }
  for (const v of k) p.append('kind', v);
  return p;
}

function favBtnHTML(on){
  return `<button class="tile-fav-btn${on ? ' on' : ''}" data-w="fav"
    type="button" aria-pressed="${on ? 'true' : 'false'}"
    aria-label="${on ? 'Remove from favourites' : 'Add to favourites'}">
    <svg viewBox="0 0 24 24" ${on
      ? 'fill="currentColor"'
      : 'fill="none" stroke="currentColor" stroke-width="2" ' +
        'stroke-linecap="round" stroke-linejoin="round"'}>
      <path d="${HEART_PATH}"></path></svg></button>`;
}

/* ---- star rating -------------------------------------------------- */
// Eleven states (0 .. 5 in half steps) plus "never rated". The visual
// is two stacked rows of glyphs with the coloured one clipped to a
// width, which avoids depending on a half-star character that every
// font draws differently. The ten hit areas sit on top.
const STAR_ZONES = 10;

function starLabel(v){
  if (v === null) return 'Not rated';
  return (v === 0 ? '0' : String(v)) + ' star' + (v === 1 ? '' : 's');
}

function starsHTML(rating){
  const v = (typeof rating === 'number' && isFinite(rating))
    ? Math.max(0, Math.min(10, Math.round(rating * 2))) : null;
  const zones = [];
  for (let i = 1; i <= STAR_ZONES; i++){
    const s = i / 2;
    zones.push(`<button type="button" class="ts-z" data-stars="${s}"
        aria-label="Rate ${starLabel(s)}" title="${starLabel(s)}"></button>`);
  }
  return `<div class="tile-stars${v === null ? '' : ' rated'}"
      role="group" aria-label="Rating: ${starLabel(v)}"
      style="--pct:${v === null ? 0 : (v / STAR_ZONES) * 100}%">
    <span class="ts-row" aria-hidden="true">
      <span class="ts-bg">★★★★★</span
      ><span class="ts-fg">★★★★★</span></span>
    <span class="ts-zones">${zones.join('')}</span>
  </div>`;
}

function tileRating(tile){
  const v = tile.dataset.rating;
  if (v === undefined || v === '') return null;
  const n = parseFloat(v);
  return isFinite(n) ? n : null;
}

/* Repaint one tile's stars without re-rendering the gallery. */
function paintStarsTile(tile, stars){
  tile.dataset.rating = (stars === null || stars === undefined) ? '' : stars;
  const el = tile.querySelector('.tile-stars');
  if (el) el.outerHTML = starsHTML(stars);
}

async function setRating(tile, stars){
  const kind = tile.dataset.kind || 'characters';
  const slug = tile.dataset.slug;
  if (!favs[kind]){
    toast('Ratings are only available for characters and artists');
    return;
  }
  const prev = tileRating(tile);
  // Clicking the value already showing clears it -- the only way back
  // to "never rated" without a second control competing for tile space.
  const next = (prev !== null && prev === stars) ? null : stars;

  paintStarsTile(tile, next);              // optimistic
  try {
    const res = await fetch('/api/ratings/set', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ kind, slug, stars: next }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.ok)
      throw new Error(data.error || ('HTTP ' + res.status));
    paintStarsTile(tile, data.stars);
    toast(data.stars === null ? 'Rating cleared'
                              : '★ ' + starLabel(data.stars));
  } catch (err){
    paintStarsTile(tile, prev);
    toast('Could not save rating — ' + err.message);
  }
}

/* ===== collections =============================================== */

async function apiJSON(url, opts){
  const res = await fetch(url, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok || data.ok === false)
    throw new Error(data.error || ('HTTP ' + res.status));
  return data;
}
const postJSON = (url, body, method = 'POST') =>
  apiJSON(url, { method, headers: { 'Content-Type': 'application/json' },
                 body: JSON.stringify(body || {}) });

// What the open picker applies to: one card, or the whole selection.
let colTargets = [];

function pickerTargets(){
  if (state.selecting){
    const out = [];
    for (const [kind, slugs] of Object.entries(state.selected))
      for (const slug of slugs) out.push({ kind, slug });
    return out;
  }
  return colTargets;
}

/* ---- multi-select -------------------------------------------------- */
function selectedCount(){
  return Object.values(state.selected).reduce((n, s) => n + s.size, 0);
}

function updateBulkBar(){
  const bar = $('#bulkbar');
  if (!bar) return;
  bar.hidden = !(state.selecting && selectedCount() > 0);
  const n = $('#bulk-count');
  if (n) n.textContent = `${selectedCount()} selected`;
  const btn = $('#select-toggle');
  if (btn){
    btn.setAttribute('aria-pressed', state.selecting ? 'true' : 'false');
    btn.classList.toggle('on', state.selecting);
    btn.querySelector('.sel-label').textContent =
      state.selecting ? 'Done selecting' : 'Select multiple';
  }
  gallery.classList.toggle('selecting', state.selecting);
}

function setSelectMode(on){
  state.selecting = on;
  if (!on) state.selected = {};
  gallery.querySelectorAll('.tile.selected').forEach(t =>
    t.classList.remove('selected'));
  updateBulkBar();
}

function toggleTileSelection(tile){
  const kind = tile.dataset.kind;
  const slug = tile.dataset.slug;
  if (!kind || !slug) return;
  const set = state.selected[kind] || (state.selected[kind] = new Set());
  const on = !set.has(slug);
  on ? set.add(slug) : set.delete(slug);
  tile.classList.toggle('selected', on);
  updateBulkBar();
}

/* ---- the picker --------------------------------------------------- */
async function openCollections(targets){
  colTargets = targets || [];
  // No targets means the picker is opened purely to maintain folders,
  // which is how the Collections page reaches the same controls.
  const manage = colTargets.length === 0 && !state.selecting;
  if (!manage && !pickerTargets().length){ toast('Nothing selected'); return; }
  const box = $('#colpicker');
  box.hidden = false;
  box.classList.toggle('manage', manage);
  $('#colpicker-sub').textContent = manage
    ? 'Create, rename or delete folders.'
    : colTargets.length === 1
      ? `Filing “${colTargets[0].name}”`
      : `Filing ${colTargets.length} selected cards`;
  await refreshPicker();
}

async function refreshPicker(){
  // Ask the server which folders already hold the card(s) we are filing.
  // Mixed-kind selections are skipped: one kind per request, and a
  // half-true tick would be worse than none.
  const byKind = {};
  for (const t of colTargets)
    (byKind[t.kind] = byKind[t.kind] || []).push(t.slug);
  const kinds = Object.keys(byKind);
  let qs = '';
  if (kinds.length === 1){
    qs = '?kind=' + encodeURIComponent(kinds[0])
       + byKind[kinds[0]].map(s =>
           '&slug=' + encodeURIComponent(s)).join('');
  }
  let data;
  try {
    data = await apiJSON('/api/collections' + qs);
  } catch (err){
    $('#colpicker-tree').innerHTML =
      `<p class="colpicker-err">Could not load collections — ${esc(err.message)}</p>`;
    return;
  }
  renderPickerTree(data.tree || [], data.counts || {});
}

function colRowHTML(node, depth, counts){
  const kids = node.children || [];
  const n = counts[String(node.id)] || 0;
  const actions =
    `<span class="cp-acts">`
    + `<button type="button" class="cp-act" data-cpadd="${node.id}"`
    +   ` title="Create a collection inside this one">＋</button>`
    // Rename used to carry the ✎, but that glyph now means "note"
    // everywhere in the app and two of them in one row reads as a bug.
    + `<button type="button" class="cp-act" data-cpren="${node.id}"`
    +   ` title="Rename">Aa</button>`
    + `<button type="button" class="cp-act${node.note ? ' has-note' : ''}"`
    +   ` data-cpnote="${node.id}" data-cpname="${esc(node.name)}"`
    +   ` data-cpcurrent="${esc(node.note || '')}"`
    +   ` title="${node.note ? 'Edit this folder\u2019s note'
                            : 'Add a note to this folder'}">✎</button>`
    + `<button type="button" class="cp-act cp-del" data-cpdel="${node.id}"`
    +   ` title="Delete (contents move up)">✕</button>`
    + `</span>`;
  return `<li class="cp-node${node.member ? ' member' : ''}"`
    + ` data-id="${node.id}" role="treeitem">`
    + `<label class="cp-row">`
    +   `<input type="checkbox" class="cp-check" data-cpid="${node.id}"`
    +     (node.member ? ' checked' : '') + `>`
    +   `<span class="cp-name">${esc(node.name)}</span>`
    +   `<span class="cp-n" title="${n} filed directly here">${n || ''}</span>`
    +   actions
    + `</label>`
    // A folder's note shows beneath its row so the tree stays readable
    // without opening anything; it is clipped for the same reason a card
    // clips it.
    + (node.note ? `<div class="cp-note">${esc(clipNote(node.note))}</div>`
                 : '')
    + (kids.length ? `<ul class="cp-kids" role="group">`
        + kids.map(k => colRowHTML(k, depth + 1, counts)).join('') + `</ul>`
        : '')
    + `</li>`;
}

function renderPickerTree(nodes, counts){
  const el = $('#colpicker-tree');
  if (!nodes.length){
    el.innerHTML = `<p class="colpicker-empty">No collections yet. Name one `
      + `below to create your first folder.</p>`;
    return;
  }
  el.innerHTML = `<ul class="cp-root" role="tree">`
    + nodes.map(n => colRowHTML(n, 0, counts)).join('') + `</ul>`;
}

/* Apply one collection to every card the picker is working on. */
async function applyMembership(cid, on){
  const targets = pickerTargets();
  if (!targets.length) return;
  // Group by dataset: the API takes one kind per call.
  const byKind = {};
  for (const t of targets)
    (byKind[t.kind] = byKind[t.kind] || []).push(t.slug);
  const total = targets.length;
  try {
    for (const [kind, slugs] of Object.entries(byKind))
      await postJSON(`/api/collections/${cid}/members`,
                     { kind, slugs }, on ? 'POST' : 'DELETE');
    toast(on ? `Filed ${total} card(s) into this collection`
             : `Removed ${total} card(s) from this collection`);
  } catch (err){
    toast('Could not update collection — ' + err.message);
  }
  await refreshCollectionsUI();
}

/* Where the name box will create its collection: null means the top
   level. Set by the per-folder "+" so nesting needs no extra dialog. */
let pendingParent = null;

function setPendingParent(id, name){
  pendingParent = id;
  const input = $('#colpicker-newname');
  input.placeholder = id == null
    ? 'New collection name…'
    : `New collection inside “${name}”…`;
  input.focus();
}

async function createCollection(name, parentId){
  const targets = pickerTargets();
  const one = targets.length === 1 ? targets[0] : null;
  const body = { name };
  if (parentId) body.parent_id = parentId;
  if (one){ body.kind = one.kind; body.slugs = [one.slug]; }
  else if (targets.length){
    // bulk: create the folder, then file each dataset into it
    try {
      const d = await postJSON('/api/collections', body);
      const byKind = {};
      for (const t of targets)
        (byKind[t.kind] = byKind[t.kind] || []).push(t.slug);
      for (const [kind, slugs] of Object.entries(byKind))
        await postJSON(`/api/collections/${d.id}/members`, { kind, slugs });
      toast(`Created “${name}” with ${targets.length} card(s)`);
      await refreshCollectionsUI();
    } catch (err){
      toast('Could not create collection — ' + err.message);
    }
    return;
  }
  try {
    await postJSON('/api/collections', body);
    toast(`Created “${name}”`);
    await refreshCollectionsUI();
  } catch (err){
    toast('Could not create collection — ' + err.message);
  }
}

/* A folder row lives in the picker or in the sidebar; find either. */
function collNameOf(cid){
  const el = document.querySelector(`#colpicker-tree .cp-node[data-id="${cid}"]`)
          || document.querySelector(`#facets .cs-row[data-id="${cid}"]`);
  if (!el) return '';
  const label = el.querySelector('.cp-name') || el.querySelector('.cs-name');
  return label ? label.textContent : '';
}

async function deleteCollection(cid){
  const name = collNameOf(cid) || 'it';
  if (!window.confirm(`Delete the collection “${name}”? Sub-collections and `
    + `entries move up a level; the cards themselves are untouched.`))
    return;
  try {
    const d = await apiJSON(`/api/collections/${cid}`, { method: 'DELETE' });
    toast(`Deleted “${name}”` +
      (d.promoted || d.members_moved
        ? ` — moved up ${d.promoted} folder(s), ${d.members_moved} entr(y/ies)`
        : ''));
    await refreshCollectionsUI();
  } catch (err){
    toast('Could not delete — ' + err.message);
  }
}

async function renameCollection(cid){
  const name = window.prompt('Rename collection', collNameOf(cid));
  if (name === null) return;
  try {
    await postJSON(`/api/collections/${cid}`, { name }, 'PATCH');
    await refreshCollectionsUI();
  } catch (err){
    toast('Could not rename — ' + err.message);
  }
}

function closeCollections(){
  $('#colpicker').hidden = true;
  colTargets = [];
}

/* ---- the Collections page ----------------------------------------- */
const COLL_ALL = '__all';

function syncCollBtn(){
  const btn = $('#coll-btn');
  if (!btn) return;
  const on = state.mode === 'collections';
  btn.classList.toggle('on', on);
  btn.setAttribute('aria-current', on ? 'page' : 'false');
}

async function loadCollCount(){
  try {
    const d = await apiJSON('/api/collections');
    const el = $('#coll-count');
    if (el){
      el.textContent = (d.filed || 0).toLocaleString();
      el.hidden = !d.filed;
    }
  } catch {/* the pill simply shows no number */}
}

/* The sidebar doubles as folder navigation here. Rather than a second
   mechanism, the rows carry the very same data-cpadd / ren / del hooks
   the picker uses, so one set of handlers serves both. */
async function renderCollectionSidebar(){
  let data;
  try {
    data = await apiJSON('/api/collections');
  } catch {
    facetsEl.innerHTML =
      '<div class="fgroup"><div class="fempty">could not load</div></div>';
    return;
  }
  const cur = [...(state.filters.col || [])][0] || COLL_ALL;
  const row = (id, label, n, depth, note) => {
    const active = (id === null ? COLL_ALL : String(id)) === cur;
    const acts = id === null ? '' :
      `<span class="cp-acts">`
      + `<button type="button" class="cp-act" data-cpadd="${id}"`
      +   ` title="New collection inside this one">＋</button>`
      + `<button type="button" class="cp-act" data-cpren="${id}"`
      +   ` title="Rename">Aa</button>`
      + `<button type="button" class="cp-act${note ? ' has-note' : ''}"`
      +   ` data-cpnote="${id}" data-cpname="${esc(label)}"`
      +   ` data-cpcurrent="${esc(note || '')}"`
      +   ` title="${note ? 'Edit this folder\u2019s note'
                          : 'Add a note to this folder'}">✎</button>`
      + `<button type="button" class="cp-act cp-del" data-cpdel="${id}"`
      +   ` title="Delete (contents move up)">✕</button></span>`;
    return `<div class="cs-row${active ? ' on' : ''}" data-id="${id === null ? '' : id}"
              style="padding-left:${7 + depth * 15}px">
        <button type="button" class="cs-name"
                data-colid="${id === null ? COLL_ALL : id}">${esc(label)}</button>
        <span class="cs-n">${n ? n.toLocaleString() : ''}</span>${acts}</div>`;
  };
  let html = row(null, 'All filed cards', data.filed || 0, 0)
           + row('', 'Uncategorised', data.uncategorised || 0, 0);
  const walk = (nodes, depth) => (nodes || []).forEach(n => {
    html += row(n.id, n.name, data.counts[String(n.id)] || 0, depth,
                n.note);
    walk(n.children, depth + 1);
  });
  walk(data.tree || [], 1);
  facetsEl.innerHTML = html
    + `<button type="button" class="cs-manage" id="cs-manage">`
    + `Manage collections…</button>`;
}

/* Keep whichever collection views are on screen in step. */
async function refreshCollectionsUI(){
  if (!$('#colpicker').hidden) await refreshPicker();
  if (state.mode === 'collections'){
    await renderCollectionSidebar();
    runSearch(state.page);
  }
  await loadCollCount();
}

async function loadFavourites(){
  try {
    const d = await (await fetch('/api/favourites')).json();
    favs.characters = new Set(d.characters || []);
    favs.artists    = new Set(d.artists || []);
    favTotal = d.total || 0;
  } catch {
    /* No list is better than no gallery -- the hearts just start off. */
  }
  syncFavBtn();
}

function syncFavBtn(){
  const count = $('#fav-count');
  count.textContent = favTotal;
  count.hidden = favTotal === 0;
  const btn = $('#fav-btn');
  const on = state.mode === 'favourites';
  btn.classList.toggle('on', on);
  btn.setAttribute('aria-current', on ? 'page' : 'false');
  renderFavCounts();
  syncFavKindBoxes();
}

/* Repaint one tile's heart without re-rendering the gallery. */
function paintFavTile(tile, on){
  const btn = tile.querySelector('.tile-fav-btn');
  if (btn) btn.outerHTML = favBtnHTML(on);
}

function dropFavTile(tile){
  tile.remove();
  state.total = Math.max(0, (state.total || 1) - 1);
  renderResultCount();
  if (!gallery.querySelector('.tile')) renderEmptyState();
}

async function toggleFavourite(tile){
  const kind = tile.dataset.kind || 'characters';
  const slug = tile.dataset.slug;
  if (!favs[kind]){                 // tiles that can't be hearted
    toast('Favourites are only available for characters and artists');
    return;
  }
  const want = !favs[kind].has(slug);

  // optimistic: the heart flips immediately and rolls back on failure
  favs[kind].add(slug);
  if (!want) favs[kind].delete(slug);
  favTotal = Math.max(0, favTotal + (want ? 1 : -1));
  paintFavTile(tile, want);
  syncFavBtn();

  try {
    const res = await fetch('/api/favourites/toggle', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ kind, slug }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.ok)
      throw new Error(data.error || ('HTTP ' + res.status));
    if (typeof data.total === 'number') favTotal = data.total;
    syncFavBtn();
    if (state.mode === 'favourites' && !data.favourited) dropFavTile(tile);
    toast(data.favourited ? '♥ Added to favourites'
                          : 'Removed from favourites');
  } catch (err){
    if (want) favs[kind].delete(slug); else favs[kind].add(slug);
    favTotal = Math.max(0, favTotal + (want ? -1 : 1));
    paintFavTile(tile, !want);
    syncFavBtn();
    toast('Could not update favourites — ' + err.message);
  }
}

/* ===== notes ------------------------------------------------======= */
// Two numbers that look like they should agree and must not be confused.
// NOTE_MAX is what the server will store; NOTE_CLIP is what fits on a
// card. A note is a scratchpad, so the ceiling is generous; the tile is
// about the size of a sticky label, so it shows a fragment and lets you
// click through for the rest.
const NOTE_MAX = 2000;   // keep in step with db.NOTE_MAX_CHARS + maxlength
const NOTE_CLIP = 72;

function clipNote(text){
  const flat = String(text || '').replace(/\s+/g, ' ').trim();
  if (flat.length <= NOTE_CLIP) return flat;
  // Cut at a word boundary when one is near enough, because "the quick
  // brown f…" reads like a bug rather than a truncation. The 60% floor
  // stops a note with one very long first word from showing almost nothing.
  const cut = flat.slice(0, NOTE_CLIP);
  const sp = cut.lastIndexOf(' ');
  const head = (sp > NOTE_CLIP * 0.6 ? cut.slice(0, sp) : cut)
    .replace(/[,.;:]+$/, '');
  return head + '…';
}

/* ===== tiles ======================================================== */
function tileHTML(c){
  const mode = state.mode;
  const kind = tileKind(c);         // what this tile should look like
  const slug = encodeURIComponent(c.slug);
  const initial = (c.name || '?').trim().charAt(0).toUpperCase() || '?';

  // Copyright browse tile: collage, name, character count, no overlay.
  if (mode === 'copyrights'){
    return `<article class="tile tile-copyright" data-slug="${esc(c.slug)}"
              data-name="${esc(c.name)}">
      <div class="thumb">
        <div class="ph" style="--h:${hueOf(c.name || c.slug)}">
          <span>${esc(initial)}</span></div>
        <img class="shot" loading="lazy" decoding="async"
             src="${esc(c.thumb_url || '')}" alt="${esc(c.name)}"
             onerror="this.remove()">
      </div>
      <div class="meta">
        <div class="name" title="${esc(c.name)}">${esc(c.name)}</div>
        <div class="subtag">${c.count.toLocaleString()} character${
          c.count === 1 ? '' : 's'}</div>
      </div>
    </article>`;
  }

  const ph = `<div class="ph" style="--h:${hueOf(c.name || c.slug)}">
      <span>${esc(initial)}</span><em>awaiting render</em></div>`;
  const shot = c.has_image
    ? `<img class="shot" loading="lazy" decoding="async"
            src="${esc(c.thumb_url || '')}" alt="${esc(c.name)}"
            onerror="this.remove()">` : '';

  const buttons = [];
  buttons.push(`<button type="button" class="actbtn collectbtn">
      <span class="ic">▤</span> Collections</button>`);
  if (c.has_image)
    buttons.push(`<button class="actbtn previewbtn">
      <span class="ic">⛶</span> Full image</button>`);
  if (c.url)
    buttons.push(`<a class="actbtn" href="${esc(c.url)}" target="_blank"
      rel="noopener"><span class="ic">↗</span> Danbooru</a>`);
  const top = buttons.length ? `<div class="ov-top">${buttons.join('')}</div>`
                             : '';

  // Your own note, shown on hover alongside the trigger rather than as a
  // permanent line: a card already carries a name, a series, a count and
  // a rating, and notes are the one thing you read deliberately instead
  // of scanning past. The ✎ badge is what tells you one exists.
  //
  // An empty note still gets the slot, as a call to action, because
  // otherwise there would be nothing to click on the first time.
  const noteSec = `
        <div class="ov-label">Note</div>
        <button type="button" class="ov-note${c.note ? '' : ' empty'}"
                data-note-edit title="${c.note ? 'Edit your note'
                                          : 'Add a note to this card'}">${
          c.note ? esc(clipNote(c.note)) : 'Add a note…'}</button>`;

  let overlay, meta;
  if (kind === 'artists'){
    overlay = `
      <div class="ov-scroll">
        <div class="ov-label">Artist tag</div>
        <div class="ov-trigger">@${esc(c.trigger)}</div>${noteSec}
      </div>
      <div class="ov-actions">
        ${top}
        <button class="copybtn" data-copy="trigger">
          <span class="ic">⧉</span> Copy @artist</button>
      </div>`;
    // Style distinctiveness, in the slot the old artwork score used to
    // occupy. The tile shows the RANK rather than the raw score: the
    // score is badly skewed -- 99% of artists sit under 20 out of 100
    // and only ten ever clear 50 -- so `#4112` out of the recognised set
    // reads far better than `1.59`. Ties are broken by post count, so of
    // two equally-scored artists the better-evidenced one comes first.
    const uniqBadge = c.uniqueness_rank != null
      ? `<span class="uniqbadge" tabindex="0"><i>Uniqueness</i> ` +
        `#${c.uniqueness_rank}` +
          `<span class="uniq-pop"><b>Uniqueness #${c.uniqueness_rank}</b>` +
            `<p>Sorting by post count only reveals mainstream popularity.` +
              ` Uniqueness highlights the hidden gems: distinct,` +
              ` unconventional styles with expressive line work,` +
              ` rendering and palette identity that stand out from` +
              ` generic anime aesthetics.</p>` +
            `<span>Raw score ${esc(String(c.uniqueness_score))} — measured` +
              ` against the other Anima-recognised artists, so it is a` +
              ` relative ranking rather than an absolute quality mark.</span>` +
          `</span></span>`
      : '';
    meta = `<div class="name" title="${esc(c.name)}">${esc(c.name)}</div>
      ${uniqBadge}`;
  } else {
    const tags = c.tags.map(t => `<span class="tag">${esc(t)}</span>`)
                       .join('');
    overlay = `
      <div class="ov-scroll">
        <div class="ov-label">Trigger</div>
        <div class="ov-trigger">${esc(c.trigger)}</div>
        <div class="ov-label">Tags · ${c.tags.length}</div>
        <div class="ov-tags">${tags}</div>${noteSec}
      </div>
      <div class="ov-actions">
        ${top}
        <div class="ov-copy">
          <button class="copybtn" data-copy="trigger">
            <span class="ic">⧉</span> Trigger</button>
          <button class="copybtn" data-copy="all">
            <span class="ic">⧉</span> Trigger + tags</button>
        </div>
      </div>`;
    // a real link to the series-filtered view: middle / Ctrl+click opens
    // it in a new tab natively; a plain left-click is handled in-app.
    const cpHref = '/?' + new URLSearchParams(
      { copyright: c.copyright }).toString();
    // A variant says whose it is. The head needs no such line -- it IS
    // the name -- and a base outside the catalogue has no card to link
    // to, so it prints as plain text rather than a dead href.
    const isVariant = c.base_character && c.base_character !== c.slug;
    const baseLabel = c.base_name || c.base_character || '';
    const baseLink = isVariant
      ? (c.base_name
          ? `<a class="base-link" href="/c/${
              encodeURIComponent(c.base_character)}"
               data-base="${esc(c.base_character)}"
               data-base-name="${esc(baseLabel)}"
               title="Part of the ${esc(baseLabel)} family">↳ ${
              esc(baseLabel)}</a>`
          : `<span class="base-link plain"
               title="Part of the ${esc(baseLabel)} family, which is`
            + ` below this catalogue's inclusion floor">↳ ${
              esc(baseLabel)}</span>`)
      : '';
    meta = `<div class="name" title="${esc(c.name)}">${esc(c.name)}</div>
      <a class="copyright" href="${esc(cpHref)}"
         data-copyright="${esc(c.copyright)}"
         title="${esc(c.copyright_name)}">${esc(c.copyright_name)}</a>
      ${baseLink}`;
  }

  // On the favourites and collections pages characters and artists
  // share a grid, so each tile says which it is.
  const mixed = mode === 'favourites' || mode === 'collections';
  const kindBadge = mixed
    ? `<div class="badge badge-kind">${kind === 'artists'
        ? 'Artist' : 'Character'}</div>`
    : '';

  // Folders this card belongs to. The badge shows how many places it
  // was put; hovering reveals the full paths. Only the folders it is
  // filed in directly are listed -- a path already names its ancestors.
  const colls = c.collections || [];
  const collBadge = colls.length
    ? `<div class="badge badge-coll" tabindex="0">
         <i>▤</i> ${colls.length}
         <div class="coll-pop"><ul>${
           colls.map(p => `<li>${esc(p)}</li>`).join('')}</ul></div>
       </div>`
    : '';
  // ⑂ on every member of a variant group, not only the head: the group is
  // the same set whichever end you start from, so one badge means one
  // thing and the panel it opens is the same panel.
  const varBadge = c.n_variants
    ? `<button type="button" class="badge badge-var" data-variants
         title="${c.n_variants} related character${
           c.n_variants === 1 ? '' : 's'} — click to see them">
         <i>⑂</i> ${c.n_variants}</button>`
    : '';
  const noteBadge = c.note ? noteBadgeHTML() : '';
  return `<article class="tile" data-slug="${esc(c.slug)}"
                   data-kind="${esc(kind)}" data-name="${esc(c.name)}"
                   data-rating="${c.rating == null ? '' : c.rating}"
                   data-note="${esc(c.note || '')}"
                   data-img-url="${esc(c.img_url || '')}">
    <div class="thumb">
      ${ph}${shot}
      <div class="tbadges">
        ${kindBadge}${collBadge}${varBadge}${noteBadge}<div class="badge badge-count"><i>▲</i> ${fmt(c.count)}</div>
      </div>
      <div class="overlay">${overlay}</div>
      ${favBtnHTML(favs[kind] && favs[kind].has(c.slug))}
      ${starsHTML(c.rating)}
    </div>
    <div class="meta">${meta}</div>
  </article>`;
}

function noteBadgeHTML(){
  return `<button type="button" class="badge badge-note" data-note-edit
          title="Your note — click to read or edit"><i>✎</i></button>`;
}

function skeletons(n){
  let h = '';
  for (let i = 0; i < n; i++)
    h += `<div class="tile skel"><div class="thumb"></div>
      <div class="meta"><div class="sk-line"></div>
      <div class="sk-line short"></div></div></div>`;
  return h;
}

/* ===== variant + note panels ======================================== */
/* Both are dialogs rather than popovers. A variant group runs to 122
   members, which no hover popover positions sensibly near a grid edge,
   and a note editor has to survive the pointer wandering off the tile
   on its way to the keyboard. */
let openPanelEl = null;
let noteTarget = null;      // {tile} for a card, {cid, name} for a folder

function showPanel(el){
  hidePanel();
  el.hidden = false;
  openPanelEl = el;
  document.body.classList.add('noscroll');
}

function hidePanel(){
  if (!openPanelEl) return;
  openPanelEl.hidden = true;
  openPanelEl = null;
  noteTarget = null;
  document.body.classList.remove('noscroll');
}

function goToCharacter(slug, name){
  /* Jumping to a named card always goes through switchMode, even when you
     are already on the characters page, because that is what clears the
     search box. Filtering alone would keep the words you typed -- and a
     family member rarely matches them, so clicking "Hatsune Miku" from a
     search for "racing miku" would land on an empty grid. */
  switchMode('characters', { facet: 'character', value: slug, label: name });
}

async function openVariants(tile){
  const el = $('#variants');
  const grid = $('#variants-grid');
  showPanel(el);
  $('#variants-title').textContent = tile.dataset.name || tile.dataset.slug;
  $('#variants-sub').textContent = 'Loading…';
  grid.innerHTML = '';
  let d;
  try {
    d = await apiJSON('/api/characters/'
                      + encodeURIComponent(tile.dataset.slug) + '/variants');
  } catch (err){
    $('#variants-sub').textContent = 'Could not load them — ' + err.message;
    return;
  }
  $('#variants-sub').textContent =
    `${d.total} characters in this family, sharing the tag ${d.base}`;
  grid.innerHTML = d.results.map(v => `
    <a class="vcard${v.slug === d.current ? ' current' : ''}"
       href="/c/${encodeURIComponent(v.slug)}" data-vslug="${esc(v.slug)}"
       data-vname="${esc(v.name)}">
      <span class="vthumb"><img loading="lazy" decoding="async"
          src="${esc(v.thumb_url)}" alt="${esc(v.name)}"
          onerror="this.remove()"></span>
      <span class="vname">${esc(v.name)}</span>
      <span class="vcount">${fmt(v.count)}</span>
    </a>`).join('');
}

function openNoteForCard(tile){
  noteTarget = { tile };
  showPanel($('#notepanel'));
  $('#note-title').textContent = 'Note';
  $('#note-sub').textContent = tile.dataset.name || tile.dataset.slug;
  const ta = $('#note-text');
  ta.value = tile.dataset.note || '';
  syncNoteFoot();
  ta.focus();
}

function openNoteForCollection(cid, name, current){
  noteTarget = { cid, name };
  showPanel($('#notepanel'));
  $('#note-title').textContent = 'Collection note';
  $('#note-sub').textContent = name;
  const ta = $('#note-text');
  ta.value = current || '';
  syncNoteFoot();
  ta.focus();
}

function syncNoteFoot(){
  const n = $('#note-text').value.length;
  $('#note-count').textContent = `${n} / ${NOTE_MAX}`;
  $('#note-count').classList.toggle('near', n > NOTE_MAX * 0.9);
}

async function commitNote(){
  const ta = $('#note-text');
  const st = $('#note-state');
  const text = ta.value.trim();
  st.textContent = 'Saving…';
  try {
    if (noteTarget && noteTarget.tile){
      const d = await postJSON('/api/notes/set', {
        kind: noteTarget.tile.dataset.kind,
        slug: noteTarget.tile.dataset.slug,
        text,
      });
      paintNoteTile(noteTarget.tile, d.note || '');
      st.textContent = d.note ? 'Saved' : 'Note removed';
    } else if (noteTarget){
      const d = await postJSON('/api/collections/' + noteTarget.cid,
                               { note: text }, 'PATCH');
      st.textContent = d.note ? 'Saved' : 'Note removed';
      await refreshCollectionsUI();
    }
    setTimeout(() => { st.textContent = ''; }, 1600);
  } catch (err){
    st.textContent = 'Could not save — ' + err.message;
  }
}

/* Repaint one tile's note without re-running the search, so the overlay
   you were looking at does not vanish the moment you save. Same contract
   as paintFavTile. */
function paintNoteTile(tile, text){
  tile.dataset.note = text || '';
  const ov = tile.querySelector('.ov-note');
  if (ov){
    ov.textContent = text ? clipNote(text) : 'Add a note…';
    ov.classList.toggle('empty', !text);
    ov.title = text ? 'Edit your note' : 'Add a note to this card';
  }
  const badge = tile.querySelector('.badge-note');
  if (text && !badge){
    const holder = tile.querySelector('.tbadges');
    const tpl = document.createElement('template');
    tpl.innerHTML = noteBadgeHTML().trim();
    // Placed before the post count rather than appended, so a note never
    // jumps to the far end of the row and moves the number you were reading.
    holder.insertBefore(tpl.content.firstChild,
                        holder.querySelector('.badge-count'));
  } else if (!text && badge){
    badge.remove();
  }
}

/* ===== URL <-> state ================================================ */
/* The address bar mirrors the view so the browser's back/forward
   buttons work and any view can be bookmarked or refreshed. */
function buildParams(page){
  const p = new URLSearchParams();
  if (state.q) p.set('q', state.q);
  p.set('sort', state.sort);
  if (state.sort === 'random' && state.seed) p.set('seed', state.seed);
  p.set('page', page);
  for (const f of facetOf())
    for (const v of state.filters[f]) p.append(f, v);
  appendFavKinds(p);
  return p;
}

function urlFor(page){
  const p = new URLSearchParams();
  // Always include `mode` so the gallery URL never collapses to a bare
  // "/" -- which is now the marketing landing page.
  p.set('mode', state.mode);
  if (state.q) p.set('q', state.q);
  if (state.sort !== 'count') p.set('sort', state.sort);
  if (state.sort === 'random' && state.seed) p.set('seed', state.seed);
  if (page > 1) p.set('page', page);
  for (const f of facetOf())
    for (const v of state.filters[f]) p.append(f, v);
  appendFavKinds(p);
  const qs = p.toString();
  return location.pathname + (qs ? '?' + qs : '');
}

function syncURL(page, push){
  const url = urlFor(page);
  if (push) history.pushState({}, '', url);
  else history.replaceState({}, '', url);
}

/* Sort options are per-view: "Recently Added" only exists for Favourites,
   so a sort carried over from another view falls back to Image Count. */
/* Uniqueness exists for artists only, so the sort is offered on the
   Artists page and on Collections -- where characters, having no rank,
   sink to the bottom rather than pretending to be unrankable. */
const UNIQ_MODES = new Set(['artists', 'collections']);

function syncSortControls(){
  if (state.sort === 'recent' && state.mode !== 'favourites')
    state.sort = 'count';
  if (state.mode === 'favourites' && state.sort === 'count')
    state.sort = 'recent';
  // Copyrights are a derived browse view with no rating of their own.
  if (state.sort === 'rating' && state.mode === 'copyrights')
    state.sort = 'count';
  const sortEl = $('#sort');
  sortEl.querySelector('[data-sort="recent"]').hidden =
    state.mode !== 'favourites';
  sortEl.querySelector('[data-sort="rating"]').hidden =
    state.mode === 'copyrights';
  if (state.sort === 'uniqueness' && !UNIQ_MODES.has(state.mode))
    state.sort = 'count';
  sortEl.querySelector('[data-sort="uniqueness"]').hidden =
    !UNIQ_MODES.has(state.mode);
  sortEl.querySelectorAll('button').forEach(b =>
    b.classList.toggle('on', b.dataset.sort === state.sort));
}

/* restore the whole view from the current URL (initial load + back/fwd) */
function applyURL(){
  const p = new URLSearchParams(location.search);
  const mode = p.get('mode');
  state.mode = MODES[mode] ? mode : 'characters';
  state.q = p.get('q') || '';
  const sortParam = p.get('sort');
  state.sort = (sortParam === 'az' || sortParam === 'random'
                || sortParam === 'recent' || sortParam === 'rating'
                || sortParam === 'uniqueness')
    ? sortParam : 'count';
  const seedParam = parseInt(p.get('seed'), 10);
  state.seed = (state.sort === 'random' && seedParam > 0) ? seedParam : null;
  state.favKinds = p.has('kind')
    ? new Set(p.getAll('kind')
        .filter(v => v === 'characters' || v === 'artists'))
    : new Set(['characters', 'artists']);
  state.filters = freshFilters(state.mode);
  state.labels = {};
  for (const f of facetOf()){
    for (const v of p.getAll(f)){
      state.filters[f].add(v);
      if (!state.labels[v]) state.labels[v] = v;   // slug until facets load
    }
  }
  const page = Math.max(1, parseInt(p.get('page') || '1', 10) || 1);

  $('#q').value = state.q;
  $('#modeswitch').querySelectorAll('button').forEach(b =>
    b.classList.toggle('on', b.dataset.mode === state.mode));
  syncSortControls();
  syncFavBtn();
  document.body.classList.toggle('no-sidebar', facetOf().length === 0);

  refreshChips();
  loadFacets();
  runSearch(page);
  window.scrollTo({ top: 0 });
}

/* ===== search + pagination ========================================== */
let searchSeq = 0;

async function runSearch(page){
  state.page = page;
  const seq = ++searchSeq;
  gallery.innerHTML = skeletons(24);
  statusEl.innerHTML = '';
  pagerEl.innerHTML = '';

  try {
    const data = await fetch(apiURL('/search?') + buildParams(page))
      .then(r => r.json());
    if (seq !== searchSeq) return;          // a newer search superseded us

    gallery.innerHTML = data.results.map(tileHTML).join('');
    state.total = data.total;
    state.pages = data.pages;

    renderResultCount();
    renderEmptyState();
    renderPager();
  } catch (e){
    if (seq !== searchSeq) return;
    statusEl.innerHTML =
      `<div class="big">⚠</div><div class="t1">Could not load results</div>
       <div class="t2">Is the server still running?</div>`;
  }
}

/* The two status lines, split out so removing a tile from the
   favourites page can refresh them without a second server round-trip. */
function renderResultCount(){
  const noun = MODES[state.mode].noun;
  resultEl.innerHTML =
    `<b>${state.total.toLocaleString()}</b> ${noun}` +
    (state.total === 1 ? '' : 's') +
    (state.pages > 1 ? ` · page ${state.page} of ${state.pages}` : '');
}

function renderEmptyState(){
  const noun = MODES[state.mode].noun;
  if (state.total > 0){ statusEl.innerHTML = ''; return; }

  if (state.mode === 'favourites' && favTotal === 0){
    statusEl.innerHTML = `<div class="big">♡</div>
      <div class="t1">Nothing favourited yet</div>
      <div class="t2">Tap the ♥ in the corner of any tile and it will
        show up here.</div>`;
    return;
  }
  // An empty list here is the filter's doing, not an empty database, so
  // say so -- otherwise it reads as if the favourites had gone missing.
  if (state.mode === 'favourites' && state.favKinds.size === 0){
    statusEl.innerHTML = `<div class="big">⊘</div>
      <div class="t1">Both types are hidden</div>
      <div class="t2">Tick Characters or Artists above to see your
        favourites again.</div>`;
    return;
  }
  statusEl.innerHTML = `<div class="big">⊘</div>
    <div class="t1">No ${noun}s match</div>
    <div class="t2">${state.mode === 'favourites'
      ? 'Try a different search, or show both types above.'
      : 'Try a different search or clear some filters.'}</div>`;
}

/* run a query, update the address bar, and jump to the top.
   push=false (the default is true) updates the URL without a history
   entry -- used for as-you-type search so back doesn't step per keystroke */
function go(page, push){
  runSearch(page);
  syncURL(page, push !== false);
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

function pageBtn(label, page, opts){
  opts = opts || {};
  return `<button class="pg${opts.cls ? ' ' + opts.cls : ''}"` +
    `${opts.disabled ? ' disabled' : ''}` +
    `${page ? ` data-page="${page}"` : ''}>${label}</button>`;
}

function renderPager(){
  const { page, pages } = state;
  if (pages <= 1){ pagerEl.innerHTML = ''; return; }

  const out = [pageBtn('‹ Prev', page - 1, { disabled: page <= 1 })];
  const nums = [];
  const add = p => {
    if (p >= 1 && p <= pages && !nums.includes(p)) nums.push(p);
  };
  add(1); add(2);
  for (let p = page - 1; p <= page + 1; p++) add(p);
  add(pages - 1); add(pages);
  nums.sort((a, b) => a - b);

  let prev = 0;
  for (const p of nums){
    if (p - prev > 1) out.push('<span class="pg-gap">…</span>');
    out.push(pageBtn(p, p, { cls: p === page ? 'on' : '' }));
    prev = p;
  }
  out.push(pageBtn('Next ›', page + 1, { disabled: page >= pages }));
  pagerEl.innerHTML = out.join('');
}

/* ===== facets / sidebar ============================================= */
let facetLists = {};   // name -> <div class="flist">
let facetHints = {};   // name -> <div class="fhint">

function optionHTML(name, v){
  const on = state.filters[name].has(v.value);
  return `<label class="fopt ${on ? 'on' : ''}">
    <input type="checkbox" value="${esc(v.value)}"
           data-facet="${name}" data-label="${esc(v.label)}"
           ${on ? 'checked' : ''}>
    <span class="box"></span>
    <span class="fl" title="${esc(v.label)}">${esc(v.label)}</span>
    <span class="fc">${v.count == null ? '' : fmt(v.count)}</span>
  </label>`;
}

function renderOptions(name, values, total){
  // Capture proper labels for any selected values shown here (e.g. a
  // filter restored from the URL as a bare slug).
  let labelChanged = false;
  for (const v of values){
    if (state.filters[name].has(v.value) &&
        state.labels[v.value] !== v.label){
      state.labels[v.value] = v.label;
      labelChanged = true;
    }
  }

  const shown = new Set(values.map(v => v.value));
  const pinned = [...state.filters[name]]
    .filter(v => !shown.has(v))
    .map(v => ({ value: v, label: state.labels[v] || v, count: null }));
  const all = [...pinned, ...values];
  facetLists[name].innerHTML = all.length
    ? all.map(v => optionHTML(name, v)).join('')
    : '<div class="fempty">no matches</div>';

  const hint = facetHints[name];
  if (total != null && total > values.length){
    hint.textContent =
      `${total.toLocaleString()} in total — type above to find more`;
    hint.hidden = false;
  } else {
    hint.hidden = true;
  }
  if (labelChanged) refreshChips();
}

function buildFacetGroup(name, def){
  const open = DEFAULT_OPEN.has(name);
  // A search box only helps when there are more values than are shown
  // (Character / Copyright / Artist). The small trait facets list
  // everything already, so they get no box.
  const searchable = def.total > def.values.length;
  const wrap = document.createElement('div');
  wrap.className = 'fgroup' + (open ? '' : ' collapsed') +
                   (searchable ? ' searchable' : '');
  wrap.dataset.facet = name;
  wrap.innerHTML = `
    <button class="fgroup-head" type="button">
      <span class="ti">${esc(def.label)}</span>
      <span class="badge-n" data-count="${name}" hidden></span>
      <span class="caret">▾</span>
    </button>
    <div class="fgroup-body">
      ${searchable ? `<input class="fsearch" placeholder="Type to search…"
                            data-facet="${name}">` : ''}
      <div class="flist"></div>
      <div class="fhint" hidden></div>
    </div>`;
  facetsEl.appendChild(wrap);

  facetLists[name] = wrap.querySelector('.flist');
  facetHints[name] = wrap.querySelector('.fhint');
  renderOptions(name, def.values, def.total);

  wrap.querySelector('.fgroup-head')
      .addEventListener('click', () => wrap.classList.toggle('collapsed'));

  const search = wrap.querySelector('.fsearch');
  if (search) search.addEventListener('input', debounce(async () => {
    try {
      const res = await fetch(
        apiURL('/facet/' + name) +
        '?q=' + encodeURIComponent(search.value.trim()));
      const data = await res.json();
      renderOptions(name, data.values, data.total);
    } catch {/* keep current list */}
  }, 220));
}

async function reloadFacet(name){
  if (!facetLists[name]) return;
  try {
    const res = await fetch(apiURL('/facet/' + name) + '?q=');
    const data = await res.json();
    renderOptions(name, data.values, data.total);
  } catch {/* leave as-is */}
}

async function loadFacets(){
  facetsEl.innerHTML = '';
  facetLists = {};
  facetHints = {};
  const data = await (await fetch(apiURL('/facets'))).json();
  for (const name of facetOf())
    if (data.facets[name]) buildFacetGroup(name, data.facets[name]);
  if (state.mode === 'collections') await renderCollectionSidebar();
  $('#q').placeholder = MODES[state.mode].placeholder(
    (data.total || 0).toLocaleString());
  $('#sort').querySelector('[data-sort="count"]').textContent =
    MODES[state.mode].countLabel;
  $('#fav-note').hidden = state.mode !== 'favourites';
  syncCollBtn();
}

/* ===== active filter chips ========================================== */
function refreshChips(){
  const chips = [];
  let count = 0;
  for (const f of facetOf()){
    for (const v of state.filters[f]){
      count++;
      chips.push(`<span class="achip" data-facet="${f}"
        data-value="${esc(v)}">
        <span class="cat">${FACET_LABELS[f]}</span>
        ${esc(state.labels[v] || v)}<span class="x">✕</span></span>`);
    }
  }
  chipsEl.innerHTML = chips.join('');
  clearBtn.hidden = count === 0 && !state.q;

  for (const f of facetOf()){
    const b = document.querySelector(`[data-count="${f}"]`);
    if (!b) continue;
    const n = state.filters[f].size;
    b.hidden = n === 0;
    b.textContent = n;
  }
}

function toggleFilter(facet, value, label, on){
  const set = state.filters[facet];
  if (on){ set.add(value); state.labels[value] = label; }
  else     set.delete(value);
  refreshChips();
  go(1);
}

/* tick a facet value from elsewhere (e.g. a tile's series label) */
function applyFilter(facet, value, label){
  state.filters[facet].add(value);
  state.labels[value] = label;
  refreshChips();
  reloadFacet(facet);            // re-render the sidebar group so it ticks
  go(1);
}

/* drop a tag into the search box (comma-separated -> AND-ed), then go */
function addToSearch(text){
  const box = $('#q');
  const cur = box.value.trim();
  const pieces = cur ? cur.split(',').map(p => p.trim().toLowerCase()) : [];
  const tl = text.toLowerCase();
  const next = pieces.includes(tl)
    ? cur
    : (cur ? cur + ', ' + text : text);
  box.value = next;
  state.q = next;
  refreshChips();
  go(1);
  toast('Searching ' + text);
}

/* ===== preview modal ================================================ */
const modal     = $('#modal');
const modalImg  = $('#modal-img');
const modalName = $('#modal-name');
const modalSub  = $('#modal-sub');

function openPreview(tile){
  modal.classList.add('loading');
  modalImg.removeAttribute('src');
  modalName.textContent = tile.querySelector('.name').textContent;
  const sub = tile.querySelector('.copyright, .subtag');
  modalSub.textContent = sub ? sub.textContent : '';
  modal.hidden = false;
  document.body.classList.add('noscroll');
  // URL was attached to the tile at render time so the same code
  // works against any backend (Flask returns a /img/<mode>/<slug>
  // path, the worker returns an absolute R2 URL).
  modalImg.src = tile.dataset.imgUrl || '';
}
function closePreview(){
  modal.hidden = true;
  modalImg.removeAttribute('src');
  document.body.classList.remove('noscroll');
}
modalImg.addEventListener('load',  () => modal.classList.remove('loading'));
modalImg.addEventListener('error', () => modal.classList.remove('loading'));
modal.addEventListener('click', e => {
  if (e.target.closest('[data-close]')) closePreview();
});

/* ===== dataset / browse switching =================================== */
function switchMode(mode, preset){
  if (!MODES[mode]) return;
  if (mode === state.mode && !preset) return;
  state.mode = mode;
  state.q = '';
  $('#q').value = '';
  state.filters = freshFilters(mode);
  state.labels = {};
  state.favKinds = new Set(['characters', 'artists']);
  setSelectMode(false);          // a selection never crosses datasets
  if (preset){                          // pre-apply a filter (e.g. series)
    state.filters[preset.facet] = new Set([preset.value]);
    state.labels[preset.value] = preset.label;
  }
  $('#modeswitch').querySelectorAll('button').forEach(b =>
    b.classList.toggle('on', b.dataset.mode === mode));
  document.body.classList.toggle('no-sidebar',
    MODES[mode].facets.length === 0);
  syncSortControls();
  syncFavBtn();
  refreshChips();
  loadFacets();
  go(1);
}

/* ===== events ======================================================= */
// dataset toggle
$('#modeswitch').addEventListener('click', e => {
  const btn = e.target.closest('button');
  if (btn) switchMode(btn.dataset.mode);
});

// Favourites -- a real link so Ctrl/middle-click opens its own tab,
// but a plain click stays inside the app like the mode switch does.
// Collections -- same link-then-intercept pattern as Favourites.
$('#coll-btn').addEventListener('click', e => {
  if (e.metaKey || e.ctrlKey || e.shiftKey || e.button === 1) return;
  e.preventDefault();
  switchMode('collections');
});

$('#fav-btn').addEventListener('click', e => {
  if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
  e.preventDefault();
  switchMode('favourites');
});

// Characters / Artists tickboxes -- narrow the list in place.
$('#fav-filters').addEventListener('change', e => {
  const cb = e.target.closest('[data-favkind]');
  if (!cb) return;
  if (cb.checked) state.favKinds.add(cb.dataset.favkind);
  else            state.favKinds.delete(cb.dataset.favkind);
  syncFavKindBoxes();
  go(1);
});

/* ----- import an exported favourites list -------------------------- */
const favImportPanel  = $('#fav-import-panel');
const favImportFile   = $('#fav-import-file');
const favImportGo     = $('#fav-import-go');
const favImportStatus = $('#fav-import-status');

function setFavImportOpen(open){
  favImportPanel.hidden = !open;
  $('#fav-import-btn').setAttribute('aria-expanded', String(open));
  if (!open) return;
  favImportStatus.textContent = '';
  favImportFile.value = '';
  $('#fav-import-replace').checked = false;
  $('#fav-import-replace').closest('.fopt').classList.remove('on');
}

$('#fav-import-btn').addEventListener('click',
  () => setFavImportOpen(favImportPanel.hidden));
$('#fav-import-cancel').addEventListener('click',
  () => setFavImportOpen(false));
$('#fav-import-replace').addEventListener('change', e =>
  e.target.closest('.fopt').classList.toggle('on', e.target.checked));

favImportGo.addEventListener('click', async () => {
  const file = favImportFile.files && favImportFile.files[0];
  if (!file){
    favImportStatus.textContent = 'Choose a file first.';
    return;
  }
  const form = new FormData();
  form.append('file', file);
  if ($('#fav-import-replace').checked) form.append('mode', 'replace');

  favImportGo.disabled = true;
  favImportStatus.textContent = 'Importing…';
  try {
    const res = await fetch('/api/favourites/import',
                            { method: 'POST', body: form });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.ok)
      throw new Error(data.error || ('HTTP ' + res.status));

    // The server is the source of truth for hearts, counts and order.
    await loadFavourites();
    runSearch(state.page);

    const bits = [data.added + ' added'];
    if (data.existing)  bits.push(data.existing + ' already hearted');
    if (data.duplicate) bits.push(data.duplicate + ' repeated in the file');
    if (data.unknown)   bits.push(data.unknown + ' not in this catalogue');
    favImportStatus.textContent = bits.join(', ') + '.';
    toast('Imported ' + data.added + ' favourite' +
          (data.added === 1 ? '' : 's'));
    // Hand the leftovers to the user rather than logging them: a tag the
    // catalogue no longer holds is usually a rename, not a lost artist.
    showDangling(data.unresolved, data.filename);
  } catch (err){
    favImportStatus.textContent = 'Import failed — ' + err.message;
  } finally {
    favImportGo.disabled = false;
  }
});


/* ----- what an import could not place ------------------------------ */
/* A favourites list written against an older dataset can name a tag this
   catalogue no longer holds -- typically a slave tag whose master is the
   entry Anima actually knows. Dropping those into a console line loses a
   favourite the user still cares about, so show the list, say why, and
   let it be saved for looking up later. */
let danglingList = [];
let danglingFile = '';

function closeDangling(){ $('#dangling').hidden = true; }

function showDangling(entries, filename){
  danglingList = entries || [];
  danglingFile = filename || '';
  if (!danglingList.length){ closeDangling(); return; }
  const n = danglingList.length;
  $('#dangling-sub').textContent =
    `${n} ${n === 1 ? 'entry' : 'entries'} from ${danglingFile || 'that file'}`
    + ' matched no card here.';
  $('#dangling-list').innerHTML = danglingList.map(e =>
    `<li><span class="dg-name">${esc(e.name)}</span>`
    + (e.slug ? `<code class="dg-slug" title="the tag your file used">` +
               `${esc(e.slug)}</code>` : '')
    + '</li>').join('');
  $('#dangling').hidden = false;
  $('#dangling-save').focus();
}

/* Plain text rather than CSV: the point is a list to read on a second
   monitor while Danbooru is open in a browser tab, not something to
   re-import. The old tag rides along because that is what to search for
   if the display name proves ambiguous. */
function danglingText(){
  const stamp = new Date().toISOString().slice(0, 10);
  const L = [
    'AnimaDex -- favourites left out of an import',
    'Saved ' + stamp + (danglingFile ? '   (from ' + danglingFile + ')' : ''),
    '',
    'These tags were in the exported list but match no card in this',
    'AnimaDex catalogue. That rarely means Anima has forgotten the',
    'artist: an export may have recorded a slave tag, one Danbooru',
    'keeps secondary to a master tag, and this catalogue lists only',
    'the master.',
    '',
    'To recover one:',
    '  1. Look the name up on https://danbooru.donmai.us/artists',
    '  2. Note the artist tag it uses now.',
    '  3. Search AnimaDex for that corrected name and favourite it again.',
    '',
  ];
  danglingList.forEach(e =>
    L.push('  ' + e.name + (e.slug ? '   --   ' + e.slug : '')));
  return { stamp, body: L.join('\n') + '\n' };
}

function saveDangling(){
  const { stamp, body } = danglingText();
  if (typeof URL.createObjectURL !== 'function') return;   // no Blob support
  const a = document.createElement('a');
  a.href = URL.createObjectURL(
    new Blob([body], { type: 'text/plain;charset=utf-8' }));
  a.download = 'animadex-unmatched-' + stamp + '.txt';
  document.body.appendChild(a);
  a.click();
  a.remove();
}

$('#dangling-save').addEventListener('click', saveDangling);
document.querySelectorAll('#dangling [data-dangleclose]')
        .forEach(b => b.addEventListener('click', closeDangling));

// facet checkboxes (delegated)
facetsEl.addEventListener('change', e => {
  const cb = e.target;
  if (cb.type !== 'checkbox') return;
  cb.closest('.fopt').classList.toggle('on', cb.checked);
  toggleFilter(cb.dataset.facet, cb.value, cb.dataset.label, cb.checked);
});

// active-chip removal
chipsEl.addEventListener('click', e => {
  const chip = e.target.closest('.achip');
  if (!chip) return;
  const { facet, value } = chip.dataset;
  state.filters[facet].delete(value);
  const box = facetsEl.querySelector(
    `input[data-facet="${facet}"][value="${CSS.escape(value)}"]`);
  if (box){ box.checked = false; box.closest('.fopt').classList.remove('on'); }
  refreshChips();
  go(1);
});

// clear all
clearBtn.addEventListener('click', () => {
  state.q = '';
  $('#q').value = '';
  state.filters = freshFilters(state.mode);
  facetsEl.querySelectorAll('input:checked').forEach(b => {
    b.checked = false; b.closest('.fopt').classList.remove('on');
  });
  refreshChips();
  go(1);
});

// search submits on Enter or the magnifying-glass button; typing no
// longer fires a request per keystroke. The input still auto-clears when
// the box is emptied (the native X / select-all + delete).
function submitSearch(){
  state.q = $('#q').value.trim();
  refreshChips();
  go(1);
}
$('#q').addEventListener('keydown', e => {
  if (e.key === 'Enter'){ e.preventDefault(); submitSearch(); }
});
$('#q').addEventListener('input', e => {
  if (!e.target.value && state.q){       // box was just emptied
    state.q = '';
    refreshChips();
    go(1, false);
  }
});
$('#search-go').addEventListener('click', submitSearch);

// sort toggle -- re-clicking 'random' reshuffles with a new seed.
$('#sort').addEventListener('click', e => {
  const btn = e.target.closest('button');
  if (!btn) return;
  const sort = btn.dataset.sort;
  if (sort === 'random'){
    state.sort  = 'random';
    state.seed  = Math.floor(Math.random() * 2147483646) + 1;
  } else {
    if (btn.classList.contains('on')) return;
    state.sort = sort;
    state.seed = null;
  }
  $('#sort').querySelectorAll('button').forEach(b =>
    b.classList.toggle('on', b.dataset.sort === state.sort));
  go(1);
});

/* ---- collections: select mode, bulk bar, picker ------------------- */
$('#select-toggle').addEventListener('click',
  () => setSelectMode(!state.selecting));

$('#bulk-clear').addEventListener('click', () => {
  state.selected = {};
  gallery.querySelectorAll('.tile.selected')
         .forEach(t => t.classList.remove('selected'));
  updateBulkBar();
});

$('#bulk-collect').addEventListener('click', () => {
  const targets = pickerTargets();
  if (!targets.length){ toast('Nothing selected'); return; }
  openCollections(targets);
});

// Document level: the same ＋/✎/✕ controls appear in the picker and
// in the Collections sidebar, so one handler keeps both behaving alike.
document.addEventListener('click', e => {
  if (e.target.closest('[data-colclose]')){ closeCollections(); return; }
  const add = e.target.closest('[data-cpadd]');
  if (add){
    const id = +add.dataset.cpadd;
    if ($('#colpicker').hidden) openCollections([]).then(
      () => setPendingParent(id, collNameOf(id)));
    else setPendingParent(id, collNameOf(id));
    return;
  }
  const ren = e.target.closest('[data-cpren]');
  if (ren){ renameCollection(+ren.dataset.cpren); return; }
  const note = e.target.closest('[data-cpnote]');
  if (note){
    openNoteForCollection(+note.dataset.cpnote, note.dataset.cpname,
                          note.dataset.cpcurrent);
    return;
  }
  const del = e.target.closest('[data-cpdel]');
  if (del) deleteCollection(+del.dataset.cpdel);
});

// Collections sidebar: choose which folder the gallery shows.
facetsEl.addEventListener('click', e => {
  if (state.mode !== 'collections') return;
  if (e.target.closest('#cs-manage')){ openCollections([]); return; }
  const nameBtn = e.target.closest('.cs-name');
  if (!nameBtn) return;
  const id = nameBtn.dataset.colid;
  state.filters.col = (id === COLL_ALL) ? new Set() : new Set([id]);
  state.labels[id] = nameBtn.textContent.trim();
  refreshChips();   // otherwise the active-filter bar never learns
  go(1);
});

$('#colpicker-tree').addEventListener('change', e => {
  const cb = e.target.closest('.cp-check');
  if (cb) applyMembership(+cb.dataset.cpid, cb.checked);
});

$('#variants-grid').addEventListener('click', e => {
  const a = e.target.closest('.vcard');
  if (!a) return;
  // Modified clicks fall through so the browser opens /c/<slug> natively.
  if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
  e.preventDefault();
  hidePanel();
  goToCharacter(a.dataset.vslug, a.dataset.vname);
});

$('#note-save').addEventListener('click', commitNote);
$('#note-clear').addEventListener('click', async () => {
  $('#note-text').value = '';
  syncNoteFoot();
  await commitNote();
});
$('#note-text').addEventListener('input', syncNoteFoot);
document.querySelectorAll('#variants [data-panelclose], '
                          + '#notepanel [data-panelclose]')
        .forEach(b => b.addEventListener('click', hidePanel));
$('#note-text').addEventListener('keydown', e => {
  if ((e.ctrlKey || e.metaKey) && e.key === 'Enter'){
    e.preventDefault();
    commitNote();
  }
});

$('#colpicker-newgo').addEventListener('click', async () => {
  const input = $('#colpicker-newname');
  const name = input.value.trim();
  if (!name){ toast('A collection needs a name'); input.focus(); return; }
  input.value = '';
  await createCollection(name, pendingParent);
});

$('#colpicker-newname').addEventListener('keydown', e => {
  if (e.key === 'Enter'){ e.preventDefault(); $('#colpicker-newgo').click(); }
});

document.addEventListener('keydown', e => {
  // The note and variant panels open on top of the picker, so they close
  // first -- otherwise Esc would dismiss the picker and leave the panel
  // floating over a page that no longer shows it.
  if (e.key === 'Escape' && openPanelEl){ hidePanel(); return; }
  // this dialog sits above the collection picker, so it closes first
  if (e.key === 'Escape' && !$('#dangling').hidden){
    closeDangling();
    return;
  }
  if (e.key === 'Escape' && !$('#colpicker').hidden){
    closeCollections();
    return;
  }
  if (e.key === 'Escape' && state.selecting) setSelectMode(false);
});

// gallery: browse to a series, preview, search a tag, filter, or copy
gallery.addEventListener('click', e => {
  const tile = e.target.closest('.tile');
  if (!tile) return;

  // The heart sits inside the thumbnail, ahead of everything else that
  // claims a click (dev-mode tile clicks, the copy buttons below).
  if (e.target.closest('.tile-fav-btn')){
    e.preventDefault();
    toggleFavourite(tile);
    return;
  }

  // Half-star hit areas, directly below the heart.
  const zone = e.target.closest('.ts-z');
  if (zone){
    e.preventDefault();
    setRating(tile, parseFloat(zone.dataset.stars));
    return;
  }

  // File this card into collections.
  if (e.target.closest('.collectbtn')){
    e.preventDefault();
    openCollections([{ kind: tile.dataset.kind, slug: tile.dataset.slug,
                       name: tile.dataset.name || tile.dataset.slug }]);
    return;
  }

  // ⑂ -- the family this character belongs to. Handled ahead of the
  // select-mode branch below, so the badge still works while you are
  // ticking cards rather than opening the panel instead of a tick.
  if (e.target.closest('[data-variants]')){
    e.preventDefault();
    openVariants(tile);
    return;
  }

  // Your note, from either the ✎ badge or the text in the hover overlay.
  if (e.target.closest('[data-note-edit]')){
    e.preventDefault();
    openNoteForCard(tile);
    return;
  }

  // While selecting, a bare click on a tile ticks it. The overlay's own
  // buttons still do their usual job, so you can file without leaving
  // the mode.
  if (state.selecting && !e.target.closest('.actbtn')
      && !e.target.closest('.copybtn')){
    e.preventDefault();
    toggleTileSelection(tile);
    return;
  }

  if (state.mode === 'copyrights'){
    switchMode('characters', { facet: 'copyright',
      value: tile.dataset.slug, label: tile.dataset.name });
    return;
  }

  if (e.target.closest('.previewbtn')){ openPreview(tile); return; }

  const tag = e.target.closest('.tag');
  if (tag){
    addToSearch(tag.textContent.trim());
    return;
  }

  const series = e.target.closest('.copyright');
  if (series){
    // a modified click (Ctrl/Cmd/Shift/Alt) -- and middle-click, which
    // never fires 'click' -- falls through to the browser so the link
    // opens in a new tab/window.
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault();          // plain click -> filter in-app, no reload
    // The favourites list has no series filter of its own, so a series
    // link there jumps to the character view already narrowed to it.
    if (state.mode === 'favourites'){
      switchMode('characters', { facet: 'copyright',
        value: series.dataset.copyright,
        label: series.textContent.trim() });
      return;
    }
    applyFilter('copyright', series.dataset.copyright,
                series.textContent.trim());
    return;
  }

  // "Part of X" under a variant's name. A base that is in the catalogue
  // links to its card; one that is not has no card to visit, so it opens
  // the family panel instead -- the relationship is still worth exploring.
  const base = e.target.closest('.base-link');
  if (base){
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    if (base.dataset.base) goToCharacter(base.dataset.base,
                                         base.dataset.baseName);
    else openVariants(tile);
    return;
  }

  const copy = e.target.closest('.copybtn');
  if (!copy) return;
  const trigger = escParens(tile.querySelector('.ov-trigger').textContent);
  if (copy.dataset.copy === 'all'){
    const tags = [...tile.querySelectorAll('.ov-tags .tag')]
      .map(t => escParens(t.textContent));
    copyText(trigger + ', ' + tags.join(', '), 'Trigger + tags copied');
  } else {
    copyText(trigger, state.mode === 'artists'
      ? 'Artist tag copied' : 'Trigger copied');
  }
});

// pager
pagerEl.addEventListener('click', e => {
  const btn = e.target.closest('.pg[data-page]');
  if (btn && !btn.disabled) go(Number(btn.dataset.page));
});

// keyboard: "/" focuses search, Escape closes modal / clears search
document.addEventListener('keydown', e => {
  if (e.key === 'Escape' && !modal.hidden){ closePreview(); return; }
  const typing = /^(INPUT|TEXTAREA)$/.test(document.activeElement.tagName);
  if (e.key === '/' && !typing){ e.preventDefault(); $('#q').focus(); }
  if (e.key === 'Escape' && document.activeElement === $('#q')){
    $('#q').value = ''; state.q = ''; refreshChips(); go(1);
  }
});

// browser back / forward -- restore the view from the URL
window.addEventListener('popstate', applyURL);

/* ===== mobile drawer ================================================ */
/* Below 760px the modeswitch and sort controls are reparented from the
   topbar into the sidebar, and the sidebar becomes a fixed slide-in
   drawer. We move the actual DOM nodes (not clones) so every existing
   event listener on them keeps working without rebinding. */
(() => {
  const mql       = window.matchMedia('(max-width: 760px)');
  const topbar    = document.querySelector('.topbar');
  const sidebar   = $('#sidebar');
  const searchEl  = topbar.querySelector('.search');
  const sidebarTitle = sidebar.querySelector('.sidebar-title');
  const modeswitch = $('#modeswitch');
  const sort       = $('#sort');

  // Original positions so we can restore them when crossing back.
  const home = {
    modeswitch: { parent: topbar, before: searchEl },
    sort:       { parent: topbar, before: null      },   // last child
  };

  let layout = null;   // 'mobile' | 'desktop'

  function toMobile(){
    // Insert in REVERSE so the final on-screen order is
    // modeswitch -> sort -> (sidebar-title -> facets).
    sidebar.insertBefore(sort,       sidebarTitle);
    sidebar.insertBefore(modeswitch, sort);
  }
  function toDesktop(){
    closeDrawer();
    for (const [key, pos] of Object.entries(home)){
      const el = { modeswitch, sort }[key];
      if (pos.before) pos.parent.insertBefore(el, pos.before);
      else            pos.parent.appendChild(el);
    }
  }
  function applyLayout(){
    const want = mql.matches ? 'mobile' : 'desktop';
    if (want === layout) return;
    (want === 'mobile' ? toMobile : toDesktop)();
    layout = want;
  }

  // Drawer open / close
  const toggleBtn = $('#filters-toggle');
  const closeBtn  = $('#sidebar-close');
  const backdrop  = $('#sidebar-backdrop');
  function setDrawer(open){
    document.body.classList.toggle('drawer-open', open);
    toggleBtn.setAttribute('aria-expanded', String(open));
  }
  function openDrawer(){ setDrawer(true); }
  function closeDrawer(){ setDrawer(false); }

  toggleBtn.addEventListener('click', () => {
    setDrawer(!document.body.classList.contains('drawer-open'));
  });
  closeBtn.addEventListener('click', closeDrawer);
  backdrop.addEventListener('click', closeDrawer);
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' &&
        document.body.classList.contains('drawer-open')) closeDrawer();
  });

  mql.addEventListener('change', applyLayout);
  applyLayout();
})();


/* ===== boot ========================================================= */
if ('scrollRestoration' in history) history.scrollRestoration = 'manual';
(async () => {
  // The hearted slugs must be known before the first gallery render, or
  // every tile would paint unhearted and then flicker on.
  await loadFavourites();
  loadCollCount();          // the pill's tally; not needed before paint
  applyURL();
})();
