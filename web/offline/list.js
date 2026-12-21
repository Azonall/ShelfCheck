'use strict'
const saved = JSON.parse(localStorage.getItem('shelfcheck.offline') || 'null')
if (saved) {
  const [query,missing] = document.querySelectorAll('input')
  document.querySelector('#stamp').textContent = 'Read-only · saved ' + new Date(saved.at).toLocaleString()
  function show() {
    const main = document.querySelector('main')
    main.replaceChildren()
    for (const row of saved.rows) {
      if (missing.checked && row.owned) continue
      if (!(row.title + ' ' + row.isbn).toLowerCase().includes(query.value.trim().toLowerCase())) continue
      const item = document.createElement('article')
      item.textContent = row.title
      const status = document.createElement('small')
      status.textContent = [row.owned ? 'Owned' : 'Missing', row.status, row.isbn].filter(Boolean).join(' · ')
      item.append(status)
      main.append(item)
    }
    if (!main.childElementCount) main.textContent = 'No matching books.'
  }
  query.oninput = missing.onchange = show
  show()
}
