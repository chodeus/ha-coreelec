"""The SSH client, against a real SSH server."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import suppress
import logging
from typing import Any

import pytest

from custom_components.coreelec import client as client_module
from custom_components.coreelec.client import (
    CoreElecAuthError,
    CoreElecClient,
    CoreElecError,
    CoreElecHostKeyError,
)
from custom_components.coreelec.const import CONF_HOST_KEY
from homeassistant.const import CONF_PASSWORD

from .fake_box import OUTPUT, FakeBox


@pytest.fixture
async def client(saved: dict[str, Any]) -> AsyncIterator[CoreElecClient]:
    client = CoreElecClient(saved)
    yield client
    await client.async_close()


async def test_connection_is_kept_open(box: FakeBox, client: CoreElecClient) -> None:
    box.passwords_seen.clear()

    outputs = [await client.async_run(command) for command in ("first", "second")]

    assert outputs == [OUTPUT, OUTPUT]
    assert box.commands == ["first", "second"]
    assert box.passwords_seen == [box.password]


async def test_commands_at_the_same_time_share_the_connection(
    box: FakeBox, client: CoreElecClient
) -> None:
    outputs = await asyncio.gather(
        client.async_run("first"), client.async_run("second")
    )

    assert outputs == [OUTPUT, OUTPUT]
    assert box.commands == ["first", "second"]
    assert box.passwords_seen == [box.password]


async def test_wrong_password(box: FakeBox, saved: dict[str, Any]) -> None:
    client = CoreElecClient({**saved, CONF_PASSWORD: "wrong"})

    with pytest.raises(CoreElecAuthError):
        await client.async_run("read")

    assert box.commands == []
    await box.wait_until_all_left()


def test_host_key_is_the_ed25519_one(saved: dict[str, Any]) -> None:
    assert saved[CONF_HOST_KEY].startswith("ssh-ed25519 ")


async def test_password_is_not_sent_to_another_host_key(
    box: FakeBox, client: CoreElecClient
) -> None:
    box.reinstall()
    await box.restart()

    with pytest.raises(CoreElecHostKeyError):
        await client.async_run("read")

    assert box.passwords_seen == []


async def test_half_an_answer_is_an_error(box: FakeBox, client: CoreElecClient) -> None:
    box.loses_connection = True
    with pytest.raises(CoreElecError):
        await client.async_run("read")

    box.loses_connection = False
    output = await client.async_run("read")
    assert output == OUTPUT


async def test_failed_command_is_an_error(box: FakeBox, client: CoreElecClient) -> None:
    box.status = 1

    with pytest.raises(CoreElecError, match="status 1"):
        await client.async_run("read")


async def test_stuck_connection_is_replaced(
    box: FakeBox, client: CoreElecClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    await client.async_run("read")
    box.stop_answering_open_connections()
    with monkeypatch.context() as stuck:
        stuck.setattr(client_module, "TIMEOUT", 0.5)
        with pytest.raises(CoreElecError, match=r"No answer within 0\.5 seconds"):
            await client.async_run("read")

    output = await client.async_run("read")
    assert output == OUTPUT


async def test_password_is_never_logged(
    box: FakeBox, saved: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    for password in ("Kx7-typed-wrong", box.password):
        client = CoreElecClient({**saved, CONF_PASSWORD: password})
        with suppress(CoreElecAuthError):
            await client.async_run("read")
        await client.async_close()

    assert box.passwords_seen == ["Kx7-typed-wrong", box.password]
    assert "Beginning auth for user root" in caplog.text
    assert "Kx7-typed-wrong" not in caplog.text
    assert box.password not in caplog.text


async def test_box_off_and_on_again(box: FakeBox, client: CoreElecClient) -> None:
    await client.async_run("read")
    await box.stop()
    for _ in ("the open connection", "a new connection"):
        with pytest.raises(CoreElecError):
            await client.async_run("read")

    await box.start()
    output = await client.async_run("read")
    assert output == OUTPUT


async def test_restart_between_two_commands_is_not_an_error(
    box: FakeBox, client: CoreElecClient
) -> None:
    await client.async_run("read")
    await box.restart()

    output = await client.async_run("read")
    assert output == OUTPUT


async def test_close_waits_for_a_running_command(
    box: FakeBox, client: CoreElecClient
) -> None:
    running = asyncio.create_task(client.async_run("read"))
    await asyncio.sleep(0)

    await client.async_close()

    output = await running
    assert output == OUTPUT
    await box.wait_until_all_left()
