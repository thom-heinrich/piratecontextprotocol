import { usage } from './usage.js'
import { enabled as moderation, watchReports, showReports } from './reports.js'
import { mcp } from './mcp.js'
import { shareFiles } from './share.js'
import { attachHelp } from './help.js'
import { api, adminRoot, nestedDemo, attachSession } from './session.js'
import { applicationMenu, applicationManager } from './applications.js'
import { server, checkStatus, diagnose, tools } from './server.js'
import { anything } from './anything.js'
import { links, shareLink } from './links.js'
import { icon } from './icons.js'
import { playground } from './playground.js'

const $ = (s) => document.querySelector(s)
const view = $('#view'),
  dialog = $('#dialog')
const pages = {
  server: 'Server',
  install: 'Install application',
  mcp: 'PCP → MCP',
  anything: 'PCP → Anything',
  share: 'Share files',
  create: 'Create application',
  links: 'Links & Access',
  grants: 'Grants',
  activity: 'Activity',
  playground: 'NBL Playground',
  inspector: 'Protocol Inspector',
  docs: 'Documentation',
  settings: 'Settings',
}
const usageEnabled = !!document.querySelector('meta[name=pcp-usage]')
if (usageEnabled) {
  pages.usage = 'Usage'
  $('#dev-list').insertAdjacentHTML('afterbegin', '<a href="#usage">Usage</a>')
}
if (moderation) pages.reports = 'Abuse reports'
const accessPages = ['links', 'grants', 'activity']
const developerPages = ['usage', 'playground', 'inspector', 'docs']
const demoTab = 'demo-workspace'

const menus = [...document.querySelectorAll('.dropdown')]
$('#primary').innerHTML = `<a href="#server">${icon('server', 17)}Server</a>
  <a href="#links">${icon('link', 17)}Links &amp; Access</a>`
$('#demo-symbol').innerHTML = icon('stack', 19)
$('#workspace-symbol').innerHTML = icon('stack', 27)
$('#settings').innerHTML = icon('gear', 19)
$('#leave-demo').hidden = !nestedDemo
$('#leave-demo').href = adminRoot + '/#server'
attachSession(failure)
watchReports()
attachHelp()
let stopShare, stopMcp, pendingFile
function closeMenus(except) {
  for (const menu of menus) {
    if (menu === except) continue
    menu.querySelector('button').setAttribute('aria-expanded', 'false')
    menu.querySelector('div').hidden = true
  }
}
for (const menu of menus) {
  const button = menu.querySelector('button'),
    list = menu.querySelector('div')
  button.onclick = () => {
    closeMenus(menu)
    list.hidden = !list.hidden
    button.setAttribute('aria-expanded', String(!list.hidden))
  }
  menu.onkeydown = (e) => {
    if (e.key === 'Escape') {
      closeMenus()
      button.focus()
      return
    }
    if (!['ArrowDown', 'ArrowUp'].includes(e.key)) return
    e.preventDefault()
    if (list.hidden) button.click()
    const items = [...list.querySelectorAll('a')]
    const currentItem = items.indexOf(document.activeElement)
    const next =
      currentItem < 0
        ? e.key === 'ArrowDown'
          ? 0
          : items.length - 1
        : (currentItem + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length
    items[next].focus()
  }
  list.onclick = () => closeMenus()
}
for (const event of ['focusin', 'click'])
  document.addEventListener(event, (e) => closeMenus(e.target.closest('.dropdown')))
const esc = (s) =>
  String(s ?? '').replace(
    /[&<>"']/g,
    (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[ch],
  )
const formatDate = (date) =>
  new Date(date).toLocaleString('en-GB', { dateStyle: 'medium', timeStyle: 'short' })
const nonce = () =>
  btoa(String.fromCharCode(...crypto.getRandomValues(new Uint8Array(12))))
    .replaceAll('+', '-')
    .replaceAll('/', '_')
const detail = (label, value) =>
  `<div class="detail"><span>${label}</span><strong>${esc(value)}</strong></div>`
const btn = (label, action, glyph, style = '') =>
  `<button type="button" class="btn ${style}" data-action="${action}">${glyph ? icon(glyph, 16) : ''}${label}</button>`
const access = (grant) => (grant.partial ? 'Scoped' : grant.write ? 'Read & write' : 'Read only')
const live = (grant) => grant.status === 'Active'
const tab = () => {
  const page = location.hash.slice(1)
  return /^app\/[a-z][a-z0-9_]{0,31}$/.test(page) || page === demoTab || Object.hasOwn(pages, page)
    ? page
    : 'server'
}
let linkSource = 0
let state,
  current,
  events = [],
  filter = 0,
  opFilter = '',
  selected,
  toastTimer,
  lastFetch,
  pageVersion = 0,
  request = 0

function showToast(message) {
  $('#toast').textContent = message
  $('#toast').hidden = false
  clearTimeout(toastTimer)
  toastTimer = setTimeout(() => ($('#toast').hidden = true), 3200)
}
function failure(e) {
  const el = dialog.open && dialog.querySelector('.error')
  if (el) el.textContent = e.message
  else showToast(e.message)
}
async function copy(text) {
  await navigator.clipboard.writeText(text)
  if (dialog.open) {
    const button = dialog.querySelector('[data-action="copy"]')
    if (button) {
      button.innerHTML = icon('check', 16) + 'Copied'
      setTimeout(() => (button.innerHTML = icon('copy', 16) + 'Copy URL'), 1800)
    }
  } else showToast('Copied to clipboard')
}
function remember(g, cap) {
  sessionStorage.setItem('pcp.' + g.prefix, cap)
}
function key(g) {
  return sessionStorage.getItem('pcp.' + g.prefix)
}
function address(g) {
  return (state.origin || location.origin) + state.prefix + '/' + key(g)
}
function modal(title, body) {
  dialog.innerHTML = `<div class="head"><h2 id="modal-title">${esc(title)}</h2><button class="icon" data-action="close" aria-label="Close">${icon('close')}</button></div>${body}<div class="error" role="alert"></div>`
  if (!dialog.open) dialog.showModal()
  dialog.querySelector('input:not([readonly])')?.focus()
}
function chooseWorkspace() {
  modal(
    'Workspaces',
    state.workspaces
      .map(
        (w) =>
          `<button class="row" data-wid="${w.id}">${icon('stack')}${esc(w.name)} <code>${esc(w.slug)}</code>${w.id === current?.id ? icon('check') : icon('next')}</button>`,
      )
      .join('') + `<div class="tools bar">${btn('Create workspace', 'workspace', 'plus', 'hot')}</div>`,
  )
}
function newWorkspace() {
  modal(
    'Create workspace',
    `<form id="new-space"><label>Workspace name<input name="name" required maxlength="80" placeholder="e.g. North Sea Atlas"></label><button class="btn hot">Create workspace</button></form>`,
  )
}
function newGrant() {
  modal(
    'New grant',
    `<form id="new-grant">
    <label>Agent name<input name="label" placeholder="e.g. Claude" maxlength="64" required></label>
    <label>Access<select name="profile"><option value="rw">Read &amp; write</option><option value="read-batch">Read with batches</option><option value="read">Read only</option><option value="partial-notes">Selected notes only</option></select></label>
    <label hidden id="scope">Note IDs<input name="ids" placeholder="1, 3, 5"></label>
    <label><input type="checkbox" name="history" value="true"> View workspace history</label>
    <label><input type="checkbox" name="programs" value="true"> Save programs as short URLs</label>
    <button class="btn hot">Create grant</button></form>`,
  )
  const form = $('#new-grant')
  form.elements.profile.onchange = () => {
    $('#scope').hidden = form.elements.profile.value !== 'partial-notes'
    form.elements.programs.disabled = form.elements.profile.value === 'read'
    if (form.elements.programs.disabled) form.elements.programs.checked = false
  }
}
function share(grant) {
  shareLink({ grant, address, nonce, modal, btn, esc, copy, failure, api, wid: current.id })
}
function grantDetails(g, created = false) {
  selected = g
  const canUse = live(g) && g.version === '0.5'
  modal(
    created ? 'Grant created' : g.label,
    `<div class="flow">
    <div>${created ? detail('Agent', g.label) : ''}${detail('Access', access(g))}${detail('Status', g.status)}
      ${detail('Application', g.application || 'Workspace')}${detail('Grant ID', '#' + g.id)}${g.revokedAt ? detail('Revoked', formatDate(g.revokedAt)) : ''}
      ${detail('Protocol', 'PCP ' + g.version)}${detail('Created', formatDate(g.created))}
      ${g.expires ? detail('Expires', formatDate(g.expires * 1000)) : ''}
      ${detail('History', g.modules.includes('core.history') ? 'Enabled' : 'Off')}
      ${detail('Saved programs', g.modules.includes('core.programs') ? 'Enabled' : 'Off')}</div>
    ${
      canUse && key(g)
        ? `<label>Capability URL<input class="field" id="full-url" readonly value="${esc(address(g))}"></label>
        <p class="sub">Keep this URL for later. This tab remembers the URL.</p>
        <div class="tools">${btn('For chat', 'share', 'link', 'hot')}${btn('Copy URL', 'copy', 'copy')}${g.modules.includes('nbl.batch') ? btn('Playground', 'use', 'playground') : ''}</div>`
        : canUse
          ? `<form id="attach"><p class="sub">The server stores a hash. Paste the original URL to use this grant in this tab.</p><input aria-label="Capability URL" type="url" name="url" required placeholder="https://…"><button class="btn dark">Use URL</button></form>`
          : ''
    }
    ${g.link ? btn('New link from these settings', 'duplicate', 'link') : ''}
    ${live(g) || g.status === 'Unavailable' ? `<div class="tools right">${btn('Revoke grant', 'ask-revoke', null, 'danger')}</div>` : ''}
  </div>`,
  )
}
function revokePrompt() {
  modal(
    'Revoke grant?',
    `<div class="flow"><p>${esc(selected.label)} will lose access to ${esc(current.name)}. Its current URL will stop working.</p>
    <div class="tools right">${btn('Cancel', 'back') + btn('Revoke grant', 'revoke', null, 'hot')}</div></div>`,
  )
}
function rowGrant(g) {
  const tag = live(g) ? access(g) : g.status
  const mark = esc(g.label.slice(0, 1).toUpperCase())
  return `<button class="row grant" data-grant="${g.id}"><span class="avatar" data-id="${(g.id - 1) % 4}">${mark}</span>
    <span class="gname"><b>${esc(g.label)}</b><small>${g.application ? esc(g.application) + ' · ' : ''}${g.last ? 'Last write ' + ago(g.last) : 'No writes yet'}</small></span>
    <span class="tag ${!live(g) ? 'off' : g.write ? '' : 'read'}">${tag}</span><span class="icon">${icon('dots', 17)}</span></button>`
}
const labels = {
  NOTE_CREATED: 'created a note',
  TASK_COMPLETED: 'completed a task',
  TASK_CREATED: 'created a task',
  NOTE_DELETED: 'deleted a note',
  DELETE_STAGED: 'staged a deletion',
  UNCHANGED: 'checked a task',
  DD_POSTED: 'posted to the board',
  DD_CLAIMED: 'claimed a post',
  DD_REPLIED: 'replied to a post',
  MEMORY_APPENDED: 'updated memory',
  TICKET_CANCELLED: 'cancelled a deletion',
}
function ago(iso) {
  let secs = Math.max(0, Math.floor(state.now - Date.parse(iso) / 1000))
  return secs < 60
    ? 'just now'
    : secs < 3600
      ? Math.floor(secs / 60) + 'm ago'
      : secs < 86400
        ? Math.floor(secs / 3600) + 'h ago'
        : Math.floor(secs / 86400) + 'd ago'
}
function rowEvent(event) {
  const slot = event.slots.find((s) => labels[s.code]) || event.slots[0]
  const multi = event.slots.length > 1
  const type = multi
    ? 'stack'
    : { dd: 'post', mem: 'memory', ticket: 'ticket' }[slot.op.split('/')[0]] || slot.op.split('/')[0]
  const what = multi ? `ran ${event.slots.length} operations` : labels[slot.code] || slot.op
  return `<button class="row event" data-event="${event.id}"><span class="symbol ${esc(type)}">${icon(type, 17)}</span>
    <span class="text"><b>${esc(event.agent)}</b> ${esc(what)} ${!multi && slot.target ? `<code>${esc(slot.target)}</code>` : ''}${event.result === 'PARTIAL' ? ' · partial' : ''}</span>
    <span class="time" title="${formatDate(event.at)}">${ago(event.at)}</span><span class="state">v${event.version}</span></button>`
}
function eventDetails(e) {
  modal(
    'Activity details',
    `<div class="flow"><div>${detail('Grant', e.agent)}${e.claim ? detail('Self-reported', e.claim) : ''}${detail('Time', formatDate(e.at))}${detail('Committed state', 'v' + e.version)}${detail('Mode', e.mode)}${detail('Result', e.result)}</div>
  <div>${e.slots.map((slot, i) => `<div class="step"><code>@${i + 1}</code><div><b>${esc(slot.op)}</b><p class="sub">${esc(slot.code)} ${esc(slot.target)}</p></div><code>${esc(slot.status)}</code></div>`).join('')}</div></div>`,
  )
}
function empty(text, glyph) {
  return `<div class="empty">${icon(glyph, 27)}${text}</div>`
}
function nodeContext() {
  return { view, current, api, esc, detail, icon, btn, modal, copy, failure, disconnected, showToast }
}
async function loadActivity(append = false) {
  const version = ++pageVersion
  const data = await api('activity', {
    wid: current.id,
    grant: filter,
    op: opFilter,
    before: append ? events.at(-1).id : 0,
  })
  if (version !== pageVersion) return
  events = append ? [...events, ...data.items] : data.items
  $('#events').innerHTML =
    events.map(rowEvent).join('') || empty('No changes for this selection.', 'activity')
  $('#more').hidden = !data.more
}
function ticketCard(t, index) {
  return `<div class="row">${icon('ticket')}<b>Pending deletion</b><span>${esc(t.label)} · note.${t.target}</span><span class="time">${Math.ceil(t.expires - state.now)}s left</span><button class="btn" data-ticket="${index}">Inspect</button></div>`
}
function inspectTicket(t) {
  const g = state.grants.find((g) => g.id === t.grantId)
  selected = g
  const buttons = ['cancel', 'confirm']
    .filter((a) => g.ops.includes('ticket/' + a))
    .map(
      (a) =>
        `<button data-terminal="${a}/${t.id}" class="btn ${a === 'confirm' ? 'hot' : ''}">${a === 'cancel' ? 'Cancel deletion' : 'Confirm deletion'}</button>`,
    )
    .join('')
  modal(
    'Pending deletion',
    `<div class="flow">
    <p>${esc(t.label)} · note.${t.target} · expires ${formatDate(t.expires * 1000)}</p><pre>${esc(t.content)}</pre>
    <p class="sub">An unconfirmed ticket expires without deleting the note.</p>
    <div class="tools">${key(g) ? buttons : btn('Connect issuing grant', 'back', 'link')}</div></div>`,
  )
}
const collections = {
  notes: ['Notes', 'note', 'note'],
  tasks: ['Tasks', 'task', 'task'],
  board: ['Board', 'post', 'dd'],
  memory: ['Memory', 'memory', 'mem'],
}
let collection = 'notes'
async function demoWorkspace() {
  const version = pageVersion
  const wid = current.id
  const { records } = await api('links/catalog', { wid })
  if (version !== pageVersion) return
  events = state.events.items
  view.innerHTML = `<div class="grid workspace-grid">
    <article class="panel">
      <div class="head"><h2>Shared records</h2><a href="#links" class="btn hot">${icon('link', 16)} Build link</a></div>
      <div class="record-types" aria-label="Record types">
        ${Object.entries(collections)
          .map(
            ([id, [label, glyph]]) =>
              `<button data-collection="${id}">${icon(glyph, 16)}${label} <small>${records[id].length}</small></button>`,
          )
          .join('')}
      </div>
      <div class="list" id="records"></div>
    </article>
    <article class="panel"><div class="head"><h2>Recent activity</h2><a href="#activity">View all ${icon('arrow', 16)}</a></div>
      <div class="list">${events.map(rowEvent).join('') || empty('Committed changes will appear here.', 'activity')}</div></article>
    </div>`
  function showRecords() {
    const [label, glyph, prefix] = collections[collection]
    for (const button of view.querySelectorAll('[data-collection]')) {
      button.setAttribute('aria-pressed', String(button.dataset.collection === collection))
    }
    $('#records').innerHTML =
      records[collection]
        .map(
          (item) =>
            `<div class="row"><code>${prefix}.${esc(item.id)}</code><span>${esc(item.text)}</span></div>`,
        )
        .join('') || empty('No ' + label.toLowerCase() + ' records yet.', glyph)
  }
  for (const button of view.querySelectorAll('[data-collection]')) {
    button.onclick = () => {
      collection = button.dataset.collection
      showRecords()
    }
  }
  showRecords()
}

const appPage = () => tab().startsWith('app/')
const activeApp = () => state.applications?.find((a) => a.id === tab().slice(4) && !a.builtin)
const pageTitle = () => (appPage() ? activeApp()?.name || 'Application' : pages[tab()])
function renderMast() {
  const demo = tab() === demoTab
  const home = tab() === 'server'
  $('.context').hidden =
    home ||
    ['usage', 'reports', 'docs', 'inspector', 'install', 'create', 'anything', 'mcp', 'share'].includes(tab())
  $('#eyeline').textContent = demo
    ? 'Multi-Agent Workspace'
    : appPage() || ['install', 'create', 'anything', 'mcp', 'share'].includes(tab())
      ? 'Application Interface 0.1'
      : 'PCP 0.5  /  NBL 0.1'
  if (tab() === 'share') $('#eyeline').textContent = 'PCP Link · Text files'
  $('#page-title-main').textContent = demo
    ? 'Demo Workspace'
    : home
      ? 'Server status'
      : accessPages.includes(tab())
        ? pages.links
        : pageTitle()
  $('#app-story').hidden = !home && !demo
  $('#app-story').innerHTML = demo
    ? 'One agent writes a brief. Another picks up the task. Explore the shared project with sample data.'
    : 'Connect any AI agent to anything you control. <strong>All it takes is a link.</strong>'
  $('#version').textContent = current ? 'v' + current.version : ''
  $('#switch').innerHTML =
    `<span id="title">${esc(current?.name || 'Create workspace')}</span>${icon('down', 16)}`
  $('#switch').hidden = !current
  const metrics =
    current && !demo
      ? [
          ['grants', 'Grants', state.grants.filter(live).length],
          ['activity', 'Receipts', state.counts.receipts],
          ['playground', 'Programs', state.counts.programs],
        ]
      : []
  $('#metrics').innerHTML = metrics
    .filter(([, , n]) => n != null)
    .map(([g, k, n]) => `<span class="stat">${icon(g, 16)}<b>${n}</b> ${k}</span>`)
    .join('')
}

function render() {
  pageVersion++
  if (stopMcp) {
    stopMcp()
    stopMcp = null
  }
  if (stopShare && tab() !== 'share') {
    stopShare()
    stopShare = null
  }
  const demo = tab() === demoTab
  if (demo && !state.demo) {
    location.replace(adminRoot + '/demo/#demo-workspace')
    return
  }
  document.body.classList.toggle('building', !demo && tab() !== 'server')
  document.body.classList.toggle('server-page', tab() === 'server')
  current = state.workspace
  for (const a of document.querySelectorAll('#primary a, #dev-list a, #access-tabs a, #settings')) {
    if (
      a.hash.slice(1) === tab() ||
      (a.parentElement.id === 'primary' && a.hash === '#links' && accessPages.includes(tab()))
    )
      a.setAttribute('aria-current', 'page')
    else a.removeAttribute('aria-current')
  }
  $('#access-tabs').hidden = !accessPages.includes(tab())
  $('#open-demo').href = state.demo ? '#demo-workspace' : adminRoot + '/demo/#demo-workspace'
  $('#demo-card').href = $('#open-demo').href
  if (demo) $('#open-demo').setAttribute('aria-current', 'page')
  else $('#open-demo').removeAttribute('aria-current')
  applicationMenu(state.applications || [], tab(), esc, icon)
  $('#apps-toggle').classList.toggle(
    'active',
    demo || appPage() || ['install', 'create', 'anything', 'mcp', 'share'].includes(tab()),
  )
  $('#dev-toggle').classList.toggle('active', developerPages.includes(tab()))
  document.title = `${demo ? 'Demo Workspace' : pageTitle()} · Pirate Context Protocol`
  renderMast()
  $('#pending').innerHTML =
    current && (tab() === 'activity' || demo) ? state.tickets.map(ticketCard).join('') : ''
  $('.future').hidden = tab() !== 'server'
  if (tab() === 'server') {
    server(nodeContext())
    return
  }
  if (usageEnabled && tab() === 'usage') {
    usage(nodeContext())
    return
  }
  if (moderation && tab() === 'reports') {
    showReports(nodeContext())
    return
  }
  if (['settings', 'docs', 'inspector'].includes(tab())) {
    tools(nodeContext(), tab()).catch(failure)
    return
  }
  if (tab() === 'share') {
    if (!stopShare) stopShare = shareFiles(view, state.linkOrigin, pendingFile)
    pendingFile = null
    return
  }
  if (['mcp', 'anything'].includes(tab())) {
    if (state.demo) {
      view.innerHTML =
        '<div class="panel empty"><h2>Connect on your own node</h2><p>External connections are unavailable in the disposable demo.</p></div>'
    } else if (tab() === 'mcp') {
      const relayHere =
        state.linkOrigin === location.origin ||
        ['127.0.0.1', 'localhost', '[::1]'].includes(location.hostname)
      stopMcp = mcp({
        ...nodeContext(),
        refresh,
        installed: [...state.reservedAppIds, ...state.applications.map((a) => a.id)],
        share: relayHere
          ? (file) => {
              pendingFile = file
              location.hash = 'share'
            }
          : null,
      })
    } else {
      anything({ ...nodeContext(), refresh })
    }
    return
  }
  if (['create', 'install'].includes(tab())) {
    applicationManager(
      { ...nodeContext(), apps: state.applications, reserved: state.reservedAppIds, refresh, nestedDemo },
      tab(),
    )
    return
  }
  if (appPage() && !activeApp()?.enabled) {
    view.innerHTML =
      '<div class="panel empty"><h2>Application unavailable</h2><a href="#install">Manage applications →</a></div>'
    return
  }
  if (!current) {
    view.innerHTML = `<article class="panel empty">${icon('compass', 32)}<h2>Your first workspace</h2>${btn('Create workspace', 'workspace', 'plus', 'hot')}</article>`
    return
  }
  switch (appPage() ? 'links' : tab()) {
    case demoTab:
      demoWorkspace().catch(failure)
      break
    case 'links': {
      const wid = current.id
      links({
        view,
        current,
        api,
        esc,
        icon,
        btn,
        failure,
        source: linkSource,
        apps: state.applications,
        application: appPage() ? activeApp() : null,
        issued: async (result) => {
          // Keep the new key even if a subsequent refresh fails.
          const g = {
            id: result.id,
            prefix: result.cap.slice(0, 8),
            label: result.label,
            application: result.application,
            write: result.write,
            partial: result.partial,
            expires: result.expires,
          }
          remember(g, result.cap)
          share(g)
          if (current.id === wid) await refresh(wid, true)
        },
      }).catch((e) => {
        view.innerHTML = empty(esc(e.message), 'link')
      })
      linkSource = 0
      break
    }
    case 'grants':
      view.innerHTML = `<article class="panel"><div class="head"><h2>Agent grants <span class="badge">${state.grants.length}</span></h2><div class="tools">${btn('Check link', 'diagnose', 'link')}${btn('New grant', 'issue', 'plus', 'hot')}</div></div>
      <div class="list">${state.grants.map(rowGrant).join('') || empty('No grants yet.', 'grants')}</div></article>`
      break
    case 'activity':
      view.innerHTML = `<article class="panel"><div class="head activity-head"><h2>Activity log</h2><div class="tools"><select id="filter" aria-label="Filter by grant"><option value="0">All grants</option>
      ${state.grants.map((g) => `<option value="${g.id}" ${g.id === filter ? 'selected' : ''}>${esc(g.label)} · #${g.id}</option>`).join('')}</select>
      <select id="op-filter" aria-label="Filter by operation"><option value="">All operations</option>
      ${state.operations.map((o) => `<option ${o === opFilter ? 'selected' : ''}>${esc(o)}</option>`).join('')}</select></div></div>
      <div class="list" id="events"></div><div class="bar" id="more" hidden>${btn('Load earlier changes', 'more', 'down')}</div></article>`
      $('#op-filter').onchange = (e) => {
        opFilter = e.target.value
        loadActivity().catch(failure)
      }
      $('#filter').onchange = (e) => {
        filter = Number(e.target.value)
        loadActivity().catch(failure)
      }
      loadActivity().catch(failure)
      break
    case 'playground':
      playground({
        view,
        state,
        current,
        api,
        esc,
        btn,
        key,
        address,
        nonce,
        copy,
        selected,
        grantDetails,
        icon,
        refresh,
        failure,
      })
  }
}
async function refresh(wid = current?.id, passive = false) {
  const id = ++request
  const data = await api('state', { wid: wid || 0 })
  if (id !== request) return
  state = data
  lastFetch = Date.now()
  for (const grant of data.grants || []) {
    const cap = data.examples?.[grant.id]
    if (cap) remember(grant, cap)
    if (!live(grant) && grant.status !== 'Unavailable') sessionStorage.removeItem('pcp.' + grant.prefix)
  }
  $('#sample').hidden = !data.demo
  if (passive && tab() === 'links') return
  if (passive && tab() === 'playground' && current?.id === data.workspace?.id) {
    if (current) Object.assign(current, data.workspace)
    renderMast()
    if ($('#policy')) $('#policy').textContent = 'Policy · ' + current.policy
    return
  }
  if (passive && (dialog.open || tab() !== demoTab)) return
  render()
}
function theme() {
  $('#theme').innerHTML = icon(document.documentElement.dataset.theme === 'dark' ? 'sun' : 'moon')
}
$('#theme').onclick = () => {
  const mode = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'
  document.documentElement.dataset.theme = mode
  localStorage.setItem('pcp.theme', mode)
  theme()
}
theme()
$('#mcp').innerHTML = icon('mcp', 30)
$('#anything-symbol').innerHTML = icon('anything', 31)
$('#switch').onclick = chooseWorkspace
dialog.addEventListener('click', (e) => {
  if (e.target !== dialog) return
  const r = dialog.getBoundingClientRect()
  if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) dialog.close()
})
window.addEventListener('hashchange', () => {
  closeMenus()
  window.scrollTo(0, 0)
  dialog.close()
  filter = 0
  opFilter = ''
  if (state) {
    if (tab() !== 'server' && Date.now() - lastFetch > 5000) refresh().catch(failure)
    else render()
  }
})
document.addEventListener('submit', async (e) => {
  e.preventDefault()
  const form = e.target
  const values = Object.fromEntries(new FormData(form))
  const submit = form.querySelector('button')
  submit.disabled = true
  try {
    if (form.id === 'new-space') {
      const { id } = await api('workspace', values)
      selected = null
      filter = 0
      opFilter = ''
      dialog.close()
      if (!appPage()) location.hash = 'grants'
      await refresh(id)
    } else if (form.id === 'new-grant') {
      const issued = await api('issue', { ...values, wid: current.id })
      await refresh()
      const newG = state.grants.find((g) => g.id === issued.id)
      remember(newG, issued.cap)
      grantDetails(newG, true)
    } else if (form.id === 'attach') {
      const path = new URL(values.url).pathname
      const cap = path.split('/').pop()
      if (!/^[\w-]{22}$/.test(cap) || !cap.startsWith(selected.prefix))
        throw Error('Use the entry URL for this grant.')
      const test = await fetch(state.prefix + '/' + cap)
      if (!test.ok) throw Error('This grant is no longer active.')
      remember(selected, cap)
      grantDetails(selected)
    }
  } catch (err) {
    failure(err)
  } finally {
    submit.disabled = false
  }
})
document.addEventListener('click', async (e) => {
  const target = e.target.closest('button')
  if (!target || target.disabled) return
  const d = target.dataset
  try {
    if (d.wid) {
      dialog.close()
      selected = null
      filter = 0
      opFilter = ''
      await refresh(Number(d.wid))
      return
    }
    if (d.grant) return grantDetails(state.grants.find((g) => g.id === Number(d.grant)))
    if (d.event) return eventDetails(events.find((ev) => ev.id === Number(d.event)))
    if (d.ticket) return inspectTicket(state.tickets[Number(d.ticket)])
    if (d.terminal) {
      target.disabled = true
      const [verb, ticket] = d.terminal.split('/')
      const guard =
        current.policy === 'all' || (current.policy === 'stateful' && verb === 'confirm')
          ? `opt/expect/v${current.version}/--/`
          : ''
      const res = await fetch(
        `${state.prefix}/${key(selected)}/n/${nonce()}/b/${guard}ticket/${verb}/${ticket}`,
      )
      const msg = new DOMParser()
        .parseFromString(await res.text(), 'text/html')
        .querySelector('pre')?.textContent
      dialog.close()
      await refresh()
      showToast(
        res.ok
          ? verb === 'cancel'
            ? 'Deletion cancelled'
            : 'Note deleted'
          : msg?.split('\n')[0] || 'Ticket unavailable',
      )
      return
    }
    switch (d.action) {
      case 'diagnose':
        diagnose(nodeContext())
        break
      case 'workspace':
        newWorkspace()
        break
      case 'issue':
        newGrant()
        break
      case 'close':
        dialog.close()
        break
      case 'back':
        grantDetails(selected)
        break
      case 'more':
        await loadActivity(true)
        break
      case 'share':
        share(selected)
        break
      case 'duplicate':
        linkSource = selected.id
        dialog.close()
        location.hash = 'links'
        break
      case 'ask-revoke':
        revokePrompt()
        break
      case 'copy':
        await copy(address(selected))
        break
      case 'use':
        dialog.close()
        if (tab() === 'playground') render()
        else location.hash = 'playground'
        break
      case 'revoke':
        target.disabled = true
        await api('revoke', { wid: current.id, grant: selected.id })
        dialog.close()
        selected = null
        await refresh()
        showToast('Grant revoked')
        break
    }
  } catch (err) {
    failure(err)
  }
})
function disconnected() {
  $('#connection').className = 'offline'
  $('#connection span').textContent = 'Offline'
}
refresh()
  .then(() => {
    if (tab() !== 'server') checkStatus(nodeContext())
  })
  .catch(() => {
    disconnected()
    if (tab() === 'server') {
      state = { workspaces: [], grants: [], demo: nestedDemo }
      render()
    } else view.innerHTML = empty('Waiting for the local server.', 'activity')
  })
setInterval(() => {
  if (document.hidden) return
  checkStatus(nodeContext())
  if (
    (!state || tab() === demoTab) &&
    !dialog.open &&
    menus.every((m) => m.querySelector('div').hidden) &&
    !view.contains(document.activeElement) &&
    Date.now() - (lastFetch || 0) > 4500
  )
    refresh(undefined, true).catch(disconnected)
}, 5000)
