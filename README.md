# Photos to Sheet

Turns photos of a cross trainer display into rows of a Google Sheet. An AI reads the numbers, and simple rules decide whether they can be trusted.

![One photo whose numbers fit becomes a row in the sheet. Another one whose numbers don't fit goes to the folder Check.](overview.png)

*Drawn displays with made-up numbers.*

## Why

After a workout, the cross trainer shows time, distance and calories, and then they are gone. Taking a photo is quick, typing the numbers into a table isn't. An AI can read the photo, but it sometimes misreads a digit without noticing. A wrong number in a table looks just like a right one, so this tool checks every reading before it writes anything.

## What it does

You save a photo in a Google Drive folder. Every 15 minutes the tool looks there:

1. **Read:** Google's AI Gemini fills in a fixed form: time, distance, speed, calories, heart rate.
2. **Check:** Normal code compares the numbers. Nothing is entered if one of the rules below is broken.
3. **Compare:** Two photos of the same workout make one row. The photo with the longer time counts.
4. **Write:** It adds the row, reads it back from the sheet and compares it.
5. **File:** The photo moves to the folder `Done`. A refused photo moves to `Check` with the reason in its description, and a popup tells you.

The rules:

| Rule | Example of a refused photo |
|---|---|
| Distance and time must match the shown speed within 5% | 5.70 km in 30:22 would be 11.3 km/h, but the display shows 10.1 km/h |
| Every value must be possible | Heart rate 14 |
| Every digit must be readable | A lamp reflects on the distance |

## Try it without an account

You need only Python 3:

```sh
git clone https://github.com/Paul-F-Dev/photos-to-sheet.git
cd photos-to-sheet
python3 demo.py
```

The demo sends four made-up readings through the same rules, two of them wrong. Change a number in `demo.py` and see what happens.

## Prepare your accounts

You do this once.

**1. Folder and sheet**

- In [Google Drive](https://drive.google.com), create a folder with three folders in it, named exactly `Inbox`, `Done` and `Check`.
- Create an empty [Google Sheet](https://sheets.new). The tool adds its own tab, `Workouts`.

**2. A Google account for the tool.** This is called a service account. It can open only what you share with it, not the rest of your Drive.

- Create a project in the [Google Cloud console](https://console.cloud.google.com/projectcreate).
- Click "Enable" for the [Drive API](https://console.cloud.google.com/apis/library/drive.googleapis.com) and the [Sheets API](https://console.cloud.google.com/apis/library/sheets.googleapis.com).
- Create a [service account](https://console.cloud.google.com/iam-admin/serviceaccounts/create). A name is enough, then click "Create and close".
- Open it, go to "Keys", then "Add key", "Create new key", "JSON". Your browser downloads a file.
- Share the Drive folder and the sheet with the service account's e-mail address, as "Editor".

**3. A key for the AI**

- Create a [Gemini API key](https://aistudio.google.com/apikey). Without paying, you can send about 20 photos a day (limit seen in December 2026).

## Install

You need Linux with systemd, Python 3.10 or newer, and `git`. On Debian and Ubuntu, also run `sudo apt install python3-venv libnotify-bin`.

```sh
git clone https://github.com/Paul-F-Dev/photos-to-sheet.git
cd photos-to-sheet
./install.sh
```

Then:

1. Save the downloaded JSON file as `~/.config/photos-to-sheet/google-key.json`.
2. Fill in `~/.config/photos-to-sheet/config.json`. The ID of the folder and of the sheet is the long part of its web address, after `/folders/` or `/d/`.
3. Run `./install.sh` again. It now starts the timer.

Keep both files private: whoever has them can use your Gemini key and open the shared folder and sheet.

- **Look for photos now:** `systemctl --user start photos-to-sheet`
- **See what it did:** `journalctl --user -u photos-to-sheet`
- **Update:** run `git pull` and `./install.sh`.
- **Remove:** run `./install.sh --uninstall`. Your photos, sheet and settings stay.

## When something goes wrong

| Case | What happens |
|---|---|
| No internet, or Gemini is busy or at its limit | The photos wait in `Inbox`. After 8 failed runs in a row, about 2 hours, you get one popup. |
| The computer stops in the middle | A photo leaves `Inbox` only after its row was read back. The next run starts again and finds the row, so there is no second one. |
| Someone changes the headings in the sheet | It writes nothing. The photos wait. |

## Limits

- **Small misreadings can pass.** 5.12 km instead of 5.10 km still matches the speed. In the example above, the speed rule catches 57 of the 90 possible single wrong digits, and the ones it misses change the value only a little. Calories and heart rate are only checked for possible values.
- **The photo needs its date.** Some messengers remove it, and then the photo goes to `Check`. JPG and PNG work, HEIC (the iPhone's usual format) doesn't.
- **Kilometres only.** A display in miles goes to `Check`.
- **The photo goes to Google.** The tool sends a smaller copy without location data. On the free tier, Google may use it to improve its products, except in the EU, Switzerland and the UK ([terms](https://ai.google.dev/gemini-api/terms)).
- **The computer must be on.** Photos wait until then.

## How it is built

| File | What is in it |
|---|---|
| [checks.py](checks.py) | The rules. No internet, no AI. Start reading here. |
| [photos_to_sheet.py](photos_to_sheet.py) | Google Drive, Google Sheets, Gemini and the order of the steps |
| [demo.py](demo.py) | The demo |
| [tests/](tests) | Tests with made-up photos: `python3 -m unittest discover tests` |

For another kind of photo, such as an electricity meter, change the form and the rules in `checks.py` and the question to the AI in `photos_to_sheet.py`.

## About this project

The version I use at home is older and larger: it also enters shop receipts. This public version is a smaller rewrite with little practice behind it so far.

It was tested with the real Google Drive, Google Sheets and Gemini, on Arch Linux with GNOME. Gemini read five displays correctly, two of them on real photos, and reported a sixth one with a reflection as unreadable. macOS and Windows are untested, and the installer doesn't support them.

I fix bugs that I can reproduce. Please [report them here](https://github.com/Paul-F-Dev/photos-to-sheet/issues).

License: [MIT](LICENSE)
