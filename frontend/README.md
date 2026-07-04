# frontend

Web app for searching the meetings database: pick a state, filter to a
municipality, browse its meetings, and read full transcripts. A tag filter is
in the UI already but stays disabled until the analysis stage populates tags.
A "Don't see yours? Add it to the database." form queues councils in the
`council_requests` table for the future automated meeting finder.

FastAPI serves both the JSON API and the static UI (vanilla HTML/JS/CSS, no
build step). All database access goes through the `council_db` package.

## Running (containerized)

The database stack must be up first — the frontend joins its docker network:

```sh
cd db && docker compose up -d
cd ../frontend && docker compose up -d --build
```

Then open http://localhost:8001. Override the port with `FRONTEND_PORT`, and
the db credentials with the same `POSTGRES_*` variables the db stack uses
(e.g. via a `frontend/.env` file).

The image is built from the repo root (`context: ..`) so it can install the
sibling `db/` package; rebuild with `docker compose up -d --build` after
changing either package.

## Running locally (dev)

```sh
pip install -e .\db -e .\frontend[dev]     # from the repo root, db first
uvicorn council_frontend.app:app --reload  # uses COUNCIL_DB_DSN or localhost:5432
```

## API

| route                     | returns                                                    |
|---------------------------|------------------------------------------------------------|
| `GET /api/stats`          | database totals and date range                             |
| `GET /api/states`         | states that have meetings, with council/meeting counts     |
| `GET /api/councils?state=IL&q=cham` | municipalities in a state, name-filtered        |
| `GET /api/meetings?state=IL&name=Champaign` | meeting metadata list, oldest first     |
| `GET /api/meetings/{id}`  | one meeting including full transcript                      |
| `POST /api/council-requests` | queue a council for the future meeting finder (body: `{name, state}`) |
| `GET /api/tags`           | `{available: false, tags: []}` until analysis exists       |

`GET /api/meetings` also accepts `tag=`, which returns `501` until tag
generation lands — the parameter reserves the API shape the UI already wires.

## Tests

Integration tests against the running db container (auto-skipped when it's
down); they clean up their fixture rows:

```sh
..\.venv\Scripts\python -m pytest    # from frontend/
```
