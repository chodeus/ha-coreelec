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


def copy(project: str, *, is_changed: bool = True) -> dict[str, Any]:
    """Return a copy of a project, in which someone has or has not changed something."""
    return {
        "full_name": project,
        "created_at": "2026-11-01T08:00:00Z",
        "pushed_at": "2026-12-01T08:00:00Z" if is_changed else "2026-10-30T20:15:11Z",
    }


class FakeGitHub:
    """GitHub: put in it what it should have, or change what it answers."""

    def __init__(self) -> None:
        self.projects: dict[str, Any] = {}
        self.copies: dict[str, list[dict[str, Any]]] = {}
        self.status = HTTPStatus.OK
        # For one question only, see asked.
        self.statuses: dict[str, HTTPStatus] = {}
        self.takes = 0.0
        self.asked: list[str] = []
        self.app = web.Application()
        self.app.router.add_get("/repos/{owner}/{name}/releases", self._releases)
        self.app.router.add_get("/repos/{owner}/{name}/forks", self._forks)
        self.app.router.add_get("/search/repositories", self._search)

    async def _releases(self, request: web.Request) -> web.Response:
        project = "{owner}/{name}".format(**request.match_info)
        count = min(int(request.query.get("per_page", 30)), 100)
        releases = self.projects.get(project)
        return await self._answer(project, releases and releases[:count])

    async def _forks(self, request: web.Request) -> web.Response:
        project = "{owner}/{name}".format(**request.match_info)
        copies = self.copies.get(project, [] if project in self.projects else None)
        return await self._answer(f"copies of {project}", copies)

    async def _search(self, request: web.Request) -> web.Response:
        name = request.query["q"].removesuffix(" in:name")
        copies = {
            copy["full_name"] for copies in self.copies.values() for copy in copies
        }
        found = [
            {"full_name": project, "name": project.partition("/")[2]}
            for project in self.projects
            if name.lower() in project.lower() and project not in copies
        ]
        return await self._answer(f"name {name}", {"items": found})

    async def _answer(self, asked: str, answer: Any) -> web.Response:
        self.asked.append(asked)
        await asyncio.sleep(self.takes)
        status = self.statuses.get(asked, self.status)
        if answer is None and status == HTTPStatus.OK:
            status = HTTPStatus.NOT_FOUND
        if status != HTTPStatus.OK:
            return web.json_response({"message": "No"}, status=status)
        return web.json_response(answer)
