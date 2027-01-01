"""The names of formats, as Kodi gives them and as the user sees them."""

import pytest

from custom_components.coreelec.formats import audio_format, video_format


@pytest.mark.parametrize(
    ("labels", "shown"),
    [
        (
            ("4K", "p", "hevc", "dolbyvision", "7FEL"),
            "4K HEVC Dolby Vision profile 7 FEL",
        ),
        (
            ("4K", "p", "hevc", "dolbyvision", "7MEL"),
            "4K HEVC Dolby Vision profile 7 MEL",
        ),
        (
            ("4K", "p", "hevc", "dolbyvision", "8.1"),
            "4K HEVC Dolby Vision profile 8.1",
        ),
        # Kodi 21 has no detail.
        (("4K", "p", "hevc", "dolbyvision", ""), "4K HEVC Dolby Vision"),
        (("4K", "p", "hevc", "hdr10", ""), "4K HEVC HDR10"),
        (("4K", "p", "av1", "hdr10plus", ""), "4K AV1 HDR10+"),
        (("4K", "p", "vp9", "hlg", ""), "4K VP9 HLG"),
        (("1080", "p", "h264", "", ""), "1080p H.264"),
        (("1080", "i", "vc1", "", ""), "1080i VC-1"),
        (("576", "i", "mpeg2video", "", ""), "576i MPEG-2"),
        (("", "p", "hevc", "", ""), "HEVC"),
        # What Kodi says between two films.
        (("", "p", "", "", ""), ""),
    ],
)
def test_video(labels: tuple[str, ...], shown: str) -> None:
    assert video_format(*labels) == shown


@pytest.mark.parametrize(
    ("codec", "channels", "is_passthrough", "shown"),
    [
        ("truehd_atmos", "8", True, "Dolby TrueHD Atmos 7.1, passthrough"),
        ("dtshd_ma_x", "8", True, "DTS:X 7.1, passthrough"),
        ("dtshd_ma", "6", False, "DTS-HD MA 5.1"),
        # Kodi 21 and 22 name it differently.
        ("dca", "6", False, "DTS 5.1"),
        ("dts", "6", False, "DTS 5.1"),
        ("eac3_ddp_atmos", "6", True, "Dolby Digital Plus Atmos 5.1, passthrough"),
        ("ac3", "2", False, "Dolby Digital stereo"),
        ("aac_lc", "2", False, "AAC stereo"),
        ("he_aac_v2", "2", False, "HE-AAC stereo"),
        ("pcm_s16le", "1", False, "PCM mono"),
        ("flac", "3", False, "FLAC 3 channels"),
        ("opus", "", False, "OPUS"),
        # A film without sound.
        ("", "", False, ""),
        ("", "", True, ""),
    ],
)
def test_audio(codec: str, channels: str, is_passthrough: bool, shown: str) -> None:
    assert audio_format(codec, channels, is_passthrough=is_passthrough) == shown
