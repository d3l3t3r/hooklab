"""Teste pentru versuri lowercase, sincronizare karaoke/beatcut și aliniere lyrics.txt."""

import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np

from app import beatcut, history, hooks, lyrics, lyrics_web, pipeline, render, server, shazam_id


def _parse_ass_time(stamp):
    h, m, rest = stamp.split(":")
    s, cs = rest.split(".")
    return int(h) * 360000 + int(m) * 6000 + int(s) * 100 + int(cs)


def _dialogue_lines(ass_text):
    return [line for line in ass_text.splitlines() if line.startswith("Dialogue:")]


class LowercaseAndKaraokeSyncTests(unittest.TestCase):
    def test_karaoke_is_strictly_lowercase_with_diacritics_and_hyphens(self):
        words = [
            {"word": "Te", "start": 10.0, "end": 10.4},
            {"word": "Rog,", "start": 10.4, "end": 10.8},
            {"word": "Să-Mi", "start": 10.8, "end": 11.2},
            {"word": "Spui", "start": 11.2, "end": 11.6},
            {"word": "„Și”!", "start": 11.6, "end": 12.0},
            {"word": "N-Am", "start": 12.1, "end": 12.5},
            {"word": "Don't...", "start": 12.5, "end": 12.9},
            {"word": "Întoarce-Te,", "start": 12.9, "end": 13.5},
        ]
        ass = render._karaoke(words, 10.0, 10.0, font="montserrat")
        dialogues = _dialogue_lines(ass)
        self.assertTrue(dialogues)
        for line in dialogues:
            text_part = line.split(",", 9)[9]
            visible = re.sub(r"\{[^}]*\}", "", text_part)
            self.assertEqual(visible, visible.lower(), f"Majuscule detectate în: {visible}")
            self.assertFalse(re.search(r"[.,;:!?„”“\"']", visible.replace("don't", "dont")))
        joined = " ".join(re.sub(r"\{[^}]*\}", "", line.split(",", 9)[9]) for line in dialogues)
        for expected in ("să-mi", "și", "n-am", "don't", "întoarce-te"):
            self.assertIn(expected, joined)

    def test_beatcut_first_line_is_lowercase_and_clean(self):
        words = [
            {"word": "„Toate", "start": 1.0, "end": 1.4},
            {"word": "Sărutările,", "start": 1.4, "end": 1.9},
            {"word": "N-Au", "start": 1.9, "end": 2.3},
            {"word": "Încetat!”", "start": 2.3, "end": 2.9},
        ]
        line = beatcut._first_line(words)
        self.assertEqual(line, "toate sărutările n-au încetat")

    def test_karaoke_no_last_word_cutoff_no_overlap_and_zero_kf_drift(self):
        # Date reale din 20261212_200427 Hook 1 (anterior reteza 5 din 6 rânduri cu 8–20 cs)
        words = [
            {"word": "le", "start": 114.70, "end": 116.08},
            {"word": "spăl", "start": 116.08, "end": 116.34},
            {"word": "la", "start": 116.34, "end": 116.46},
            {"word": "90", "start": 116.46, "end": 116.94},
            {"word": "de", "start": 116.94, "end": 117.26},
            {"word": "grade", "start": 117.26, "end": 117.60},
            {"word": "Te", "start": 117.60, "end": 118.82},
            {"word": "rog", "start": 118.82, "end": 119.28},
            {"word": "să", "start": 119.28, "end": 119.34},
            {"word": "nu", "start": 119.34, "end": 119.56},
            {"word": "te", "start": 119.56, "end": 119.72},
            {"word": "mai", "start": 119.72, "end": 119.98},
            {"word": "întorci", "start": 119.98, "end": 120.54},
            {"word": "de", "start": 120.54, "end": 120.74},
            {"word": "uite,", "start": 120.74, "end": 121.26},
            {"word": "cu", "start": 121.38, "end": 122.10},
            {"word": "o", "start": 122.10, "end": 122.26},
            {"word": "mie", "start": 122.26, "end": 122.60},
            {"word": "de", "start": 122.60, "end": 122.80},
            {"word": "rotații", "start": 122.80, "end": 123.40},
            {"word": "pe", "start": 123.40, "end": 123.56},
            {"word": "minut", "start": 123.56, "end": 123.88},
            {"word": "Toate", "start": 123.88, "end": 125.08},
            {"word": "săruturile", "start": 125.08, "end": 125.88},
        ]
        ass = render._karaoke(words, 114.47, 11.71)
        dialogues = _dialogue_lines(ass)
        self.assertGreaterEqual(len(dialogues), 4)

        prev_end = 0
        for line in dialogues:
            fields = line.split(",", 9)
            start_cs = _parse_ass_time(fields[1])
            end_cs = _parse_ass_time(fields[2])
            body = fields[9]
            self.assertGreaterEqual(start_cs, prev_end, "Două rânduri se suprapun pe ecran!")
            self.assertGreater(end_cs, start_cs)
            durations = [int(v) for v in re.findall(r"\\kf?(\d+)", body)]
            self.assertTrue(durations)
            # Ultimul cuvânt trebuie să se termine cel târziu la end_cs (niciodată retezat!)
            self.assertLessEqual(start_cs + sum(durations), end_cs)
            # Nicio literă mare în textul vizibil
            visible = re.sub(r"\{[^}]*\}", "", body)
            self.assertEqual(visible, visible.lower())
            prev_end = end_cs

        # Primul cuvânt „le” (1.38 s brut) trebuie clampat la < 0.80 s pentru a nu porni pe pauză
        first_kf = int(re.search(r"\\kf(\d+)", dialogues[0]).group(1))
        self.assertLess(first_kf, 80)

    def test_ffmpeg_sync_flags_in_render_and_beatcut(self):
        captured = []
        job = {
            "song": "assets/songs/hackstage.mp3",
            "font": "montserrat",
            "beats": [10.0, 10.5, 11.0, 11.5, 12.0, 12.5, 13.0],
            "hooks": [{
                "index": 0, "label": "Refren", "start": 10.0, "end": 20.0, "duration": 10.0,
                "has_vocals": True,
                "words": [{"word": "Salut", "start": 10.5, "end": 11.0}],
            }],
        }

        def fake_encode(cmd, dest):
            captured.append(cmd)

        with patch.object(render, "encode", side_effect=fake_encode), \
             patch.object(render, "check_clip", return_value=None):
            render.render_clip(job, 0, "karaoke", "outputs/dummy.mp4", ["assets/backgrounds/sad/sad_01.mp4"])

        cmd = captured[0]
        song_i = cmd.index("assets/songs/hackstage.mp3")
        # Nu trebuie să existe -ss imediat înainte de -i <song>
        self.assertNotEqual(cmd[song_i - 2], "-ss")
        vf = cmd[cmd.index("-vf") + 1]
        self.assertTrue(vf.startswith("setpts=PTS-STARTPTS,"))
        self.assertLess(vf.index("setpts=PTS-STARTPTS"), vf.index("fps=30"))
        self.assertLess(vf.index("setpts=PTS-STARTPTS"), vf.index("subtitles="))
        af = cmd[cmd.index("-af") + 1]
        self.assertIn("atrim=start=10.000:duration=10.000,asetpts=PTS-STARTPTS", af)

        captured.clear()
        with patch.object(render, "encode", side_effect=fake_encode), \
             patch.object(render, "check_clip", return_value=None), \
             patch.object(beatcut, "_duration_at", return_value=12.0):
            beatcut.render_beatcut(job, 0, "outputs/dummy_bc.mp4", ["assets/backgrounds/sad/sad_01.mp4"])
        bc_cmd = captured[0]
        bc_song_i = bc_cmd.index("assets/songs/hackstage.mp3")
        self.assertNotEqual(bc_cmd[bc_song_i - 2], "-ss")
        fc = bc_cmd[bc_cmd.index("-filter_complex") + 1]
        self.assertIn("atrim=start=10.000:duration=10.000,asetpts=PTS-STARTPTS", fc)


class LyricsAlignmentAndHooksTests(unittest.TestCase):
    def test_apply_lyrics_fixes_replace_blocks_and_interpolates_timestamps(self):
        # 1-la-1 replace + multi-word replace (2 cuvinte auzite -> 3 cuvinte reale) între ancore
        lyric = ["am", "zidit", "o", "dragoste", "din", "ură", "și", "greșeli"]
        heard = [
            {"word": "Am", "start": 1.0, "end": 1.2},
            {"word": "zidit-o,", "start": 1.2, "end": 1.9},
            {"word": "dracoste", "start": 1.9, "end": 2.5},
            {"word": "din", "start": 2.5, "end": 2.7},
            {"word": "urâși", "start": 2.7, "end": 3.1},
            {"word": "și", "start": 3.1, "end": 3.3},
            {"word": "greșeli", "start": 3.3, "end": 3.9},
        ]
        fixed = lyrics._apply_lyrics(heard, lyric, [lyrics._norm(w) for w in lyric])
        self.assertEqual([w["word"] for w in fixed], lyric)
        # Timpi strict monotoni și în limitele inițiale
        for prev, nxt in zip(fixed, fixed[1:]):
            self.assertLessEqual(prev["end"], nxt["start"] + 1e-6)
        for w in fixed:
            self.assertLess(w["start"], w["end"])

    def test_extract_tokens_ignores_structure_and_repeat_markers(self):
        orig, norm = lyrics._extract_tokens([
            "[Refren]",
            "Te rog să nu te mai întorci (x2)",
            "[Strofă 1]",
            "x2 O mie de rotații",
        ])
        self.assertEqual(orig, ["Te", "rog", "să", "nu", "te", "mai", "întorci", "O", "mie", "de", "rotații"])
        self.assertEqual(len(orig), len(norm))

    def test_filter_hallucinations_removes_whisper_artifacts_and_loops(self):
        words = [
            {"word": "♪", "start": 0.1, "end": 0.4},
            {"word": "Subtitrare", "start": 0.5, "end": 1.0},
            {"word": "realizată", "start": 1.0, "end": 1.5},
            {"word": "de", "start": 1.5, "end": 1.7},
            {"word": "te", "start": 2.0, "end": 2.2},
            {"word": "rog", "start": 2.2, "end": 2.5},
            {"word": "la", "start": 3.0, "end": 3.2},
            {"word": "la", "start": 3.2, "end": 3.4},
            {"word": "la", "start": 3.4, "end": 3.6},
            {"word": "la", "start": 3.6, "end": 3.8},
            {"word": "la", "start": 3.8, "end": 4.0},
        ]
        cleaned = lyrics._filter_hallucinations(words)
        self.assertEqual([w["word"] for w in cleaned], ["te", "rog", "la"])

    def test_refine_hooks_edge_tolerance_and_duration_consistency(self):
        h = [{"index": 0, "start": 114.47, "end": 126.18, "duration": 11.71}]
        ws = [[
            {"word": "le", "start": 114.45, "end": 114.90},
            {"word": "tale,", "start": 125.88, "end": 126.20},
        ]]
        refined = hooks.refine_hooks(h, ws, [])
        self.assertEqual(len(refined[0]["words"]), 2)
        self.assertEqual(refined[0]["words"][0]["start"], 114.47)
        self.assertEqual(refined[0]["words"][1]["end"], 126.18)
        self.assertEqual(refined[0]["duration"], round(refined[0]["end"] - refined[0]["start"], 2))

    def test_lyrics_web_parses_underscore_separator_and_vertical_noise(self):
        artist, title = lyrics_web._guess("", "", "The Motans _ 1000 RPM_Vertical.mp4")
        self.assertEqual(artist, "The Motans")
        self.assertEqual(title, "1000 RPM")

    def test_waveform_normalizes_to_0_100_range(self):
        rms = np.linspace(0.0, 1.0, 500)
        wf = hooks._waveform(rms, bars=180)
        self.assertEqual(len(wf), 180)
        self.assertTrue(all(isinstance(v, int) and 0 <= v <= 100 for v in wf))
        self.assertEqual(wf[-1], 100)

    def test_shazam_identify_handles_disabled_and_errors_silently(self):
        with patch.dict(os.environ, {"HOOKLAB_SHAZAM": "0"}):
            self.assertIsNone(shazam_id.identify_song("assets/songs/hackstage.mp3", 120))
        self.assertIsNone(shazam_id.identify_song("nu_exista_deloc.mp3", 120))

    def test_web_lyrics_shazam_first_then_fallback(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            outputs = root / "outputs"
            job_dir = outputs / "shazam1"
            job_dir.mkdir(parents=True)
            song = job_dir / "song.mp3"
            song.write_bytes(b"fake-mp3")
            state = root / "state" / "history.sqlite3"
            with patch.object(pipeline, "ROOT", root), \
                 patch.object(pipeline, "OUTPUTS", outputs), \
                 patch.object(history, "_DB", state):
                job_data = pipeline.new_job("shazam1", "outputs/shazam1/song.mp3", None, "", "", "auto", "auto")
                job_data["duration"] = 180.0
                pipeline.write_job("shazam1", job_data)
                job = pipeline._Job("shazam1")
                with patch.object(shazam_id, "identify_song",
                                  return_value={"artist": "The Motans", "title": "1000 RPM", "shazam_id": "1"}), \
                     patch.object(lyrics_web, "find_lyrics",
                                  return_value={"text": "o mie de rotatii", "synced": "[00:10.00] o mie",
                                                "artist": "The Motans", "title": "1000 RPM", "id": 42}) as find:
                    path = pipeline._web_lyrics(job, job.snapshot(), "outputs/shazam1")
                self.assertEqual(path, "outputs/shazam1/lyrics.txt")
                self.assertTrue((job_dir / "synced.lrc").is_file())
                snap = pipeline.read_job("shazam1")
                self.assertEqual(snap["artist"], "The Motans")
                self.assertEqual(snap["title"], "1000 RPM")
                self.assertEqual(snap["identified_by"], "shazam")
                find.assert_called_once_with("The Motans", "1000 RPM", "", 180.0)

    def test_edit_hook_selective_regeneration_skips_pov_on_lyrics_only_edit(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            outputs = root / "outputs"
            job_dir = outputs / "sel1"
            job_dir.mkdir(parents=True)
            state = root / "state" / "history.sqlite3"
            with patch.object(pipeline, "ROOT", root), \
                 patch.object(pipeline, "OUTPUTS", outputs), \
                 patch.object(server, "ROOT", root), \
                 patch.object(history, "_DB", state):
                job_data = pipeline.new_job("sel1", "outputs/sel1/song.mp3", None, "A", "T", "ro", "sad")
                job_data["duration"] = 60.0
                job_data["status"]["step"] = "done"
                job_data["hooks"] = [{"index": 0, "start": 10.0, "end": 22.0, "duration": 12.0,
                                      "has_vocals": True, "words": [{"word": "vechi", "start": 11.0, "end": 11.5}]}]
                job_data["clips"] = [
                    {"id": "clip_01", "hook_index": 0, "template": "karaoke", "requested_template": "karaoke",
                     "source": "library", "status": "ok", "backgrounds": ["bg.mp4"]},
                    {"id": "clip_02", "hook_index": 0, "template": "pov", "requested_template": "pov",
                     "source": "library", "status": "ok", "backgrounds": ["bg.mp4"]},
                    {"id": "clip_03", "hook_index": 0, "template": "beatcut", "requested_template": "beatcut",
                     "source": "library", "status": "ok", "backgrounds": ["bg.mp4"]},
                ]
                pipeline.write_job("sel1", job_data)
                captured_targets = []

                def fake_thread(target, args, daemon=True):
                    captured_targets.extend(c["id"] for c in args[3])
                    server._RUN_LOCK.release()
                    class Dummy:
                        def start(self): pass
                    return Dummy()

                edit = server.HookEdit(start=10.0, end=22.0,
                                       words=[server.TimedWord(word="nou", start=11.0, end=11.5)])
                with patch.object(server.threading, "Thread", side_effect=fake_thread):
                    server._queue_revision("sel1", hook_index=0, edit=edit)
                # Doar karaoke și beatcut se regenerează când nu s-a mutat intervalul audio!
                self.assertEqual(captured_targets, ["clip_01", "clip_03"])


if __name__ == "__main__":
    unittest.main()
