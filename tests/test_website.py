"""The headers that keep other people's scripts and frames away from the website."""
import json
import re
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from gateway.website import HEADERS, Website

ROOT = Path(__file__).parent.parent


def test_every_page_and_file_has_them(tmp_path):
    (tmp_path / "index.html").write_text("<p>home")
    (tmp_path / "a.js").write_text("1")
    app = FastAPI()
    app.mount("/", Website(directory=tmp_path, html=True))
    client = TestClient(app)
    for path in ("/", "/console/keys", "/a.js"):
        answer = client.get(path)
        assert answer.status_code == 200 and HEADERS.items() <= dict(answer.headers).items()
    assert client.get("/api/nothing").status_code == 404


def test_vercel_sends_the_same():
    rule, = json.loads((ROOT / "vercel.json").read_text())["headers"]
    assert rule["source"] == "/(.*)" and {h["key"]: h["value"] for h in rule["headers"]} == HEADERS


def test_the_page_has_no_script_of_its_own():
    """The policy would block it."""
    scripts = re.findall(r"<script([^>]*)>(.*?)</script>", (ROOT / "web/index.html").read_text(), re.S)
    assert scripts and all("src=" in tag and not body.strip() for tag, body in scripts)
