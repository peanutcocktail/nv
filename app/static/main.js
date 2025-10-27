const $ = (s, r=document)=> r.querySelector(s)
const $$ = (s, r=document)=> Array.from(r.querySelectorAll(s))

const state = {
  notes: [],        // raw results from API
  items: [],        // view items (may include create-candidate at index 0)
  selected: null,   // full note (when opened)
  selectedId: null,
  query: '',
  tag: null,
  dirty: false,
  saveTimer: null,
  preview: false,
  selectionIndex: 0,
}

const els = {
  search: $('#search'),
  list: $('#list'),
  editor: $('#editor'),
  status: $('#status'),
  layoutToggle: $('#layoutToggle'),
}

function fmtTitle(content){
  const first = (content || '').split(/\n/)[0] || ''
  return first.trim()
}

function setStatus(s){
  els.status.textContent = s
}

async function fetchJSON(url, opts){
  const r = await fetch(url, opts)
  if(!r.ok) throw new Error(await r.text())
  const ct = r.headers.get('content-type') || ''
  return ct.includes('application/json') ? r.json() : r.text()
}

// No tags in classic NV

function renderList(){
  els.list.innerHTML = ''
  state.items.forEach((item, idx)=>{
    const li = document.createElement('li')
    const isActive = idx === state.selectionIndex
    li.className = 'note' + (isActive ? ' active':'') + (item._create ? ' create':'')
    li.onclick = ()=> activateSelection(idx)
    const t = document.createElement('div')
    t.className = 'title'
    t.textContent = item._create ? `Create "${item.title}"` : (item.title || '(untitled)')
    const s = document.createElement('div')
    s.className = 'snippet'
    s.textContent = item._create ? 'Press Enter to create a new note' : (item.snippet || '')
    li.appendChild(t)
    li.appendChild(s)
    els.list.appendChild(li)
  })
}

function hasExactTitleMatch(){
  if(!state.query) return false
  const q = state.query.trim().toLowerCase()
  return state.notes.some(n => (n.title||'').trim().toLowerCase() === q)
}

function buildItems(){
  const items = [...state.notes]
  if(state.query && !hasExactTitleMatch()){
    // inject create candidate at top
    items.unshift({ _create: true, id: null, title: state.query, snippet: '' })
  }
  state.items = items
  // set selectionIndex sensibly
  if(state.selectedId){
    const idx = state.items.findIndex(x => !x._create && x.id === state.selectedId)
    state.selectionIndex = idx >= 0 ? idx : 0
  } else {
    if(state.selectionIndex >= state.items.length) state.selectionIndex = Math.max(0, state.items.length-1)
  }
}

async function refreshList(){
  const params = new URLSearchParams()
  if(state.query) params.set('q', state.query)
  // no tag param in classic NV
  const data = await fetchJSON('/api/notes' + (params.toString()?`?${params}`:''))
  state.notes = data.notes
  buildItems()
  renderList()
}

async function openNote(id, focusEditor=true){
  state.selected = await fetchJSON(`/api/notes/${id}`)
  state.selectedId = id
  els.editor.value = state.selected.content || ''
  setStatus('Saved')
  state.dirty = false
  buildItems(); renderList()
  if(focusEditor) els.editor.focus()
  fetchJSON(`/api/notes/${id}/view`, {method:'POST'})
}

function debounceSave(){
  clearTimeout(state.saveTimer)
  state.saveTimer = setTimeout(save, 300)
}

async function save(){
  if(!state.selected) return
  const content = els.editor.value
  try{
    await fetchJSON(`/api/notes/${state.selected.id}`, {
      method:'PUT',
      headers:{'Content-Type':'application/json'},
      body: JSON.stringify({content})
    })
    state.selected.content = content
    state.selected.title = fmtTitle(content)
    state.dirty = false
    setStatus('Saved')
    refreshList()
  }catch(e){
    console.error(e)
    setStatus('Error')
  }
}

async function createNoteFromQuery(query){
  const content = `${query}\n`
  const r = await fetchJSON('/api/notes', {
    method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({title:query, content})
  })
  await refreshList()
  await openNote(r.id, true)
  }

// No preview in classic NV

function topTitleMatchesQuery(){
  if(!state.notes.length || !state.query) return false
  return (state.notes[0].title || '').toLowerCase() === state.query.toLowerCase()
}

function moveSelection(delta){
  if(!state.items.length) return
  state.selectionIndex = Math.max(0, Math.min(state.items.length - 1, state.selectionIndex + delta))
  renderList()
  const item = state.items[state.selectionIndex]
  if(item){
    if(item._create){
      state.selected = null
      state.selectedId = null
      els.editor.value = ''
      setStatus('')
    } else if (item.id) {
      // Show note content while search keeps focus (modeless)
      openNote(item.id, false)
    }
  }
}

async function activateSelection(idx=state.selectionIndex){
  if(!state.items.length) return
  const item = state.items[idx]
  if(item._create){
    await createNoteFromQuery(item.title)
  } else if (item.id){
    await openNote(item.id, true)
  }
}

async function onSearchKey(e){
  const key = e.key
  if(key === 'Enter' || key === 'Tab'){
    e.preventDefault()
    return activateSelection()
  }
  if(key === 'ArrowDown'){
    e.preventDefault(); return moveSelection(1)
  }
  if(key === 'ArrowUp'){
    e.preventDefault(); return moveSelection(-1)
  }
  if(key === 'Escape'){
    e.preventDefault(); state.query=''; els.search.value=''; return refreshList()
  }
  if((e.ctrlKey||e.metaKey) && key.toLowerCase()==='n'){
    e.preventDefault();
    const title = state.query?.trim() || `Untitled ${new Date().toLocaleString()}`
    return createNoteFromQuery(title)
  }
  if(key === 'Delete' || ( (e.ctrlKey||e.metaKey) && key.toLowerCase()==='backspace')){
    e.preventDefault();
    const item = state.items[state.selectionIndex]
    if(item && !item._create && item.id){
      if(confirm('Delete note?')){
        await fetchJSON(`/api/notes/${item.id}`, {method:'DELETE'})
        state.selectedId = (state.selectedId === item.id) ? null : state.selectedId
        await refreshList()
      }
    }
  }
}

function bind(){
  els.search.addEventListener('input', async (e)=>{
    state.query = e.target.value
    state.selectionIndex = 0
    await refreshList()
  })
  els.search.addEventListener('keydown', onSearchKey)

  els.editor.addEventListener('input', ()=>{
    state.dirty = true
    setStatus('Saving…')
    debounceSave()
  })

  // Layout toggle
  if (els.layoutToggle) {
    els.layoutToggle.addEventListener('click', toggleLayout)
  }

  // shortcuts
  document.addEventListener('keydown', (e)=>{
    if((e.ctrlKey||e.metaKey) && e.key.toLowerCase()==='l'){
      e.preventDefault(); els.search.focus(); els.search.select();
    }
    if(e.altKey && e.key.toLowerCase()==='l'){
      e.preventDefault(); toggleLayout()
    }
  })
}

async function init(){
  bind()
  await refreshList()
  // Focus search on start
  els.search.focus()
  // restore layout
  const savedLayout = localStorage.getItem('nv_layout') || 'vertical'
  document.querySelector('.app').classList.toggle('horizontal', savedLayout === 'horizontal')
}

init()

function toggleLayout(){
  const appEl = document.querySelector('.app')
  const isHorizontal = appEl.classList.toggle('horizontal')
  localStorage.setItem('nv_layout', isHorizontal ? 'horizontal' : 'vertical')
}
