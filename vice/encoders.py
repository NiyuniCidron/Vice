"""What this machine's ffmpeg can really encode, in one place.

Every feature that re-encodes video asks here instead of keeping its own list
or hardcoding libx264. ``ffmpeg -encoders`` only says how ffmpeg was built:
Fedora's ffmpeg-free lists h264_vaapi, and Fedora's Mesa then refuses to open
it ("No usable encoding profile found"), while libx264 is not built in at all.
So an encoder only counts once a few frames of a tiny test pattern have gone
through it. The answer is cached for the life of the process, because each
check starts ffmpeg.
"""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Optional

log = logging.getLogger("vice.encoders")

VAAPI_RENDER_NODE = "/dev/dri/renderD128"

# H.264 for files Vice hands to people and other apps: editor exports,
# watermarked recordings, Discord copies and the in-app preview proxy.
# libx264 first, because it gives the best file for the size and every other
# encoder is measured against it. OpenH264 last: it works everywhere Fedora's
# Cisco repository is enabled, but has no constant-quality mode.
H264_ENCODERS = ("libx264", "h264_nvenc", "h264_vaapi", "libopenh264")

_PROBE_TIMEOUT = 20

_lock = threading.Lock()
_listed: Optional[set[str]] = None
_probed: dict[str, tuple[bool, str]] = {}


def ffmpeg_path() -> Optional[str]:
    return shutil.which("ffmpeg")


def ffprobe_path() -> Optional[str]:
    return shutil.which("ffprobe")


def listed_encoders() -> set[str]:
    """Video encoders this ffmpeg was built with. Empty when ffmpeg is missing."""
    global _listed
    with _lock:
        if _listed is not None:
            return set(_listed)
    try:
        out = subprocess.check_output(
            ["ffmpeg", "-hide_banner", "-encoders"],
            stderr=subprocess.DEVNULL, text=True, timeout=_PROBE_TIMEOUT,
        )
        names = {line.split()[1] for line in out.splitlines()
                 if line.startswith(" V") and len(line.split()) > 1}
    except (OSError, subprocess.SubprocessError):
        names = set()
    with _lock:
        _listed = names
    return set(names)


def _probe_cmd(encoder: str) -> list[str]:
    source = ["-f", "lavfi", "-i", "testsrc2=size=256x144:rate=30"]
    if encoder.endswith("_vaapi"):
        return ["ffmpeg", "-hide_banner", "-nostdin", "-v", "error",
                "-vaapi_device", VAAPI_RENDER_NODE, *source,
                "-vf", "format=nv12,hwupload", "-frames:v", "5",
                "-c:v", encoder, "-f", "null", "-"]
    return ["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", *source,
            "-pix_fmt", "yuv420p", "-frames:v", "5",
            "-c:v", encoder, "-f", "null", "-"]


def encoder_works(encoder: str) -> tuple[bool, str]:
    """(works, why not) for one encoder, by encoding five tiny frames.

    The reason is ffmpeg's own last line, so it says whether the encoder is
    missing from the build or the driver refused it.
    """
    with _lock:
        if encoder in _probed:
            return _probed[encoder]
    if encoder.endswith("_vaapi") and not Path(VAAPI_RENDER_NODE).exists():
        result = (False, f"{VAAPI_RENDER_NODE} does not exist")
    elif not ffmpeg_path():
        result = (False, "ffmpeg is not installed")
    elif (listed := listed_encoders()) and encoder not in listed:
        # An empty listing is no opinion: the test encode below decides.
        result = (False, "not built into this ffmpeg")
    else:
        try:
            proc = subprocess.run(_probe_cmd(encoder), stdin=subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                  timeout=_PROBE_TIMEOUT)
            # "[h264_vaapi @ 0x55...] No usable encoding profile found": the
            # bracket is noise for a person reading it.
            lines = [re.sub(r"^\[[^\]]*\]\s*", "", line.strip())
                     for line in proc.stderr.decode(errors="replace").splitlines()
                     if line.strip()]
            if proc.returncode == 0:
                result = (True, "")
            else:
                # The first line names the cause ("No usable encoding profile
                # found"); the rest is ffmpeg unwinding.
                result = (False, lines[0] if lines else f"ffmpeg exited {proc.returncode}")
        except subprocess.TimeoutExpired:
            result = (False, f"the test encode took longer than {_PROBE_TIMEOUT}s")
        except OSError as exc:
            result = (False, str(exc))
    with _lock:
        _probed[encoder] = result
    if result[0]:
        log.info("Encoder %s works", encoder)
    else:
        log.info("Encoder %s unusable: %s", encoder, result[1])
    return result


def working(names) -> list[str]:
    """The encoders in *names* that really encode here, in the same order."""
    return [name for name in names if encoder_works(name)[0]]


def h264_encoders() -> list[str]:
    """Working H.264 encoders, best first. May be empty."""
    return working(H264_ENCODERS)


def best_h264() -> Optional[str]:
    found = h264_encoders()
    return found[0] if found else None


def reset() -> None:
    """Forget every answer, so the next question probes again."""
    global _listed
    with _lock:
        _listed = None
        _probed.clear()


# ── arguments ────────────────────────────────────────────────────────────────

def h264_encode_args(encoder: str, *, kbps: Optional[int] = None, quality: int = 23,
                     preset: str = "veryfast") -> tuple[list[str], str, list[str]]:
    """(arguments before the first -i, filter to append, codec arguments).

    The filter is what has to end the video filter chain, which is only VAAPI's
    upload to the GPU. Keeping it separate lets ``-vf`` chains and
    ``-filter_complex`` graphs both use it.

    With *kbps* the encode targets that average bitrate, capped at 1.45 times
    it. Without it the encoder's constant-quality mode is used at roughly
    x264's CRF *quality*. *preset* applies to libx264 only.
    """
    if kbps:
        rate = ["-b:v", f"{kbps}k", "-maxrate", f"{round(kbps * 1.45)}k",
                "-bufsize", f"{kbps * 2}k"]
    else:
        rate = []
    if encoder == "h264_vaapi":
        mode = ["-rc_mode", "VBR", *rate] if kbps else ["-qp", str(quality)]
        return (["-vaapi_device", VAAPI_RENDER_NODE], "format=nv12,hwupload",
                ["-c:v", encoder, *mode])
    if encoder == "h264_nvenc":
        mode = ["-rc", "vbr", *rate] if kbps else ["-rc", "vbr", "-cq", str(quality)]
        return [], "", ["-c:v", encoder, *mode, "-preset", "p4", "-pix_fmt", "yuv420p"]
    if encoder == "libopenh264":
        # OpenH264 has no constant-quality mode worth the name, so without a
        # target it gets a generous bitrate instead.
        mode = (["-rc_mode", "bitrate", *rate] if kbps
                else ["-rc_mode", "bitrate", "-b:v", "8M", "-maxrate", "12M"])
        return [], "", ["-c:v", encoder, *mode, "-pix_fmt", "yuv420p"]
    mode = rate if kbps else ["-crf", str(quality)]
    return [], "", ["-c:v", encoder, "-preset", preset, *mode, "-pix_fmt", "yuv420p"]


# AV1 for in-app previews where the window cannot decode H.264: Fedora's
# QtWebEngine uses Fedora's libavcodec, which has no H.264 decoder it accepts,
# while AV1 decodes there. Only encoders verified on such a machine are listed.
AV1_PREVIEW_ENCODERS = ("av1_vaapi", "libsvtav1")


def av1_preview_encoders() -> list[str]:
    """Working AV1 encoders for previews, fastest first. May be empty."""
    return working(AV1_PREVIEW_ENCODERS)


def av1_preview_args(encoder: str, filters: str) -> tuple[list[str], list[str]]:
    """(arguments before -i, ``-vf`` plus codec arguments) for an AV1 preview.

    A preview only has to look right in the player, so it gets a generous
    bitrate on the GPU and SVT-AV1's fast presets on the CPU.
    """
    if encoder == "av1_vaapi":
        return (["-vaapi_device", VAAPI_RENDER_NODE],
                ["-vf", ",".join(p for p in (filters, "format=nv12,hwupload") if p),
                 "-c:v", encoder, "-rc_mode", "VBR", "-b:v", "8M", "-maxrate", "12M"])
    vf = ["-vf", filters] if filters else []
    return [], [*vf, "-c:v", encoder, "-preset", "10", "-crf", "35", "-pix_fmt", "yuv420p"]


def h264_vf_args(encoder: str, filters: str, **kwargs) -> tuple[list[str], list[str]]:
    """(arguments before -i, ``-vf`` plus codec arguments) for a plain filter chain."""
    before, tail, codec = h264_encode_args(encoder, **kwargs)
    chain = ",".join(part for part in (filters, tail) if part)
    return before, (["-vf", chain] if chain else []) + codec


# ── report ───────────────────────────────────────────────────────────────────

CODEC_CANDIDATES = {
    "H.264": H264_ENCODERS,
    "HEVC": ("libx265", "hevc_nvenc", "hevc_vaapi"),
    "AV1": ("libsvtav1", "av1_nvenc", "av1_vaapi"),
}


def _os_release() -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        for line in Path("/etc/os-release").read_text().splitlines():
            key, sep, value = line.partition("=")
            if sep:
                out[key.strip()] = value.strip().strip('"')
    except OSError:
        pass
    return out


def _rpm_installed(package: str) -> bool:
    if not shutil.which("rpm"):
        return False
    try:
        return subprocess.run(["rpm", "-q", package], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _amd_gpu() -> bool:
    try:
        for vendor in Path("/sys/class/drm").glob("card*/device/vendor"):
            if vendor.read_text().strip().lower() == "0x1002":
                return True
    except OSError:
        pass
    return False


# From RPM Fusion's own Configuration and Howto/Multimedia pages.
RPMFUSION_REPOS = (
    "sudo dnf install https://mirrors.rpmfusion.org/free/fedora/rpmfusion-free-release-$(rpm -E %fedora).noarch.rpm "
    "https://mirrors.rpmfusion.org/nonfree/fedora/rpmfusion-nonfree-release-$(rpm -E %fedora).noarch.rpm"
)
RPMFUSION_FFMPEG = "sudo dnf swap ffmpeg-free ffmpeg --allowerasing"
RPMFUSION_MESA_VA = "sudo dnf install mesa-va-drivers-freeworld"


def fix_commands() -> list[str]:
    """Commands that would give this machine full H.264, or [] when there is
    no supported fix Vice knows of. Only Fedora (not its atomic variants) is
    covered: that is where the stock ffmpeg lacks libx264."""
    if Path("/run/ostree-booted").exists() or _os_release().get("ID") != "fedora":
        return []
    commands: list[str] = []
    needs_ffmpeg = _rpm_installed("ffmpeg-free") and not encoder_works("libx264")[0]
    needs_mesa = (_amd_gpu() and "h264_vaapi" in listed_encoders()
                  and not encoder_works("h264_vaapi")[0]
                  and not _rpm_installed("mesa-va-drivers-freeworld"))
    if (needs_ffmpeg or needs_mesa) and not _rpm_installed("rpmfusion-free-release"):
        commands.append(RPMFUSION_REPOS)
    if needs_ffmpeg:
        commands.append(RPMFUSION_FFMPEG)
    if needs_mesa:
        commands.append(RPMFUSION_MESA_VA)
    return commands


def status() -> dict:
    """What the UI and ``vice doctor`` show. Probes, so call it off the event loop.

    ``h264`` is the encoder exports and Discord copies will use, or None when
    none works. ``limited`` means only OpenH264 is left, which works but
    cannot match libx264's quality for the size.
    """
    ffmpeg, ffprobe = ffmpeg_path(), ffprobe_path()
    h264 = best_h264() if ffmpeg else None
    return {
        "ffmpeg": bool(ffmpeg),
        "ffprobe": bool(ffprobe),
        "h264": h264,
        "limited": h264 == "libopenh264",
        "fix": fix_commands() if ffmpeg else [],
    }


def report_lines() -> list[str]:
    """``vice doctor``'s Video encoding section."""
    ffmpeg = ffmpeg_path()
    lines = [f"  ffmpeg: {ffmpeg or '(not found)'}",
             f"  ffprobe: {ffprobe_path() or '(not found)'}"]
    if not ffmpeg:
        lines.append("  Vice needs ffmpeg and ffprobe to save, trim, export and share clips.")
        return lines
    for package in ("ffmpeg", "ffmpeg-free"):
        if _rpm_installed(package):
            lines.append(f"  Package: {package}")
    for codec, names in CODEC_CANDIDATES.items():
        usable = working(names)
        lines.append(f"  {codec}: {usable[0] if usable else 'none works'}")
        for name in names:
            ok, why = encoder_works(name)
            lines.append(f"    {name}: {'works' if ok else why}")
    state = status()
    if state["h264"] is None:
        lines.append("  No H.264 encoder works, so editor exports, watermarks and Discord copies fail.")
    elif state["limited"]:
        lines.append("  Only OpenH264 works for H.264: exports and Discord copies work at lower quality.")
    if state["fix"]:
        lines.append("  To get full H.264 support, from RPM Fusion:")
        lines += [f"    {command}" for command in state["fix"]]
    return lines

