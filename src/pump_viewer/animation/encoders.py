"""Frame sinks for animation export (V1 stage 8): MP4 (FFmpeg/H.264), GIF, PNG sequence.

FFmpeg is optional. Search order: explicit user path -> binary shipped with the
application (pump_viewer/bin or the frozen bundle) -> PATH. Nothing is downloaded.
Every sink writes to a temporary name and publishes the final name only on
success (`finish`); `abort` removes partial output. Frames are streamed, never
accumulated in RAM.
"""
from __future__ import annotations
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import numpy as np


class EncoderError(RuntimeError):
    pass


def _bundled_candidates():
    here = Path(__file__).resolve().parents[1]
    names = ('ffmpeg.exe', 'ffmpeg') if os.name == 'nt' else ('ffmpeg',)
    roots = [here / 'bin']
    if getattr(sys, '_MEIPASS', None):
        roots.insert(0, Path(sys._MEIPASS))
    return [r / n for r in roots for n in names]


def find_ffmpeg(user_path=None):
    """(path or None, source) following the documented search order."""
    if user_path:
        p = Path(user_path)
        return (str(p), 'user') if p.is_file() and os.access(p, os.X_OK) else (None, 'user path not executable')
    for c in _bundled_candidates():
        if c.is_file() and os.access(c, os.X_OK):
            return str(c), 'bundled'
    p = shutil.which('ffmpeg')
    if p:
        return p, 'PATH'
    if sys.platform == 'darwin':
        for candidate in ('/opt/homebrew/bin/ffmpeg','/usr/local/bin/ffmpeg','/opt/local/bin/ffmpeg'):
            if Path(candidate).is_file() and os.access(candidate,os.X_OK):
                return candidate, 'macOS installed encoder'
    return None, 'not found'


def probe_h264(ffmpeg, timeout=20):
    """Short real encode (8 black frames) to prove libx264 + yuv420p work before a long render."""
    if not ffmpeg:
        return False, 'FFmpeg not found'
    try:
        r = subprocess.run([ffmpeg, '-hide_banner', '-loglevel', 'error', '-f', 'lavfi', '-i',
                            'color=c=black:s=64x64:r=8:d=1', '-frames:v', '8', '-c:v', 'libx264',
                            '-pix_fmt', 'yuv420p', '-f', 'null', '-'],
                           capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f'FFmpeg probe failed: {exc}'
    if r.returncode != 0:
        return False, 'H.264 encoder (libx264) unavailable: ' + (r.stderr.strip().splitlines() or ['?'])[-1]
    return True, 'libx264 OK'


def mp4_available(user_path=None):
    path, source = find_ffmpeg(user_path)
    ok, msg = probe_h264(path) if path else (False, f'FFmpeg {source}')
    return ok, path, source, msg


class _Sink:
    def __init__(self, output, width, height, fps):
        self.output = Path(output); self.width, self.height, self.fps = int(width), int(height), int(fps)
        self.frames = 0
        self.output.parent.mkdir(parents=True, exist_ok=True)

    def info(self):
        return {}


class Mp4Sink(_Sink):
    """Raw RGB frames piped to FFmpeg; constant frame rate, H.264, yuv420p, faststart, no audio."""
    def __init__(self, output, width, height, fps, *, ffmpeg, crf=19, preset='medium'):
        super().__init__(output, width, height, fps)
        if not ffmpeg:
            raise EncoderError('MP4 needs FFmpeg with H.264; choose GIF or PNG sequence')
        self.tmp = self.output.with_name(self.output.name + '.partial.mp4')
        self.args = [ffmpeg, '-hide_banner', '-loglevel', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24',
                     '-s', f'{self.width}x{self.height}', '-r', str(self.fps), '-i', '-', '-an',
                     '-c:v', 'libx264', '-preset', preset, '-crf', str(crf), '-pix_fmt', 'yuv420p',
                     '-r', str(self.fps), '-fps_mode', 'cfr', '-movflags', '+faststart', str(self.tmp)]
        self.crf, self.preset, self.ffmpeg = crf, preset, ffmpeg
        self.proc = subprocess.Popen(self.args, stdin=subprocess.PIPE, stderr=subprocess.PIPE)

    def write(self, rgb):
        rgb = np.ascontiguousarray(rgb[..., :3], dtype=np.uint8)
        if rgb.shape != (self.height, self.width, 3):
            raise EncoderError(f'frame {rgb.shape} != {(self.height, self.width, 3)}')
        try:
            self.proc.stdin.write(rgb.tobytes())
        except (BrokenPipeError, OSError):
            err = self.proc.stderr.read().decode(errors='replace') if self.proc.stderr else ''
            raise EncoderError('FFmpeg stopped: ' + err.strip()[-400:])
        self.frames += 1

    def finish(self, cancel=None):
        self.proc.stdin.close()
        while True:                              # EXP-06: encoding can be cancelled; FFmpeg is then killed
            try:
                rc = self.proc.wait(timeout=0.1)
                break
            except subprocess.TimeoutExpired:
                if cancel is not None and cancel('encode'):
                    from .exporter import ExportCancelled
                    raise ExportCancelled('encode')
        err = self.proc.stderr.read().decode(errors='replace')
        self.proc.stderr.close()
        if rc != 0 or not self.tmp.is_file():
            self.tmp.unlink(missing_ok=True)
            raise EncoderError(f'FFmpeg failed ({rc}): {err.strip()[-400:]}')
        os.replace(self.tmp, self.output)
        return self.output

    def abort(self):
        try:
            if self.proc.stdin and not self.proc.stdin.closed:
                self.proc.stdin.close()
        except OSError:
            pass
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait()                         # no FFmpeg child survives a cancel
        try:
            if self.proc.stderr and not self.proc.stderr.closed:
                self.proc.stderr.close()         # Windows: release the pipe handle
        except OSError:
            pass
        self.tmp.unlink(missing_ok=True)

    def info(self):
        return dict(encoder='ffmpeg', ffmpeg=self.ffmpeg, codec='h264 (libx264)', pix_fmt='yuv420p',
                    crf=self.crf, preset=self.preset, faststart=True, audio=None, frame_rate='constant')


def gif_delays_cs(n_frames, fps):
    """Per-frame delays in 1/100 s whose running sum tracks i/fps (no drift)."""
    edges = [round(i * 100 / fps) for i in range(n_frames + 1)]
    return [max(edges[i + 1] - edges[i], 1) for i in range(n_frames)]


class GifSink(_Sink):
    """Disk-cached frames, one global 255-colour palette (median cut over 3 sample frames),
    no dithering (no flicker), delays distributed in centiseconds."""
    def __init__(self, output, width, height, fps):
        super().__init__(output, width, height, fps)
        self.dir = Path(tempfile.mkdtemp(prefix='pv_gif_', dir=str(self.output.parent)))

    def write(self, rgb):
        from PIL import Image
        Image.fromarray(np.ascontiguousarray(rgb[..., :3], dtype=np.uint8)).save(
            self.dir / f'{self.frames:06d}.png', compress_level=1)
        self.frames += 1

    def finish(self, cancel=None):
        from PIL import Image
        n = self.frames
        if n == 0:
            self.abort(); raise EncoderError('no frames')
        files = [self.dir / f'{i:06d}.png' for i in range(n)]
        picks = sorted({0, n // 2, n - 1})
        sample = []
        for i in picks:
            with Image.open(files[i]) as im:
                sample.append(np.asarray(im.convert('RGB')))
        strip = Image.fromarray(np.concatenate(sample, axis=0))
        palette = strip.quantize(colors=255, method=Image.Quantize.MEDIANCUT)
        def frames():
            for k, f in enumerate(files[1:], start=2):
                if cancel is not None and cancel('finalize', k):     # EXP-06: GIF finalisation
                    from .exporter import ExportCancelled
                    raise ExportCancelled('finalize')
                with Image.open(f) as im:                            # close every frame file (Windows)
                    q = im.convert('RGB').quantize(palette=palette, dither=Image.Dither.NONE)
                yield q
        with Image.open(files[0]) as im:
            first = im.convert('RGB').quantize(palette=palette, dither=Image.Dither.NONE)
        self.delays = gif_delays_cs(n, self.fps)
        tmp = self.output.with_name(self.output.name + '.partial.gif')
        first.save(tmp, save_all=True, append_images=frames(), duration=[d * 10 for d in self.delays],
                   loop=0, optimize=False, disposal=1)
        os.replace(tmp, self.output)
        shutil.rmtree(self.dir, ignore_errors=True)
        with Image.open(self.output) as im:
            self.stored = im.n_frames
        return self.output

    def abort(self):
        shutil.rmtree(self.dir, ignore_errors=True)
        self.output.with_name(self.output.name + '.partial.gif').unlink(missing_ok=True)

    def info(self):
        return dict(encoder='pillow-gif', palette='global 255 colours, median cut of first/middle/last frame',
                    dither=None, delay_unit='1/100 s', delays_cs_sum=sum(getattr(self, 'delays', [])),
                    rendered_frames=self.frames, stored_gif_frames=getattr(self, 'stored', None),
                    note='GIF stores delays in 1/100 s; 24/30 FPS use alternating delays (no drift). '
                         'Pillow stores runs of identical consecutive frames once with the summed delay, '
                         'so stored_gif_frames can be < rendered_frames with identical playback timing')


class PngSink(_Sink):
    """frame_000001.png … written straight to disk in `<dir>.partial`, renamed on success."""
    def __init__(self, output, width, height, fps):
        super().__init__(output, width, height, fps)
        self.tmp = self.output.with_name(self.output.name + '.partial')
        if self.output.exists():
            raise EncoderError(f'{self.output} already exists')
        shutil.rmtree(self.tmp, ignore_errors=True); self.tmp.mkdir(parents=True)
        self.manifest_frames = []

    def write(self, rgb):
        from PIL import Image
        self.frames += 1
        Image.fromarray(np.ascontiguousarray(rgb[..., :3], dtype=np.uint8)).save(
            self.tmp / f'frame_{self.frames:06d}.png', compress_level=3)

    def finish(self, cancel=None):
        if cancel is not None and cancel('finalize'):        # EXP-06: before the sequence is published
            from .exporter import ExportCancelled
            raise ExportCancelled('finalize')
        if self.output.exists():
            # keep the previous sequence (never deleted): renamed next to the new one
            import time as _t
            os.replace(self.output, self.output.with_name(self.output.name + _t.strftime('.previous-%Y%m%d-%H%M%S')))
        os.replace(self.tmp, self.output)
        return self.output

    def abort(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def info(self):
        return dict(encoder='png-sequence', pattern='frame_%06d.png', first=1, last=self.frames)


def make_sink(spec, ffmpeg=None):
    if spec.fmt == 'mp4':
        return Mp4Sink(spec.output, spec.width, spec.height, spec.fps, ffmpeg=ffmpeg, crf=spec.crf)
    if spec.fmt == 'gif':
        return GifSink(spec.output, spec.width, spec.height, spec.fps)
    return PngSink(spec.output, spec.width, spec.height, spec.fps)
