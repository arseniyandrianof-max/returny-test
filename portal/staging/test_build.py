from html.parser import HTMLParser
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from urllib.parse import urljoin, urlsplit

from .build import export, FILENAME, ROOT, VERSION


URL = f"https://github.com/example/returny-test/releases/download/v{VERSION}/{FILENAME}"
MAC_RELEASE = "https://github.com/example/returny-test/releases/download/v1.1.3/"
APPLE_SUPPORT = "https://support.apple.com/ru-ru/102445"
USB_HELP_LINKS = {
    "https://support.apple.com/ru-ru/109054",
    "https://support.apple.com/ru-ru/108643",
    "https://apps.microsoft.com/detail/9np83lwlpz9k",
}
DOWNLOADS = {
    "windows": URL,
    "mac-arm": MAC_RELEASE + "returny-1.1.3-Apple-Silicon.dmg",
    "mac-intel": MAC_RELEASE + "returny-1.1.3-Intel.dmg",
}


class Page(HTMLParser):
    def __init__(self, path):
        super().__init__(convert_charrefs=True)
        self.refs = []
        self.attrs = []
        self.tags = []
        self.feed(path.read_text(encoding="utf-8"))

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        self.tags.append(tag)
        self.attrs.append(attrs)
        for attr in ("href", "src", "action"):
            if attr in attrs:
                self.refs.append(attrs[attr])


class ExportTest(unittest.TestCase):
    def test_all_routes_resolve_at_root_and_project_prefix(self):
        with TemporaryDirectory() as temp:
            target = Path(temp)
            export(target, URL)
            for base in ("https://example.net/", "https://pages.example.net/team/"):
                for page in target.glob("*.html"):
                    contents = Page(page)
                    self.assertNotIn("form", contents.tags)
                    self.assertNotIn("iframe", contents.tags)
                    for ref in contents.refs:
                        resolved = urljoin(base + page.name, ref)
                        if resolved in DOWNLOADS.values() or resolved == APPLE_SUPPORT:
                            self.assertEqual(page.name, "download.html")
                            continue
                        if resolved in USB_HELP_LINKS:
                            self.assertEqual(page.name, "help.html")
                            continue
                        self.assertTrue(resolved.startswith(base), resolved)
                        local = urlsplit(resolved).path.removeprefix(urlsplit(base).path)
                        self.assertTrue((target / local).is_file(), ref)
                        fragment = urlsplit(resolved).fragment
                        if fragment:
                            self.assertIn(fragment, [a.get("id") for a in Page(target / local).attrs], ref)
            for start, end in (("index", "mini"), ("index", "download"), ("mini", "checkout"), ("checkout", "download")):
                self.assertIn(end + ".html", Page(target / (start + ".html")).refs)
            buttons = {attrs["id"]: attrs.get("href") for attrs in Page(target / "download.html").attrs
                       if attrs.get("id") in DOWNLOADS}
            self.assertEqual(buttons, DOWNLOADS)
            self.assertIn(APPLE_SUPPORT, Page(target / "download.html").refs)
            self.assertFalse(any(x.suffix in (".py", ".sqlite3", ".zip", ".dmg") for x in target.rglob("*")))
            self.assertFalse((target / "admin.html").exists())

    def test_platform_instructions_available_from_landing_mini_and_download(self):
        with TemporaryDirectory() as temp:
            target = Path(temp)
            export(target, URL)
            for page in ("index", "mini", "download"):
                refs = Page(target / f"{page}.html").refs
                self.assertTrue(any(ref.startswith("help.html") for ref in refs), page)
            download = Page(target / "download.html").refs
            self.assertIn("help.html#windows", download)
            self.assertIn("help.html#macos", download)
            help_page = Page(target / "help.html")
            self.assertTrue(USB_HELP_LINKS.issubset(help_page.refs))
            self.assertNotIn("script", help_page.tags)

    def test_real_catalog_aliases_ids_and_sha(self):
        with TemporaryDirectory() as temp:
            target = Path(temp)
            export(target, URL)
            rows = [item["data-search"] for item in Page(target / "mini.html").attrs if "data-search" in item]
            examples = json.loads((ROOT / "portal/static/catalog-examples.json").read_text(encoding="utf-8"))
            groups = examples["groups"]
            public = (target / "mini.html").read_text(encoding="utf-8")
            self.assertIn(examples["checked_on"], public)
            self.assertNotIn("564177498", public)
            known = json.loads((ROOT / "store-helper/catalog.json").read_text(encoding="utf-8"))
            known_releases = {r["id"]: r for g in known for r in g["releases"]}
            self.assertEqual(len(rows), len(groups))
            for row, group in zip(rows, groups):
                for release in group["releases"]:
                    self.assertEqual(release, known_releases[release["id"]])
                    self.assertIn(release["id"], row)
                    self.assertIn(release["aliases"].lower().replace("ё", "е"), row)
            download = (target / "download.html").read_text(encoding="utf-8")
            for url in DOWNLOADS.values():
                tag, filename = url.rsplit("/", 2)[1:]
                manifest = (ROOT / "packaging/releases" / f"{tag}.sha256").read_text(encoding="utf-8")
                digest, = [line.split()[0] for line in manifest.splitlines() if line.split()[1] == filename]
                self.assertIn(digest, download)

    def test_rejects_other_destinations_and_preserves_existing_directory(self):
        with TemporaryDirectory() as temp:
            target = Path(temp)
            for bad in (URL.replace("https:", "http:"), URL.replace("github.com", "other.net"),
                        URL.replace("github.com", "name@example.com"), URL + "?token=secret",
                        URL.replace(FILENAME, "different.zip")):
                with self.subTest(url=bad), self.assertRaises(ValueError):
                    export(target, bad)
                self.assertFalse(list(target.iterdir()))
            original = target / "my-file"
            original.write_text("keep", encoding="utf-8")
            with self.assertRaises(ValueError):
                export(target, URL)
            self.assertEqual(original.read_text(encoding="utf-8"), "keep")
