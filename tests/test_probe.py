"""The parser, fed with what a real box printed."""

from datetime import UTC, datetime
from fnmatch import fnmatchcase

from freezegun.api import FrozenDateTimeFactory
import pytest

from custom_components.coreelec.probe import COMMAND, NotCoreElecError, parse

from .fake_box import MAC, OUTPUT, WIFI_MAC, a_minute_later, with_line, without


@pytest.mark.parametrize(
    "source", sorted({line.partition(":")[0] for line in OUTPUT.splitlines()})
)
def test_command_asks_for_every_source_in_the_output(source: str) -> None:
    words = COMMAND.split()

    assert f'"s/^/{source}:/"' in words or any(
        fnmatchcase(source, word) for word in words
    )


def test_first_reading(freezer: FrozenDateTimeFactory) -> None:
    freezer.move_to("2026-12-31 12:00:00+00:00")

    reading = parse(OUTPUT)

    assert reading.macs == (MAC, WIFI_MAC)
    assert reading.model == "Ugoos AM9 Pro"
    assert reading.version == "22.0-Piers"
    # 3 days, 18:49:49.34 before the reading
    assert reading.booted_at == datetime(2026, 12, 27, 17, 10, 10, 660000, tzinfo=UTC)
    assert reading.gpu_usage == 11
    assert reading.memory_usage == 32.1
    assert reading.storage_usage == 0.6
    assert (reading.load_1m, reading.load_5m, reading.load_15m) == (1.86, 1.89, 1.91)
    assert reading.temperature == 39.3
    assert reading.running_services == 25
    assert reading.failed_services == 0
    assert reading.cable_speed == 1000
    assert reading.picture_mode == "2160p60hz"
    assert reading.hdr_type == "sdr"
    assert reading.color_format == "ycbcr_422"
    assert reading.color_depth == 10
    assert reading.storage_wear == 10
    assert reading.failed_service_names == ()
    # The newer of the two crash logs.
    assert reading.last_crash == datetime(2026, 12, 29, 0, 47, 43, tzinfo=UTC)
    assert reading.swap_usage is None
    assert reading.cpu_usage is None
    assert reading.network_in is None
    assert reading.network_out is None


@pytest.mark.parametrize(
    ("model", "board", "name"),
    [
        # All Ugoos boxes in the device trees of CoreELEC 21 and 22.
        ("UGOOS AM6", "g12b_s922x_ugoos_am6_rev_a_2g", "UGOOS AM6"),
        ("UGOOS AM6B", "g12b_s922x_ugoos_am6b", "UGOOS AM6B"),
        ("Ugoos AM7", "sc2_s905x4_ugoos_am7", "Ugoos AM7"),
        ("Ugoos AM8", "s5_s928x_ugoos_am8_4g", "Ugoos AM8"),
        ("Ugoos AM8 Pro", "s5_s928x_ugoos_am8_8g", "Ugoos AM8 Pro"),
        ("Ugoos AM9", "s6_s905x5_ugoos_am9", "Ugoos AM9"),
        ("Ugoos AM9 Pro", "s6_s905x5_ugoos_am9_pro", "Ugoos AM9 Pro"),
        ("Ugoos SK1", "s5_s928x_ugoos_sk1_8g", "Ugoos SK1"),
        ("Ugoos SK4", "s7d_s905x5m_ugoos_sk4", "Ugoos SK4"),
        ("Amlogic", "sm1_s905x3_ugoos_x3_pro_4g_1gbit", "Ugoos X3 Pro"),
        ("Ugoos X4", "sc2_s905x4_ugoos_x4", "Ugoos X4"),
        ("Ugoos X5M Pro", "s7d_s905x5m_ugoos_x5m_pro", "Ugoos X5M Pro"),
        # A box without a name of its own.
        ("Amlogic", "sm1_s905x3_4g_1gbit", "Amlogic"),
    ],
)
def test_box_goes_by_its_own_name(model: str, board: str, name: str) -> None:
    output = with_line(OUTPUT, "/proc/device-tree/model", model)
    output = with_line(output, "/proc/device-tree/coreelec-dt-id", board)

    assert parse(output).model == name


def test_libreelec_without_a_device_tree() -> None:
    output = without(OUTPUT, "/proc/device-tree/")
    output = output.replace('ID="coreelec"', 'ID="libreelec"')
    output = output.replace('NAME="CoreELEC"', 'NAME="LibreELEC"')

    assert parse(output).model == "LibreELEC"


def test_box_on_wi_fi_with_more_sensors() -> None:
    before = with_line(OUTPUT, "/sys/class/thermal/thermal_zone1/temp", "61200")
    after = a_minute_later(before)
    source = "/sys/class/net/wlan0/statistics/rx_bytes"
    before, after = with_line(before, source, "0"), with_line(after, source, "60000")

    reading = parse(after, parse(before))

    assert reading.temperature == 61.2
    assert reading.network_in == 3000


def test_usage_and_rates_come_from_the_last_two_readings() -> None:
    second = parse(a_minute_later(OUTPUT), parse(OUTPUT))
    third = parse(a_minute_later(a_minute_later(OUTPUT)), second)

    for reading in (second, third):
        assert reading.cpu_usage == 25.0
        assert reading.network_in == 2000
        assert reading.network_out == 100


def test_no_usage_or_rates_across_a_reboot() -> None:
    rebooted = with_line(
        a_minute_later(OUTPUT), "/proc/sys/kernel/random/boot_id", "another-boot"
    )

    reading = parse(rebooted, parse(OUTPUT))

    assert reading.cpu_usage is None
    assert reading.network_in is None
    assert reading.network_out is None


def test_no_rate_when_the_counters_went_back() -> None:
    reset = with_line(
        a_minute_later(OUTPUT), "/sys/class/net/eth0/statistics/rx_bytes", "500"
    )

    reading = parse(reset, parse(OUTPUT))

    assert reading.network_in is None
    assert reading.network_out == 100
    assert reading.cpu_usage == 25.0


@pytest.mark.parametrize(
    ("ticks", "usage"),
    [
        # user nice system idle iowait irq softirq steal
        ("1100 0 0 990 0 0 0 0", 100.0),
        ("990 0 0 1100 0 0 0 0", 0.0),
    ],
    ids=["idle went back", "busy went back"],
)
def test_cpu_usage_stays_between_0_and_100(ticks: str, usage: float) -> None:
    before = parse(with_line(OUTPUT, "/proc/stat", "cpu  1000 0 0 1000 0 0 0 0"))
    output = with_line(a_minute_later(OUTPUT), "/proc/stat", f"cpu  {ticks}")

    assert parse(output, before).cpu_usage == usage


def test_box_with_swap() -> None:
    output = with_line(OUTPUT, "/proc/meminfo:SwapTotal", "  1000 kB")
    output = with_line(output, "/proc/meminfo:SwapFree", "   750 kB")

    assert parse(output).swap_usage == 25.0


@pytest.mark.parametrize("unplugged", ["-1", "0"])
def test_cable_speed_needs_a_cable(unplugged: str) -> None:
    source = "/sys/class/net/eth0/speed"
    output = with_line(OUTPUT, source, unplugged)
    assert parse(output).cable_speed is None

    second_adapter = "/sys/class/net/eth1/speed:100\n"
    assert parse(output + second_adapter).cable_speed == 100


@pytest.mark.parametrize(
    ("mode", "shown"),
    [
        ("1080i50hz", "1080i50hz"),
        ("smpte24hz", "smpte24hz"),
        ("576cvbs", "576cvbs"),
        ("null", None),
        ("invalid", None),
        ("dummy_l", None),
    ],
)
def test_picture_mode_needs_a_tv(mode: str, shown: str | None) -> None:
    output = with_line(OUTPUT, "/sys/class/display/mode", mode)
    assert parse(output).picture_mode == shown


def test_new_hdr_type_is_not_taken_for_another_one() -> None:
    source = "/sys/class/amhdmitx/amhdmitx0/hdmi_hdr_status"

    assert parse(with_line(OUTPUT, source, "HDR12")).hdr_type is None


@pytest.mark.parametrize(
    ("number", "shown"),
    [
        ("0", "rgb"),
        ("1", "ycbcr_422"),
        ("2", "ycbcr_444"),
        ("3", "ycbcr_420"),
        ("4", None),
    ],
)
def test_color_format_is_the_one_that_the_driver_counts(
    number: str, shown: str | None
) -> None:
    output = with_line(OUTPUT, "/sys/class/amhdmitx/amhdmitx0/cs", number)
    assert parse(output).color_format == shown


@pytest.mark.parametrize(
    ("number", "bits"),
    [
        ("4", 8),
        ("5", 10),
        ("6", 12),
        ("7", 16),
        # The driver of the older chips counts from 0, and not the same things.
        ("0", None),
        ("3", None),
    ],
)
def test_color_depth_is_only_taken_from_the_newer_driver(
    number: str, bits: int | None
) -> None:
    output = with_line(OUTPUT, "/sys/class/amhdmitx/amhdmitx0/cd", number)
    assert parse(output).color_depth == bits


@pytest.mark.parametrize("mode", ["null", "576cvbs", "480cvbs"])
def test_colors_need_a_tv_on_hdmi(mode: str) -> None:
    reading = parse(with_line(OUTPUT, "/sys/class/display/mode", mode))

    assert reading.hdr_type is None
    assert reading.color_format is None
    assert reading.color_depth is None


@pytest.mark.parametrize(
    ("estimates", "wear"),
    [
        ("0x01 0x01", 10),
        ("0x02 0x03", 30),
        ("0x0a 0x01", 100),
        # Past the life that its maker gave it.
        ("0x0b 0x0a", 110),
        ("0x00 0x04", 40),
        ("0x00 0x00", None),
        # Not a step that the standard knows.
        ("0xff 0x02", 20),
    ],
)
def test_storage_wear_is_the_worst_estimate(estimates: str, wear: int | None) -> None:
    output = with_line(OUTPUT, "/sys/block/mmcblk0/device/life_time", estimates)
    assert parse(output).storage_wear == wear


def test_storage_wear_of_the_worst_of_two() -> None:
    second = "/sys/block/mmcblk1/device/life_time:0x05 0x01\n"
    assert parse(OUTPUT + second).storage_wear == 50


def test_failed_service_is_counted_and_named() -> None:
    failed = "service:smbd.service loaded failed failed Samba SMB Daemon\n"

    reading = parse(OUTPUT + failed)

    assert reading.failed_services == 1
    assert reading.failed_service_names == ("smbd.service",)
    assert reading.running_services == 25


def test_missing_source_blanks_only_its_own_value() -> None:
    output = without(OUTPUT, "storage:")
    output = without(output, "service:")
    output = without(output, "/sys/class/thermal/")
    output = without(output, "/sys/class/mpgpu/")
    output = without(output, "/sys/class/display/")
    output = without(output, "/sys/class/amhdmitx/")
    output = without(output, "/sys/class/net/eth0/speed")
    output = without(output, "crash:")
    output = without(output, "/sys/block/")

    reading = parse(output)

    assert reading.storage_usage is None
    assert reading.running_services is None
    assert reading.failed_services is None
    assert reading.temperature is None
    assert reading.gpu_usage is None
    assert reading.picture_mode is None
    assert reading.hdr_type is None
    assert reading.color_format is None
    assert reading.color_depth is None
    assert reading.storage_wear is None
    assert reading.failed_service_names is None
    assert reading.cable_speed is None
    assert reading.last_crash is None
    assert reading.memory_usage == 32.1


@pytest.mark.parametrize(
    "output",
    [
        "/etc/os-release:# Debian\n/etc/os-release:\n/etc/os-release:ID=debian\n",
        "Unknown command\n",
        "",
    ],
    ids=["other Linux", "not Linux", "nothing"],
)
def test_other_devices_are_refused(output: str) -> None:
    with pytest.raises(NotCoreElecError):
        parse(output)
