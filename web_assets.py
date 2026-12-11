from pathlib import Path


WEB = Path(__file__).with_name("web")
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/account.js": ("account.js", "text/javascript; charset=utf-8"),
    "/desktop.js": ("desktop.js", "text/javascript; charset=utf-8"),
    "/remote-audio.js": ("remote-audio.js", "text/javascript; charset=utf-8"),
}


def load_assets():
    return {url: ((WEB / name).read_bytes(), mimetype) for url, (name, mimetype) in ASSETS.items()}
