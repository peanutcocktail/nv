# NV (Notational Velocity Web)

NV is a keyboard-first, modeless note app that mirrors the original Notational Velocity’s UI and UX: a single search/create field at the top, a note list below it, and an editor pane at the bottom. It’s single-user and fully persistent.

Key behaviors:
- One search/create field: type to filter. When there’s no exact title match, a “Create” row appears and Enter creates a new note with the query as the title.
- First line is the title; the rest is the body (plain text; no Markdown preview).
- Autosave on edit; no explicit Save.
- Instant full-text search with ranking (title > body with light recency/frequency boosts).
- Layout toggle: switch between vertical (NV default) and horizontal via the header button or Alt+L. Layout choice is saved locally.

## Project Structure

```
project-root/
├── app/
│   ├── server.py             # FastAPI server (serves API + static web UI)
│   ├── requirements.txt      # Backend dependencies
│   ├── static/               # Web UI (no build step required)
│   │   ├── index.html
│   │   ├── main.css
│   │   └── main.js
│   └── data/
│       └── notes/            # Markdown note files (one per note)
├── install.js                # Install backend deps
├── start.js                  # Launch server (daemon)
├── update.js                 # Update deps
├── reset.js                  # Reset dependencies (keep user data)
├── pinokio.js                # Dynamic UI for Pinokio
└── pinokio.json              # Metadata
```

## How To Use

1. In Pinokio, open this project and run Install.
2. Run Start. When the URL appears, the Open WebUI tab will activate.
3. Use the search box to find or create notes.
   - Enter on a non-matching query creates a new note titled by your query.
   - First line is the title; body is plain text (no Markdown preview).

## API

Base URL: `http://localhost:<PORT>/api`

- GET `/notes`
  - Query: `q` (string), `limit` (int)
  - Returns: ranked list of `{ id, title, snippet, updatedAt, lastViewedAt, openCount }`

- POST `/notes`
  - Body: `{ title?: string, content?: string }`
  - Creates a note. If `content` is missing, server uses `title + "\n"`.

- GET `/notes/{id}`
  - Returns: `{ id, title, content, updatedAt, lastViewedAt, openCount }`

- PUT `/notes/{id}`
  - Body: `{ content: string }` (full replacement; server derives title from first line)

- PATCH `/notes/{id}`
  - Body: partial, e.g., `{ content: string }`

- DELETE `/notes/{id}`

- POST `/notes/{id}/view`
  - Increments open/view count and updates `lastViewedAt`.

// no Markdown preview or tags in classic NV

### Examples

JavaScript:
```js
// search
fetch('/api/notes?q=meeting').then(r=>r.json()).then(console.log)

// create
fetch('/api/notes', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({title:'Idea', content:'Idea\n#tag'})})

// update
fetch('/api/notes/ID', {method:'PUT', headers:{'Content-Type':'application/json'}, body: JSON.stringify({content:'New Title\nBody'})})
```

Python:
```python
import requests

r = requests.get('http://localhost:8000/api/notes', params={'q': 'todo'})
print(r.json())
```

curl:
```bash
curl 'http://localhost:8000/api/notes?q=design'
curl -X POST 'http://localhost:8000/api/notes' -H 'Content-Type: application/json' -d '{"title":"Note","content":"Note\nBody #tag"}'
```

## Implementation Notes

- Storage: one plain-text (Markdown-compatible) file per note in `app/data/notes/<id>.md`.
- Index: SQLite + FTS5 for instant search and ranking.
- Ranking: bm25 with boosts for exact/prefix title matches and recent/frequent notes.
- No Markdown preview or tag UI (classic NV).
- Layout toggling is purely client-side via a CSS class on `.app` and persisted in `localStorage` under `nv_layout`.

## Development

- Install dependencies: via Pinokio `install.js` (uses `uv pip`).
- Start server: via Pinokio `start.js` (URL capture + Open WebUI).
- Reset dependencies: `reset.js` removes the venv only (keeps your notes).
- Update: `update.js` re-runs dependency installation.

## License

MIT
