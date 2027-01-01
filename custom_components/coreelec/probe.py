"""The command that reads the box, and the reading made from its output."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
import re
from typing import Final

from homeassistant.helpers.device_registry import format_mac
from homeassistant.util import dt as dt_util

from .client import CoreElecError
from .releases import github_project

# Both make the same announcement on the network, so discovery finds both.
SYSTEMS: Final = ("coreelec", "libreelec")

# What the HDMI driver says, and the state of the sensor.
HDR_TYPES: Final = {
    "SDR": "sdr",
    "HDR10-GAMMA_ST2084": "hdr10",
    "HDR10Plus-VSIF": "hdr10_plus",
    "HDR10-GAMMA_HLG": "hlg",
    "HDR10-others": "other_hdr",
    "DolbyVision-Std": "dolby_vision",
    "DolbyVision-Lowlatency": "dolby_vision_low_latency",
}
COLOR_FORMATS: Final = {
    "0": "rgb",
    "1": "ycbcr_422",
    "2": "ycbcr_444",
    "3": "ycbcr_420",
}
# Bits per color. The driver of older chips counts from 0 and differently: not taken.
COLOR_DEPTHS: Final = {"4": 8, "5": 10, "6": 12, "7": 16}
# An eMMC counts its used life in steps of 10 %: 1 is up to 10 %, 11 is past the end.
WEAR_STEPS: Final = range(1, 12)

# Read-only and fixed: nothing a user types may ever be put into this text.
# Every line it prints starts with the name of its source and a colon.
COMMAND: Final = """\
grep -Hs "" /etc/os-release /proc/device-tree/model /proc/device-tree/coreelec-dt-id \
/proc/sys/kernel/random/boot_id /proc/uptime /proc/loadavg /proc/meminfo \
/sys/class/thermal/thermal_zone*/temp /sys/class/mpgpu/utilization \
/sys/class/display/mode /sys/class/amhdmitx/amhdmitx0/hdmi_hdr_status \
/sys/class/amhdmitx/amhdmitx0/cs /sys/class/amhdmitx/amhdmitx0/cd \
/sys/class/net/eth*/address /sys/class/net/wlan*/address \
/sys/class/net/eth*/speed \
/sys/class/net/eth*/statistics/[rt]x_bytes /sys/class/net/wlan*/statistics/[rt]x_bytes \
/sys/block/mmcblk[0-9]/device/life_time
grep -Hs "^cpu " /proc/stat
df -Pk /storage | sed "s/^/storage:/"
stat -c %Y /storage/.kodi/temp/kodi_crashlog_*.log 2>/dev/null | sed "s/^/crash:/"
stat -c %Y /etc/os-release | sed "s/^/built:/"
systemctl list-units --type=service --state=running,failed --plain --no-legend \
| sed "s/^/service:/"
"""


class NotCoreElecError(CoreElecError):
    """The device answered, but it runs neither CoreELEC nor LibreELEC."""


@dataclass(frozen=True, kw_only=True, slots=True)
class Build:
    """Where the system on a box comes from."""

    system: str
    # The type of box, such as "Amlogic-no.aarch64".
    kind: str
    project: str
    at: datetime


@dataclass(frozen=True, kw_only=True, slots=True)
class Reading:
    """One look at the box; None is a value the box did not give."""

    macs: tuple[str, ...]
    model: str
    version: str
    build: Build | None

    # Counters since the box started. Usage and rates come from two readings.
    boot_id: str
    uptime: float
    cpu_busy: int
    cpu_total: int
    received: int
    sent: int

    booted_at: datetime
    cpu_usage: float | None
    gpu_usage: int | None
    memory_usage: float | None
    swap_usage: float | None
    storage_usage: float | None
    load_1m: float
    load_5m: float
    load_15m: float
    network_in: int | None
    network_out: int | None
    cable_speed: int | None
    temperature: float | None
    picture_mode: str | None
    hdr_type: str | None
    color_format: str | None
    color_depth: int | None
    storage_wear: int | None
    last_crash: datetime | None
    running_services: int | None
    failed_services: int | None
    failed_service_names: tuple[str, ...]


def parse(output: str, previous: Reading | None = None) -> Reading:
    """Turn the output of COMMAND into a reading."""
    files: defaultdict[str, list[str]] = defaultdict(list)
    for line in output.splitlines():
        name, _, value = line.partition(":")
        files[name].append(value)

    system = {
        key: value.strip('"')
        for key, _, value in (line.partition("=") for line in files["/etc/os-release"])
    }
    if system.get("ID") not in SYSTEMS:
        raise NotCoreElecError("The device runs neither CoreELEC nor LibreELEC")

    boot_id = files["/proc/sys/kernel/random/boot_id"][0]
    uptime = float(files["/proc/uptime"][0].split()[0])
    ticks = [int(count) for count in files["/proc/stat"][0].split()[1:9]]
    cpu_total = sum(ticks)
    cpu_busy = cpu_total - ticks[3] - ticks[4]  # idle and iowait
    received = sum(map(int, _first_lines(files, "/rx_bytes")))
    sent = sum(map(int, _first_lines(files, "/tx_bytes")))

    cpu_usage = network_in = network_out = None
    if previous and previous.boot_id == boot_id and previous.uptime < uptime:
        seconds = uptime - previous.uptime
        cpu_usage = _percent(
            cpu_busy - previous.cpu_busy, cpu_total - previous.cpu_total
        )
        network_in = _rate(received - previous.received, seconds)
        network_out = _rate(sent - previous.sent, seconds)

    memory = {
        name: int(size) for name, size, *_ in map(str.split, files["/proc/meminfo"])
    }
    load_1m, load_5m, load_15m = map(float, files["/proc/loadavg"][0].split()[:3])
    temperatures = [int(value) / 1000 for value in _first_lines(files, "/temp")]
    gpu = _first_lines(files, "/mpgpu/utilization")
    hdr_type = "".join(files["/sys/class/amhdmitx/amhdmitx0/hdmi_hdr_status"])
    picture_mode = _picture_mode("".join(files["/sys/class/display/mode"]))
    # Whatever the driver says: no colors go to no TV, or to one on the AV jack.
    colors = files if picture_mode and "cvbs" not in picture_mode else {}
    crashes = [int(seconds) for seconds in files["crash"]]
    units = [line.split() for line in files["service"]]
    services = [unit[3] for unit in units]

    return Reading(
        macs=tuple(map(format_mac, _first_lines(files, "/address"))),
        model=_model(files) or system["NAME"],
        version=system["VERSION"],
        build=_build(system, files["built"]),
        boot_id=boot_id,
        uptime=uptime,
        cpu_busy=cpu_busy,
        cpu_total=cpu_total,
        received=received,
        sent=sent,
        booted_at=dt_util.utcnow() - timedelta(seconds=uptime),
        cpu_usage=cpu_usage,
        gpu_usage=int(gpu[0]) if gpu else None,
        memory_usage=_percent(
            memory["MemTotal:"] - memory["MemAvailable:"], memory["MemTotal:"]
        ),
        swap_usage=_percent(
            memory["SwapTotal:"] - memory["SwapFree:"], memory["SwapTotal:"]
        ),
        storage_usage=_storage_usage(files["storage"]),
        load_1m=load_1m,
        load_5m=load_5m,
        load_15m=load_15m,
        network_in=network_in,
        network_out=network_out,
        cable_speed=_cable_speed(_first_lines(files, "/speed")),
        temperature=round(max(temperatures), 1) if temperatures else None,
        picture_mode=picture_mode,
        hdr_type=HDR_TYPES.get(hdr_type),
        color_format=COLOR_FORMATS.get("".join(_first_lines(colors, "/cs"))),
        color_depth=COLOR_DEPTHS.get("".join(_first_lines(colors, "/cd"))),
        storage_wear=_storage_wear(_first_lines(files, "/life_time")),
        last_crash=dt_util.utc_from_timestamp(max(crashes)) if crashes else None,
        # No services at all means systemctl failed: sshd itself is one.
        running_services=services.count("running") if services else None,
        failed_services=services.count("failed") if services else None,
        failed_service_names=tuple(unit[0] for unit in units if unit[3] == "failed"),
    )


def _build(system: dict[str, str], built: list[str]) -> Build | None:
    """Return where the system comes from; None without a page on GitHub."""
    project = github_project(system.get("BUG_REPORT_URL", ""))
    # DISTRO_ARCH since version 22, COREELEC_ARCH or LIBREELEC_ARCH before.
    kind = next((system[key] for key in system if key.endswith("_ARCH")), None)
    if not (project and kind and built):
        return None
    return Build(
        system=system["NAME"],
        kind=kind,
        project=project,
        at=dt_util.utc_from_timestamp(int(built[0])),
    )


def _first_lines(files: dict[str, list[str]], suffix: str) -> list[str]:
    """Return the first line of each file whose path ends with suffix."""
    return [lines[0] for path, lines in files.items() if path.endswith(suffix)]


def _model(files: dict[str, list[str]]) -> str | None:
    """Return the name of the box; a few device trees only say "Amlogic"."""
    model = next(iter(files["/proc/device-tree/model"]), None)
    if model != "Amlogic":
        return model
    # The board name can still tell: sm1_s905x3_ugoos_x3_pro_4g_1gbit
    words = "".join(files["/proc/device-tree/coreelec-dt-id"]).split("_")[2:]
    named = [w.capitalize() for w in words if not re.fullmatch(r"\dg|1gbit", w)]
    return " ".join(named) or model


def _storage_usage(lines: list[str]) -> float | None:
    """Return how full /storage is, counted the way df does."""
    if not lines:
        return None
    used, available = map(int, lines[-1].split()[2:4])
    return _percent(used, used + available)


def _storage_wear(estimates: list[str]) -> int | None:
    """Return how much of its life the built-in storage has used, in percent."""
    steps = [int(step, 16) for line in estimates for step in line.split()]
    known = [step for step in steps if step in WEAR_STEPS]
    return min(max(known), 10) * 10 if known else None


def _cable_speed(speeds: list[str]) -> int | None:
    """Return the speed of the fastest cable; an adapter without one can say -1."""
    speed = max(map(int, speeds), default=-1)
    return speed if speed > 0 else None


def _picture_mode(mode: str) -> str | None:
    """Return the mode; without a TV the driver says null, invalid or dummy_l."""
    return mode if re.search(r"\d", mode) else None


def _percent(part: int, whole: int) -> float | None:
    if whole <= 0:
        return None
    # The kernel can count idle time backwards by a few ticks.
    return round(min(max(100 * part / whole, 0.0), 100.0), 1)


def _rate(amount: int, seconds: float) -> int | None:
    """Return bytes per second, or None if the counters went back."""
    return round(amount / seconds) if amount >= 0 else None
