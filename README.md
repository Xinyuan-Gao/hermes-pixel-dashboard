<p align="center">
  <img src="assets/preview.svg" alt="Hermes Pixel Dashboard preview" width="100%">
</p>

<h1 align="center">Hermes Pixel Dashboard</h1>

<p align="center">
  A pixel-art command room for watching
  <a href="https://github.com/nous-research/hermes-agent">Hermes</a>
  multi-agent sessions unfold in real time.
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.9%2B-3776AB?style=for-the-badge&logo=python&logoColor=white">
  <img alt="aiohttp" src="https://img.shields.io/badge/aiohttp-WebSocket-2C5BB4?style=for-the-badge">
  <img alt="Canvas" src="https://img.shields.io/badge/Canvas-Pixel%20Art-F9C74F?style=for-the-badge">
  <img alt="License" src="https://img.shields.io/badge/License-MIT-06D6A0?style=for-the-badge">
</p>

---

## What It Does

Hermes Pixel Dashboard turns the usually invisible life of a multi-agent session into a tiny animated game scene.

- The root session appears as the boss agent at the top desk.
- Child sessions appear as worker agents below.
- Active agents animate while work is happening.
- Finished workers walk back up to the boss to report.
- Token usage floats above each character.
- Hovering an agent reveals session details.

No frontend framework, no build step, no heavy dashboard stack. Just a Python server, a WebSocket, and a single canvas page.

## Quick Start

Use the Hermes virtual environment if you already have Hermes installed:

```bash
~/.hermes/hermes-agent/venv/bin/python3 server.py
```

Or install the dependency yourself:

```bash
pip install -r requirements.txt
python3 server.py
```

Then open:

```text
http://127.0.0.1:8787
```

Start Hermes in another terminal and watch sessions appear live.

## Requirements

- Python 3.9+
- Hermes installed at `~/.hermes/`
- A readable Hermes `state.db`
- `aiohttp`

## Custom Hermes Home

If your Hermes data lives somewhere else:

```bash
HERMES_HOME=/path/to/hermes python3 server.py
```

## How It Works

```text
~/.hermes/state.db
        |
        | polled every 0.8s
        v
   server.py  ---- WebSocket ---->  index.html
   aiohttp                         canvas renderer
```

`server.py` reads Hermes session data from SQLite, tracks changes, and streams updates to the browser. `index.html` renders the pixel-art scene directly with Canvas and `requestAnimationFrame`.

## Agent Flow

```text
new session
    |
    v
working
    |
    | session ends
    v
walking to boss
    |
    v
done
```

## Project Structure

```text
hermes-pixel-dashboard/
├── assets/
│   └── preview.svg
├── index.html
├── server.py
├── requirements.txt
└── README.md
```

## License

MIT
