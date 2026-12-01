"""Builds ffmpeg command lines and checks what this machine's ffmpeg can do.

Every piece that plays (episode part, commercial, "be right back" card) is
encoded to exactly the same format, so pieces can be joined into one endless
stream without the player noticing the seams.
"""
from __future__ import annotations

import asyncio
import glob
import logging
import os
import re
import shutil
import subprocess

log = logging.getLogger("rerun.ffmpeg")

RESOLUTIONS = {"480p": (854, 480), "720p": (1280, 720), "1080p": (1920, 1080)}
FPS = "30000/1001"
GOP = 60
# Kinds of video every VA-API chip decodes; when one refuses a file of these, it's that file (an odd
# variant, like 10-bit H.264), not the kind (see FFmpeg.chip_refused)
EVERYDAY_CODECS = {"h264", "hevc", "mpeg2video", "mpeg4", "vc1", "vp8", "vp9", "mjpeg"}


def _to_tv_levels(black: int, white: int) -> str:
    """A filter moving a picture's own black and white to TV black (16) and white (235). Full range
    (0-255) gets its colour scaled the same way; a hot capture (16-255) only has its brightness touched."""
    black, white = max(0, min(int(black), 16)), min(255, max(int(white), 235))
    if white - black < 100:
        return "null"
    y = f"clip((val-{black})*{219 / (white - black):.5f}+16\\,0\\,255)"
    uv = "clip((val-128)*0.87843+128\\,0\\,255)" if black < 8 else "val"  # 224/255: full-range colour
    return f"format=yuv420p,lutyuv=y='{y}':u='{uv}':v='{uv}'"
FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
]


ENCODER_LABELS = {"none": "the processor", "vaapi": "Intel Quick Sync / AMD (VA-API)",
                  "vaapi_lp": "Intel Quick Sync, low-power mode", "nvenc": "NVIDIA NVENC", "auto": "Automatic"}
DEFAULT_RENDER = "/dev/dri/renderD128"


def render_device(configured: str | None = None) -> str:
    """The graphics chip to use. Left on the default, prefer Intel, then AMD, when a machine has several."""
    if configured and configured != DEFAULT_RENDER:
        return configured
    rank = {"i915": 0, "xe": 0, "amdgpu": 1, "radeon": 2}
    found = []
    for node in sorted(glob.glob("/dev/dri/renderD*")):
        driver = os.path.basename(os.path.realpath(f"/sys/class/drm/{os.path.basename(node)}/device/driver"))
        found.append((rank.get(driver, 9), node))
    return min(found)[1] if found else DEFAULT_RENDER


def _tool(env: str, name: str) -> str:
    chosen = os.environ.get(env, "")
    if chosen and os.access(chosen, os.X_OK):
        return chosen
    return shutil.which(name) or name


def filter_escape(value: str) -> str:
    """Escape a path for a filter option inside -vf (ffmpeg parses two levels of escaping)."""
    v = value.replace("\\", "/")
    for ch in ("\\", "'", ":"):  # level 1: the filter's own option parser
        v = v.replace(ch, "\\" + ch)
    for ch in ("\\", "'", "[", "]", ",", ";"):  # level 2: the filtergraph parser
        v = v.replace(ch, "\\" + ch)
    return v


def green_key(inp: str, out_label: str, lo: int = 30, hi: int = 160) -> str:
    """A filtergraph making the green of a green-screen picture see-through, cleanly at the edges.

    A pixel is see-through by how much greener it is than the brighter of its red and blue (the key
    green: fully; a soft edge between green and white: partly; SpongeBob's yellow, white and every other
    colour: not at all), and its green is brought down to that brighter of red and blue, so a soft edge
    carries no green tint (the thin green outline ffmpeg's chromakey leaves). Built from ffmpeg's own
    fast filters. `inp` is the start of a chain ending in a comma, e.g. "[3:v:0]scale=1280:720,".
    """
    return (f"{inp}format=gbrp,extractplanes=r+g+b[kr][kg][kb];"  # (planes come out in r, g, b order)
            f"[kr]split[kr1][kr2];[kb]split[kb1][kb2];[kg]split[kg1][kg2];"
            f"[kr1][kb1]blend=all_mode=lighten[km];[km]split[km1][km2];"         # the brighter of red and blue
            f"[kg1][km1]blend=all_mode=subtract[ke];"                             # how much greener than that
            f"[ke]lut=c0='clip(255*({hi}-val)/({hi}-{lo}),0,255)',erosion[ka];"   # -> how solid (the rim off)
            f"[kg2][km2]blend=all_mode=darken[kg3];"                              # green down to that level
            f"[kg3][kb2][kr2][ka]mergeplanes=0x00102030:gbrap{out_label}")


class FFmpeg:
    def __init__(self):
        # The installer may point these at a newer ffmpeg (Jellyfin's build on Ubuntu 22.04).
        self.ffmpeg = _tool("RERUN_FFMPEG", "ffmpeg")
        self.ffprobe = _tool("RERUN_FFPROBE", "ffprobe")
        self.version = ""
        self.major = 0
        self.encoders: set[str] = set()
        self.filters: set[str] = set()
        self.has_burst = False
        self.font = next((f for f in FONT_CANDIDATES if os.path.exists(f)), "")
        self.encoder_status = {"requested": "none", "using": "none", "label": ENCODER_LABELS["none"], "ok": False,
                               "message": "Not tested yet"}
        # Keeping the picture on the graphics chip from decoding to encoding (see gpu_fit): on once the
        # self test has seen the whole chain work on this machine. Files it failed on go the old way.
        self.gpu_frames = False
        self.gpu_why = ""
        self.cpu_frames: set[str] = set()
        self.scale_opts = ""
        self._codecs: dict[str, str] = {}  # (tests fill this in by hand; real lookups go through probe_of)
        self._probes: dict[str, dict] = {}
        self.no_chip_files: set[str] = set()
        try:
            from .store import DATA_DIR, read_json
            self.no_chip: set[str] = set(read_json(DATA_DIR / "chip_no_decode.json", []) or [])
        except Exception:
            self.no_chip = set()

    def _run(self, *args) -> str:
        try:
            r = subprocess.run([self.ffmpeg, "-hide_banner", *args], capture_output=True, text=True, timeout=30,
                               errors="replace")
            return r.stdout + r.stderr
        except (OSError, subprocess.SubprocessError) as e:
            log.error("Could not run ffmpeg: %s", e)
            return ""

    def detect(self):
        out = self._run("-version")
        m = re.search(r"ffmpeg version n?(\d+)\.(\d+)", out)
        self.version = out.splitlines()[0] if out else "ffmpeg not found"
        self.major = int(m.group(1)) if m else 0
        minor = int(m.group(2)) if m else 0
        self.encoders = set(re.findall(r"^\s*V\S*\s+(\S+)", self._run("-encoders"), re.M))
        self.filters = set(re.findall(r"^\s*\S+\s+(\S+)\s+\S+->\S+", self._run("-filters"), re.M))
        # -readrate_initial_burst arrived in ffmpeg 6.1; it lets each piece start a little ahead of real time.
        self.has_burst = (self.major, minor) >= (6, 1) or "readrate_initial_burst" in self._run("-h", "full")
        if os.environ.get("RERUN_TEST_OLD_FFMPEG"):  # for testing the ffmpeg 4.4 path on a newer ffmpeg
            self.has_burst = False
        log.info("Using %s (burst=%s, drawtext=%s)", self.version, self.has_burst, "drawtext" in self.filters)

    @property
    def available(self) -> bool:
        return self.major > 0

    # ---- encoder selection ------------------------------------------------------------
    # "vaapi" is Intel Quick Sync (and AMD) through VA-API; "vaapi_lp" is the same chip in low-power
    # mode, which newer Intel chips (Ice Lake / Jasper Lake / Alder Lake N and later) may require.
    def _video_codec(self, s: dict, hw: str) -> list[str]:
        vk = int(s.get("video_kbps") or 4000)
        rate = ["-b:v", f"{vk}k", "-maxrate", f"{vk}k", "-bufsize", f"{vk * 2}k", "-g", str(GOP)]
        if hw in ("vaapi", "vaapi_lp"):
            return ["-c:v", "h264_vaapi", *(["-low_power", "1"] if hw == "vaapi_lp" else []), *rate, "-bf", "0"]
        if hw == "nvenc":
            return ["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "cbr", *rate, "-bf", "0"]
        # superfast: about a quarter less processor than veryfast for a picture that looks the same on TV
        return ["-c:v", "libx264", "-preset", "superfast", "-profile:v", "high", "-level:v", "4.1", *rate,
                "-keyint_min", str(GOP), "-sc_threshold", "0", "-bf", "2"]

    def _hw_prefix(self, s: dict, hw: str, decode: bool = False, frames: bool = False) -> list[str]:
        if hw not in ("vaapi", "vaapi_lp"):
            return ["-hwaccel", "cuda"] if hw == "nvenc" and decode else []
        args = ["-init_hw_device", f"vaapi=va:{render_device(s.get('vaapi_device'))}", "-filter_hw_device", "va"]
        # Decoding on the graphics chip too takes most of the work off the processor. Without `frames`,
        # frames come back to memory for the picture filters, and anything the chip can't decode is decoded
        # normally; with it, they stay on the chip for gpu_fit.
        if not decode:
            return args
        return args + ["-hwaccel", "vaapi", "-hwaccel_device", "va",
                       *(["-hwaccel_output_format", "vaapi"] if frames else [])]

    def gpu_fit(self, W: int, H: int) -> str:
        """Deinterlace and size the picture on the graphics chip (frames decoded there stay there)."""
        return f"deinterlace_vaapi=auto=1,scale_vaapi=w={W}:h={H}{self.scale_opts}:format=nv12"

    def gpu_pad(self, W: int, H: int) -> str:
        return f"pad_vaapi=w={W}:h={H}:x=(ow-iw)/2:y=(oh-ih)/2,setsar=1,fps={FPS}"

    def full_gpu(self, src: str, hw_decode: bool) -> bool:
        return (self.gpu_frames and hw_decode and src not in self.cpu_frames
                and self.encoder_status.get("using") in ("vaapi", "vaapi_lp"))

    def cpu_frames_for(self, src: str):
        """A file the graphics chip couldn't take all the way: its pictures go through the processor."""
        if len(self.cpu_frames) > 5000:
            self.cpu_frames.clear()
        self.cpu_frames.add(src)

    # ---- kinds of video the chip can't decode ----------------------------------------------
    # Older Intel chips decode H.264, HEVC and VP9 but not AV1, which is what YouTube serves most videos
    # as. Given one anyway, ffmpeg doesn't fail: it sits there making nothing. So each file's kind is
    # looked up (once) before it plays, and a kind the chip turned down once is decoded by the processor
    # from then on (remembered across restarts).
    def probe_of(self, src: str) -> dict:
        """{"codec", "pix_fmt", "range"} of a file's video ("" each if unknown, or not a local file)."""
        if not src or src.startswith(("http://", "https://")):
            return {}
        got = self._probes.get(src)
        if got is None:
            got = {}
            try:
                r = subprocess.run([self.ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries",
                                    "stream=codec_name,pix_fmt,color_range", "-of", "default=nw=1", "file:" + src],
                                   capture_output=True, text=True, timeout=10, errors="replace")
                kv = dict(line.split("=", 1) for line in r.stdout.splitlines() if "=" in line)
                got = {"codec": kv.get("codec_name", "").lower(), "pix_fmt": kv.get("pix_fmt", "").lower(),
                       "range": kv.get("color_range", "").lower()}
            except (OSError, subprocess.SubprocessError, ValueError):
                pass
            if len(self._probes) > 20000:
                self._probes.clear()
            self._probes[src] = got
        return got

    def codec_of(self, src: str) -> str:
        """The video codec of a file ("h264", "av1"...), or "" if unknown (or not a local file)."""
        if src in self._codecs:
            return self._codecs[src]
        return self.probe_of(src).get("codec", "")

    def says_full_range(self, src: str) -> bool:
        """The file says its picture is full range (black 0, white 255): yuvj, or tagged "pc"."""
        p = self.probe_of(src)
        return p.get("pix_fmt", "").startswith("yuvj") or p.get("range") in ("pc", "jpeg", "full")

    def chip_decodes(self, src: str) -> bool:
        if self.encoder_status.get("using") not in ("vaapi", "vaapi_lp"):
            return True  # no chip in use: nothing to decide
        if src in self.no_chip_files:
            return False
        codec = self.codec_of(src)
        return not codec or codec not in self.no_chip

    def chip_refused(self, src: str, msg: str = "") -> str:
        """The chip couldn't decode this file: this file goes to the processor, and, for a kind the chip
        either decodes or doesn't (AV1), every file of its kind. The everyday kinds (H.264, HEVC...) are
        only ever this one file: the chip refuses an odd variant (10-bit H.264), not the kind."""
        if len(self.no_chip_files) > 5000:
            self.no_chip_files.clear()
        self.no_chip_files.add(src)
        m = re.search(r"\[dec:(\w+)", msg or "")
        codec = (m.group(1).lower() if m else "") or self.codec_of(src)
        if codec and codec not in self.no_chip and codec not in EVERYDAY_CODECS:
            self.no_chip.add(codec)
            log.info("The graphics chip can't decode %s video; the processor decodes it from now on", codec)
            try:
                from .store import DATA_DIR, atomic_write_json
                atomic_write_json(DATA_DIR / "chip_no_decode.json", sorted(self.no_chip))
            except Exception:
                pass
        return codec

    def _filter_help(self, name: str) -> str:
        return self._run("-h", f"filter={name}")

    async def _gpu_frames_test(self, s: dict, hw: str, W: int, H: int) -> str:
        """Run the whole chip-only chain on a short sample; "" if it works, else why not."""
        need = [f for f in ("deinterlace_vaapi", "scale_vaapi", "pad_vaapi") if f not in self.filters]
        if need:
            return f"this ffmpeg has no {', '.join(need)}"
        helptext = await asyncio.to_thread(self._filter_help, "scale_vaapi")
        if "force_original_aspect_ratio" not in helptext:
            return "this ffmpeg's scale_vaapi can't keep the picture's shape"
        self.scale_opts = ":force_original_aspect_ratio=decrease" + (
            ":force_divisible_by=2" if "force_divisible_by" in helptext else "")
        import tempfile
        fd, sample = tempfile.mkstemp(suffix=".ts", prefix="rerun-gpu-")
        os.close(fd)
        base = [self.ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-y"]
        tries = [
            # a 4:3 SD picture, made on the chip, like most old shows
            [*base, *self._hw_prefix(s, hw), "-f", "lavfi", "-i", f"testsrc2=s=720x480:r={FPS}", "-t", "2",
             "-vf", "format=nv12,hwupload", *self._video_codec(s, hw), "-f", "mpegts", sample],
            # all on the chip, as a plain piece plays
            [*base, *self._hw_prefix(s, hw, True, True), "-i", sample,
             "-vf", f"{self.gpu_fit(W, H)},{self.gpu_pad(W, H)}", *self._video_codec(s, hw), "-f", "null", "-"],
            # sized on the chip, drawn over by the processor, as a piece with a logo or banner plays
            [*base, *self._hw_prefix(s, hw, True, True), "-i", sample,
             "-vf", f"{self.gpu_fit(W, H)},hwdownload,format=nv12,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,setsar=1,"
                    f"fps={FPS},{self._vf_tail(hw)}", *self._video_codec(s, hw), "-f", "null", "-"],
        ]
        try:
            for args in tries:
                proc = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.DEVNULL,
                                                            stderr=asyncio.subprocess.PIPE)
                try:
                    _, err = await asyncio.wait_for(proc.communicate(), 30)
                except asyncio.TimeoutError:
                    proc.kill()
                    return "the test took too long"
                if proc.returncode:
                    return err.decode(errors="replace").strip()[-200:] or "the test failed"
            return ""
        except OSError as e:
            return str(e)
        finally:
            try:
                os.remove(sample)
            except OSError:
                pass

    def _vf_tail(self, hw: str) -> str:
        return "format=nv12,hwupload" if hw in ("vaapi", "vaapi_lp") else "format=yuv420p"

    def candidates(self, requested: str) -> list[str]:
        has_gpu = bool(glob.glob("/dev/dri/renderD*"))
        if requested == "auto":
            tries = ["vaapi", "vaapi_lp"] if has_gpu and "h264_vaapi" in self.encoders else []
        elif requested == "vaapi":
            tries = ["vaapi", "vaapi_lp"]
        else:
            tries = [requested]
        return list(dict.fromkeys([*tries, "none"]))

    async def self_test(self, s: dict) -> dict:
        """Try the chosen encoder for one second; fall back to plain software encoding if it fails."""
        requested = s.get("hwaccel") or "none"
        W, H = RESOLUTIONS.get(s.get("resolution"), RESOLUTIONS["720p"])
        status = {"requested": requested, "using": "none", "label": ENCODER_LABELS["none"], "ok": False, "message": ""}
        for hw in self.candidates(requested):
            args = [self.ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", *self._hw_prefix(s, hw),
                    "-f", "lavfi", "-i", f"testsrc2=s={W}x{H}:r={FPS}", "-t", "1",
                    "-vf", self._vf_tail(hw), *self._video_codec(s, hw), "-f", "null", "-"]
            try:
                proc = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.DEVNULL,
                                                            stderr=asyncio.subprocess.PIPE)
                _, err = await asyncio.wait_for(proc.communicate(), 30)
                ok = proc.returncode == 0
            except (OSError, asyncio.TimeoutError) as e:
                ok, err = False, str(e).encode()
            if ok:
                status.update(using=hw, label=ENCODER_LABELS[hw], ok=True)
                if hw == "none" and requested not in ("none", "auto"):
                    status["message"] = (f"{ENCODER_LABELS.get(requested, requested)} didn't work on this machine, so "
                                         "Rerun is using the processor instead. Run “rerun check-gpu” on the server to see why.")
                if hw != "none":
                    status["device"] = render_device(s.get("vaapi_device")) if hw != "nvenc" else ""
                break
            log.warning("Encoder test failed for %s: %s", hw, err.decode(errors="replace").strip()[-300:])
        if not status["ok"]:
            status["message"] = "ffmpeg couldn't encode video. Check that ffmpeg is installed."
        self.gpu_frames, self.gpu_why = False, ""
        if status["using"] in ("vaapi", "vaapi_lp"):
            why = await self._gpu_frames_test(s, status["using"], W, H)
            self.gpu_frames, self.gpu_why = not why, why
            if why:
                log.warning("Keeping pictures on the graphics chip didn't work, so the processor sizes them: %s", why)
            else:
                log.info("Decoding, sizing and encoding all on the graphics chip")
        status["gpu_frames"] = self.gpu_frames
        status["gpu_why"] = self.gpu_why
        self.encoder_status = status
        return status

    # ---- command lines ----------------------------------------------------------------
    def _input_pacing(self, burst: float | None) -> list[str]:
        if burst is None:  # a quick-start piece: made as fast as the machine can, not at play speed
            return []
        args = ["-re"]
        if self.has_burst and burst > 0:
            args += ["-readrate_initial_burst", f"{burst:.1f}"]
        return args

    def _audio_out(self, s: dict) -> list[str]:
        af = "aresample=async=1:first_pts=0"
        if s.get("even_volume", True):
            af += ",loudnorm=I=-18:TP=-2:LRA=11,aresample=48000"
        return ["-af", af, "-c:a", "aac", "-b:a", f"{int(s.get('audio_kbps') or 192)}k", "-ac", "2", "-ar", "48000"]

    def _ts_out(self, duration: float) -> list[str]:
        # flush_packets: hand each bit of picture on as soon as it's made, rather than in 32 KB lumps.
        return ["-t", f"{duration:.3f}", "-max_muxing_queue_size", "4096", "-flush_packets", "1",
                "-f", "mpegts", "pipe:1"]

    def media_cmd(self, src: str, offset: float, duration: float, s: dict, burst: float, has_audio: bool,
                  hw_decode: bool = True, overlay: dict | None = None, gpu: bool = False,
                  levels: tuple[int, int] | None = None) -> list[str]:
        """One piece of a show or commercial, as live TV. `overlay` can add the network's logo in the
        corner ("logo": a picture file) and the "Up next" banner ("banner": a picture file, shown from t0 to
        t1 seconds into the piece, fading in as it slides in from the left). Both sit inside the picture
        itself, before any side bars are added. `levels`: (black, white) the picture was measured to really
        go to, out of TV range though the file doesn't say so (see picture.py)."""
        hw = self.encoder_status.get("using") or "none"
        W, H = RESOLUTIONS.get(s.get("resolution"), RESOLUTIONS["720p"])
        ov = overlay or {}
        # `gpu`: the picture stays on the graphics chip from decoding to encoding where this machine can
        # (only live channels ask: they go back to the old way for a file it fails on)
        # a kind of video the chip can't decode (AV1 on chips before 2020's) is decoded by the processor:
        # tried on the chip, ffmpeg would sit there making nothing, and the channel would freeze
        hw_decode = hw_decode and self.chip_decodes(src)
        # A picture out of TV range (black 0 / white 255, or captured too hot) is brought to TV range (16-235),
        # or it plays blown out: by the processor. A file that says it's full range is converted by its tag;
        # one measured out of range (`levels`) has its own black and white moved to TV black and white.
        tagged = not levels and self.says_full_range(src)
        on_chip = gpu and self.full_gpu(src, hw_decode) and not (levels or tagged)
        args = [self.ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error",
                *self._hw_prefix(s, hw, hw_decode, on_chip)]
        args += self._input_pacing(burst)
        if src.startswith(("http://", "https://")):
            args += ["-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "5"]
        else:
            src = "file:" + src  # never let a file name be read as some other ffmpeg protocol
        if offset > 0.05:
            args += ["-ss", f"{offset:.3f}"]
        args += ["-t", f"{duration + 1:.3f}", "-i", src]
        n = 1
        if not has_audio:
            args += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
            audio, n = f"{n}:a:0", n + 1
        else:
            audio = "0:a:0"
        can = "overlay" in self.filters
        logo = ov.get("logo") if can and os.path.isfile(ov.get("logo") or "") else None
        # banners: "Up next", "After the break", promos; each {file, art, t0, t1, motion, place}
        banners = list(ov.get("banners") or [])
        if ov.get("banner"):  # the older single-banner form
            banners.append({"file": ov["banner"], "art": ov.get("banner_art"), "t0": ov.get("t0"), "t1": ov.get("t1"),
                            "motion": ov.get("motion"), "place": ov.get("place")})
        banners = [b for b in banners if can and os.path.isfile(b.get("file") or "")]
        fit = f"bwdif=mode=send_frame:parity=auto:deint=interlaced,scale={W}:{H}:force_original_aspect_ratio=decrease"
        if tagged:
            fit = fit.replace(f"scale={W}:{H}:", f"scale={W}:{H}:in_range=pc:out_range=tv:")
        elif levels:
            fit = f"{_to_tv_levels(*levels)},{fit}"
        tail = f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={FPS},{self._vf_tail(hw)}"
        if on_chip:  # sized on the chip; anything drawn over it is drawn by the processor, then sent back
            fit = f"{self.gpu_fit(W, H)},hwdownload,format=nv12"
        tpl = ov.get("template") if can and os.path.isfile((ov.get("template") or {}).get("file") or "") else None
        anims = [a for a in ov.get("anims") or [] if can and os.path.isfile(a.get("file") or a.get("bar") or "")]
        card = ov.get("card") if can and os.path.isfile((ov.get("card") or {}).get("file") or "") else None
        if not (logo or banners or tpl or anims or card):
            vf = f"{self.gpu_fit(W, H)},{self.gpu_pad(W, H)}" if on_chip else f"{fit},{tail}"
            args += ["-map", "0:v:0", "-vf", vf]
        else:
            graph, cur = [f"[0:v:0]{fit}[pic]"], "pic"
            if logo:  # a still picture, held for the whole piece
                args += ["-loop", "1", "-framerate", "5", "-i", "file:" + logo]
                right, under = ov.get("logo_at") or (0.045, 0.065)  # from the picture's edges
                graph.append(f"[{cur}][{n}:v:0]overlay=x=main_w-overlay_w-main_w*{right:.4f}:"
                             f"y=main_h-overlay_h-main_h*{under:.4f}:eof_action=repeat[pb]")
                cur, n = "pb", n + 1
            if card:  # a music video's credits: they cut on and off, with no fade
                args += ["-loop", "1", "-framerate", "5", "-i", "file:" + card["file"]]
                up = "+".join(f"between(t,{a:.2f},{b:.2f})" for a, b in card["times"])
                graph.append(f"[{cur}][{n}:v:0]overlay=x=main_w*{card['x']:.4f}:y=main_h*{card['y']:.4f}:eof_action=repeat:"
                             f"enable='{up}'[cr]")
                cur, n = "cr", n + 1
            for j, ban in enumerate(banners):
                a, b = float(ban.get("t0") or 0), float(ban.get("t1") or 0)
                rest = f"max(0,1-(t-{a:.2f})/0.45)"  # 1 when the banner appears, 0 once it's in place
                motion = ban.get("motion") or "left"  # each style comes on its own way, ending where it sits

                def moved(x, y):
                    if motion == "left":
                        return f"{x}-main_w*0.035*{rest}", y
                    if motion == "right":
                        return f"{x}+main_w*0.05*{rest}", y
                    if motion == "up":
                        return x, f"{y}+main_h*0.06*{rest}"
                    if motion == "rise":  # comes up from below the picture
                        return x, f"{y}+overlay_h*{rest}"
                    return x, y

                place = ban.get("place") or ""
                x, y = "main_w*0.055", "main_h*0.73"
                if place == "bottom":  # along the bottom edge of the picture
                    x, y = "main_w*0.012", "main_h-overlay_h"
                elif place == "edge":  # from the picture's very left edge; whatever's wider runs off the right
                    x, y = "0", "main_h-overlay_h"
                layers = [(ban["file"], *moved(x, y))]
                if ban.get("art") and os.path.isfile(ban["art"]):  # its artwork, near the picture's right edge
                    layers.append((ban["art"], *moved("main_w*0.95-overlay_w", "main_h-overlay_h-4")))
                for i, (pic, lx, ly) in enumerate(layers):
                    args += ["-loop", "1", "-framerate", "15", "-t", f"{duration + 1:.3f}", "-i", "file:" + pic]
                    graph.append(f"[{n}:v:0]format=rgba,fade=t=in:st={a:.2f}:d=0.4:alpha=1,"
                                 f"fade=t=out:st={b - 0.4:.2f}:d=0.4:alpha=1[ban{j}_{i}]")
                    graph.append(f"[{cur}][ban{j}_{i}]overlay=x='{lx}':y='{ly}':eval=frame:"
                                 f"enable='between(t,{a:.2f},{b:.2f})'[pn{j}_{i}]")
                    cur, n = f"pn{j}_{i}", n + 1
            if tpl or anims:
                if tpl:
                    n, cur = self._template(args, graph, tpl, cur, n, W, H, duration)
                else:
                    graph.append(f"[{cur}]pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={FPS}[full]")
                    cur = "full"
                for i, an in enumerate(anims):
                    draw = self._xmas if an.get("kind") == "xmas" else self._nick2009
                    n, cur = draw(args, graph, an, cur, n, duration, i)
                graph.append(f"[{cur}]{self._vf_tail(hw)}[v]")
            else:
                graph.append(f"[{cur}]{tail}[v]")
            args += ["-filter_complex", ";".join(graph), "-map", "[v]"]
        args += ["-map", audio, "-sn", "-dn", *self._video_codec(s, hw), *self._audio_out(s), *self._ts_out(duration)]
        return args

    def _template(self, args: list, graph: list, tpl: dict, cur: str, n: int, W: int, H: int,
                  duration: float) -> tuple[int, str]:
        """Your own "Up next" template, laid over the whole picture (after the side bars), its green or
        black made see-through. With a window, the show squeezes into it while the template plays."""
        a, b = float(tpl["t0"]), float(tpl["t1"])
        pad_tail = f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={FPS}"
        if tpl.get("window"):  # the picture itself (no side bars) is what squeezes into the window
            graph.append(f"[{cur}]split=3[p1][p2][p3]")
            graph.append(f"[p1]{pad_tail}[full]")
        else:
            graph.append(f"[{cur}]{pad_tail}[full]")
        if tpl.get("video"):
            args += ["-i", "file:" + tpl["file"]]
            src = f"[{n}:v:0]setpts=PTS+{a:.3f}/TB,"
        else:
            args += ["-loop", "1", "-framerate", "15", "-t", f"{duration + 1:.3f}", "-i", "file:" + tpl["file"]]
            src = f"[{n}:v:0]"
        n += 1
        key = tpl.get("key") or "0x00ff00"
        tw, th = int(tpl.get("w") or W), int(tpl.get("h") or H)
        sc = min(W / tw, H / th)
        fw, fh = int(tw * sc) // 2 * 2, int(th * sc) // 2 * 2
        ox, oy = (W - fw) // 2, (H - fh) // 2
        # a few pixels off each edge first: video templates often have a darker line of green along an edge
        # (from how they were encoded) that the key would leave showing as a thin green line
        trim = "crop=iw-6:ih-6:3:3,"
        if tpl.get("how") == "black":
            graph.append(f"{src}{trim}colorkey={key}:0.08:0.05,scale={fw}:{fh},format=rgba,"
                         f"pad={W}:{H}:{ox}:{oy}:color=0x00000000[tk]")
        else:  # keyed at full size, so the edges come out clean
            graph.append(green_key(f"{src}{trim}scale={fw}:{fh},", "[tk0]"))
            graph.append(f"[tk0]format=rgba,pad={W}:{H}:{ox}:{oy}:color=0x00000000[tk]")
        on = f"enable='between(t,{a:.2f},{b:.2f})'"
        if tpl.get("window"):
            wx, wy, ww, wh = tpl["window"]
            sw, shh = int(fw * ww) // 2 * 2, int(fh * wh) // 2 * 2
            sx, sy = ox + int(fw * wx), oy + int(fh * wy)
            # the show fills the window (trimmed a little if the shapes differ); the black behind it is
            # made from the show's own frames, so it ends when the show does
            graph.append(f"[p2]scale={sw}:{shh}:force_original_aspect_ratio=increase,crop={sw}:{shh}[sq]")
            graph.append(f"[p3]{pad_tail},drawbox=x=0:y=0:w=iw:h=ih:color=black:t=fill[bg]")
            graph.append(f"[bg][sq]overlay=x={sx}:y={sy}[bs]")
            graph.append(f"[bs][tk]overlay=0:0:eof_action=pass[sqc]")
            graph.append(f"[full][sqc]overlay=0:0:{on}[tp]")
        else:
            graph.append(f"[full][tk]overlay=0:0:eof_action=pass:{on}[tp]")
        cur = "tp"
        if tpl.get("title_png"):
            args += ["-loop", "1", "-framerate", "5", "-i", "file:" + tpl["title_png"]]
            tx, ty = ox + int(fw * tpl["title_x"]), oy + int(fh * tpl["title_y"])
            graph.append(f"[{cur}][{n}:v:0]overlay=x={tx}:y={ty}:eof_action=repeat:{on}[tt]")
            n, cur = n + 1, "tt"
        return n, cur

    def still_cmd(self, png: str, duration: float, s: dict, burst: float | None, bg: str | None = None,
                  bg_audio: bool = False) -> list[str]:
        """A drawn card (a trivia question) as a piece of live TV: on its own with a slow camera move, or
        laid over a background clip or picture (looped, with the clip's own sound)."""
        hw = self.encoder_status.get("using") or "none"
        W, H = RESOLUTIONS.get(s.get("resolution"), RESOLUTIONS["720p"])
        args = [self.ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", *self._hw_prefix(s, hw)]
        args += self._input_pacing(burst)
        fit = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,fps={FPS}"
        if bg and os.path.isfile(bg):
            still_bg = bg.lower().endswith((".png", ".jpg", ".jpeg", ".webp"))
            args += (["-loop", "1", "-framerate", "30", "-i", "file:" + bg] if still_bg
                     else ["-stream_loop", "-1", "-i", "file:" + bg])
            args += ["-loop", "1", "-framerate", "30", "-i", "file:" + png]
            graph = (f"[0:v:0]{fit}[b];[1:v:0]format=rgba,scale={W}:{H},fade=t=in:st=0.2:d=0.5:alpha=1[c];"
                     f"[b][c]overlay=0:0,{self._vf_tail(hw)}[v]")
            audio_in = 2
            if bg_audio and not still_bg:
                audio = "0:a:0"
            else:
                args += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
                audio = f"{audio_in}:a:0"
        else:
            args += ["-loop", "1", "-framerate", "30", "-i", "file:" + png]
            args += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
            d = max(1.0, duration)
            # a slow drift across a slightly bigger picture, the way the card would have moved on air
            graph = (f"[0:v:0]scale={int(W * 1.06) // 2 * 2}:{int(H * 1.06) // 2 * 2},"
                     f"crop={W}:{H}:x='(iw-ow)*t/{d:.2f}':y='(ih-oh)/2',setsar=1,fps={FPS},"
                     f"fade=t=in:st=0:d=0.3,{self._vf_tail(hw)}[v]")
            audio = "1:a:0"
        args += ["-filter_complex", graph, "-map", "[v]", "-map", audio, *self._video_codec(s, hw),
                 *self._audio_out(s), *self._ts_out(duration)]
        return args

    def _nick2009(self, args: list, graph: list, an: dict, cur: str, n: int, duration: float, i: int) -> tuple[int, str]:
        """Nickelodeon's 2009-2011 "Up next", animated as the original moved (measured at 60 frames a second):
        the bar slides in from the right (0.3 s); the show's name, then UP NEXT, drop in from above, seen only
        inside the bar; the character pops up from below with a little overshoot; at the end the character
        drops away, the lettering rises out, and the bar slides off to the left. `an` is from
        images.nick2009_layers, plus "t0" (when it starts, in this piece's time) and "len" (how long)."""
        t0, L = float(an["t0"]), float(an["len"])
        T = f"(t-{t0:.3f})"

        def p(a, b):  # 0 before a, 1 after b, in between: how far along, in the animation's own time
            return f"clip(({T}-{a:.3f})/{b - a:.3f},0,1)"

        def ease_out(x):
            return f"(1-pow(1-{x},2))"

        def ease_in(x):
            return f"pow({x},2)"

        def back_out(x):  # overshoots a little, then settles
            return f"(1+2.70158*pow({x}-1,3)+1.70158*pow({x}-1,2))"

        files = ["bar", "label", "name", "shadow"] + (["char"] if an.get("char") else [])
        idx = {}
        # the layers last only until the animation is over; after that the picture passes straight through
        # (eof_action=pass below) instead of the layers being stacked up, unseen, for the rest of the piece
        last = min(duration + 1, t0 + L + 0.5)
        for f in files:
            args += ["-loop", "1", "-framerate", "30", "-t", f"{last:.3f}", "-i", "file:" + an[f]]
            idx[f], n = n, n + 1
        W, ly = an["W"], an["layer_y"]
        dl, dn = an["label_drop"], an["name_drop"]
        y_label = f"-{dl}*(1-{ease_out(p(0.35, 0.55))})-{dl}*{ease_in(p(L - 0.96, L - 0.80))}"
        y_name = f"-{dn}*(1-{ease_out(p(0.30, 0.42))})-{dn}*{ease_in(p(L - 0.93, L - 0.76))}"
        x_bar = f"{W}*(1-{p(0, 0.30)})-{W}*{p(L - 0.69, L - 0.22)}"
        g = f"n9{i}"
        graph.append(f"[{idx['bar']}:v:0]format=rgba,split[{g}b][{g}bm]")
        graph.append(f"[{g}bm]alphaextract[{g}m]")
        graph.append(f"[{g}b][{idx['label']}:v:0]overlay=x=0:y='{y_label}':eval=frame[{g}1]")
        graph.append(f"[{g}1][{idx['name']}:v:0]overlay=x=0:y='{y_name}':eval=frame[{g}2]")
        graph.append(f"[{g}2][{idx['shadow']}:v:0]overlay=0:0,format=rgba[{g}3]")
        graph.append(f"[{g}3][{g}m]alphamerge[{g}grp]")
        on = f"enable='between(t,{t0:.3f},{t0 + L:.3f})'"
        graph.append(f"[{cur}][{g}grp]overlay=x='{x_bar}':y={ly}:eval=frame:eof_action=pass:{on}[{g}o]")
        cur = f"{g}o"
        if an.get("char"):
            rise = an["char_rise"]
            y_char = (f"{an['char_y']}+{rise}*(1-{back_out(p(0.70, 0.95))})+{rise}*{ease_in(p(L - 1.23, L - 1.03))}")
            graph.append(f"[{cur}][{idx['char']}:v:0]overlay=x={an['char_x']}:y='{y_char}':eval=frame:"
                         f"eof_action=pass:{on}[{g}c]")
            cur = f"{g}c"
        return n, cur

    def _xmas(self, args: list, graph: list, an: dict, cur: str, n: int, duration: float, i: int) -> tuple[int, str]:
        """The Christmas Channel's "Up next" (xmaslook.py): a clip made beforehand, its picture above and its
        see-through-ness (white: solid) below, laid along the bottom of the picture. One clip, one overlay: nothing
        here waits for anything else, so nothing here can hold the stream up."""
        W, G, g = an["W"], an["G"], f"xm{i}"
        t0, t1 = float(an["t0"]), float(an["t0"]) + float(an["len"])
        args += ["-i", "file:" + an["file"]]
        graph.append(f"[{n}:v:0]setpts=PTS-STARTPTS+{t0:.3f}/TB,split[{g}a][{g}b]")
        graph.append(f"[{g}a]crop={W}:{G}:0:0[{g}c]")
        graph.append(f"[{g}b]crop={W}:{G}:0:{G},extractplanes=y[{g}m]")
        graph.append(f"[{g}c][{g}m]alphamerge[{g}k]")
        graph.append(f"[{cur}][{g}k]overlay=x=0:y=main_h-{G}:eof_action=pass:enable='between(t,{t0:.3f},{t1:.3f})'[{g}o]")
        return n + 1, f"{g}o"

    def ident_cmd(self, png: str, duration: float, s: dict, burst: float | None) -> list[str]:
        """A station ID (images.station_id) as a piece of live TV: it fades up from black, drifts slowly
        closer, and fades back down, in silence."""
        hw = self.encoder_status.get("using") or "none"
        W, H = RESOLUTIONS.get(s.get("resolution"), RESOLUTIONS["720p"])
        d = max(0.5, duration)
        fade = min(0.4, d / 4)
        args = [self.ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", *self._hw_prefix(s, hw)]
        args += self._input_pacing(burst)
        args += ["-loop", "1", "-framerate", str(FPS), "-i", "file:" + png]
        args += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
        graph = (f"[0:v:0]scale=w='trunc({W}*(1+0.04*t/{d:.2f})/2)*2':h=-2:eval=frame,crop={W}:{H},setsar=1,fps={FPS},"
                 f"fade=t=in:st=0:d={fade:.2f},fade=t=out:st={max(0.0, d - fade):.2f}:d={fade:.2f},"
                 f"{self._vf_tail(hw)}[v]")
        args += ["-filter_complex", graph, "-map", "[v]", "-map", "1:a:0", *self._video_codec(s, hw),
                 "-c:a", "aac", "-b:a", f"{int(s.get('audio_kbps') or 192)}k", "-ac", "2", "-ar", "48000",
                 *self._ts_out(duration)]
        return args

    def slate_cmd(self, text_file: str | None, duration: float, s: dict, burst: float) -> list[str]:
        hw = self.encoder_status.get("using") or "none"
        W, H = RESOLUTIONS.get(s.get("resolution"), RESOLUTIONS["720p"])
        args = [self.ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", *self._hw_prefix(s, hw)]
        args += [*self._input_pacing(burst), "-f", "lavfi", "-i", f"color=c=0x0f172a:s={W}x{H}:r={FPS}"]
        args += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
        vf = ""
        if text_file and self.font and "drawtext" in self.filters:
            vf = (f"drawtext=fontfile={filter_escape(self.font)}:textfile={filter_escape(text_file)}:"
                  f"expansion=none:fontcolor=white:fontsize={H // 16}:line_spacing={H // 40}:"
                  f"x=(w-text_w)/2:y=(h-text_h)/2,")
        args += ["-map", "0:v:0", "-map", "1:a:0", "-vf", vf + self._vf_tail(hw), *self._video_codec(s, hw),
                 "-c:a", "aac", "-b:a", f"{int(s.get('audio_kbps') or 192)}k", "-ac", "2", "-ar", "48000",
                 *self._ts_out(duration)]
        return args

    def joiner_cmd(self, list_url: str, service_name: str, ts_offset: float = 0.0) -> list[str]:
        # ts_offset keeps timestamps moving forward if a channel's joiner ever has to restart.
        offset = ["-output_ts_offset", f"{ts_offset:.3f}"] if ts_offset > 0 else []
        return [
            self.ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error",
            # Every piece is in the same known format, so there's no need to study the first one for
            # seconds before starting; this gets the picture to the player sooner.
            "-probesize", "500000", "-analyzeduration", "500000",
            "-f", "concat", "-safe", "0", "-protocol_whitelist", "file,http,tcp",
            "-i", list_url,
            "-map", "0:v:0", "-map", "0:a:0", "-c", "copy", *offset,
            "-metadata", "service_provider=Rerun", "-metadata", f"service_name={service_name}",
            "-mpegts_pmt_start_pid", "4096", "-mpegts_start_pid", "256",  # streaming.py looks for these
            "-f", "mpegts", "pipe:1",
        ]

    def blank_cmd(self, duration: float, s: dict) -> list[str]:
        """A plain dark screen with silence: the last-resort piece when nothing else will play."""
        return self.slate_cmd(None, duration, s, 0)
