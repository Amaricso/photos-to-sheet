#!/usr/bin/env python3
"""Photos of a cross trainer display in Google Drive become rows in a Google Sheet.

One run handles every photo in the Drive folder "Inbox" and then ends. A timer starts it every
15 minutes. The rules for what may go into the sheet are in checks.py.
"""

import base64
import datetime as dt
import fcntl
import io
import json
import os
import shutil
import subprocess
import sys
import traceback
from pathlib import Path

import requests
from google.auth.transport.requests import AuthorizedSession
from google.oauth2.service_account import Credentials
from PIL import Image, ImageOps

from checks import COLUMNS, FORM, NeedsPerson, check, find_same_workout, is_later_photo

HOME = Path.home()
SETTINGS = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config") / "photos-to-sheet"
STATE = Path(os.environ.get("XDG_STATE_HOME") or HOME / ".local/state") / "photos-to-sheet"
TAB = "Workouts"
LAST_COLUMN = "G"
FAILED_RUNS_BEFORE_POPUP = 8  # about 2 hours, so a short internet outage stays quiet
ANSWER_WITHIN = 300  # seconds. Gemini sometimes needs minutes, and nobody is waiting

DRIVE = "https://www.googleapis.com/drive/v3/files"
SHEETS = "https://sheets.googleapis.com/v4/spreadsheets"
GEMINI = "https://generativelanguage.googleapis.com/v1beta/interactions"
PROMPT = """Read the numbers on this photo of a cross trainer (elliptical) display and fill in the form.
Copy digits exactly as shown. A decimal comma becomes a point: 5,10 is 5.10.
A value that is not on the display is null. A value shown as 0 is 0.
Never guess: put every field whose digits you can't read clearly into "unclear"."""


class TryLater(Exception):
    """A service didn't answer or the setup is wrong. The photos stay in the Inbox."""


def send(session, method, url, **options):
    """Send one request to Google and return the answer."""
    try:
        answer = session.request(method, url, timeout=ANSWER_WITHIN, **options)
    except Exception as error:  # no internet, sign-in refused, timeout
        raise TryLater(f"no connection to Google: {error}")
    if not answer.ok:
        raise TryLater(f"Google answered with error {answer.status_code}: {answer.text[:300]}")
    return answer


# ---------- Google Drive ----------

class Drive:
    def __init__(self, session, folder):
        self.session = session
        found = {f["name"]: f["id"] for f in self.list(folder, "=")}
        missing = [name for name in ("Inbox", "Done", "Check") if name not in found]
        if missing:
            raise TryLater(f"folder missing in Google Drive: {', '.join(missing)}")
        self.folders = found

    def list(self, folder, folders="!="):
        """The files in a folder, or with "=" the folders in it."""
        query = f"'{folder}' in parents and trashed = false " \
                f"and mimeType {folders} 'application/vnd.google-apps.folder'"
        options = {"q": query, "fields": "files(id,name)", "orderBy": "createdTime"}
        return send(self.session, "GET", DRIVE, params=options).json()["files"]

    def new_photos(self):
        return self.list(self.folders["Inbox"])

    def download(self, photo):
        return send(self.session, "GET", f"{DRIVE}/{photo['id']}", params={"alt": "media"}).content

    def move(self, photo, target, note=""):
        """Move a photo out of the Inbox. Drive shows the note under "Details"."""
        options = {"addParents": self.folders[target], "removeParents": self.folders["Inbox"]}
        send(self.session, "PATCH", f"{DRIVE}/{photo['id']}", params=options, json={"description": note})


# ---------- Google Sheets ----------

class Sheet:
    def __init__(self, session, sheet_id):
        self.session, self.url = session, f"{SHEETS}/{sheet_id}"
        tabs = send(session, "GET", self.url, params={"fields": "sheets.properties"}).json()["sheets"]
        if TAB not in [tab["properties"]["title"] for tab in tabs]:
            self.create_tab()
        if self.read(f"A1:{LAST_COLUMN}1") != [COLUMNS]:
            raise TryLater(f'the first line of the tab "{TAB}" is not: {", ".join(COLUMNS)}')

    def create_tab(self):
        answer = send(self.session, "POST", self.url + ":batchUpdate",
                      json={"requests": [{"addSheet": {"properties": {"title": TAB}}}]}).json()
        tab_id = answer["replies"][0]["addSheet"]["properties"]["sheetId"]
        self.write("A1", COLUMNS)
        # Sheets stores a date as a number, so column A needs a date format. The heading gets it too,
        # because a new row copies the format of the row above it.
        date = {"numberFormat": {"type": "DATE_TIME", "pattern": "yyyy-mm-dd hh:mm"}}
        send(self.session, "POST", self.url + ":batchUpdate", json={"requests": [{"repeatCell": {
            "range": {"sheetId": tab_id, "startColumnIndex": 0, "endColumnIndex": 1},
            "cell": {"userEnteredFormat": date}, "fields": "userEnteredFormat.numberFormat"}}]})

    def read(self, cells):
        answer = send(self.session, "GET", f"{self.url}/values/{TAB}!{cells}",
                      params={"valueRenderOption": "UNFORMATTED_VALUE"})
        return answer.json().get("values", [])

    def write(self, first_cell, row):
        send(self.session, "PUT", f"{self.url}/values/{TAB}!{first_cell}",
             params={"valueInputOption": "RAW"}, json={"values": [row]})

    def rows(self):
        return self.read(f"A2:{LAST_COLUMN}")

    def save(self, row):
        """Write a workout, read it back and compare. Return what was done."""
        rows = self.rows()
        position = find_same_workout(rows, row)
        if position is None:
            answer = send(self.session, "POST", f"{self.url}/values/{TAB}!A1:append",
                          params={"valueInputOption": "RAW", "insertDataOption": "INSERT_ROWS"},
                          json={"values": [row]}).json()
            cells, done = answer["updates"]["updatedRange"].split("!")[1], "added"
        elif is_later_photo(rows[position], row):
            line = position + 2  # line 1 holds the headings
            self.write(f"A{line}", row)
            cells, done = f"A{line}:{LAST_COLUMN}{line}", "replaced the earlier photo of the same workout"
        else:
            return "same workout is already in the sheet"
        if self.read(cells) != [row]:
            raise TryLater(f"{cells} in the sheet differs from what was written")
        return done


# ---------- the photo and the AI ----------

def open_photo(data):
    """Return the time the photo was taken and a smaller copy without location data."""
    try:
        image = Image.open(io.BytesIO(data))
        taken = image.getexif().get_ifd(0x8769).get(0x9003)  # the camera's "date taken"
        image = ImageOps.exif_transpose(image).convert("RGB")
        image.thumbnail((1600, 1600))
        small = io.BytesIO()
        image.save(small, "JPEG", quality=90)
    except Exception:  # broken file or a format that Pillow doesn't know
        raise NeedsPerson("the file can't be opened as a photo")
    try:
        return dt.datetime.strptime(str(taken), "%Y:%m:%d %H:%M:%S"), small.getvalue()
    except ValueError:
        raise NeedsPerson("the photo doesn't say when it was taken")


def ask_gemini(settings, photo):
    """Let the AI fill in the form for one photo."""
    question = {
        "model": settings["gemini_model"],
        "store": False,
        "input": [{"type": "text", "text": PROMPT},
                  {"type": "image", "mime_type": "image/jpeg", "data": base64.b64encode(photo).decode()}],
        "response_format": {"type": "text", "mime_type": "application/json", "schema": FORM},
    }
    answer = send(requests, "POST", GEMINI, json=question, headers={"x-goog-api-key": settings["gemini_key"]})
    try:
        texts = [part["text"] for step in answer.json()["steps"] if step["type"] == "model_output"
                 for part in step["content"] if part["type"] == "text"]
        reading = json.loads("".join(texts))
        if not isinstance(reading, dict):
            raise ValueError("no form")
        return reading
    except (KeyError, TypeError, ValueError):
        raise NeedsPerson("the AI gave no usable answer")


# ---------- one run ----------

def popup(title, text):
    print(f"{title}: {text}")
    if shutil.which("notify-send"):
        subprocess.run(["notify-send", "--app-name=Photos to Sheet", "--urgency=critical", title, text])


def handle_photos(drive, sheet, read_with_ai):
    for photo in drive.new_photos():
        try:
            taken, small_copy = open_photo(drive.download(photo))
            row = check(read_with_ai(small_copy), taken, photo["name"])
        except NeedsPerson as reason:
            drive.move(photo, "Check", str(reason))
            popup("A workout photo needs you", f"{photo['name']} is in the Drive folder Check: {reason}.")
            continue
        done = sheet.save(row)
        drive.move(photo, "Done")  # only after the row was read back
        print(f"{photo['name']}: {done}")


def run():
    try:
        settings = json.loads((SETTINGS / "config.json").read_text())
        account = Credentials.from_service_account_file(
            SETTINGS / "google-key.json",
            scopes=["https://www.googleapis.com/auth/drive", "https://www.googleapis.com/auth/spreadsheets"])
        folder, sheet_id = settings["drive_folder"], settings["sheet"]
        settings["gemini_key"], settings["gemini_model"]
    except (OSError, ValueError, KeyError) as error:
        raise TryLater(f"the settings in {SETTINGS} are incomplete: {error!r}")
    google = AuthorizedSession(account)
    handle_photos(Drive(google, folder), Sheet(google, sheet_id), lambda photo: ask_gemini(settings, photo))


def run_and_count():
    """Do one run. After several failed runs in a row, show one popup."""
    counter = STATE / "failed-runs"
    try:
        run()
    except Exception as problem:
        if not isinstance(problem, TryLater):
            traceback.print_exc()  # a mistake in the program: keep the details for the log
        try:
            failed = int(counter.read_text()) + 1
        except (OSError, ValueError):
            failed = 1
        counter.write_text(str(failed))
        print(f"Failed run {failed}: {problem}", file=sys.stderr)
        if failed == FAILED_RUNS_BEFORE_POPUP:
            popup("Workout photos are waiting", f"No photo could be entered in the last {failed} runs. {problem}")
        return 1
    counter.unlink(missing_ok=True)
    return 0


def main():
    STATE.mkdir(parents=True, exist_ok=True)
    with open(STATE / "lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("Another run is still busy.")
            return 0
        return run_and_count()


if __name__ == "__main__":
    sys.exit(main())
