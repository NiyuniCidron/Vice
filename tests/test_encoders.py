"""vice/encoders.py: one answer to "what can this ffmpeg really encode", used by
every feature that re-encodes video. Fedora's ffmpeg-free lists h264_vaapi and
Fedora's Mesa refuses it, and libx264 is not built in at all, so listing is not
enough: an encoder only counts after a test encode."""

from __future__ import annotations

import shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from vice import encoders
from vice.editor import Source, build_export_cmd, validate_project


def _has_encoder(name: str) -> bool:
    if not shutil.which("ffmpeg"):
        return False
    out = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"],
                         capture_output=True, text=True).stdout
    return f" {name} " in out


class ProbeTests(unittest.TestCase):
    def setUp(self) -> None:
        encoders.reset()
        self.addCleanup(encoders.reset)

    @unittest.skipUnless(_has_encoder("libx264"), "this ffmpeg has no libx264")
    def test_a_real_encoder_passes_the_test_encode(self) -> None:
        self.assertEqual(encoders.encoder_works("libx264"), (True, ""))

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is not installed")
    def test_an_encoder_missing_from_the_build_says_so(self) -> None:
        self.assertEqual(encoders.encoder_works("vice_no_such_encoder"),
                         (False, "not built into this ffmpeg"))

    def test_a_refused_encoder_carries_ffmpegs_reason_without_the_bracket(self) -> None:
        refused = subprocess.CompletedProcess(
            [], 1, b"", b"[h264_vaapi @ 0x55ee414d15c0] No usable encoding profile found.\n"
                        b"[vost#0:0/h264_vaapi @ 0x55] Error while opening encoder\n")
        with mock.patch.object(encoders, "ffmpeg_path", return_value="/usr/bin/ffmpeg"), \
             mock.patch.object(encoders, "listed_encoders", return_value={"h264_vaapi"}), \
             mock.patch.object(encoders.Path, "exists", return_value=True), \
             mock.patch.object(encoders.subprocess, "run", return_value=refused) as run:
            self.assertEqual(encoders.encoder_works("h264_vaapi"),
                             (False, "No usable encoding profile found."))
            # Cached: a second question does not start ffmpeg again.
            encoders.encoder_works("h264_vaapi")
        run.assert_called_once()
        cmd = run.call_args.args[0]
        self.assertIn("hwupload", " ".join(cmd))
        self.assertEqual(cmd[cmd.index("-vaapi_device") + 1], encoders.VAAPI_RENDER_NODE)

    def test_vaapi_without_a_render_node_is_not_tried(self) -> None:
        with mock.patch.object(encoders, "ffmpeg_path", return_value="/usr/bin/ffmpeg"), \
             mock.patch.object(encoders, "VAAPI_RENDER_NODE", "/nonexistent/renderD128"), \
             mock.patch.object(encoders.subprocess, "run") as run:
            ok, why = encoders.encoder_works("h264_vaapi")
        self.assertFalse(ok)
        self.assertIn("does not exist", why)
        run.assert_not_called()

    def test_no_ffmpeg_means_nothing_works(self) -> None:
        with mock.patch.object(encoders, "ffmpeg_path", return_value=None):
            self.assertEqual(encoders.encoder_works("libx264"), (False, "ffmpeg is not installed"))

    def test_an_empty_listing_lets_the_test_encode_decide(self) -> None:
        ok = subprocess.CompletedProcess([], 0, b"", b"")
        with mock.patch.object(encoders, "ffmpeg_path", return_value="/usr/bin/ffmpeg"), \
             mock.patch.object(encoders, "listed_encoders", return_value=set()), \
             mock.patch.object(encoders.subprocess, "run", return_value=ok):
            self.assertEqual(encoders.encoder_works("libx264"), (True, ""))


def _fedora(works: set[str]):
    """encoder_works as the Fedora 45 laptop answered it."""
    return mock.patch.object(encoders, "encoder_works",
                             side_effect=lambda name: (name in works, "refused"))


class ChoiceTests(unittest.TestCase):
    def test_h264_order_is_libx264_first_openh264_last(self) -> None:
        with _fedora({"libx264", "h264_vaapi", "libopenh264"}):
            self.assertEqual(encoders.h264_encoders(), ["libx264", "h264_vaapi", "libopenh264"])

    def test_stock_fedora_falls_back_to_openh264_and_says_it_is_limited(self) -> None:
        with _fedora({"libopenh264", "av1_vaapi", "libsvtav1"}), \
             mock.patch.object(encoders, "ffmpeg_path", return_value="/usr/bin/ffmpeg"), \
             mock.patch.object(encoders, "ffprobe_path", return_value="/usr/bin/ffprobe"), \
             mock.patch.object(encoders, "fix_commands", return_value=[]):
            state = encoders.status()
        self.assertEqual(state, {"ffmpeg": True, "ffprobe": True, "h264": "libopenh264",
                                 "limited": True, "fix": []})

    def test_missing_ffprobe_is_reported(self) -> None:
        with _fedora({"libx264"}), \
             mock.patch.object(encoders, "ffmpeg_path", return_value="/usr/bin/ffmpeg"), \
             mock.patch.object(encoders, "ffprobe_path", return_value=None), \
             mock.patch.object(encoders, "fix_commands", return_value=[]):
            self.assertFalse(encoders.status()["ffprobe"])


class FixCommandTests(unittest.TestCase):
    def _fix(self, *, os_id="fedora", rpms=(), works=(), listed=(), amd=False, ostree=False):
        real_exists = Path.exists

        def exists(path):
            if str(path) == "/run/ostree-booted":
                return ostree
            return real_exists(path)

        with mock.patch.object(encoders, "_os_release", return_value={"ID": os_id}), \
             mock.patch.object(encoders, "_rpm_installed", side_effect=lambda p: p in rpms), \
             mock.patch.object(encoders, "encoder_works",
                               side_effect=lambda n: (n in works, "refused")), \
             mock.patch.object(encoders, "listed_encoders", return_value=set(listed)), \
             mock.patch.object(encoders, "_amd_gpu", return_value=amd), \
             mock.patch.object(encoders.Path, "exists", exists):
            return encoders.fix_commands()

    def test_the_laptop_gets_rpm_fusion_ffmpeg_and_the_mesa_driver(self) -> None:
        self.assertEqual(
            self._fix(rpms={"ffmpeg-free"}, works={"libopenh264"},
                      listed={"h264_vaapi", "libopenh264"}, amd=True),
            [encoders.RPMFUSION_REPOS, encoders.RPMFUSION_FFMPEG, encoders.RPMFUSION_MESA_VA])

    def test_rpm_fusion_already_enabled_skips_adding_it(self) -> None:
        self.assertEqual(
            self._fix(rpms={"ffmpeg-free", "rpmfusion-free-release"}, works=set()),
            [encoders.RPMFUSION_FFMPEG])

    def test_full_ffmpeg_and_working_vaapi_need_nothing(self) -> None:
        self.assertEqual(
            self._fix(rpms={"ffmpeg"}, works={"libx264", "h264_vaapi"},
                      listed={"h264_vaapi"}, amd=True), [])

    def test_other_distros_and_atomic_fedora_get_no_commands(self) -> None:
        self.assertEqual(self._fix(os_id="nobara", rpms={"ffmpeg-free"}), [])
        self.assertEqual(self._fix(rpms={"ffmpeg-free"}, ostree=True), [])


class ArgumentTests(unittest.TestCase):
    def test_vaapi_ends_the_chain_with_the_upload_and_takes_no_pix_fmt(self) -> None:
        before, tail, codec = encoders.h264_encode_args("h264_vaapi", quality=20)
        self.assertEqual(before, ["-vaapi_device", encoders.VAAPI_RENDER_NODE])
        self.assertEqual(tail, "format=nv12,hwupload")
        self.assertNotIn("-pix_fmt", codec)

    def test_libx264_keeps_its_preset_and_crf(self) -> None:
        self.assertEqual(encoders.h264_encode_args("libx264", quality=20, preset="fast")[2],
                         ["-c:v", "libx264", "-preset", "fast", "-crf", "20",
                          "-pix_fmt", "yuv420p"])

    def test_vf_args_join_the_filters_and_the_upload(self) -> None:
        _, video = encoders.h264_vf_args("h264_vaapi", "scale=-2:720")
        self.assertEqual(video[:2], ["-vf", "scale=-2:720,format=nv12,hwupload"])
        _, video = encoders.h264_vf_args("libx264", "")
        self.assertNotIn("-vf", video)

    def test_av1_preview_on_the_gpu_uploads_after_the_filters(self) -> None:
        before, video = encoders.av1_preview_args("av1_vaapi", "pad=ceil(iw/2)*2:ceil(ih/2)*2")
        self.assertEqual(before, ["-vaapi_device", encoders.VAAPI_RENDER_NODE])
        self.assertEqual(video[:2], ["-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2,format=nv12,hwupload"])
        self.assertNotIn("-pix_fmt", video)

    def test_av1_preview_on_the_cpu_is_eight_bit_svt(self) -> None:
        before, video = encoders.av1_preview_args("libsvtav1", "")
        self.assertEqual(before, [])
        self.assertNotIn("-vf", video)
        self.assertEqual(video[video.index("-pix_fmt") + 1], "yuv420p")

    def test_av1_preview_encoders_are_gpu_first_and_only_working_ones(self) -> None:
        with mock.patch.object(encoders, "encoder_works",
                               side_effect=lambda name: (name == "libsvtav1", "")):
            self.assertEqual(encoders.av1_preview_encoders(), ["libsvtav1"])
        self.assertEqual(encoders.AV1_PREVIEW_ENCODERS[0], "av1_vaapi")


class EditorExportTests(unittest.TestCase):
    """The editor used to hardcode libx264, so every export failed on stock Fedora."""

    def _cmd(self, encoder: str, **kwargs) -> list[str]:
        src = {"Clip_A": Source(Path("/clips/Clip_A.mp4"), 10.0, 1920, 1080, True)}
        project = {"version": 1,
                   "tracks": [{"id": "T1", "type": "text", "label": "T1"},
                              {"id": "V1", "type": "video", "label": "V1"},
                              {"id": "A1", "type": "audio", "label": "A1"}],
                   "items": [{"id": "i1", "kind": "clip", "trackId": "V1", "clipId": "Clip_A",
                              "start": 0, "offset": 0, "dur": 5}]}
        normalized, errors = validate_project(project, src)
        self.assertEqual(errors, [])
        return build_export_cmd(normalized, src, Path("/out/x.mp4"), encoder=encoder, **kwargs)

    def test_openh264_export_uses_openh264(self) -> None:
        cmd = self._cmd("libopenh264")
        self.assertEqual(cmd[cmd.index("-c:v") + 1], "libopenh264")
        self.assertNotIn("libx264", cmd)

    def test_vaapi_export_uploads_at_the_end_of_the_graph(self) -> None:
        cmd = self._cmd("h264_vaapi")
        graph = cmd[cmd.index("-filter_complex") + 1]
        self.assertIn("format=nv12,hwupload[venc]", graph)
        self.assertEqual(cmd[cmd.index("-map") + 1], "[venc]")
        self.assertLess(cmd.index("-vaapi_device"), cmd.index("-i"))
        self.assertNotIn("-pix_fmt", cmd)

    def test_libx264_export_is_unchanged(self) -> None:
        cmd = self._cmd("libx264")
        at = cmd.index("-c:v")
        self.assertEqual(cmd[at:at + 8], ["-c:v", "libx264", "-preset", "veryfast",
                                          "-crf", "20", "-pix_fmt", "yuv420p"])

    def test_discord_export_targets_a_bitrate_with_any_encoder(self) -> None:
        cmd = self._cmd("libopenh264", discord_optimized=True)
        self.assertIn("-b:v", cmd)
        self.assertIn("bitrate", cmd)


if __name__ == "__main__":
    unittest.main()
