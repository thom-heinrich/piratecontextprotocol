// Optional rolling totals. Values are integers and labels are fixed by the UI.
export async function usage({ view }) {
  const box = document.createElement('section')
  box.className = 'flow'
  view.replaceChildren(box)
  const fmt = (t) =>
    new Date(t * 1000).toLocaleString('en-GB', {
      day: '2-digit',
      month: 'short',
      hour: '2-digit',
      minute: '2-digit',
    })
  const total = (row, kind, actor) =>
    Object.entries(row).reduce((v, [key, n]) => {
      const [action, client] = key.split('.')
      return v + (kind.split(' ').includes(action) && (!actor || client === actor) ? Number(n) : 0)
    }, 0)
  const table = (headers, rows) =>
    `<div style="overflow:auto;max-width:100%"><table style="width:100%;border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums"><thead><tr>${headers.map((h, i) => `<th style="padding:10px 12px;text-align:${i ? 'right' : 'left'}">${h}</th>`).join('')}</tr></thead><tbody>${rows.map((r) => `<tr>${r.map((v, i) => `<td style="padding:10px 12px;text-align:${i ? 'right' : 'left'};border-top:1px solid var(--line)">${v}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`
  const panel = (name, body, more = '') =>
    `<article class="panel" style="min-width:0"><div class="head"><h2>${name}</h2>${more}</div><div style="padding:12px 20px 20px">${body}</div></article>`
  const pages = 'home quickstart guide page',
    downloads = 'wheel source workspaceZip pdf fixtures'
  let span = 24,
    seq = 0
  const draw = async () => {
    const current = ++seq
    try {
      const r = await fetch('/pcp/admin/usage', {
        method: 'POST',
        cache: 'no-store',
        redirect: 'error',
        headers: { 'X-PCP-CSRF': document.querySelector('meta[name=pcp-admin]').content },
      })
      if (!r.ok)
        throw Error(r.status === 401 ? 'Sign in again.' : 'Usage data is unavailable. Check the collector.')
      const s = await r.json()
      if (!box.isConnected || current !== seq) return
      const end = Number(s.updated)
      const hour = Math.floor(end / 3600) * 3600
      const start = Math.max(s.start, hour - (span - 1) * 3600)
      const github = s.github.filter((g) => g.at >= start && g.at <= end)
      const first = github[0],
        last = github.at(-1)
      const delta = (key) =>
        !last
          ? '–'
          : Number(last[key]) + ' (' + (last[key] >= first[key] ? '+' : '') + (last[key] - first[key]) + ')'
      const combined = {},
        groups = new Map()
      for (let t = Math.floor(start / 3600) * 3600; t <= hour; t += 3600) {
        const label =
          span === 24
            ? fmt(Math.max(start, t))
            : new Date(t * 1000).toLocaleDateString('en-GB', { day: '2-digit', month: 'short' })
        const row = groups.get(label) || { counts: {} }
        for (const [k, v] of Object.entries(s.hours[t] || {})) {
          row.counts[k] = (row.counts[k] || 0) + Number(v)
          combined[k] = (combined[k] || 0) + Number(v)
        }
        groups.set(label, row)
      }
      for (const sample of github) {
        const label =
          span === 24
            ? fmt(Math.max(start, Math.floor(sample.at / 3600) * 3600))
            : new Date(sample.at * 1000).toLocaleDateString('en-GB', { day: '2-digit', month: 'short' })
        if (groups.has(label)) groups.get(label).gh = sample
      }
      const n = (kind, ua) => total(combined, kind, ua)
      const hours = Array.from(groups, ([label, { counts, gh }]) => [
        label,
        ...[
          pages,
          'quickstart',
          downloads,
          'new',
          'opened',
          'active',
          'external',
          'assistant',
          'read',
          'write',
          'share',
          'fileRead',
        ].map((k) => total(counts, k)),
        gh ? Number(gh.stars) : '–',
        gh ? Number(gh.forks) : '–',
      ]).reverse()
      const state = Date.now() / 1000 - end > 60 ? 'Update delayed' : 'Live'
      const select = `<select id="usage-period" aria-label="Period">${[
        [24, '24 hours'],
        [168, '7 days'],
        [720, '30 days'],
      ]
        .map(([v, l]) => `<option value="${v}" ${v === span ? 'selected' : ''}>${l}</option>`)
        .join('')}</select>`
      box.innerHTML =
        panel(
          'Activity',
          `<p>${fmt(start)} – ${fmt(end)} · Local time · ${state}</p>
      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(144px,1fr));gap:16px;margin-block:22px">${[
        ['Page requests', n(pages)],
        ['Downloads', n(downloads)],
        ['Workspaces', n('new')],
        ['With operations', n('active')],
        ['Via shared link', n('external')],
        ['With AI label', n('assistant')],
        ...(last
          ? [
              ['GitHub stars', delta('stars')],
              ['Forks', delta('forks')],
            ]
          : []),
      ]
        .map(([l, v]) => `<div><div class="sub">${l}</div><strong style="font-size:25px">${v}</strong></div>`)
        .join('')}</div>
      <p class="sub">Page totals include Quickstart and crawlers. Downloads count full file responses. Repeat requests can count again. No visitor IDs. ${last ? 'GitHub changes are measured from ' + fmt(first.at) + ' to ' + fmt(last.at) + '.' : ''}</p>`,
          select + '<button class="btn" id="usage-refresh">Refresh</button>',
        ) +
        panel(
          span === 24 ? 'Hourly totals' : 'Daily totals',
          table(
            [
              'From',
              'Pages',
              'Quickstart',
              'Downloads',
              'Created',
              'Opened',
              'Used',
              'Via link',
              'AI',
              'Reads',
              'Writes',
              'Shares',
              'File reads',
              'Stars',
              'Forks',
            ],
            hours,
          ) +
            '<p class="sub">Opened counts workspaces with a successful entry fetch. Used counts workspaces with a successful batch operation, including the form. Via link counts workspaces with a successful operation outside the form. AI counts workspaces where a client named an AI service. Each flag counts once per workspace and can first occur in a later hour. The groups overlap.</p>',
        ) +
        panel(
          'What people requested',
          table(
            ['Pages and documents', 'Requests', 'Files', 'Downloads'],
            [
              ['Homepage', n('home'), 'Python wheel', n('wheel')],
              ['Quickstart', n('quickstart'), 'Server source', n('source')],
              ['Guides', n('guide'), 'Workspace ZIP', n('workspaceZip')],
              ['Other pages', n('page'), 'Spec PDF', n('pdf')],
              ['Other Markdown & llms.txt', n('markdown'), 'Test ZIP', n('fixtures')],
              ['PCP public entry / probe', n('node'), '', ''],
            ],
          ),
        ) +
        panel(
          'Client categories',
          table(
            ['Declared client', 'Pages', 'Downloads', 'Entry fetches', 'Reads', 'Writes', 'File reads'],
            Object.entries({
              chatgpt: 'ChatGPT',
              claude: 'Claude',
              gemini: 'Gemini',
              grok: 'Grok',
              perplexity: 'Perplexity',
              browser: 'Browser',
              panel: 'Same-site form / fetch',
              crawler: 'Bot or crawler',
              other: 'Other / unknown',
            }).map(([k, l]) => [
              l,
              ...[pages, downloads, 'entry', 'read', 'write', 'fileRead'].map((e) => n(e, k)),
            ]),
          ) +
            '<p class="sub">Client labels are hints. Agents using a browser may appear as browsers. Reads and writes count successful workspace operations, excluding dry runs and write replays. No identifiers, content or full links are retained.</p>',
        )
      box.querySelector('#usage-refresh').onclick = draw
      box.querySelector('#usage-period').onchange = (e) => {
        span = Number(e.target.value)
        draw()
      }
    } catch (error) {
      if (current === seq) box.textContent = error.message
    }
  }
  await draw()
  const timer = setInterval(() => {
    if (!box.isConnected) clearInterval(timer)
    else if (!document.hidden) draw()
  }, 60000)
}
