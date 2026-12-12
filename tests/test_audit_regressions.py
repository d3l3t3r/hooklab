"""Regression cases for interrupted jobs, subprocess limits and automatic vibe."""

from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app import captions, history, lyrics, pipeline, render, server


class AuditRegressions(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.outputs = self.root / "outputs"
        self.outputs.mkdir()
        state = self.root / "state" / "history.sqlite3"
        for module, attribute, value in (
            (pipeline, "ROOT", self.root), (pipeline, "OUTPUTS", self.outputs),
            (server, "ROOT", self.root), (history, "_DB", state),
        ):
            context = patch.object(module, attribute, value)
            context.start()
            self.addCleanup(context.stop)

    def job(self, name, vibe="auto"):
        folder = self.outputs / name
        folder.mkdir()
        job = pipeline.new_job(name, song="song.mp3", lyrics_txt=None,
                               artist="", title="", language="ro", vibe=vibe)
        pipeline.write_job(name, job)
        return job

    def test_auto_vibe_waits_before_planning_library(self):
        job = self.job("auto-vibe")
        job["hooks"] = [{"index": 0, "start": 10, "end": 20, "has_vocals": True, "words": []}]
        pipeline.write_job("auto-vibe", job)
        planned = []

        def pool(vibe):
            planned.append(vibe)
            return [f"{vibe}.mp4"]

        def create(snapshot, index, template, destination, backgrounds, text):
            self.assertEqual(snapshot["vibe"], "night")
            self.assertEqual(set(backgrounds), {"night.mp4"})
            (self.root / destination).touch()

        with patch.object(pipeline, "_pool", side_effect=pool),              patch.object(captions, "make_captions", return_value={"vibe": "night"}),              patch.object(render, "render_clip", side_effect=create):
            pipeline._step_render(pipeline._Job("auto-vibe"), None)
        result = pipeline.read_job("auto-vibe")
        self.assertIn("night", planned)
        self.assertTrue(result["clips"])
        self.assertTrue(all(clip["status"] == "ok" for clip in result["clips"]))

    def test_restart_marks_interrupted_jobs_and_keeps_exports(self):
        interrupted = self.job("interrupted")
        interrupted["status"].update(step="render", percent=94)
        interrupted["clips"] = [{"id": "clip_01", "status": "ok"}, {"id": "clip_02", "status": "pending"}]
        pipeline.write_job("interrupted", interrupted)
        revision = self.job("revision")
        revision["status"]["step"] = "done"
        revision["revision"] = {"status": "pending"}
        pipeline.write_job("revision", revision)
        finished = self.job("finished")
        finished["status"]["step"] = "done"
        pipeline.write_job("finished", finished)
        server._recover_interrupted()
        server._recover_interrupted()
        restored = pipeline.read_job("interrupted")
        self.assertEqual(restored["status"]["step"], "error")
        self.assertEqual([clip["status"] for clip in restored["clips"]], ["ok", "error"])
        self.assertEqual(pipeline.read_job("revision")["revision"]["status"], "error")
        self.assertEqual(pipeline.read_job("finished")["status"]["step"], "done")
        self.assertEqual(len(history.events("interrupted")), 1)

    def test_ffmpeg_and_ffprobe_have_deadlines(self):
        for command, timeout in (("ffmpeg", 180), ("ffprobe", 30)):
            with self.subTest(command=command), patch.object(
                subprocess, "run", side_effect=subprocess.TimeoutExpired(command, timeout)
            ) as run:
                with self.assertRaisesRegex(ValueError, str(timeout)):
                    render._run(command)
                self.assertEqual(run.call_args.kwargs["timeout"], timeout)

    def test_worker_releases_lock_after_timeout(self):
        self.job("timeout")
        self.assertTrue(server._RUN_LOCK.acquire(blocking=False))
        with patch.object(server, "_check_duration", side_effect=subprocess.TimeoutExpired("ffprobe", 30)):
            server._worker("timeout")
        self.assertFalse(server._RUN_LOCK.locked())
        self.assertEqual(pipeline.read_job("timeout")["status"]["step"], "error")

    def test_duration_limit_applies_before_analysis(self):
        with patch.object(subprocess, "run", return_value=SimpleNamespace(stdout="601.00")):
            with self.assertRaisesRegex(ValueError, "10 minute"):
                server._check_duration({"song": "song.mp3"})

    def test_lyrics_file_can_correct_a_reliable_local_match(self):
        heard = ["intro"] * 9 + ["ma", "uit", "sus"] + ["final"] * 9
        original = ["alta"] * 9 + ["mă", "uit", "sus"] + ["piesa"] * 9
        words = [{"word": word, "start": i, "end": i + .5} for i, word in enumerate(heard)]
        corrected = lyrics._apply_lyrics(words, original, [lyrics._norm(word) for word in original])
        self.assertEqual(corrected[9]["word"], "mă")
        self.assertEqual(corrected[0]["word"], "intro")

    def test_history_wal_used_once_and_events_not_lost(self):
        for i in range(2):
            history.record("one", "step", str(i))
        self.assertEqual([event["message"] for event in history.events("one")], ["0", "1"])
        with history._db() as connection:
            self.assertEqual(connection.execute("PRAGMA journal_mode").fetchone()[0], "wal")


if __name__ == "__main__":
    unittest.main()
