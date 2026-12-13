"""Generate original test media locally for the HookLab quick start."""

from math import exp, pi, sin
from pathlib import Path
import shutil
import struct
import subprocess
from tempfile import TemporaryDirectory
import wave

ROOT = Path(__file__).resolve().parents[1]
SONG = ROOT / "assets" / "songs" / "hooklab-demo.mp3"
BACKGROUND = ROOT / "assets" / "backgrounds" / "night" / "hooklab-demo.mp4"


def main():
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SystemExit("Instalează FFmpeg și adaugă-l în PATH.")
    SONG.parent.mkdir(parents=True, exist_ok=True)
    BACKGROUND.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as temp:
        if not SONG.exists():
            source = Path(temp) / "demo.wav"
            sample_rate = 22050
            chords = ((130.81, 155.56, 196.00), (103.83, 130.81, 155.56),
                      (155.56, 196.00, 233.08), (116.54, 146.83, 174.61))
            with wave.open(str(source), "wb") as track:
                track.setparams((1, 2, sample_rate, 0, "NONE", "not compressed"))
                for second in range(48):
                    chord = chords[(second // 2) % len(chords)]
                    intensity = .7 if second < 16 else 1.0 if second < 34 else .82
                    samples = bytearray()
                    for index in range(sample_rate):
                        t = second + index / sample_rate
                        beat = t % .5
                        bass = sin(2 * pi * 52 * beat) * exp(-beat * 18)
                        harmony = sum(sin(2 * pi * tone * t) for tone in chord)
                        envelope = min(1.0, t * 5, (48 - t) * 5)
                        samples.extend(struct.pack("<h", int(28000 * (bass * .32 + harmony * .065) *
                                                              intensity * envelope)))
                    track.writeframes(samples)
            subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-n", "-i", str(source),
                            "-c:a", "libmp3lame", "-q:a", "3", str(SONG)], check=True)
    if not BACKGROUND.exists():
        subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-n", "-f", "lavfi",
                        "-i", "gradients=s=540x960:r=30:c0=0x10243d:c1=0x663462:c2=0xca9050:n=3:speed=0.07",
                        "-t", "8", "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                        "-movflags", "+faststart", str(BACKGROUND)], check=True)
    print("Audio:", SONG.relative_to(ROOT))
    print("Fundal:", BACKGROUND.relative_to(ROOT))


if __name__ == "__main__":
    main()
