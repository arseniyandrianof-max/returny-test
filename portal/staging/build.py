"""Export the zero-ruble usability stand into a new or empty directory."""
import argparse
from html import escape
import json
from pathlib import Path
import re
import shutil
from string import Template
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SOURCE_ASSETS = ROOT / "portal/static/assets"
VERSION = "1.1.2"
FILENAME = f"returny-{VERSION}-Windows-x64.zip"
MAC_VERSION = "1.1.3"
ICONS = ("sber", "alfa", "tbank")
ASSETS = ("style.css", "returny.png", "usb-studio.jpg", *(f"group-{key}.png" for key in ICONS))


def validate_download_url(raw):
    parts = urlsplit(raw)
    release_path = r"/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/releases/download/v" + re.escape(VERSION) + "/" + re.escape(FILENAME)
    if (parts.scheme != "https" or parts.hostname != "github.com" or parts.username is not None
            or parts.password is not None or parts.port not in (None, 443) or parts.query
            or parts.fragment or any(char.isspace() or ord(char) < 32 for char in raw)
            or not re.fullmatch(release_path, parts.path)):
        raise ValueError(f"Provide the HTTPS GitHub Releases URL for {FILENAME} (tag v{VERSION}).")
    return raw


def rows_for(groups):
    rows = []
    for group in groups:
        title = escape(group["title"])
        key = group["key"]
        releases = group["releases"]
        names = [group["title"], group["aliases"]]
        items = []
        for release in releases:
            names.extend([release["title"], release["aliases"], release["id"]])
            items.append(f'<li><span>{escape(release["title"])}</span><code>{escape(release["id"])}</code></li>')
        search = escape(" ".join(names).lower().replace("ё", "е"), quote=True)
        if key in ICONS:
            icon = f'<img class="tile" src="assets/group-{key}.png" alt="" width="41" height="41">'
        else:
            icon = f'<span class="tile fallback" aria-hidden="true">{escape(group["title"][:2].upper())}</span>'
        rows.append(f'<details class="app-row" data-search="{search}"><summary>{icon}'
                    f'<span class="app-name"><strong>{title}</strong><small>Выпуски: {len(releases)}</small>'
                    f'</span></summary><ul class="releases">{"".join(items)}</ul></details>')
    return "\n".join(rows)


def release_digest(version, filename):
    manifest = (ROOT / f"packaging/releases/v{version}.sha256").read_text(encoding="utf-8")
    digest, = re.findall(r"^([0-9a-f]{64})  " + re.escape(filename) + "$", manifest, re.M)
    return digest


def export(output, windows_url):
    windows_url = validate_download_url(windows_url)
    examples = json.loads((SOURCE_ASSETS.parent / "catalog-examples.json").read_text(encoding="utf-8"))
    chrome = Template((HERE / "page.html").read_text(encoding="utf-8"))
    values = {
        "rows": rows_for(examples["groups"]),
        "checked_on": escape(examples["checked_on"]),
        "version": VERSION,
        "digest": release_digest(VERSION, FILENAME),
        "windows_url": escape(windows_url, quote=True),
        "mac_version": MAC_VERSION,
    }
    downloads_base = windows_url.rsplit("/", 2)[0]
    for key, architecture in (("mac_arm", "Apple-Silicon"), ("mac_intel", "Intel")):
        filename = f"returny-{MAC_VERSION}-{architecture}.dmg"
        values[f"{key}_url"] = escape(f"{downloads_base}/v{MAC_VERSION}/{filename}", quote=True)
        values[f"{key}_digest"] = release_digest(MAC_VERSION, filename)
    pages = {}
    for name, title, body_class in (
        ("index", "Вернуть приложения на iPhone", "landing"),
        ("mini", "Примеры удалённых выпусков", "utility mini"),
        ("checkout", "Тестовая оплата", "utility"),
        ("download", "Скачать returny для Windows и Mac", "utility"),
    ):
        content = Template((HERE / f"{name}.html").read_text(encoding="utf-8")).substitute(values)
        pages[f"{name}.html"] = chrome.substitute(title=title, body_class=body_class, content=content)

    output = Path(output)
    if output.is_symlink() or (output.exists() and (not output.is_dir() or any(output.iterdir()))):
        raise ValueError("Output must be a new or empty directory.")
    assets = output / "assets"
    assets.mkdir(parents=True)
    for name in ASSETS:
        shutil.copyfile(SOURCE_ASSETS / name, assets / name)
    for name in ("stage.js", "stage.css"):
        shutil.copyfile(HERE / name, assets / name)
    for name, html in pages.items():
        (output / name).write_text(html, encoding="utf-8")
    shutil.copyfile(SOURCE_ASSETS.parent / "help.html", output / "help.html")
    (output / "robots.txt").write_text("User-agent: *\nDisallow: /\n", encoding="utf-8")
    (output / ".nojekyll").touch()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output", required=True, type=Path)
    cli.add_argument("--windows-url", required=True)
    args = cli.parse_args()
    try:
        export(args.output, args.windows_url)
    except ValueError as error:
        cli.error(str(error))
