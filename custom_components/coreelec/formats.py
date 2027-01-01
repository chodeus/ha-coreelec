"""Names that people use for the picture and sound formats that Kodi plays."""

from typing import Final

HDR_NAMES: Final = {
    "dolbyvision": "Dolby Vision",
    "hdr10": "HDR10",
    "hdr10plus": "HDR10+",
    "hlg": "HLG",
}
# Of every other name, the part before the first _ in capitals is good enough.
CODECS: Final = {
    "ac3": "Dolby Digital",
    "dca": "DTS",
    "dtshd_hra": "DTS-HD HRA",
    "dtshd_ma": "DTS-HD MA",
    "dtshd_ma_x": "DTS:X",
    "dtshd_ma_x_imax": "DTS:X IMAX",
    "eac3": "Dolby Digital Plus",
    "eac3_ddp_atmos": "Dolby Digital Plus Atmos",
    "h264": "H.264",
    "he_aac": "HE-AAC",
    "he_aac_v2": "HE-AAC",
    "mpeg1video": "MPEG-1",
    "mpeg2video": "MPEG-2",
    "mpeg4": "MPEG-4",
    "truehd": "Dolby TrueHD",
    "truehd_atmos": "Dolby TrueHD Atmos",
    "vc1": "VC-1",
}
CHANNELS: Final = {"1": "mono", "2": "stereo", "6": "5.1", "7": "6.1", "8": "7.1"}


def video_format(
    resolution: str, scan_type: str, codec: str, hdr_type: str, hdr_detail: str
) -> str:
    """Return for example "4K HEVC Dolby Vision profile 7 FEL"; empty for nothing."""
    size = f"{resolution}{scan_type}" if resolution.isdigit() else resolution
    hdr = HDR_NAMES.get(hdr_type, hdr_type)
    # Only Dolby Vision has a detail: its profile, such as "8.1" or "7FEL".
    profile = hdr_detail.replace("FEL", " FEL").replace("MEL", " MEL")
    return _join(size, _codec(codec), hdr, f"profile {profile}" if profile else "")


def audio_format(codec: str, channels: str, *, is_passthrough: bool) -> str:
    """Return for example "Dolby TrueHD Atmos 7.1, passthrough"; empty for nothing."""
    layout = CHANNELS.get(channels, f"{channels} channels" if channels else "")
    sound = _join(_codec(codec), layout)
    return f"{sound}, passthrough" if sound and is_passthrough else sound


def _codec(name: str) -> str:
    return CODECS.get(name, name.partition("_")[0].upper())


def _join(*parts: str) -> str:
    return " ".join(part for part in parts if part)
