import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from app import lyrics, subtitles


def word(text, start, end):
    return {"word": text, "start": start, "end": end}


class LyricsRecoveryTests(unittest.TestCase):
    def test_reference_preserves_headings_and_missing_lines_without_inventing_words(self):
        given = ["[Refren]", "Văd luminile", "Lipsește acest rând", "Plec spre casă"]
        heard = [word("vad", 1, 1.3), word("luminile", 1.4, 2),
                 word("plec", 5, 5.3), word("spre", 5.4, 5.7), word("casa", 5.8, 6)]
        rows, tokens = lyrics.align_reference(given, heard, 8)
        self.assertEqual([row["text"] for row in rows], given)
        self.assertEqual([row["status"] for row in rows], ["heading", "aligned", "needs_review", "aligned"])
        self.assertEqual((rows[2]["start"], rows[2]["end"]), (2, 5))
        corrected = lyrics._apply_lyrics(heard, tokens, [lyrics._norm(token) for token in tokens])
        self.assertEqual([entry["word"] for entry in corrected], ["Văd", "luminile", "Plec", "spre", "casă"])

    def test_reference_without_recognized_voice_has_no_invented_times(self):
        lines = ["Text complet", "Cuvinte încă neconfirmate"]
        result, _ = lyrics.align_reference(lines, [], 48)
        self.assertEqual(result, [{"text": line, "status": "needs_review"} for line in lines])

    def test_short_audible_gap_is_flagged_but_silence_and_long_breaks_are_not(self):
        rate = lyrics.SAMPLE_RATE
        audio = np.zeros(12 * rate, dtype=np.float32)
        audio[rate:3*rate] = .025
        audio[6*rate:10*rate] = .025
        recognized = [word("unu",.5,1), word("doi",3,3.4), word("trei",5.2,5.5), word("patru",10,10.4)]
        self.assertEqual(lyrics._suspected_gaps(audio, recognized), [{"start":1,"end":3}])

    def test_long_gap_candidates_are_suggestions_and_are_not_accepted_as_words(self):
        audio = np.full(30 * lyrics.SAMPLE_RATE, .02, dtype=np.float32)
        words = [word("start", 1, 1.4), word("sfârșit", 20, 20.5)]
        candidates = [SimpleNamespace(word=text, start=start, end=start+.3, probability=.9)
                      for text, start in [("o", 3), ("linie", 3.4), ("posibilă", 3.8)]]
        segment = SimpleNamespace(words=candidates, avg_logprob=-.5, compression_ratio=1.2)
        model = SimpleNamespace(transcribe=lambda *args, **kwargs: ([segment], None))
        results = lyrics._suggest_missed_lines(model, audio, "ro", words, 20.5, [])
        self.assertEqual(len(words), 2)
        self.assertEqual(results, [{"start": 4.4, "end": 5.5, "suggestion": "o linie posibilă"}])
        self.assertEqual(subtitles.clip_review(results, 2, 8), results)
        self.assertEqual(subtitles.unresolved_review(results, words), results)
        self.assertEqual(subtitles.unresolved_review(results, [word("verificat", 4.4, 5.5)]), [])

    def test_automatic_gap_is_retried_and_only_confident_words_are_inserted(self):
        rate = lyrics.SAMPLE_RATE
        audio = np.full(7*rate,.02,dtype=np.float32)
        def timed(text,start,end,confidence=.95):
            return SimpleNamespace(word=text,start=start,end=end,probability=confidence)
        first = [SimpleNamespace(words=[timed("Văd",1,1.3),timed("luna",1.4,2),timed("spre",4,4.3),timed("casă",4.4,4.8)])]
        retry = [SimpleNamespace(words=[timed("drumul",2.3,2.7),timed("incert",3,3.3,.25)])]
        model = SimpleNamespace(transcribe=None)
        with tempfile.TemporaryDirectory() as out, patch("app.lyrics.load_model", return_value=model),              patch("faster_whisper.decode_audio",return_value=audio),              patch.object(model,"transcribe",side_effect=[(first,SimpleNamespace(language="ro")),(retry,None)]) as transcribe:
            result = lyrics.get_words("sample.mp3",out,[{"start":0,"end":6}],"ro")
            self.assertFalse(transcribe.call_args.kwargs["vad_filter"])
            self.assertEqual([entry["word"] for entry in result["words_by_hook"][0]],
                             ["Văd","luna","drumul","spre","casă"])
            self.assertTrue(result["review_by_hook"][0])
            self.assertTrue(Path(out,"words.json").is_file())


if __name__ == "__main__":
    unittest.main()
