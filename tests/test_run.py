"""Tests for whole runs, with stand-ins for Google Drive, the sheet and the AI.

Needs the packages in requirements.txt:  python3 -m unittest discover tests
"""

import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    import photos_to_sheet as P
except ImportError as missing:
    raise unittest.SkipTest(f"packages from requirements.txt are not installed ({missing})")
from PIL import Image  # noqa: E402

FOLDER = "application/vnd.google-apps.folder"


def photo(taken="2027:01:04 18:40:00", size=(40, 30)):
    exif = Image.Exif()
    if taken:
        exif.get_ifd(0x8769)[0x9003] = taken
        exif.get_ifd(0x8825)[1] = "N"  # stands for the location a phone saves
    data = io.BytesIO()
    Image.new("RGB", size, "gray").save(data, "JPEG", exif=exif)
    return data.getvalue()


class Answer:
    ok, status_code = True, 200

    def __init__(self, data):
        self.data = data
        self.content = data if isinstance(data, bytes) else b""
        self.text = "" if isinstance(data, bytes) else json.dumps(data)

    def json(self):
        return json.loads(self.text)


class FakeGoogle:
    """Answers the same requests as Google Drive and Google Sheets, from memory."""

    def __init__(self, photos):
        self.photos = {name: {"data": data, "in": "Inbox", "note": None} for name, data in photos.items()}
        self.cells = None  # the tab doesn't exist yet
        self.damage = False  # True: the sheet changes what is written
        self.down = False

    def request(self, method, url, timeout, params=None, json=None):
        if self.down:
            raise ConnectionError("no internet")
        if url == P.DRIVE:
            if f"mimeType = '{FOLDER}'" in params["q"]:
                return Answer({"files": [{"name": n, "id": n} for n in ("Inbox", "Done", "Check")]})
            return Answer({"files": [{"name": n, "id": n} for n, p in self.photos.items() if p["in"] == "Inbox"]})
        if url.startswith(P.DRIVE):
            entry = self.photos[url.rsplit("/", 1)[1]]
            if method == "PATCH":
                entry.update({"in": params["addParents"], "note": json["description"]})
            return Answer(entry["data"])
        return Answer(self.sheet(method, url, json))

    def sheet(self, method, url, body):
        if url.endswith(":batchUpdate"):
            if "addSheet" in body["requests"][0]:
                self.cells = []
                return {"replies": [{"addSheet": {"properties": {"sheetId": 7}}}]}
            return {}
        if "/values/" not in url:
            return {"sheets": [{"properties": {"title": "Sheet1"}}]
                    + ([] if self.cells is None else [{"properties": {"title": P.TAB}}])}
        cells = url.rsplit("!", 1)[1]
        if method == "POST":
            self.cells.append(self.changed(body["values"][0]))
            line = len(self.cells)
            return {"updates": {"updatedRange": f"{P.TAB}!A{line}:G{line}"}}
        if method == "PUT":
            line = int(cells[1:])
            self.cells[line - 1:line] = [self.changed(body["values"][0])]
            return {}
        first, last = cells.split(":")
        return {"values": self.cells[int(first[1:]) - 1:int(last[1:]) if last[1:] else None]}

    def changed(self, row):
        return row[:2] + [99] + row[3:] if self.damage and row != P.COLUMNS else row


def reading(**changes):
    good = {"is_workout_display": True, "time": "30:22", "distance": 5.10, "distance_unit": "km",
            "speed": 10.1, "calories": 262, "heart_rate": 142, "unclear": []}
    return {**good, **changes}


class Runs(unittest.TestCase):
    def setUp(self):
        self.popups = []
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for name, value in {"STATE": Path(folder.name) / "state", "SETTINGS": Path(folder.name),
                            "popup": lambda title, text: self.popups.append(text)}.items():
            patch = mock.patch.object(P, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        (Path(folder.name) / "config.json").write_text(json.dumps(
            {"drive_folder": "D", "sheet": "S", "gemini_key": "K", "gemini_model": "M"}))

    def run_with(self, google, *readings):
        """One complete run, in which the AI returns these readings one after another."""
        answers = iter(readings)

        def ai(settings, small_copy):
            answer = next(answers)
            if isinstance(answer, Exception):
                raise answer
            return answer
        with mock.patch.object(P, "ask_gemini", ai), \
                mock.patch.object(P, "AuthorizedSession", lambda account: google), \
                mock.patch.object(P.Credentials, "from_service_account_file", lambda *a, **k: None), \
                mock.patch("builtins.print"):
            return P.main()

    def test_good_photo_is_entered_and_moved(self):
        google = FakeGoogle({"a.jpg": photo()})
        self.assertEqual(self.run_with(google, reading()), 0)
        self.assertEqual(google.cells[0], P.COLUMNS)
        self.assertEqual(google.cells[1][1:], [30.37, 5.10, 10.1, 262, 142, "a.jpg"])
        self.assertEqual((google.photos["a.jpg"]["in"], self.popups), ("Done", []))

    def test_doubtful_photo_goes_to_check_with_reason(self):
        google = FakeGoogle({"a.jpg": photo(), "b.jpg": photo(None), "c.jpg": b"not a photo"})
        self.run_with(google, reading(distance=5.70))  # only a.jpg reaches the AI
        self.assertEqual({p["in"] for p in google.photos.values()}, {"Check"})
        self.assertEqual(len(self.popups), 3)
        self.assertIn("11.3 km/h", google.photos["a.jpg"]["note"])
        self.assertIn("when it was taken", google.photos["b.jpg"]["note"])
        self.assertIn("can't be opened", google.photos["c.jpg"]["note"])
        self.assertEqual(len(google.cells), 1)

    def test_two_photos_of_one_workout_make_one_row(self):
        early, late = photo("2027:01:04 18:35:00"), photo("2027:01:04 18:40:00")
        google = FakeGoogle({"early.jpg": early, "late.jpg": late})
        self.run_with(google, reading(time="25:22", distance=4.26), reading())
        self.assertEqual([row[6] for row in google.cells[1:]], ["late.jpg"])
        google.photos["early.jpg"]["in"] = "Inbox"  # shared once more
        self.run_with(google, reading(time="25:22", distance=4.26))
        self.assertEqual([row[6] for row in google.cells[1:]], ["late.jpg"])

    def test_stop_before_the_move_makes_no_second_row(self):
        google = FakeGoogle({"a.jpg": photo()})
        with mock.patch.object(P.Drive, "move", side_effect=P.TryLater("connection lost")):
            self.assertEqual(self.run_with(google, reading()), 1)
        self.assertEqual(google.photos["a.jpg"]["in"], "Inbox")
        self.assertEqual(self.run_with(google, reading()), 0)
        self.assertEqual((len(google.cells), google.photos["a.jpg"]["in"]), (2, "Done"))

    def test_wrong_read_back_keeps_the_photo_in_the_inbox(self):
        google = FakeGoogle({"a.jpg": photo()})
        google.damage = True
        self.assertEqual(self.run_with(google, reading()), 1)
        self.assertEqual(google.photos["a.jpg"]["in"], "Inbox")

    def test_changed_headings_stop_the_run(self):
        google = FakeGoogle({"a.jpg": photo()})
        google.cells = [["Something else"]]
        self.assertEqual(self.run_with(google, reading()), 1)
        self.assertEqual((google.cells, google.photos["a.jpg"]["in"]), ([["Something else"]], "Inbox"))

    def test_popup_after_eight_failed_runs_and_again_after_recovery(self):
        google = FakeGoogle({"a.jpg": photo()})
        limit = P.TryLater("Google answered with error 429")
        for _ in range(12):
            self.assertEqual(self.run_with(google, limit), 1)
        self.assertEqual(len(self.popups), 1)
        self.assertEqual(self.run_with(google, reading()), 0)
        google.down = True
        for _ in range(8):
            self.run_with(google)
        self.assertEqual(len(self.popups), 2)

    def test_second_run_at_the_same_time_does_nothing(self):
        google = FakeGoogle({"a.jpg": photo()})
        P.STATE.mkdir()
        with open(P.STATE / "lock", "w") as lock:
            P.fcntl.flock(lock, P.fcntl.LOCK_SH)
            self.assertEqual(self.run_with(google), 0)
        self.assertIsNone(google.cells)


class PhotoAndAI(unittest.TestCase):
    def test_copy_for_the_ai_is_small_and_has_no_location(self):
        _, small = P.open_photo(photo(size=(4000, 3000)))
        image = Image.open(io.BytesIO(small))
        self.assertEqual((image.size, dict(image.getexif())), ((1600, 1200), {}))

    def ask(self, data):
        with mock.patch.object(P.requests, "request", return_value=Answer(data)):
            return P.ask_gemini({"gemini_model": "M", "gemini_key": "K"}, b"photo")

    def test_ai_answer_is_read(self):
        text = json.dumps(reading())
        steps = [{"type": "thought"}, {"type": "model_output", "content": [{"type": "text", "text": text}]}]
        self.assertEqual(self.ask({"steps": steps}), reading())

    def test_useless_ai_answers_need_a_person(self):
        for data in ({}, {"steps": []}, {"steps": [{"type": "model_output", "content": [
                {"type": "text", "text": "[1]"}]}]}):
            with self.assertRaises(P.NeedsPerson):
                self.ask(data)


if __name__ == "__main__":
    unittest.main()
