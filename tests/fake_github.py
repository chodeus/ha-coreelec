"""A web server on this machine that answers like GitHub."""

import asyncio
from http import HTTPStatus
import json
from pathlib import Path
from typing import Any

from aiohttp import web

# What GitHub answered for CoreELEC, without the fields that nobody reads.
COREELEC = json.loads(
    (Path(__file__).parent / "fixtures" / "coreelec_releases.json").read_text()
)


def release(
    version: str,
    published_at: str,
    *,
    kind: str = "Amlogic-no.aarch64",
    prerelease: bool = False,
) -> dict[str, Any]:
    """Return a release that has the files for one type of box."""
    names = (f"{version}-Generic.img.gz", f"{version}-Generic.img.gz.sha256")
    return COREELEC[0] | {
        "html_url": f"https://github.com/example/CoreELEC/releases/tag/v{version}",
        "prerelease": prerelease,
        "published_at": published_at,
        "assets": [
            {"name": f"CoreELEC-{kind}-{name}"}
            for name in (*names, f"{version}.tar", f"{version}.tar.sha256")
        ],
        "body": f"What is new in {version}",
    }


def zip_release(
    tag: str, published_at: str, *files: str, prerelease: bool = False
) -> dict[str, Any]:
    """Return a release of an add-on that has these files."""
    return COREELEC[0] | {
        "tag_name": tag,
        "html_url": f"https://github.com/example/player/releases/tag/{tag}",
        "prerelease": prerelease,
        "published_at": published_at,
        "assets": [{"name": name} for name in (*files, "SHA256SUMS")],
        "body": f"What is new in {tag}",
    }


class FakeGitHub:
    """GitHub: put in it what it should have, or change what it answers."""

    def __init__(self) -> None:
        self.projects: dict[str, Any] = {}
        self.status = HTTPStatus.OK
        self.takes = 0.0
        self.asked: list[str] = []
        self.app = web.Application()
        self.app.router.add_get("/repos/{owner}/{name}/releases", self._releases)

    async def _releases(self, request: web.Request) -> web.Response:
        project = "{owner}/{name}".format(**request.match_info)
        self.asked.append(project)
        await asyncio.sleep(self.takes)
        if self.status != HTTPStatus.OK:
            return web.json_response({"message": "No"}, status=self.status)
        if project not in self.projects:
            return web.json_response({"message": "Not Found"}, status=404)
        count = min(int(request.query.get("per_page", 30)), 100)
        return web.json_response(self.projects[project][:count])
