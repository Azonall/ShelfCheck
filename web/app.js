'use strict'
const $ = (s) => document.querySelector(s),
  $$ = (s) => [...document.querySelectorAll(s)]
const modal = $('dialog'),
  main = $('main')
const esc = (x) =>
  String(x ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
const icon = (name, n = 18) =>
  `<svg class="icon" width="${n}" height="${n}" aria-hidden="true"><use href="/icons.svg#${name}"/></svg>`
const link = (url, title) =>
  `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${title} ${icon('arrow-up-right', 15)}</a>`
const img = (src, alt = '', lazy = true) =>
  src
    ? `<img ${lazy ? 'loading="lazy"' : ''} src="${esc(src)}" alt="${esc(alt)}">`
    : `<span class="placeholder">${icon('book-open', 30)}</span>`
function bookImage(book, lazy = true, key = book.key || id) {
  const custom = state.household.covers?.[volumeKey(key,book)]
  if (custom && !book.isbn) return img(custom, '', lazy).replace('<img ', '<img referrerpolicy="no-referrer" ')
  if (!book?.isbn) return img(book?.image, '', lazy)
  const urls = [custom,book.image]
  if (state.profile.providers.includes('uk')) urls.push('https://cdn.theportobellobookshop.com/img/' + book.isbn + '.jpg')
  if (state.profile.providers.includes('openlibrary')) urls.push('https://covers.openlibrary.org/b/isbn/' + book.isbn + '-M.jpg?default=false')
  const [first, ...rest] = [...new Set(urls.filter(url => typeof url === 'string' && url.startsWith('https://')))]
  return img(first, '', lazy).replace('<img ', '<img referrerpolicy="no-referrer" data-backups="' + esc(JSON.stringify(rest)) + '" ')
}
const btn = (act, name, label) =>
  `<button class="square" data-act="${act}" aria-label="${label}" title="${label}">${icon(name, 19)}</button>`
const names = { all: 'All formats', novel: 'Light Novels', manga: 'Manga', anime: 'Anime' }
const kind = (b) => (b.kind === 'novel' ? 'Light novel' : 'Manga')
const formatDate = (d) =>
  new Date(d + 'T12:00:00').toLocaleDateString('en-GB', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  })
const stamp = (t) =>
  new Date(t * 1000).toLocaleString('en-GB', {
    day: 'numeric',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
  })
const future = (b) => b.date > state.today
const ownershipCode = b => b.claim || b.isbn || b.slot
const owned = b => state.library.owned.includes(ownershipCode(b))
const watched = (v) => state.library.watched.includes(id + '-' + v.number)
const byDate = (a, b) => a.date.localeCompare(b.date)
const pub = (b) => (b.source.includes('hachette') ? 'Hachette UK' : 'The Portobello Bookshop')
let state,
  id,
  s,
  filter = 'all',
  gaps = false,
  toastTimer,
  pollTimer
async function api(endpoint, payload) {
  const r = await fetch(
    '/api/' + endpoint,
    payload
      ? {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        }
      : {},
  )
  const d = await r.json()
  if (!r.ok) throw Error(d.error || 'Please try again.')
  return d
}
function toast(msg) {
  $('#toast').textContent = msg
  $('#toast').classList.add('show')
  clearTimeout(toastTimer)
  toastTimer = setTimeout(() => $('#toast').classList.remove('show'), 2600)
}
let shopping = {alerts: [], prices: {}, tag: ''}
let dealFilter = 'On deal'
let scanning = false

function checkMenu(key, target = 'series') {
  const report = state.reports[key + ':' + target]
  const lines = report ? [...report.changes, ...report.issues] : []
  return `<div class="checkMenu">
    <button class="secondary" data-act="force" data-id="${esc(key)}" data-target="${esc(target)}">${icon('refresh-cw', 16)}Check again</button>
    <div role="status">${report ? `<small>Checked ${stamp(report.at)}</small>
      <p>${report.changes.length ? 'Updated' : 'No changes'}${report.issues.length ? ' · Some checks incomplete' : ''}</p>
      ${lines.map(line => `<small>${esc(line)}</small>`).join('')}` : '<small>No manual check yet</small>'}</div></div>`
}

async function forceCheck(button) {
  const {id: key, target} = button.dataset
  const payload = {id: key}
  if (target.startsWith('book-')) payload.isbn = target.slice(5)
  if (target.startsWith('gap-')) {
    const [, kind, n] = target.split('-')
    payload.gap = [kind, Number(n)]
  }
  if (target.startsWith('anime-')) payload.number = Number(target.slice(6))
  const status = button.nextElementSibling
  button.disabled = true
  status.textContent = 'Checking sources…'
  try {
    const report = await api('recheck', payload)
    state.reports[key + ':' + target] = report
    await load(false, true)
    if (!button.isConnected || !modal.open) return
    button.parentElement.outerHTML = checkMenu(key, target)
    if (payload.gap) {
      const found = s.books.find(b => b.kind === payload.gap[0] && Number(b.n) === payload.gap[1])
      if (found?.isbn) detail(key, found.isbn, true)
    }
    if (payload.isbn) detail(key, payload.isbn, true)
    else if (payload.number !== undefined && id === key) seasonDetail(payload.number, true)
  } catch (error) {
    status.textContent = error.message
    button.disabled = false
  }
}

function freshPrice(isbn) {
  const result = shopping.prices[isbn]
  return result && Date.now() / 1000 - result.at < 900 ? result : null
}

function amazonButton(isbn) {
  const offer = freshPrice(isbn)?.amazon
  const tag = shopping.tag ? '&tag=' + encodeURIComponent(shopping.tag) : ''
  const url = offer?.url || 'https://www.amazon.co.uk/s?k=' + encodeURIComponent(isbn) + tag
  return `<a class="secondary" href="${esc(url)}" target="_blank" rel="noopener noreferrer sponsored">${offer ? 'Amazon UK · ' + money(offer.price) : 'Search Amazon UK'} ${icon('arrow-up-right', 14)}</a>`
}

function disclosure() {
  return shopping.tag ? '<p class="disclosure">As an Amazon Associate I earn from qualifying purchases. Qualifying purchases may earn me a commission and help fund new features.</p>' : ''
}

const removed = key => state.series[key].removed && !state.library.following.includes(key)
function missingBooks() {
  const seen = new Set()
  const books = []
  for (const [key, series] of Object.entries(state.series)) {
    if (removed(key)) continue
    for (const book of visibleSeries(series).books) {
      if (!book.isbn || owned(book) || seen.has(book.isbn)) continue
      seen.add(book.isbn)
      books.push({...book, key})
    }
  }
  return books
}

function dealList(book) {
  const result = freshPrice(book.isbn)
  const offers = [...(result?.discounts || [])]
  if (result?.amazon?.before) offers.push({shop:'Amazon UK', ...result.amazon})
  return offers
}

function dealsPage() {
  const books = missingBooks()
  const shops = state.profile.providers.includes('shops')
  const groups = new Map()
  for (const book of books) {
    const deals = dealList(book)
    if (dealFilter === 'Released' && future(book)) continue
    if (dealFilter === 'Preorder' && !future(book)) continue
    if (dealFilter === 'On deal' && !deals.length) continue
    const {isbn, key} = book
    const alert = shopping.alerts.includes(isbn)
    const result = freshPrice(isbn)
    const rows = result?.rows.filter(row => !row[4]) || []
    const prices = deals.map(d => `<strong>${esc(d.shop)} · ${money(d.price)} <s>${money(d.before)}</s>${d.rrp ? ' RRP' : ''}</strong>`)
    const price = prices.join(' ') || (rows.length ? 'From ' + money(Math.min(...rows.map(row => row[2]))) : '')
    if (!groups.has(key)) groups.set(key, [])
    groups.get(key).push(`<article class="missingBook">
      <button data-act="detail" data-id="${esc(key)}" data-isbn="${isbn}" aria-label="Open ${kind(book)} volume ${esc(book.n)}">${bookImage(book)}</button>
      <div><b>${kind(book)} · Vol. ${esc(book.n)}</b>
        <small>${future(book) ? 'Preorder' : 'Released'} · ${formatDate(book.date)} · ${isbn}</small>
        <div class="dealPrice">${price}</div><small>${result ? 'Price checked ' + stamp(result.at) : 'No recent verified price'}</small>
      </div>
      <div class="dealActions">${amazonButton(isbn)}
        <button data-act="alert" ${!shops && !alert ? 'disabled' : ''} data-id="${esc(key)}" data-isbn="${isbn}" aria-pressed="${alert}">${alert ? 'Stop price alerts' : 'Alert me on deals'}</button>
      </div></article>`)
  }
  return `<div class="body subpage deals"><h1>Missing Books &amp; Deals</h1>
    <p>${shops ? 'UK print prices before delivery. Opt in per book for in-app UK shop deal alerts.' : 'Enable UK price comparison in your household profile to check deals.'}</p>${disclosure()}
    ${books.some(b => shopping.alerts.includes(b.isbn) && freshPrice(b.isbn)?.discounts?.length)
      ? '<p role="status" class="dealPrice"><strong>Price alert · A book you track is on deal.</strong></p>' : ''}
    <div class="toolbar"><div class="tabs">${['All', 'Released', 'Preorder', 'On deal'].map(label =>
      `<button data-act="dealFilter" data-filter="${label}" class="${dealFilter === label ? 'active' : ''}">${label}</button>`).join('')}</div>
      <button class="secondary" data-act="scan" ${scanning || !books.length || !shops ? 'disabled' : ''}>${scanning ? 'Checking prices…' : 'Check missing prices'}</button></div>
    ${[...groups].map(([key, rows]) => `<h2><a href="#${esc(key)}">${esc(state.series[key].title)}</a></h2>${rows.join('')}`).join('') ||
      '<p>' + (dealFilter === 'On deal' ? 'No verified deals yet.' : 'No missing books in this view.') + '</p>'}</div>`
}

async function scanPrices() {
  scanning = true
  render()
  let failed = 0
  try {
    for (const book of missingBooks()) {
      if (id !== 'deals') break
      if (owned(book) || freshPrice(book.isbn)) continue
      try {
        const result = await api('prices', {id:book.key, isbn:book.isbn})
        if (result.rows.length || result.amazon) shopping.prices[book.isbn] = result
        else failed++
      } catch { failed++ }
      if (id === 'deals') render()
    }
  } finally {
    scanning = false
    if (id === 'deals') {
      render()
      if (failed) toast(`No verified price for ${failed} book(s).`)
    }
  }
}

function header() {
  $('header').innerHTML =
    `<a class="brand" href="#library"><img src="/mark.svg" alt="">Shelf<span>Check</span></a>
 <nav><a href="#library" class="${!['feed','deals'].includes(id) ? 'current' : ''}">${icon('library-big', 19)}My Library</a>
 <a href="#feed" class="${id === 'feed' ? 'current' : ''}">${icon('calendar-days', 18)}Release Feed</a>
 <a href="#deals" class="${id === 'deals' ? 'current' : ''}" aria-label="Missing Books &amp; Deals">${icon('tag', 18)}Deals${shopping.alerts.some(code => !state.library.owned.includes(code) && freshPrice(code)?.discounts?.length) ? ' ●' : ''}</a></nav>
 <div class="right"><button class="search" data-act="search" aria-label="Search series">${icon('search')}<span>Search or add…</span><kbd>/</kbd></button>
 ${btn('settings', 'settings', 'Settings')}</div>`
}
function hero() {
  const next = s.books.filter(future).sort(byDate)[0]
  const front = s.books.find(b => b.image || state.household.covers?.[volumeKey(id,b)]) || s.books.find(b => b.isbn)
  const following = state.library.following.includes(id)
  const rating = s.mal
    ? link(
        'https://myanimelist.net/anime/' + s.mal,
        `<span class="mal">MAL</span> MyAnimeList <b>${s.score.toFixed(2)}</b><small>/10</small>`,
      )
    : ''
  return `<section class="hero ${s.banner ? '' : 'fallback'}">
 <div class="backdrop">${s.banner || !front ? img(s.banner || coverFor(s), '', false) : bookImage(front,false,id)}</div>
 <div class="intro">
 ${s.logo ? `<img class="logo" src="${s.logo}" alt="">` : ''}
 <h1>${esc(s.title)}</h1>
 ${
   s.year
     ? `<div class="meta">${s.year}${s.age ? '<span class="age">' + esc(s.age) + '</span>' : ''}<i></i>${s.genres.map(esc).join('<em>•</em>')}</div>
 <div class="scores">${rating}${s.alScore ? link('https://anilist.co/anime/' + s.al, `<span class="al">A<span>L</span></span> AniList <b>${esc(s.alScore)}%</b>`) : ''}</div>`
     : ''
 }
 ${s.description?.length > 175 ? `<p>${esc(s.description.slice(0,175).replace(/\s+\S*$/, ''))}… <button data-act="readMore">Read more</button></p>` :
 `<p>${esc(s.description || (s.kind === 'anime' ? 'Anime series' : 'English print editions · UK catalogue'))}</p>`}
 <div class="actions"><button data-act="follow" class="primary" aria-pressed="${following}">${icon(following ? 'bookmark-check' : 'bookmark-plus', 19)}${following ? 'Following' : 'Follow series'}</button>
 ${btn('more', 'ellipsis', 'Series options')}</div>
 </div>
 ${next ? `<button class="nextRelease" data-act="detail" data-isbn="${next.isbn}">${next.image ? img(next.image, '', false) : '<div class="dateIcon">' + icon('calendar-days', 28) + '</div>'}<span><small>Next UK release</small><strong>${kind(next)} Vol. ${next.n}</strong>${formatDate(next.date)}</span>${icon('chevron-right')}</button>` : ''}
 </section>`
}
const formats = ['novel', 'manga', 'anime']
const enabled = new Set(formats)
try {
  for (const key of formats) {
    if (localStorage.getItem('shelfcheck.' + key) === 'off') enabled.delete(key)
  }
} catch {}

// Count physical volume numbers once. Exact ISBN records remain accessible in detail.
function shelfBooks(series) {
  const groups = new Map()
  for (const b of series.books) {
    const key = 'slot:' + volumeKey(series.shelfKey,b)
    if (!groups.has(key)) groups.set(key, [])
    groups.get(key).push(b)
  }
  return Array.from(groups, ([claim, books]) => {
    const exact = books.find(owned)
    if (exact || books.length === 1) return exact || books[0]
    const first = books.find(b => !future(b)) || books[0]
    return {...first, claim}
  })
}
function visibleSeries(series) {
  return {
    ...series,
    books: [...shelfBooks(series), ...(series.gaps || [])].filter(b => enabled.has(b.kind)).sort((a, b) => Number(a.n) - Number(b.n)),
    seasons: enabled.has('anime') ? series.seasons : [],
  }
}

const layouts = {spines:'Bookshelf', gallery:'Gallery', list:'List'}
let layout = 'spines'
try {
  const saved = localStorage.getItem('shelfcheck.layout')
  if (Object.hasOwn(layouts,saved)) layout = saved
} catch {}

function layoutPicker() {
  return `<div class="layoutPicker" role="group" aria-label="Shelf layout">${Object.entries(layouts).map(([value,label]) =>
    `<button data-act="layout" data-view="${value}" aria-pressed="${layout === value}">${label}</button>`).join('')}</div>`
}

function progressFor(key, books) {
  const available = books.filter(b => !future(b) || owned(b))
  const missing = available.filter(b => !owned(b))
  const total = available.length
  const count = total - missing.length
  const read = available.filter(b => reading(key,b) === 'Read').length
  const percent = total ? Math.min(count === total ? 100 : 99, Math.round(100 * count / total)) : 0
  return {total,count,missing,read,percent,complete:total > 0 && count === total}
}

function spine(book) {
  if (layout !== 'spines') return ''
  const label = reading(id,book) || (owned(book) ? 'On shelf' : future(book) ? 'Upcoming' : 'Missing')
  return `<span class="binding" aria-hidden="true"><b class="spineNumber">${esc(book.n.padStart(2,'0'))}</b>
    <span>${esc(label)}</span></span>`
}

function toolbar() {
  const kinds = ['all', ...formats.filter(k => k === 'anime' ? s.seasons.length : s.books.some(b => b.kind === k))]
  if (!kinds.includes(filter) || kinds.length < 3) filter = 'all'
  return `<div class="toolbar formatBar"><div class="tabs">${(kinds.length > 2 ? kinds : []).map((k) => `<button class="${k === filter ? 'active' : ''}" data-act="filter" data-kind="${k}">${names[k]}</button>`).join('')}</div>
 <div class="tools"><button role="switch" aria-checked="${gaps}" data-act="gaps"><span class="toggle"></span>Gaps only</button>
 ${filter !== 'anime' && s.books.some((b) => !future(b)) ? `<button class="secondary" data-act="box">${icon('package', 17)}Mark several owned</button>` : ''}</div></div>`
}
function cover(b, anime, lazy = true) {
  const done = anime ? watched(b) : owned(b)
  const upcoming = !done && (anime ? b.upcoming : future(b))
  const title = anime ? b.title || 'Season ' + b.number : 'Vol. ' + b.n
  const status = done
    ? anime
      ? 'Watched'
      : 'Owned'
    : upcoming
      ? 'Upcoming'
      : anime
        ? 'Unwatched'
        : 'Missing'
  const cls = done ? 'done' : upcoming ? 'soon' : 'missing'
  const action = anime ? 'watch' : 'own'
  const val = anime ? b.number : b.isbn
  const label = anime ? title : kind(b) + ' ' + title
  return `<article class="volume ${cls}">
 <button class="poster" data-act="${anime ? 'seasonDetail' : 'detail'}" data-isbn="${val}" aria-label="Open ${esc(label)} · ${status}${anime ? '' : ' ' + esc(reading(id,b))}">
 ${anime ? img(b.image, '', lazy) : spine(b) + bookImage(b,lazy)}
 <span class="tick">${icon(upcoming ? 'calendar-days' : 'check', 16)}</span></button>
 <div class="caption"><strong>${esc(title)}</strong></div>
 ${anime ? "" : readingNote(id,b)}
 ${upcoming ? `<div class="status">Upcoming · ${anime ? esc(b.year || 'Announced') : formatDate(b.date)}</div>` :
 `<button class="status" data-act="${action}" data-isbn="${anime ? val : esc(ownershipCode(b))}" aria-pressed="${done}" aria-label="${anime ? 'Watched' : 'Owned'} · ${esc(label)}">
 ${icon(done ? 'circle-check' : 'circle-dashed', 14)}${done ? status : anime ? 'Mark watched' : 'Mark owned'}</button>`}
 </article>`
}
function shelf(k) {
  const all = s.books.filter(b => b.kind === k)
  if (!all.length) return ''
  const {total,count,read,percent,complete,missing:needed} = progressFor(id,all)
  const show = gaps ? needed : all
  const ongoing = all.find(b => reading(id,b) === 'Reading')
  const gapText = needed.slice(0,6).map(b => esc(b.n)).join(', ')
  const missing = all.filter(book => book.slot)
  const title = names[k]
  const paid = all.reduce((sum,b) => sum + (state.household.paid[volumeKey(id,b)] || 0),0)
  const prices = needed.map(b => freshPrice(b.isbn)?.rows?.filter(row => !row[4]).map(row => row[2]).sort((a,b) => a-b)[0]).filter(Number.isFinite)
  const budget = [paid ? money(paid) + ' spent' : '', prices.length ? money(prices.reduce((sum,p) => sum+p,0)) + ' for ' + prices.length + ' of ' + needed.length + ' missing · before delivery' : ''].filter(Boolean).join(' · ')
  const notice = missing.length
    ? `<p class="searchNote">${missing.length} UK print ${missing.length === 1 ? 'edition needs' : 'editions need'} verification. ${printCheck()}</p>`
    : ''
  const cards = show.map((book, index) => book.isbn ? cover(book, false, index >= 8) :
    `<article class="volume unverified ${owned(book) ? 'done' : ''}">
      <button class="poster" data-act="gapMenu" aria-label="Open ${kind(book)} volume ${book.n} · ${owned(book) ? 'Owned' : 'Missing'} ${esc(reading(id,book))}" data-kind="${k}" data-n="${book.n}">${spine(book)}${state.household.covers?.[volumeKey(id,book)] ? bookImage(book) : `<span class="placeholder">${icon('book-open', 28)}Vol. ${book.n}</span>`}${owned(book) ? `<span class="tick">${icon('check',16)}</span>` : ''}</button>
      <div class="caption"><strong>Vol. ${book.n}</strong></div>
      <small>Edition unverified</small>${readingNote(id,book)}
      <button class="status" data-act="own" aria-label="Owned · ${kind(book)} Vol. ${esc(book.n)}" data-isbn="${esc(book.slot)}" aria-pressed="${owned(book)}">${owned(book) ? 'Owned' : 'Mark owned'}</button>
    </article>`)
  return `<section class="shelf printShelf" data-format="${k}">
 <div class="shelfStats">
   <span class="count">${count} / ${total} owned</span>
   <span>${read} read</span>
   ${total ? `<progress aria-label="${title} ownership" value="${count}" max="${total}"></progress>
   <b>${complete ? '✓ Collected' : percent + '%'}</b>` : '<span>Upcoming only</span>'}
 </div>
 <div class="rowhead"><h2>${icon(k === 'manga' ? 'library-big' : 'book-open', 22)}${title}</h2>
 <div class="jumpLinks">
 ${needed.length ? `<button data-act="nextGap">Next missing · ${esc(needed[0].n)} ${icon('chevron-right',15)}</button>` : ''}
 ${ongoing && !gaps ? `<button data-act="resume">Continue · ${esc(ongoing.n)}</button>` : ''}
 </div>
 <div class="arrows">${btn('prev', 'chevron-left', 'Previous ' + title)}${btn('next', 'chevron-right', 'Next ' + title)}</div></div>
 <div class="strip ${layout}" data-key="${k}">${cards.join('') || '<small>No gaps in this row.</small>'}</div>
 ${needed.length ? `<p class="missingSummary">Missing · ${gapText}${needed.length > 6 ? ' and ' + (needed.length-6) + ' more' : ''}</p>` : ''}${budget ? `<small>${budget}</small>` : ""}${notice}</section>`
}
function tile(key, reason = false) {
  const a = visibleSeries(state.series[key])
  const count = a.books.filter(owned).length
  const hidden = !a.books.length && !a.seasons.length && (state.series[key].books.length || state.series[key].seasons.length)
  return `<a href="#${key}" class="tile"><div class="poster">${a.books.some(b => b.isbn) ? bookImage(a.books.find(b => b.isbn),true,key) : img(coverFor(a))}</div><strong>${esc(a.title)}</strong><small>${hidden ? 'Formats hidden' : reason ? esc(a.why) : !a.books.length && a.seasons.length ? a.seasons.length + (a.seasons.length === 1 ? ' anime entry' : ' anime entries') : count + ' / ' + a.books.filter((x) => !future(x) || owned(x)).length + ' owned'}</small></a>`
}
function related() {
  const known = new Set(Object.values(state.series).map(a => searchKey(a.title)))
  const suggestions = (s.recommendations || []).filter(a => !known.has(searchKey(a.title)))
  const cards = suggestions.map(a => `<button class="tile" data-act="suggestion" data-title="${esc(a.title)}">
    <div class="poster">${img(a.image)}</div><strong>${esc(a.title)}</strong><small>Find series</small></button>`)
  for (const [key, other] of Object.entries(state.series)) {
    if (!removed(key) && key !== id && other.genres?.some(g => s.genres?.includes(g))) cards.push(tile(key))
  }
  return `<section class="shelf recs"><h2>${icon('sparkles', 22)}You May Also Like</h2>
    <div class="tiles">${cards.slice(0,6).join('') || '<p>No related titles available yet.</p>'}</div></section>`
}

const requests = new Map()
function background(endpoint, payload, target, paint) {
  const identity = endpoint === 'episodes'
    ? [s.title, s.seasons.find(v => v.number === payload.number)?.al]
    : []
  const checkTarget = endpoint === 'episodes' ? 'anime-' + payload.number : 'book-' + payload.isbn
  const checked = state.reports[payload.id + ':' + checkTarget]?.at
  const key = JSON.stringify([endpoint, payload, identity, state.profile.revision, checked])
  let saved
  try {
    saved = JSON.parse(localStorage.getItem(key))
    if (saved) paint(saved.data)
  } catch {}
  if (saved && Date.now() - saved.time < 900000) return
  if (!requests.has(key)) {
    const start = performance.now()
    requests.set(key, api(endpoint, payload).finally(() => {
      performance.measure(endpoint === 'prices' ? 'Retailer lookup' : endpoint, {start})
      requests.delete(key)
    }))
  }
  requests.get(key).then(data => {
    if (saved && endpoint === 'episodes') {
      for (const k of ['cast','episodes','languages']) {
        if (!data[k]?.length && saved.data[k]) data[k] = saved.data[k]
      }
    }
    if (!Object.keys(data).length || (saved && (data.rows?.length === 0 || data.synopsis === ''))) return
    paint(data)
    try {
      if (endpoint !== 'prices') localStorage.setItem(key, JSON.stringify({data, time: Date.now()}))
    } catch {}
  }).catch(() => {
    if (!saved && endpoint === 'prices') target.textContent = 'Shop prices unavailable.'
  })
}

function seasonDetail(number, checked = false) {
  const start = performance.now()
  const description = s.description
  const season = s.seasons.find(v => v.number === number)
  dialog(esc(season.title || s.title + ' · Season ' + number),
    `<div class="feature"><div class="poster">${img(season.image,'',false)}</div><div class="summary"></div></div>
     ${checkMenu(id, 'anime-' + number)}<div class="cast"></div><div class="episodes"></div>`)
  const summary = $('.summary'), list = $('.episodes'), cast = $('.cast')
  function paint(data) {
    const item = {...season, ...data}
    const languages = new Set(item.languages || [])
    if (item.dub === true) languages.add('English')
    const dates = [['Japanese broadcast', item.broadcast], ['UK availability', item.ukDate], ['Dub release', item.dubDate]]
    summary.innerHTML = `<small>${esc(item.group || 'Main Series')} · ${item.upcoming ? 'Announced' : 'Anime'}</small>
      <p>${esc(item.overview || (number === 1 ? description : '') || 'Overview unavailable.')}</p>
      ${dates.map(([label,date]) => date ? `<p>${label} · ${esc(date)}</p>` : '').join('')}
      ${languages.size ? '<p>Dub languages · ' + [...languages].map(esc).join(', ') + '</p>' : ''}`
    if (item.cast?.length) {
      cast.innerHTML = '<h3>Cast</h3><div>' + item.cast.map(person =>
        `<details><summary>${img(person.portrait)}<strong>${esc(person.name)}</strong></summary>
         <p>${esc(person.bio)}</p>${person.voices.map(v => `<p>${esc(v.language)} · ${esc(v.name)}</p>`).join('')}</details>`
      ).join('') + '</div>'
    }
    list.innerHTML = '<h3>Episodes</h3>' + ((item.episodes || []).map((episode,i) =>
      `<article><small>${esc(episode.number ?? i+1)}</small><div><strong>${esc(episode.title || 'Episode ' + (i+1))}</strong>
      ${episode.summary ? '<p>' + esc(episode.summary) + '</p>' : ''}</div></article>`).join('') || '<p>No episode details available yet.</p>')
  }
  paint({})
  performance.measure('Season detail', {start})
  if (!checked && Date.now() / 1000 - (state.reports[id + ':anime-' + number]?.at || 0) > 900) background('episodes', {id, number}, summary, paint)
}

function printCheck() {
  if (!state.profile.providers.includes('uk')) return '<button data-act="profile">Choose print sources</button>'
  return state.refreshing || state.checking?.includes(id)
    ? 'Checking editions…'
    : '<button data-act="checkPrint">Check this series</button>'
}

function printNote() {
  if (filter === 'anime' || (!enabled.has('novel') && !enabled.has('manga')) || !s.custom || s.kind === 'anime') return ''
  if (state.checking?.includes(id)) return '<p class="searchNote">Checking UK print editions…</p>'
  if (!state.series[id].books.length)
    return `<p class="searchNote">No UK print volumes verified yet. ${printCheck()}</p>`
  return ''
}
function animeShelf() {
  if (!s.seasons.length) return ''
  const groups = ['Main Series', 'Specials', 'Films', 'Spin-offs']
  const rows = groups.map(group => {
    const entries = s.seasons.filter(v => (groups.includes(v.group) ? v.group : 'Main Series') === group)
    if (!entries.length) return ''
    const visible = gaps ? entries.filter(v => !v.upcoming && !watched(v)) : entries
    const label = group === 'Main Series' ? 'Show' : group
    return `<details data-group="${group}">
      <summary>${label}<span class="count">${visible.length}</span>${icon('chevron-right')}</summary>
      <div class="animeGrid">${visible.map(v => cover(v, true)).join('') || '<small>No gaps in this group.</small>'}</div>
    </details>`
  })
  return `<section class="shelf animeGroups"><h2>${icon('tv', 22)}Anime</h2>${rows.join('')}</section>`
}

function seriesPage() {
  const controls = toolbar()
  const shelves = formats.filter(k => enabled.has(k) && (filter === 'all' || k === filter))
    .map(k => k === 'anime' ? animeShelf() : shelf(k)).join('')
  const hidden = !shelves && (state.series[id].books.length || state.series[id].seasons.length || !enabled.size)
  return hero() + `<div class="body">${hidden ? '<p class="searchNote">Formats hidden. <button data-act="settings">Open Settings</button></p>' : controls + (filter !== 'anime' && s.books.length ? layoutPicker() : '') + printNote() + shelves}${related()}</div>`
}
let undoKey
let order = 'Title'

function collectionTile(key, series, summary) {
  const first = series.books.find(b => b.image || state.household.covers?.[volumeKey(key,b)]) || series.books.find(b => b.isbn)
  const art = first ? bookImage(first,true,key) : img(coverFor(series))
  const {count,total,read,complete,percent} = summary
  const print = series.books.length > 0
  const status = print ? `${count} / ${total} owned · ${read} read` : series.seasons.length ?
    `${series.seasons.filter(v => state.library.watched.includes(key+'-'+v.number)).length} / ${series.seasons.length} watched` :
    state.series[key].books.length || state.series[key].gaps.length || state.series[key].seasons.length ? 'Formats hidden' : 'No volumes yet'
  const rows = layout !== 'spines' ? '' : ['novel','manga'].map(k => {
    const group = series.books.filter(b => b.kind === k)
    if (!group.length) return ''
    return `<span class="miniRow"><small>${firstName(k)}</small><span class="miniRack">${group.slice(0,12).map(b =>
      `<span class="${owned(b) ? 'filled' : future(b) ? 'later' : ''}" aria-label="Vol. ${esc(b.n)} · ${owned(b) ? 'Owned' : future(b) ? 'Upcoming' : 'Missing'}">${esc(b.n)}</span>`).join('')}
      ${group.length > 12 ? `<small>+${group.length-12}</small>` : ''}</span></span>`
  }).join('')
  return `<a href="#${esc(key)}" class="tile"><div class="poster">${art}</div>
    <div class="tileText"><strong>${esc(series.title)}</strong>
    <small>${status}</small>${rows}</div>
    ${total ? `<span class="percent ${complete ? 'collected' : ''}">${complete ? '✓ Collected' : percent+'%'}</span>` : ''}</a>`
}

function library() {
  const keys = Object.keys(state.series).filter(k => !removed(k))
  const followed = [...state.library.following]
  const saved = new Set(followed)
  const others = keys.filter(k => !saved.has(k))
  const records = new Map(keys.map((key,index) => {
    const series = visibleSeries(state.series[key])
    return [key,{series, index, summary:progressFor(key,series.books)}]
  }))
  const progress = ({summary}) => summary.missing.length ? summary.missing.length / summary.total : 2
  const sort = (a,b) => {
    const x = records.get(a), y = records.get(b)
    if (order === 'Recently added') return y.index - x.index
    return (order === 'Nearly complete' && progress(x)-progress(y)) || x.series.title.localeCompare(y.series.title)
  }
  const tiles = list => `<div class="collection ${layout}">${list.sort(sort).map(key => {
    const {series,summary} = records.get(key)
    return collectionTile(key,series,summary)
  }).join('')}</div>`
  const totals = followed.map(key => records.get(key).summary)
  const sum = field => totals.reduce((n,row) => n + row[field],0)
  return `<div class="body subpage libraryPage">
    <div class="libraryHead"><h1>My Library</h1><div class="shelfAdd">
      <button class="secondary" data-act="quickScan">Scan ISBN</button>
      <button class="primary" data-act="add">${icon('plus')}Add series</button></div></div>
    ${undoKey && removed(undoKey) ? `<p role="status">${esc(state.series[undoKey].title)} removed. <button class="secondary" data-act="restore">Undo</button></p>` : ''}
    ${followed.length ? `<p class="ledger"><span><b>${sum('count')}</b> owned</span><span><b>${sum('read')}</b> read</span><span><b>${followed.length}</b> series</span><span><b>${sum('complete')}</b> collected</span></p>` : ''}
    <div class="libraryTools">${layoutPicker()}<label>Sort by <select id="sortShelf">${['Title','Recently added','Nearly complete'].map(o => `<option ${order === o ? 'selected' : ''}>${o}</option>`).join('')}</select></label></div>
    ${tiles(followed)}
    ${others.length ? `<h2>More series</h2>${tiles(others)}` : ''}
    ${dashboard()}</div>`
}
function feed() {
  const keys = state.library.following
  const books = keys.flatMap((key) => state.series[key].books.filter(b => enabled.has(b.kind)).map((b) => ({ ...b, key })))
  const upcoming = books.filter(future).sort(byDate)
  const latest = books
    .filter(b => !future(b) && Date.parse(state.today) - Date.parse(b.date) < 90 * 86400000)
    .sort(byDate)
    .reverse()
    .filter((b, i, list) => list.findIndex((x) => x.key === b.key && x.kind === b.kind) === i)
  const rows = (items) =>
    items
      .map(
        (b) => `<div class="release">${bookImage(b)}
 <div><a href="#${b.key}">${esc(state.series[b.key].title)}</a><small>${kind(b)} Vol. ${b.n} · ${owned(b) ? 'Owned' : future(b) ? 'Upcoming' : 'Missing'}</small></div>
 <div class="releaseDate">${formatDate(b.date)}${link(b.source, pub(b))}</div>
 ${future(b) ? '' : `<button class="secondary" data-act="feedOwn" data-id="${b.key}" data-isbn="${b.isbn}">${icon(owned(b) ? 'x' : 'check', 16)}<span>${owned(b) ? 'Mark missing' : 'Mark owned'}</span></button>`}
 <button class="secondary" data-act="detail" data-id="${b.key}" data-isbn="${b.isbn}">${icon('tag', 16)}<span>${future(b) ? 'Find preorder' : 'Prices'}</span></button></div>`,
      )
      .join('') || '<p>No matching English print releases.</p>'
  const latestCheck = Math.max(0, ...keys.map((k) => state.series[k].checked || 0))
  const incomplete = keys.filter((k) => state.series[k].partial)
  return `<div class="body subpage feed"><div class="rowhead"><h1>Release Feed</h1><button class="secondary" data-act="refresh" ${state.refreshing ? 'disabled' : ''}>${icon('refresh-cw', 16)}${state.refreshing ? 'Checking…' : 'Check now'}</button></div>
 <p>English print · United Kingdom · ${latestCheck ? 'Last check ' + stamp(latestCheck) : 'Checks daily'}</p>
 ${incomplete.length ? `<p class="warn">${incomplete.length} series need rechecking. <button data-act="refresh">Check again</button></p>` : ''}
 <h2>Upcoming</h2>${rows(upcoming)}<h2>Latest releases</h2>${rows(latest)}</div>`
}
function arrows() {
  $$('.strip').forEach((el) => {
    const [left, right] = el.previousElementSibling.querySelectorAll('.square')
    left.parentElement.hidden = el.scrollWidth <= el.clientWidth + 1
    left.disabled = el.scrollLeft < 2
    right.disabled = el.scrollLeft + el.clientWidth >= el.scrollWidth - 2
  })
}
function render(reset = false, skipMetadata = false) {
  const start = performance.now()
  const sameSeries = id === location.hash.slice(1)
  const expanded = sameSeries ? $$('.animeGroups details[open]').map(el => el.dataset.group) : []
  const positions = new Map($$('.strip').map(el => [
    el.dataset.key, { left: el.scrollLeft, first: el.querySelector('.poster')?.dataset.isbn },
  ]))
  id = location.hash.slice(1) || 'library'
  if (!['feed', 'library', 'deals'].includes(id) && !Object.hasOwn(state.series, id)) id = 'library'
  s = state.series[id] && visibleSeries(state.series[id])
  header()
  document.title = (s?.title || (id === 'feed' ? 'Release Feed' : id === 'deals' ? 'Missing Books & Deals' : 'My Library')) + ' · ShelfCheck'
  main.innerHTML = s ? seriesPage() : id === 'feed' ? feed() : id === 'deals' ? dealsPage() : library()
  if ($('#sortShelf')) $('#sortShelf').onchange = event => { order = event.target.value; render() }
  $$('.strip').forEach((el) => {
    const previous = positions.get(el.dataset.key)
    if (!reset && sameSeries && previous && previous.first === el.querySelector('.poster')?.dataset.isbn) {
      el.scrollLeft = previous.left
    }
    el.onscroll = arrows
  })
  for (const el of $$('.animeGroups details')) {
    el.open = expanded.includes(el.dataset.group)
  }
  if (reset) scrollTo(0, 0)
  arrows()
  if (s) {
    performance.measure('Series page', {start})
    const key = id
    if (!skipMetadata && state.profile.providers.includes('anilist') && !requests.has(key) && Date.now() / 1000 - (s.metadataAt || 0) > 86400) {
      requests.set(key, api('franchise', {id}).then(result => {
        if (id !== key) return
        if (result.pending) {
          setTimeout(() => { if (id === key) load() }, 1500)
        } else if (result.changed || result.metadataAt > (s.metadataAt || 0)) return load()
      }).catch(() => {}).finally(() => requests.delete(key)))
    }
  }
  clearTimeout(pollTimer)
  if (
    (state.refreshing && (s || id === 'feed')) ||
    (state.checking?.length && (!s || state.checking.includes(id)))
  )
    pollTimer = setTimeout(() => load(), 2000)
}
let offeredSetup = false
async function load(reset = false, skipMetadata = false) {
  try {
    const [libraryData, shopData] = await Promise.all([api('library'), api('shopping')])
    state = libraryData
    shopping = shopData
    for (const key of formats) {
      if (!state.profile.formats.includes(key)) enabled.delete(key)
      else {
        try {
          if (localStorage.getItem('shelfcheck.' + key) !== 'off') enabled.add(key)
        } catch {}
      }
    }
    render(reset, skipMetadata)
    if (!offeredSetup && !state.profile.revision && !modal.open) {
      offeredSetup = true
      editProfile()
    }
  } catch (e) {
    toast('Could not load library. ' + e.message)
  }
}
function route() {
  modal.close()
  filter = 'all'
  gaps = false
  if (state && (!location.hash || ['library','feed','deals'].includes(location.hash.slice(1)) || Object.hasOwn(state.series, location.hash.slice(1)))) return render(true)
  main.innerHTML = '<p class="body" role="status">Loading shelf…</p>'
  load(true)
}
window.onhashchange = route
window.onresize = arrows
document.addEventListener(
  'error',
  (e) => {
    const image = e.target
    if (image.tagName !== 'IMG') return
    const urls = JSON.parse(image.dataset.backups || '[]')
    if (!urls.length) image.outerHTML = img('')
    else {
      image.src = urls.shift()
      image.dataset.backups = JSON.stringify(urls)
    }
  },
  true,
)
route()
setInterval(async () => {
  if (document.hidden || !state || modal.open || scanning) return
  try {
    shopping = await api('shopping')
    if (id === 'deals') {
      state = await api('library')
      if (id === 'deals') render()
    } else if (!state.refreshing && !state.checking.length) {
      const before = state.library
      const latest = await api('library')
      if (!modal.open && before === state.library) {
        state = latest
        render(false, true)
      }
    } else header()
  } catch {
    if (id === 'deals') render()
  }
}, 60000)
function dialog(title, content) {
  modal.innerHTML = `<div class="rowhead"><h2 id="dialog-title">${title}</h2>${btn('close', 'x', 'Close')}</div>${content}<p role="alert"></p>`
  if (!modal.open) modal.showModal()
  modal.scrollTop = 0
}
const searchKey = (value) =>
  value
    .toLowerCase()
    .replaceAll('&', 'and')
    .replace(/[^\p{L}\p{N}]/gu, '')
const coverFor = (a) => a.books.find(b => b.image)?.image || a.seasons[0]?.image || a.poster
const firstName = (k) => (k === 'novel' ? 'Light novel' : names[k])
function seasonMatches(a, hit) {
  return (
    (hit.anilist && String(a.al) === hit.anilist) ||
    a.seasons.some(
      (v) =>
        (hit.anilist && (String(v.al) === hit.anilist || v.image?.includes('al' + hit.anilist + '.'))) ||
        (hit.kitsu && v.kitsu === hit.kitsu),
    )
  )
}
async function scanBook(q) {
  const video = $('#camera')
  const message = $('dialog [role="alert"]')
  let stream
  try {
    const detector = new BarcodeDetector({formats:['ean_13']})
    stream = await navigator.mediaDevices.getUserMedia({video:{facingMode:{ideal:'environment'}}})
    if (!video.isConnected || !modal.open) return
    video.hidden = false
    video.srcObject = stream
    await video.play()
    const end = Date.now() + 30000
    while (video.isConnected && modal.open && Date.now() < end) {
      const codes = await detector.detect(video)
      const match = codes.find(c => /^97[89]\d{10}$/.test(c.rawValue))
      if (match) {
        q.value = match.rawValue
        q.dispatchEvent(new Event('input'))
        return
      }
      await new Promise(resolve => setTimeout(resolve, 200))
    }
    message.textContent = 'No book barcode detected. Try again or type the ISBN.'
  } catch {
    message.textContent = 'Camera unavailable. Use HTTPS and a browser with barcode support, or type the ISBN.'
  } finally {
    stream?.getTracks().forEach(track => track.stop())
    video.hidden = true
    video.srcObject = null
  }
}

function search(seasonOf = null) {
  const initial = seasonOf ? state.series[seasonOf].title.slice(0, 120) : ''
  dialog(
    seasonOf ? 'Add anime season' : 'Search & add series',
    `<div class="lookup">${icon('search', 20)}<input id="query" type="search" autocomplete="off" maxlength="120" aria-label="Series title" placeholder="Series title or ISBN…" value="${esc(initial)}"></div>
    ${seasonOf ? '' : '<button class="secondary" id="barcode">Scan barcode</button><video id="camera" style="width:100%;max-height:240px" playsinline muted hidden></video>'}
    <div id="results"></div>
    <div class="pickerFooter"><small role="status"></small>
    <select id="pickDub" aria-label="Audio for new anime" title="Audio for new anime" hidden><option value="">Dub unknown</option><option value="yes">English dub</option><option value="no">Sub only</option></select>
    <button data-act="${seasonOf ? 'manualSeason' : 'manualAdd'}">${seasonOf ? 'Advanced' : 'Add manually'}</button></div>`,
  )
  const q = $('#query'),
    list = $('#results'),
    status = $('.pickerFooter small')
  let timer,
    version = 0,
    rows = [],
    active = -1,
    busy = false
  const local = Object.entries(state.series).sort(
    ([a], [b]) =>
      Number(state.library.following.includes(b)) - Number(state.library.following.includes(a)),
  )
  function setActive(index) {
    list.querySelector('.highlight')?.classList.remove('highlight')
    active = index
    const row = list.querySelector('[data-index="' + index + '"]')
    if (row) {
      row.classList.add('highlight')
      row.scrollIntoView({ block: 'nearest' })
    }
  }
  function paint(matches, online, message) {
    rows = [...matches, ...online]
    $('#pickDub').hidden = !online.some((r) => r.formats.includes('anime')) && !$('#pickDub').value
    active = -1
    function item(r, i) {
      const label = r.present ? 'Added' : r.open ? 'Open' : 'Add'
      return `<button class="pick" data-index="${i}" ${r.present ? 'disabled' : ''}>
        ${img(r.image, '', false)}<span><strong>${esc(r.title)}</strong><small>${esc(r.detail)}</small></span>
        <b>${label}${icon(r.present ? 'check' : r.open ? 'chevron-right' : 'plus', 16)}</b></button>`
    }
    list.innerHTML =
      (matches.length ? '<h3>Your catalogue</h3>' + matches.map(item).join('') : '') +
      (online.length
        ? '<h3>Online results</h3>' + online.map((r, i) => item(r, i + matches.length)).join('')
        : '') +
      (message ? `<p class="searchNote">${message}</p>` : '')
    status.textContent = rows.length ? rows.length + ' result' + (rows.length === 1 ? '' : 's') : ''
    list.scrollTop = 0
  }
  function lookup() {
    clearTimeout(timer)
    const current = ++version,
      query = q.value.trim(),
      needle = searchKey(query)
    $('dialog [role="alert"]').textContent = ''
    if (!seasonOf && /^97[89][\d -]*$/.test(query)) {
      const isbn = query.replace(/[ -]/g, '')
      const found = local.flatMap(([key,a]) => a.books.filter(b => b.isbn === isbn).map(b => ({
        key, isbn, title:a.title, image:b.image, open:true, detail:kind(b) + ' Vol. ' + b.n + ' · ' + isbn
      })))
      paint(found, [], found.length ? '' : 'Enter the 13-digit ISBN printed on the book.')
      if (!found.length && isbn.length === 13) {
        list.innerHTML = '<form><label>Print format<select name="kind"><option value="manga">Manga</option><option value="novel">Light novel</option></select></label><button class="primary">Look up ISBN</button></form>'
        list.querySelector('form').onsubmit = submit(async data => {
          const result = await api('isbn', {...data, isbn})
          if (!q.isConnected || current !== version || !modal.open) return
          const {title, book} = result
          dialog(esc(title), `<form><p>${kind(book)} Vol. ${esc(book.n)} · ISBN ${isbn}</p><button class="primary">Add to library</button></form>`)
          $('dialog form').onsubmit = submit(async () => {
            const added = await api('isbn', {isbn, kind:book.kind, confirm:[title,book.kind,book.n]})
            await load()
            if (state.series[added.id]) detail(added.id, isbn)
          })
        })
      }
      return
    }
    const matches = seasonOf
      ? []
      : local
          .filter(([, a]) => searchKey(a.title).includes(needle))
          .map(([key, a]) => {
            const formats = new Set([
              ...a.books.map((b) => firstName(b.kind)),
              ...(a.seasons.length ? ['Anime'] : []),
            ])
            return {
              key,
              title: a.title,
              image: coverFor(a),
              open: state.library.following.includes(key),
              detail: [a.year, ...formats].filter(Boolean).join(' · '),
            }
          })
    const ready = query.length >= 2 && needle
    paint(
      matches,
      [],
      ready ? 'Searching online…' : query ? 'Type at least two letters to search online.' : '',
    )
    if (!ready) return
    timer = setTimeout(
      async () => {
        if (!q.isConnected || !modal.open) return
        try {
          const hits = await api('search', { query, seasonOf })
          if (!q.isConnected || current !== version || busy) return
          const online = []
          for (const hit of hits) {
            const anime = hit.formats.includes('anime')
            if (seasonOf && !anime) continue
            const existing = seasonOf
              ? null
              : local.find(
                  ([, a]) =>
                    searchKey(a.title) === searchKey(hit.title) || (anime && seasonMatches(a, hit)),
                )
            if (existing) {
              if (!matches.some((r) => r.key === existing[0])) {
                const [key, a] = existing
                matches.push({
                  key,
                  title: a.title,
                  image: coverFor(a),
                  open: state.library.following.includes(key),
                  detail: [a.year, 'In catalogue'].filter(Boolean).join(' · '),
                })
              }
              continue
            }
            const labels = seasonOf ? [hit.format] : hit.formats.map(firstName)
            online.push({
              ...hit,
              query,
              present: seasonOf && seasonMatches(state.series[seasonOf], hit),
              detail: [hit.year, ...labels].filter(Boolean).join(' · '),
            })
          }
          const selected = rows[active]?.title
          paint(
            matches,
            online,
            matches.length + online.length
              ? ''
              : 'No series found. Try a shorter name or another spelling.',
          )
          if (selected) setActive(rows.findIndex((r) => r.title === selected))
        } catch (err) {
          if (q.isConnected && current === version && !busy)
            paint(matches, [], 'Online search unavailable. Your saved series still work.')
        }
      },
      initial === query ? 0 : 300,
    )
  }
  async function choose(index) {
    const row = rows[index]
    if (!row || row.present || busy) return
    if (row.isbn) return detail(row.key, row.isbn)
    busy = true
    clearTimeout(timer)
    q.readOnly = true
    const button = list.querySelector('[data-index="' + index + '"] b'),
      label = button.innerHTML
    button.textContent = row.open ? 'Opening…' : 'Adding…'
    status.textContent = row.open ? 'Opening series…' : 'Adding to library…'
    try {
      let key = row.key
      if (!key) {
        const added = await api('pick', {
          query: row.query,
          title: row.title,
          seasonOf,
          dub: $('#pickDub').value,
        })
        key = added.id
      } else if (!row.open) {
        state.library = await api('follow', { id: key, on: true })
        delete state.series[key].removed
      }
      if (!modal.open || !q.isConnected) {
        await load()
        return
      }
      modal.close()
      if (id === key) {
        filter = seasonOf ? 'anime' : 'all'
        gaps = false
        await load(true)
      } else location.hash = key
      if (!row.open) toast(seasonOf ? 'Season added' : 'Added to My Library')
    } catch (err) {
      if (!q.isConnected) return
      button.innerHTML = label
      q.readOnly = false
      busy = false
      status.textContent = ''
      $('dialog [role="alert"]').textContent = err.message
    }
  }
  list.onclick = (e) => {
    const el = e.target.closest('button[data-index]')
    if (el) choose(+el.dataset.index)
  }
  q.onkeydown = (e) => {
    if (busy) return
    if (e.key === 'Enter') {
      e.preventDefault()
      if (active >= 0) choose(active)
      else if (rows[0]?.open) choose(0)
    } else if (['ArrowDown', 'ArrowUp'].includes(e.key)) {
      e.preventDefault()
      const step = e.key === 'ArrowDown' ? 1 : -1
      let i = active < 0 ? (step === 1 ? -1 : 0) : active
      for (let n = 0; n < rows.length; n++) {
        i = (i + step + rows.length) % rows.length
        if (!rows[i].present) {
          setActive(i)
          break
        }
      }
    }
  }
  if ($('#barcode')) $('#barcode').onclick = async event => {
    const button = event.currentTarget
    button.disabled = true
    await scanBook(q)
    button.disabled = false
  }
  q.oninput = lookup
  lookup()
  q.focus()
  if (initial) q.select()
}
function box() {
  const kinds = [...new Set(s.books.filter((b) => !future(b)).map((b) => b.kind))]
  dialog(
    'Mark several owned',
    `<form id="box"><label>Format<select name="kind">${kinds.map((k) => `<option value="${k}" ${filter === k ? 'selected' : ''}>${names[k]}</option>`).join('')}</select></label>
 <div class="pair"><label>From<select name="from"></select></label><label>To<select name="to"></select></label></div>
 <label id="bonus"><input type="checkbox" name="bonus"> Include fractional volumes</label>
 <p id="range"></p><button class="primary">Mark owned</button></form>`,
  )
  const form = $('#box'),
    f = form.elements
  function options() {
    const list = s.books.filter((b) => !future(b) && b.kind === f.kind.value)
    f.from.innerHTML = f.to.innerHTML = list
      .map((b) => `<option value="${b.n}">Vol. ${b.n}</option>`)
      .join('')
    f.to.selectedIndex = Math.min(2, list.length - 1)
    $('#bonus').hidden = !list.some((b) => b.n.includes('.'))
  }
  function selected() {
    return s.books.filter(
      (b) =>
        !future(b) &&
        b.kind === f.kind.value &&
        +b.n >= +f.from.value &&
        +b.n <= +f.to.value &&
        (f.bonus.checked || !b.n.includes('.')),
    )
  }
  function preview() {
    const list = selected()
    $('#range').textContent = list.length
      ? 'Includes ' +
        list.map((b) => b.n).join(', ') +
        '. ' +
        list.filter(owned).length +
        ' already owned.'
      : 'Choose a valid volume range.'
    form.querySelector('button').disabled = !list.length
  }
  form.insertAdjacentHTML('beforeend', '<button type="button" class="secondary" id="markAll">Mark all</button>')
  $('#markAll').onclick = () => {
    f.from.selectedIndex = 0
    f.to.selectedIndex = f.to.options.length - 1
    f.bonus.checked = true
    preview()
    form.requestSubmit()
  }
  f.kind.onchange = options
  form.onchange = preview
  options()
  preview()
  form.onsubmit = submit(async () => {
    const items = selected().filter(b => !owned(b)).map(ownershipCode)
    if (!items.length) { modal.close(); return toast("Already owned") }
    await update('own', { items, on: true }, 'Volumes marked owned')
    modal.close()
  })
}
function submit(fn) {
  return async (e) => {
    e.preventDefault()
    const button = e.target.querySelector('button')
    button.disabled = true
    const text = button.textContent
    button.textContent = 'Checking…'
    try {
      await fn(Object.fromEntries(new FormData(e.target)))
    } catch (err) {
      if (modal.open) $('dialog [role="alert"]').textContent = err.message
    } finally {
      button.disabled = false
      button.textContent = text
    }
  }
}
function add(title = '') {
  const dub = $('#pickDub')?.value || ''
  dialog(
    'Add a series',
    `<form><label>English series title<input name="title" value="${esc(title)}" required minlength="2" maxlength="150" placeholder="e.g. Delicious in Dungeon"></label>
 <label>Primary format<select name="kind"><option value="manga">Manga</option><option value="novel">Light novels</option><option value="anime">Anime only</option></select></label>
 <label>Last print volume (optional)<input name="count" min="1" max="1000" type="number" placeholder="Create numbered spaces without a lookup"></label>
 <details><summary>Advanced</summary><label>First season AniList ID<input name="anilist" placeholder="Optional for print series" pattern="[0-9]+" inputmode="numeric"></label></details>
 <label>English audio<select name="dub"><option value="">Unknown</option><option value="yes">English dub</option><option value="no">Sub only</option></select></label>
 <p>Looks up numbered print editions from supported UK catalogues. Use the publisher’s exact series title.</p>
 <button class="primary">Find and follow</button></form>`,
  )
  $('dialog form select[name=dub]').value = dub
  $('dialog form').onsubmit = submit(async (data) => {
    const r = await api('add', data)
    modal.close()
    location.hash = r.id
  })
}
function season() {
  dialog(
    'Add anime season',
    `<form><label>AniList anime ID<input name="anilist" required inputmode="numeric" pattern="[0-9]+" placeholder="From the season’s AniList URL"></label>
 <label>English audio<select name="dub"><option value="">Unknown</option><option value="yes">English dub</option><option value="no">Sub only</option></select></label>
 <button class="primary">Add season ${s.seasons.length + 1}</button></form>`,
  )
  $('dialog form').onsubmit = submit(async (data) => {
    await api('season', { ...data, id })
    modal.close()
    load()
  })
}
const money = (n) => '£' + (n / 100).toFixed(2)
function markButton(key, code, confirmEdition = false) {
  const done = state.library.owned.includes(code)
  return `<div class="bookActions">
    <button class="primary" data-act="feedOwn" data-id="${esc(key)}" data-isbn="${esc(code)}" aria-pressed="${done}">${done ? icon('circle-check',18) + 'Owned · Mark missing' : confirmEdition ? 'Confirm this edition' : 'Mark owned'}</button>
    <button class="secondary" data-act="record" data-id="${esc(key)}" data-isbn="${esc(code)}">Reading, cost &amp; cover</button>
  </div>`
}

// A blurred copy of the displayed artwork works even when the publisher
// disallows canvas pixel reads. Follow the actual image through fallback loads.
function tintCover() {
  const cover = modal.querySelector('.bookArt .poster img')
  const wash = modal.querySelector('.coverWash')
  if (!cover || !wash) return
  const paint = () => {
    if (!cover.isConnected || !cover.naturalWidth) return
    const copy = cover.cloneNode()
    copy.removeAttribute('data-backups')
    wash.replaceChildren(copy)
  }
  cover.addEventListener('load', paint)
  if (cover.complete) paint()
}

function bookArt(book,key) {
  return `<div class="bookArt"><div class="coverWash" aria-hidden="true"></div>
    <div class="poster">${bookImage(book,false,key)}</div></div>`
}

function detail(key, isbn, checked = false) {
  const start = performance.now()
  const a = state.series[key],
    b = a.books.find((v) => v.isbn === isbn)
  const alternatives = a.books.filter(v => v.kind === b.kind && v.n === b.n && v.isbn !== isbn)
  const unassigned = alternatives.length && state.library.owned.includes('slot:' + volumeKey(key,b)) && ![b,...alternatives].some(owned)
  const editions = alternatives.length ? `<div class="otherPrints"><small>Other editions</small>
    ${alternatives.map(v => `<button class="secondary" data-act="detail" data-id="${esc(key)}" data-isbn="${v.isbn}">${v.isbn}${owned(v) ? ' · Owned' : ''}</button>`).join('')}</div>` : ''
  dialog(
    esc(a.title) + ' · ' + kind(b) + ' Vol. ' + esc(b.n),
    `<div class="bookSpread">${bookArt(b,key)}<div class="bookCopy">
    <small>UK English print · ${formatDate(b.date)}</small>
    <p id="synopsis">${esc(b.synopsis || 'Synopsis unavailable.')}</p>
    <small>ISBN ${isbn}</small>
    ${unassigned ? '<p>✓ Volume owned. Choose the ISBN printed on your copy.</p>' : ''}
    ${future(b) && !owned(b) ? '<small>Listed as upcoming. Mark owned only if you already have a copy.</small>' : ''}
    ${markButton(key, isbn, unassigned)}${editions}
    ${link(b.source, pub(b))}</div></div><h3>Compare UK prices</h3>
 ${checkMenu(key, 'book-' + isbn)}<div id="quotes"><p>Checking UK shops…</p></div>
 <div class="extra">Check ISBN at ${link('https://www.waterstones.com/book/' + isbn, 'Waterstones')} ${id === 'deals' ? '' : amazonButton(isbn) + disclosure()}</div>`,
  )
  tintCover()
  const el = $('#quotes')
  const synopsis = $('#synopsis')
  performance.measure('Volume detail', {start})
  if (!checked && !b.synopsis && state.profile.providers.includes('uk')) background('synopsis', {id:key,isbn}, synopsis, data => {
    if (data.synopsis) synopsis.textContent = data.synopsis
  })
  if (!state.profile.providers.includes('shops')) {
    el.textContent = 'Price comparison is disabled in your household profile.'
    return
  }
  function paintPrices(result) {
    if (result.rows.length || result.amazon) shopping.prices[isbn] = result
    if (id !== 'deals' && el.isConnected) {
      const anchor = modal.querySelector('.extra a.secondary')
      if (anchor) anchor.outerHTML = amazonButton(isbn)
    }
    el.innerHTML =
    (result.rows
      .map(
        ([shop, url, price, delivery, out]) =>
          `<a class="quote ${out ? 'out' : ''}" target="_blank" rel="noreferrer" href="${esc(url)}"><div>${esc(shop)}<small>${money(price)} + ${delivery === null ? 'delivery unknown' : delivery ? money(delivery) + ' delivery' : 'free delivery'}</small></div><b>${out ? 'Unavailable' : delivery === null ? '—' : money(price + delivery)}</b>${icon('arrow-up-right', 17)}</a>`,
      )
      .join('') || '<p>No verified shop prices right now.</p>') +
    `<small>Checked ${stamp(result.at)} · One copy, standard UK delivery. Confirm stock and postage at checkout.</small>`
  }
  const current = freshPrice(isbn)
  if (current) paintPrices(current)
  else if (checked) el.textContent = 'No current prices verified.'
  else background('prices', {id:key,isbn}, el, paintPrices)
}
async function update(action, data, msg) {
  state.library = await api(action, { id, ...data })
  if (action === "follow") delete state.series[id].removed
  shopping.alerts = shopping.alerts.filter(code => !state.library.owned.includes(code))
  render()
  toast(msg)
}
async function refresh() {
  await api('refresh', {})
  modal.close()
  toast('Checking UK releases…')
  if (id !== 'feed') location.hash = 'feed'
  load()
}
const sourceOptions = [
  ['kitsu', 'Kitsu', 'Search series by title and find episode summaries.', 'all'],
  ['uk', 'UK print catalogues', 'Verify English ISBNs and release dates with publishers and bookshops. Required for new print volumes.', 'print'],
  ['openlibrary', 'Open Library', 'Find older editions and missing ISBNs. Public, rate limited.', 'print'],
  ['google', 'Google Books', 'Find volumes, ISBNs and descriptions using your project quota.', 'print', 'https://developers.google.com/books/docs/v1/using'],
  ['isbndb', 'ISBNdb', 'Search an additional commercial book catalogue. Requires a subscription.', 'print', 'https://isbndb.com/apidocs'],
  ['shops', 'UK price comparison', 'Compare prices at SciFier, Rarewaves and Portobello.', 'print'],
  ['anilist', 'AniList', 'Discover related anime, recommendations, posters and voice credits. Includes MyAnimeList title search.', 'anime'],
  ['jikan', 'Jikan', 'Fill in episode titles using MyAnimeList IDs. Public, rate limited.', 'anime'],
]

function editProfile() {
  const profile = state.profile
  const first = !profile.revision
  const selected = new Set(profile.formats)
  const active = new Set(profile.providers)
  if (first) {
    active.add('openlibrary')
    active.add('jikan')
  }
  dialog(first ? 'Set up ShelfCheck' : 'Household profile', `
    <p>Choose what to track and where ShelfCheck looks for information. These choices apply to the shared library.</p>
    <form id="profile">
      <div class="rowhead"><h3>Formats</h3><button type="button" id="selectAll">Select all</button></div>
      <div class="formatChoices">${formats.map(key => `<label><input type="checkbox" name="format" value="${key}" ${selected.has(key) ? 'checked' : ''}>${names[key]}</label>`).join('')}</div>
      <h3>Sources</h3>
      ${sourceOptions.map(([key, title, description, group, url]) => {
        const saved = profile.configured.includes(key)
        return `<section data-group="${group}">
          <label><input name="source" value="${key}" type="checkbox" ${active.has(key) ? 'checked' : ''}>${title}</label>
          <small>${description}</small>
          ${url ? `<div class="credential">
            <label>${title} API key<input type="password" autocomplete="new-password" name="${key}" minlength="8" maxlength="512" placeholder="${saved ? 'Key saved · enter to replace' : 'Enter API key'}"></label>
            ${link(url, 'Get a key')}
            ${saved ? `<label><input type="checkbox" name="remove" value="${key}">Remove saved key</label>` : ''}
          </div>` : ''}
        </section>`
      }).join('')}
      <p>Keys are stored on this server. Anyone using this library can run lookups against your quota.</p>
      <button class="primary" type="submit">${first ? 'Start using ShelfCheck' : 'Save profile'}</button>
    </form>`)
  const form = $('#profile')
  modal.addEventListener('close', () => {
    for (const field of form.querySelectorAll('[type=password]')) field.value = ''
  }, {once:true})
  const inputs = $$('#profile [name=format]')
  const sources = $$('#profile [name=source]')
  const chosen = () => inputs.filter(el => el.checked).map(el => el.value)
  function sync() {
    const picks = chosen()
    form.querySelector('[type=submit]').disabled = !picks.length
    const print = picks.some(k => k !== 'anime')
    const uk = sources.find(el => el.value === 'uk').checked
    for (const box of sources) {
      const row = box.closest('section')
      row.hidden = row.dataset.group === 'anime' ? !picks.includes('anime') : row.dataset.group === 'print' && !print
      box.disabled = row.hidden || (!uk && ['openlibrary', 'google', 'isbndb'].includes(box.value))
      const field = row.querySelector('input[type=password]')
      if (!field) continue
      const remove = row.querySelector('[name=remove]')
      if (remove?.checked) box.checked = false
      field.disabled = box.disabled || !box.checked
      field.required = !field.disabled && !remove
      row.querySelector('.credential').hidden = !box.checked && !remove
    }
  }
  $('#selectAll').onclick = () => {
    inputs.forEach(el => { el.checked = true })
    sync()
  }
  form.onchange = sync
  sync()
  form.onsubmit = async event => {
    event.preventDefault()
    const button = form.querySelector('[type=submit]')
    const data = new FormData(form)
    const keys = {}
    for (const name of ['google', 'isbndb']) {
      if (data.getAll('remove').includes(name)) keys[name] = null
      else if (data.get(name)) keys[name] = data.get(name).trim()
    }
    button.disabled = true
    try {
      const result = await api('profile', {
        formats: chosen(), providers: data.getAll('source'), keys, revision: profile.revision,
      })
      state.profile = result
      const allHidden = !result.formats.some(key => enabled.has(key))
      for (const key of result.formats) {
        if (allHidden || !profile.formats.includes(key)) {
          enabled.add(key)
          try { localStorage.removeItem('shelfcheck.' + key) } catch {}
        }
      }
      filter = 'all'
      if (form.isConnected) modal.close()
      await load()
      toast('Household profile saved')
    } catch (err) {
      if (form.isConnected) $('dialog [role=alert]').textContent = err.message
    } finally {
      button.disabled = false
    }
  }
}

async function checkVersion() {
  const button = $('#checkVersion')
  const status = $('#versionStatus')
  button.disabled = true
  status.textContent = 'Checking for updates…'
  try {
    const { current, latest, newer } = await api('version')
    if (!latest) throw Error()
    if (newer) status.textContent = `Version ${latest} is available.`
    else if (current === latest) status.innerHTML = icon('circle-check', 16) + 'You’re on the latest version.'
    else status.textContent = `You’re ahead of the latest release (${latest}).`
  } catch {
    status.textContent = 'Couldn’t check for updates. Try again later.'
  } finally {
    button.disabled = false
  }
}

document.onclick = async (e) => {
  if (
    e.target === modal &&
    !modal.firstElementChild.contains(e.target) &&
    !((r) => e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom)(
      modal.getBoundingClientRect(),
    )
  )
    modal.close()
  const a = e.target.closest('a')
  if (a && a.getAttribute('href').startsWith('#')) modal.close()
  const el = e.target.closest('[data-act]')
  if (!el || el.disabled) return
  const { act, isbn, kind: k } = el.dataset
  try {
    switch (act) {
      case 'quickScan':
        search()
        return $('#barcode').click()
      case 'layout':
        layout = el.dataset.view
        try { localStorage.setItem('shelfcheck.layout',layout) } catch {}
        render(false,true)
        return document.querySelector('[data-view="' + layout + '"]').focus({preventScroll:true})
      case 'resume':
      case 'nextGap': {
        const section = el.closest('.printShelf')
        const row = s.books.filter(b => b.kind === section.dataset.format)
        const books = gaps ? row.filter(b => !future(b) && !owned(b)) : row
        const index = books.findIndex(b => act === 'resume' ? reading(id,b) === 'Reading' : !owned(b) && !future(b))
        const poster = section.querySelectorAll('.volume .poster')[index]
        if (act === 'resume') return poster?.click()
        poster?.focus()
        return poster?.scrollIntoView({block:'nearest',inline:'center'})
      }
      case 'record': return editRecord(el.dataset.id, isbn)
      case 'people': return people()
      case 'setup': return guided()
      case 'wishlist': return wishlist()
      case 'offline': return offlineSettings()
      case 'gapMenu': {
        const gap = s.books.find(b => b.kind === k && b.n === el.dataset.n)
        dialog(esc(s.title) + ' · ' + kind(gap) + ' Vol. ' + gap.n,
          `<div class="bookSpread">${bookArt(gap,id)}<div class="bookCopy">
            <p>Edition unverified. Ownership is saved by volume number.</p>${markButton(id,gap.slot)}
          </div></div>` + checkMenu(id, 'gap-' + k + '-' + gap.n))
        return tintCover()
      }
      case 'force':
        return await forceCheck(el)
      case 'scan':
        return await scanPrices()
      case 'dealFilter':
        dealFilter = el.dataset.filter
        return render()
      case 'alert':
        el.disabled = true
        try {
          shopping = await api('alert', {id:el.dataset.id, isbn, on:!shopping.alerts.includes(isbn)})
          render()
        } finally {
          el.disabled = false
        }
        return
      case 'search':
        return search()
      case 'close':
        return modal.close()
      case 'gaps':
        gaps = !gaps
        render()
        return $('[data-act=gaps]').focus({preventScroll:true})
      case 'filter':
        filter = k
        return render()
      case 'readMore':
        return dialog(esc(s.title), '<p>' + esc(s.description) + '</p>')
      case 'volumeCount':
        dialog('Set volume count', `<form id="counts"><p>Add numbered spaces for missing editions. Verified books are always kept.</p>
          <label>Format<select name="kind"><option value="manga">Manga</option><option value="novel">Light novels</option></select></label>
          <label>Last volume<input required type="number" min="1" max="1000" name="count"></label>
          <button class="primary">Save</button></form>`)
        $('#counts').onsubmit = submit(async data => {
          await api('volume-count', {id, kind:data.kind, count:Number(data.count)})
          modal.close()
          filter = 'all'
          await load()
        })
        return
      case 'remove':
        undoKey = id
        state.library = await api('remove', {id, on:false})
        state.series[undoKey].removed = true
        shopping = await api('shopping')
        modal.close()
        location.hash = 'library'
        return
      case 'restore':
        state.library = await api('restore', {id:undoKey, on:true})
        delete state.series[undoKey].removed
        shopping = await api('shopping')
        undoKey = null
        return render()
      case 'more':
        return dialog(
          'Series options',
          `<div class="menu"><button data-act="volumeCount">Set volume count</button><button data-act="season">${icon('tv')}Add anime season</button><a href="#feed">${icon('calendar-days')}View UK releases</a><button data-act="remove">Remove from library</button></div>${checkMenu(id)}`,
        )
      case 'formatVisibility': {
        const on = !enabled.has(k)
        if (on) enabled.add(k)
        else enabled.delete(k)
        el.setAttribute('aria-checked', String(on))
        try {
          localStorage.setItem('shelfcheck.' + k, on ? 'on' : 'off')
        } catch {
          toast('Preference applies to this session only.')
        }
        return render()
      }
      case 'profile':
        return editProfile()
      case 'settings':
        dialog(
          'Settings',
          `<div class="menu"><button data-act="people">Readers &amp; notifications</button><button data-act="setup">Quick setup &amp; CSV import</button><button data-act="offline">Offline access</button><button data-act="profile">${icon('settings')}Household profile &amp; sources</button></div><h3>Show formats on this device</h3>
          <div class="formatSettings">${state.profile.formats.map(key =>
            `<button role="switch" aria-checked="${enabled.has(key)}" data-act="formatVisibility" data-kind="${key}">${names[key]}<span class="toggle"></span></button>`
          ).join('')}</div><h3>UK release checks</h3><p>Followed series are checked daily. Only English print editions appear in the feed.</p><div class="menu"><button data-act="refresh">${icon('refresh-cw')}Check releases now</button><a download href="/api/export">${icon('download')}Export library (JSON backup)</a><button data-act="importPick">${icon('arrow-down')}Import library from JSON</button><input type="file" id="importFile" accept="application/json,.json" hidden><button data-act="add">${icon('plus')}Add a series</button></div><p>Importing adds series and merges your follows, owned volumes and watched seasons. It never removes existing data.</p>
          <section class="version">
            <h3>ShelfCheck <span>${esc(state.version)}</span></h3>
            <p id="versionStatus" role="status"></p>
            <button class="secondary" id="checkVersion" data-act="checkVersion">${icon('refresh-cw', 16)}Check for updates</button>
          </section>`,
        )
        return checkVersion()
      case 'checkVersion':
        return checkVersion()
      case 'prev':
      case 'next': {
        const strip = el.closest('.rowhead').nextElementSibling
        strip.scrollBy({ left: strip.clientWidth * (act === 'prev' ? -1 : 1), behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth' })
        return
      }
      case 'importPick':
        return $('#importFile').click()
      case 'checkPrint':
        el.disabled = true
        try {
          await api('checkPrint', {id})
          return await load()
        } finally {
          el.disabled = false
        }
      case 'refresh':
        return await refresh()
      case 'box':
        return box()
      case 'season':
        return search(id)
      case 'manualSeason':
        return season()
      case 'add':
        return search()
      case 'manualAdd':
        return add($('#query').value.trim())
      case 'suggestion':
        search()
        $('#query').value = el.dataset.title
        return $('#query').dispatchEvent(new Event('input'))
      case 'seasonDetail':
        return seasonDetail(Number(isbn))
      case 'detail':
        return await detail(el.dataset.id || id, isbn)
      case 'feedOwn': {
        const on = !state.library.owned.includes(isbn)
        state.library = await api('own', { id: el.dataset.id, items: [isbn], on, inHand:true })
        shopping.alerts = shopping.alerts.filter(code => !state.library.owned.includes(code))
        modal.close()
        render()
        return toast(on ? 'Marked as owned' : 'Marked as missing')
      }
      case 'follow': {
        const on = !state.library.following.includes(id)
        return await update(
          'follow',
          { on },
          on ? 'Following series' : 'Unfollowed · Your records are saved',
        )
      }
      case 'own': {
        const on = !state.library.owned.includes(isbn)
        const section = el.closest('.printShelf')
        const key = section?.dataset.format
        const index = [...section.querySelectorAll('.status')].indexOf(el)
        const current = id
        await update('own', { items: [isbn], on }, on ? 'Marked as owned' : 'Marked as missing')
        if (id !== current) return
        const buttons = $$('.printShelf[data-format="' + key + '"] button.status')
        const next = buttons.find(button => button.dataset.isbn === isbn) || buttons[Math.min(index,buttons.length-1)]
        return (next || $('[data-act=gaps]'))?.focus()
      }
      case 'watch': {
        const on = !state.library.watched.includes(id + '-' + isbn)
        return await update(
          'watch',
          { number: +isbn, on },
          on ? 'Marked as watched' : 'Marked as unwatched',
        )
      }
    }
  } catch (err) {
    toast(err.message)
  }
}
document.addEventListener('change', async (e) => {
  if (e.target.id !== 'importFile') return
  const file = e.target.files[0]
  e.target.value = ''
  if (!file) return
  try {
    if (file.size > 20_000_000) throw Error('That file is too large.')
    const result = await api('import', JSON.parse(await file.text()))
    modal.close()
    state.library = result.library
    toast(`Imported ${result.added} new series`)
    load(true)
  } catch (err) {
    toast('Could not import. ' + err.message)
  }
})
document.onkeydown = (e) => {
  if (modal.open || e.target.matches('input,select,textarea,[contenteditable]')) return
  const row = e.target.closest('.strip')
  if (row && e.target.matches('.poster')) {
    const books = [...row.querySelectorAll('.volume .poster')]
    const index = books.indexOf(e.target)
    const next = {ArrowLeft:index-1,ArrowRight:index+1,Home:0,End:books.length-1}[e.key]
    if (Number.isInteger(next)) {
      e.preventDefault()
      books[next]?.focus()
      return
    }
  }
  if (e.key === '/') {
    e.preventDefault()
    search()
  }
}

// Readers share physical ownership but keep separate reading lists.
function readerName() {
  const name = localStorage.getItem('reader')
  return name && Object.hasOwn(state.household.readers, name) ? name : 'Household'
}
const volumeKey = (key,b) => [key,b.kind,b.n].join(':')
function reading(key,b) {
  return state.household.readers[readerName()][volumeKey(key,b)] || ''
}
function readingNote(key,b) {
  const status = reading(key,b)
  return status ? `<small class="readingNote">${esc(status)}</small>` : ''
}
function dashboard() {
  const soon = [], close = [], deals = [], ongoing = []
  for (const key of state.library.following) {
    const series = visibleSeries(state.series[key])
    const released = series.books.filter(b => !future(b) || owned(b))
    const left = released.filter(b => !owned(b))
    if (left.length && left.length < released.length && left.length <= 3)
      close.push({key, label:series.title, note:left.length + ' left'})
    for (const book of series.books) {
      if (reading(key,book) === 'Reading') ongoing.push({key,label:series.title,note:kind(book) + ' Vol. ' + book.n})
      if (owned(book) || !book.isbn) continue
      const label = series.title + ' · Vol. ' + book.n
      if (future(book)) soon.push({key,label,date:book.date,note:formatDate(book.date)})
      for (const offer of dealList(book)) deals.push({key,label,price:offer.price,note:money(offer.price) + ' · ' + offer.shop})
    }
  }
  const panel = (title, items) => !items.length ? '' : `<section><h3>${title}</h3>${items.slice(0,3).map(item =>
    `<a href="#${esc(item.key)}">${esc(item.label)}<small>${esc(item.note)}</small></a>`).join('')}</section>`
  const paid = Object.values(state.household.paid).reduce((sum,p) => sum+p,0)
  return `<div class="readerActions"><button class="secondary" data-act="people">${esc(readerName())}</button>
    <button class="secondary" data-act="wishlist">My wishlist</button>
    <button class="secondary" data-act="setup">Quick setup</button><small>${money(paid)} spent · household</small></div>
    ${state.library.following.length ? `<div class="overviewCards">
    ${panel('Reading now',ongoing)}
    ${panel('Out soon',soon.sort(byDate))}
    ${panel('Nearly complete',close)}
    ${panel('Current deals',deals.sort((a,b) => a.price-b.price))}</div>` : '<p>Choose Quick setup to record the series and volumes on your shelf.</p>'}`
}

function people() {
  const current = readerName()
  dialog('Readers & notifications', `<form id="readers"><label>Reader on this device<select name="name">
    ${Object.keys(state.household.readers).map(name => `<option ${name === current ? 'selected' : ''}>${esc(name)}</option>`).join('')}</select></label>
    <label>Or create a reader<input name="newName" maxlength="40"></label>
    <small>Reading and wishlists are personal. Everyone can switch readers and see the shared shelf and costs.</small>
    <button class="primary">Use reader</button></form>
    <h3>Household notifications</h3><p>Get release-day reminders for followed books and verified deals for books with price alerts enabled.</p>
    <form id="channels">${['email','phone'].map(c => `<label><input type="checkbox" name="${c}"
      ${state.availableChannels.includes(c) ? '' : 'disabled'} ${state.household.channels.includes(c) ? 'checked' : ''}>
      ${c === 'email' ? 'Email via SMTP' : 'Phone via ntfy.sh'}${state.availableChannels.includes(c) ? '' : ' · server setup required'}</label>`).join('')}
    <small>Enabled services receive book titles and prices. Anyone subscribed to your ntfy topic can read its messages.</small>
    <button class="secondary">Save notifications</button></form>`)
  $('#readers').onsubmit = submit(async data => {
    const reader = data.newName.trim() || data.name
    state.household = await api('household',{reader})
    localStorage.setItem('reader',reader)
    modal.close()
    render()
  })
  $('#channels').onsubmit = submit(async data => {
    state.household = await api('household',{channels:Object.keys(data)})
    modal.close()
    toast('Notifications saved')
  })
}

function editRecord(key, code) {
  const series = state.series[key]
  const book = [...series.books,...series.gaps].find(b => (b.isbn || b.slot) === code)
  const reader = readerName()
  const paid = state.household.paid[volumeKey(key,book)]
  const original = {paid:paid ?? null, cover:state.household.covers?.[volumeKey(key,book)] || '', status:reading(key,book)}
  dialog(esc(series.title) + ' · Vol. ' + esc(book.n), `<form id="record">
    <label>${esc(reader)} · reading list<select name="status">${['','Wanted','Preordered','Reading','Read'].map(value =>
      `<option value="${value}" ${reading(key,book) === value ? 'selected' : ''}>${value || 'No status'}</option>`).join('')}</select></label>
    <label>Household amount paid (£)<input name="paid" type="number" min="0" max="100000" step=".01" value="${paid == null ? '' : (paid/100).toFixed(2)}"></label>
    <label>Cover override (optional HTTPS image)<input name="cover" type="url" maxlength="2048" placeholder="https://…" value="${esc(state.household.covers?.[volumeKey(key,book)])}"></label>
    <small>Use a trusted image host. The cover is shared with all readers. Clear to restore automatic artwork.</small>
    <small>Wanted books appear on your wishlist until owned. Saving leaves ownership unchanged.</small>
    <button class="primary">Save</button></form>`)
  $('#record').onsubmit = submit(async data => {
    state.household = await api('household',{reader,original,volume:[key,book.kind,book.n],status:data.status, cover:data.cover,
      paid:data.paid === '' ? null : Math.round(Number(data.paid)*100)})
    modal.close()
    render()
  })
}

function wishlist() {
  const lines = []
  for (const [key,series] of Object.entries(state.series)) {
    if (removed(key)) continue
    for (const book of [...shelfBooks(series),...series.gaps]) {
      if (!owned(book) && reading(key,book) === 'Wanted')
        lines.push(series.title + ' · ' + kind(book) + ' Vol. ' + book.n + (book.isbn ? ' · ISBN ' + book.isbn : ''))
    }
  }
  const text = lines.join('\n')
  dialog(esc(readerName()) + ' · Wishlist', text ? `<textarea rows="8" readonly>${esc(text)}</textarea><button class="primary" id="shareList">Share or copy</button>` :
    '<p>Open a book and choose Reading, cost &amp; cover → Wanted to add it here.</p>')
  if (text) $('#shareList').onclick = async () => {
    try {
      if (navigator.share) await navigator.share({text})
      else { await navigator.clipboard.writeText(text); toast('Wishlist copied') }
    } catch { $('dialog textarea').select() }
  }
}

function guided() {
  dialog('Set up your shelf', `<form id="guided">
    <label>New series<input name="title" required maxlength="150"></label>
    <label>Format<select name="kind"><option value="manga">Manga</option><option value="novel">Light novels</option></select></label>
    <label>Last volume<input name="count" type="number" required min="1" max="1000"></label>
    <label>Owned through volume<input name="owned" type="number" required min="0" max="1000" value="0"></label>
    <button class="primary">Review series</button></form>
    <h3>Or import a spreadsheet</h3><p>Save as CSV with columns title,format,volumes,owned. Use manga or novel. Owned counts from volume 1.</p>
    <input id="sheet" type="file" accept=".csv,text/csv">`)
  async function review(csv) {
    const {rows} = await api('setup',{csv})
    dialog('Review new series', `<form id="approve">${rows.map(row => `<p>${esc(row.title)} · ${names[row.kind]} · ${row.owned} / ${row.count} owned</p>`).join('')}
      <small>These are numbered spaces. Check editions later to load covers, prices and dates.</small>
      <button class="primary">Add to shelf</button></form>`)
    $('#approve').onsubmit = submit(async () => {
      await api('setup',{csv,confirm:true})
      modal.close()
      await load()
    })
  }
  $('#guided').onsubmit = submit(data => review('title,format,volumes,owned\n"' + data.title.replaceAll('"','""') + '",' + [data.kind,data.count,data.owned].join(',')))
  $('#sheet').onchange = async event => {
    try { await review(await event.target.files[0].text()) }
    catch (error) { $('dialog [role=alert]').textContent = error.message }
  }
}

function offlineSettings() {
  dialog('Offline access', `<p>Save a read-only copy of this reader’s book list, ISBNs and statuses. Anyone using this browser can see the copy without signing in. Save again before shopping to update it.</p>
    <button id="saveOffline" class="primary">Save on this device</button>
    <button id="forgetOffline" class="secondary">Delete copy</button>
    <p id="offlineResult"></p>`)
  $('#saveOffline').onclick = async () => {
    const result = $('#offlineResult')
    if (!navigator.serviceWorker) {
      result.textContent = 'Use HTTPS or localhost to save an offline list.'
      return
    }
    try {
      const registration = await navigator.serviceWorker.register('/offline/sw.js')
      const worker = registration.installing || registration.waiting
      if (worker) await new Promise((resolve,reject) => {
        worker.onstatechange = () => {
          if (worker.state === 'activated') resolve()
          if (worker.state === 'redundant') reject()
        }
      })
      const rows = state.library.following.flatMap(key => {
        const series = visibleSeries(state.series[key])
        return series.books.map(b => ({title:series.title + ' · ' + kind(b) + ' Vol. ' + b.n,
          isbn:b.isbn || '', owned:owned(b), status:reading(key,b)}))
      })
      localStorage.setItem('shelfcheck.offline', JSON.stringify({at:Date.now(),rows}))
      result.innerHTML = '<a class="secondary" href="/offline/index.html">Open shopping list</a> · Add this page to your home screen.'
    } catch { result.textContent = 'Could not save offline. Check browser storage and connection.' }
  }
  $('#forgetOffline').onclick = () => {
    localStorage.removeItem('shelfcheck.offline')
    $('#offlineResult').textContent = 'Copy deleted. Close any open list tabs.'
  }
}
