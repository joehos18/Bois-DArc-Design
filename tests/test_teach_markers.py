import json
from pathlib import Path
import re
import tempfile
import unittest

from cozy.teach.markers import chapters, edl, srt, tc, write_all


def make_step(n, title, start, end, say=""):
    return {
        "n": n,
        "title": title,
        "t": start,
        "end": end,
        "say": say,
        "caption": title,
    }


def milliseconds(timestamp):
    hours, minutes, seconds, millis = map(
        int, re.split(r"[:,]", timestamp)
    )
    return ((hours * 60 + minutes) * 60 + seconds) * 1000 + millis


class TimecodeTests(unittest.TestCase):
    def test_record_start_and_fractional_frames(self):
        self.assertEqual(tc(0), "01:00:00:00")
        self.assertEqual(tc(41.25), "01:00:41:08")
        self.assertEqual(tc(0.5, fps=24), "01:00:00:12")

    def test_frame_carry(self):
        self.assertEqual(tc(0.999), "01:00:01:00")
        self.assertEqual(tc(59.999), "01:01:00:00")
        self.assertEqual(tc(3599.999), "02:00:00:00")

    def test_invalid_fps(self):
        with self.assertRaises(ValueError):
            tc(0, fps=0)


class EdlTests(unittest.TestCase):
    def test_header_events_marker_names_and_colors(self):
        steps = [
            make_step(1, "Generate introduction", 0, 10),
            make_step(3, "Send to Cozy CAM", 41.25, 63.8),
            make_step(4, "Generate toolpaths", 64, 80),
            make_step(5, "Publish lesson", 80, 95),
            make_step(6, "Finish", 95, 95),
        ]
        result = edl(steps)

        self.assertTrue(
            result.startswith(
                "TITLE: Esme lesson\nFCM: NON-DROP FRAME\n\n"
            )
        )
        event_lines = re.findall(r"^\d{3}  001.*$", result, re.MULTILINE)
        self.assertEqual(len(event_lines), len(steps))
        self.assertEqual(
            event_lines[1],
            "002  001      V     C        "
            "01:00:41:08 01:00:41:09 "
            "01:00:41:08 01:00:41:09  ",
        )

        markers = [
            line for line in result.splitlines()
            if line.startswith(" |C:")
        ]
        self.assertEqual(
            markers,
            [
                " |C:ResolveColorPurple |M:1 Generate introduction |D:300",
                " |C:ResolveColorBlue |M:3 Send to Cozy CAM |D:676",
                " |C:ResolveColorGreen |M:4 Generate toolpaths |D:480",
                " |C:ResolveColorGreen |M:5 Publish lesson |D:450",
                " |C:ResolveColorBlue |M:6 Finish |D:1",
            ],
        )
        self.assertIn("|D:300\n\n002", result)

    def test_next_frame_carries_and_custom_header(self):
        result = edl(
            [make_step(1, "Start", 59 + 29 / 30, 61)],
            title="CAM lesson",
        )
        self.assertTrue(result.startswith("TITLE: CAM lesson\n"))
        self.assertIn(
            "01:00:59:29 01:01:00:00 "
            "01:00:59:29 01:01:00:00",
            result,
        )


class SrtTests(unittest.TestCase):
    def test_numbering_silent_steps_and_time_format(self):
        steps = [
            make_step(1, "Silent", 0, 1, ""),
            make_step(2, "Speak", 1.25, 3.5, "Hello, Esme."),
            make_step(3, "Whitespace", 4, 5, " \n "),
            make_step(4, "Later", 3601.005, 3603.125, "Next."),
        ]
        self.assertEqual(
            srt(steps),
            "1\n00:00:01,250 --> 00:00:03,500\nHello, Esme.\n\n"
            "2\n01:00:01,005 --> 01:00:03,125\nNext.\n",
        )

    def test_long_text_wrap_split_and_proportional_timing(self):
        narration = (
            "Now select the board and inspect every dimension before "
            "sending the completed design to Cozy CAM. "
        ) * 5
        result = srt([make_step(1, "Explain", 2, 32, narration)])
        blocks = result.strip().split("\n\n")
        self.assertGreater(len(blocks), 1)

        texts = []
        intervals = []
        for number, block in enumerate(blocks, start=1):
            lines = block.splitlines()
            self.assertEqual(lines[0], str(number))
            self.assertRegex(
                lines[1],
                r"^\d{2}:\d{2}:\d{2},\d{3} --> "
                r"\d{2}:\d{2}:\d{2},\d{3}$",
            )
            caption_lines = lines[2:]
            self.assertGreaterEqual(len(caption_lines), 1)
            self.assertLessEqual(len(caption_lines), 2)
            self.assertTrue(
                all(len(line) <= 42 for line in caption_lines)
            )
            texts.append(" ".join(caption_lines))
            start, stop = lines[1].split(" --> ")
            intervals.append((milliseconds(start), milliseconds(stop)))

        self.assertEqual(
            " ".join(texts).split(), narration.split()
        )
        self.assertEqual(intervals[0][0], 2000)
        self.assertEqual(intervals[-1][1], 32000)

        total_length = sum(map(len, texts))
        for index, ((start, stop), text) in enumerate(zip(intervals, texts)):
            self.assertGreater(stop, start)
            if index:
                self.assertEqual(start, intervals[index - 1][1])
            expected_duration = 30000 * len(text) / total_length
            self.assertAlmostEqual(
                stop - start, expected_duration, delta=1
            )

    def test_unbroken_word_still_obeys_width(self):
        result = srt([make_step(1, "Token", 0, 10, "x" * 100)])
        blocks = result.strip().split("\n\n")
        text_lines = [
            line
            for block in blocks
            for line in block.splitlines()[2:]
        ]
        self.assertTrue(all(len(line) <= 42 for line in text_lines))
        self.assertEqual("".join(text_lines), "x" * 100)


class ChapterTests(unittest.TestCase):
    def test_zero_start_and_short_step_merge(self):
        steps = [
            make_step(1, "Introduction", 5, 21),
            make_step(2, "Quick click", 21, 25),
            make_step(3, "Build", 25, 40),
            make_step(4, "Publish", 40, 60),
        ]
        self.assertEqual(
            chapters(steps),
            "0:00 Introduction\n0:25 Build\n0:40 Publish\n",
        )

    def test_hour_format(self):
        steps = [
            make_step(1, "Introduction", 0, 3600),
            make_step(2, "Assembly", 3600, 3620),
            make_step(3, "Review", 3620, 3640),
        ]
        self.assertEqual(
            chapters(steps),
            "0:00 Introduction\n1:00:00 Assembly\n1:00:20 Review\n",
        )

    def test_short_first_step_is_retained_and_spacing_is_valid(self):
        steps = [
            make_step(1, "Opening", 0, 4),
            make_step(2, "Early work", 4, 20),
            make_step(3, "Build", 20, 35),
            make_step(4, "Review", 35, 50),
        ]
        self.assertEqual(
            chapters(steps),
            "0:00 Opening\n0:20 Build\n0:35 Review\n",
        )


class WriteAllTests(unittest.TestCase):
    def test_writes_four_utf8_files_with_correct_newlines(self):
        steps = [
            make_step(1, "Esme’s introduction", 0, 12, "Let’s begin."),
            make_step(2, "Build", 12, 25, "Select the board."),
            make_step(3, "Publish", 25, 40, "Save the lesson."),
        ]

        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary) / "new" / "exports"
            paths = write_all(steps, folder, "lesson", fps=24)

            self.assertEqual(
                paths,
                {
                    "edl": folder / "lesson.edl",
                    "srt": folder / "lesson.srt",
                    "chapters": folder / "lesson_chapters.txt",
                    "steps": folder / "lesson_steps.json",
                },
            )
            self.assertTrue(all(path.is_file() for path in paths.values()))
            self.assertEqual(len(list(folder.iterdir())), 4)

            self.assertEqual(
                paths["edl"].read_bytes(),
                edl(steps, fps=24).replace("\n", "\r\n").encode("utf-8"),
            )
            self.assertEqual(
                paths["srt"].read_bytes(), srt(steps).encode("utf-8")
            )
            self.assertEqual(
                paths["chapters"].read_bytes(),
                chapters(steps).encode("utf-8"),
            )

            saved_json = paths["steps"].read_bytes()
            self.assertNotIn(b"\r", saved_json)
            self.assertEqual(
                saved_json.decode("utf-8"),
                json.dumps(steps, indent=1, ensure_ascii=False) + "\n",
            )
            self.assertEqual(json.loads(saved_json), steps)


class EmptyInputTests(unittest.TestCase):
    def test_empty_exports(self):
        self.assertEqual(
            edl([]), "TITLE: Esme lesson\nFCM: NON-DROP FRAME\n\n"
        )
        self.assertEqual(srt([]), "")
        self.assertEqual(chapters([]), "")


if __name__ == "__main__":
    unittest.main()
