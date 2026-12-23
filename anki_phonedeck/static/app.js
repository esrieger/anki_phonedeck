'use strict';

/* Anki Phonedeck front end. Talks only to this page's own server (/api, /media). */

const $ = (id) => document.getElementById(id);

const els = {
  title: $('title'), back: $('back'), undo: $('undo'), refresh: $('refresh'),
  banner: $('banner'), bannerText: $('banner-text'), bannerRetry: $('banner-retry'),
  decksView: $('view-decks'), deckList: $('deck-list'), decksEmpty: $('decks-empty'),
  reviewView: $('view-review'), reviewStats: $('review-stats'),
  card: $('card'), done: $('done'), doneBack: $('done-back'), actions: $('actions'),
};

const state = {
  deck: null,        // name of the deck being reviewed, or null on the deck list
  card: null,        // current card from AnkiConnect
  answerShown: false,
  busy: false,
  retry: null,       // what the banner's Retry button does
};

const EASE_NAMES = {
  4: ['Again', 'Hard', 'Good', 'Easy'],
  3: ['Again', 'Good', 'Easy'],
  2: ['Again', 'Good'],
};
const EASE_CLASSES = { Again: 'again', Hard: 'hard', Good: 'good', Easy: 'easy' };

/* ---------- helpers ---------- */

function h(tag, props = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === 'class') el.className = value;
    else if (key.startsWith('on')) el.addEventListener(key.slice(2), value);
    else el.setAttribute(key, value);
  }
  el.append(...children);
  return el;
}

async function api(action, params) {
  let res;
  try {
    res = await fetch('api', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(params ? { action, params } : { action }),
    });
  } catch (err) {
    throw new Error('Cannot reach the Phonedeck server. Check your connection.');
  }
  let body = null;
  try { body = await res.json(); } catch (err) { /* handled below */ }
  if (!res.ok || !body) throw new Error((body && body.error) || `Server error (${res.status})`);
  if (body.error) throw new Error(body.error);
  return body.result;
}

function showError(err, retry) {
  els.bannerText.textContent = err.message || String(err);
  els.banner.hidden = false;
  state.retry = retry || null;
  els.bannerRetry.hidden = !retry;
}

function clearError() {
  els.banner.hidden = true;
  state.retry = null;
}

/* Run an async action, ignoring taps while another one is in flight. */
async function guarded(fn, retry) {
  if (state.busy) return;
  state.busy = true;
  document.body.setAttribute('aria-busy', 'true');
  try {
    clearError();
    await fn();
  } catch (err) {
    showError(err, retry);
  } finally {
    state.busy = false;
    document.body.removeAttribute('aria-busy');
  }
}

function badge(kind, count) {
  return h('span', { class: `badge ${kind}${count ? '' : ' zero'}`, title: kind }, String(count));
}

function badges(stats) {
  return h('span', { class: 'badges' },
    badge('new', stats.new_count), badge('learn', stats.learn_count), badge('review', stats.review_count));
}

/* ---------- deck list ---------- */

async function loadDecks() {
  const decks = await api('deckNamesAndIds');          // { name: id }
  const names = Object.keys(decks).sort((a, b) => a.localeCompare(b));
  const stats = await api('getDeckStats', { decks: names }); // keyed by deck id
  const rows = [];
  for (const name of names) {
    const s = stats[String(decks[name])] || stats[decks[name]];
    if (!s) continue;
    if (name === 'Default' && !s.total_in_deck) continue; // Anki's empty built-in deck
    rows.push({ name, stats: s });
  }
  renderDecks(rows);
}

function renderDecks(rows) {
  els.deckList.replaceChildren(...rows.map(({ name, stats }) => {
    const parts = name.split('::');
    const depth = parts.length - 1;
    const row = h('button', { class: 'deck', style: `padding-left: ${16 + depth * 16}px`, onclick: () => openDeck(name) },
      h('span', { class: 'deck-name' },
        h('b', {}, parts[depth]),
        depth ? h('small', {}, parts.slice(0, -1).join(' › ')) : ''),
      badges(stats));
    return h('li', {}, row);
  }));
  els.decksEmpty.hidden = rows.length > 0;
}

function showDecks() {
  state.deck = null;
  state.card = null;
  els.title.textContent = 'Anki Phonedeck';
  els.back.hidden = els.undo.hidden = els.actions.hidden = true;
  els.reviewView.hidden = true;
  els.decksView.hidden = false;
  guarded(loadDecks, showDecks);
}

/* ---------- review ---------- */

function openDeck(name) {
  guarded(async () => {
    await api('guiDeckReview', { name });
    state.deck = name;
    els.title.textContent = name.split('::').pop();
    els.back.hidden = els.undo.hidden = false;
    els.decksView.hidden = true;
    els.reviewView.hidden = false;
    els.done.hidden = true;
    els.card.replaceChildren(h('div', { class: 'skeleton' }));
    await loadCard();
  }, () => openDeck(name));
}

async function refreshDeckStats() {
  const stats = await api('getDeckStats', { decks: [state.deck] });
  const s = Object.values(stats)[0];
  els.reviewStats.replaceChildren(s ? badges(s) : '');
}

async function loadCard() {
  const card = await api('guiCurrentCard');
  refreshDeckStats().catch(() => {}); // non-essential
  state.card = card;
  state.answerShown = false;
  if (!card) return showDone();
  els.done.hidden = true;
  els.card.hidden = false;
  renderCard(card.question, card.css);
  renderActions();
}

function showDone() {
  els.card.hidden = true;
  els.actions.hidden = true;
  els.done.hidden = false;
}

/* Rewrite card HTML so media goes through our /media route and nothing executes. */
function prepareCardHtml(html) {
  const media = (name) => 'media/' + encodeURIComponent(name);
  html = html.replace(/\[sound:([^\]]+)\]/g,
    (_, name) => `<audio controls preload="none" src="${media(name).replace(/"/g, '&quot;')}"></audio>`);
  const tpl = document.createElement('template');
  tpl.innerHTML = html;
  tpl.content.querySelectorAll('script, iframe, object, embed').forEach((n) => n.remove());
  tpl.content.querySelectorAll('[src]').forEach((n) => {
    const src = n.getAttribute('src');
    if (/^(media\/|data:|https?:|\/\/)/i.test(src)) return;
    let name = src;
    try { name = decodeURIComponent(src); } catch (err) { /* keep raw */ }
    n.setAttribute('src', media(name));
  });
  tpl.content.querySelectorAll('*').forEach((n) => {
    for (const attr of [...n.attributes]) if (/^on/i.test(attr.name)) n.removeAttribute(attr.name);
  });
  return tpl.content;
}

/* Cards render inside a shadow root so the deck's own CSS can't affect the app. */
function renderCard(html, css) {
  let host = els.card.firstElementChild;
  if (!host || !host.shadowRoot) {
    host = h('div');
    host.attachShadow({ mode: 'open' });
    els.card.replaceChildren(host);
  }
  const base = `
    :host { display: block; }
    .wrap { background: #fff; color: #111; border-radius: 14px; padding: 20px 16px;
            box-shadow: 0 1px 3px rgba(0,0,0,.12); overflow-wrap: anywhere; text-align: center;
            font: 20px/1.4 system-ui, sans-serif; }
    img, video { max-width: 100%; height: auto; }
    audio { max-width: 100%; }`;
  const style = document.createElement('style');
  style.textContent = base + '\n' + (css || '');
  const wrap = h('div', { class: 'wrap card' });
  wrap.append(prepareCardHtml(html));
  host.shadowRoot.replaceChildren(style, wrap);
  const anchor = host.shadowRoot.getElementById('answer');
  if (anchor) anchor.scrollIntoView({ block: 'start', behavior: 'smooth' });
}

function renderActions() {
  const card = state.card;
  els.actions.hidden = false;
  if (!state.answerShown) {
    els.actions.replaceChildren(h('button', { class: 'btn', onclick: showAnswer }, 'Show Answer'));
    return;
  }
  const labels = card.nextReviews || [];
  const eases = Array.isArray(card.buttons) && card.buttons.length ? card.buttons : labels.map((_, i) => i + 1);
  const names = EASE_NAMES[eases.length] || eases.map((e) => String(e));
  els.actions.replaceChildren(...eases.map((ease, i) =>
    h('button', { class: `btn ease ${EASE_CLASSES[names[i]] || ''}`, onclick: () => answer(ease) },
      h('span', {}, names[i]),
      h('small', {}, (labels[i] || '').replace(/[\u2066-\u2069]/g, '')))));
}

function showAnswer() {
  if (!state.card || state.answerShown) return;
  guarded(async () => {
    await api('guiShowAnswer');
    state.answerShown = true;
    renderCard(state.card.answer, state.card.css);
    renderActions();
  });
}

function answer(ease) {
  if (!state.card || !state.answerShown) return;
  guarded(async () => {
    const ok = await api('guiAnswerCard', { ease });
    if (ok === false) throw new Error('Anki did not accept that answer. Reloading the card.');
    await loadCard();
  }, () => guarded(loadCard));
}

function undo() {
  if (!state.deck) return;
  guarded(async () => {
    await api('guiUndo');
    await loadCard();
  });
}

/* ---------- wiring ---------- */

els.back.addEventListener('click', showDecks);
els.doneBack.addEventListener('click', showDecks);
els.undo.addEventListener('click', undo);
els.refresh.addEventListener('click', () => (state.deck ? guarded(loadCard) : showDecks()));
els.bannerRetry.addEventListener('click', () => state.retry && state.retry());

document.addEventListener('keydown', (e) => {
  if (!state.deck || e.ctrlKey || e.metaKey || e.altKey) return;
  const ease = Number(e.key);
  if (e.key === ' ' || e.key === 'Enter') {
    if (e.target.tagName === 'BUTTON') return; // let a focused button handle its own activation
    e.preventDefault();
    if (state.answerShown) {
      const eases = state.card.buttons || [1, 2, 3, 4];
      answer(eases[eases.length === 4 ? 2 : 1]); // "Good"
    } else showAnswer();
  } else if (ease >= 1 && ease <= 4 && state.answerShown) {
    const eases = state.card.buttons || [1, 2, 3, 4];
    if (ease <= eases.length) answer(eases[ease - 1]);
  } else if (e.key === 'u' || e.key === 'U') {
    undo();
  } else if (e.key === 'Escape') {
    showDecks();
  }
});

/* Refresh counts when returning to the tab (e.g. after reviewing in Anki itself). */
document.addEventListener('visibilitychange', () => {
  if (!document.hidden && !state.deck && !state.busy) showDecks();
});

showDecks();
