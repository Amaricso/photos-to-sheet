"""The rules that decide whether a reading may go into the sheet.

This file uses no internet, no AI and no Google account. demo.py shows it at work.
"""

import datetime as dt

# The shown speed may differ from distance / time by at most this share.
# In 14 real workouts the difference was never above 1.4%, because displays round their numbers.
SPEED_TOLERANCE = 0.05

# Photos whose workouts started at most this many minutes apart show the same workout.
# In 20 real photos of 14 workouts, photos of the same workout were less than 1 minute apart.
SAME_WORKOUT_MINUTES = 3

COLUMNS = ["Start", "Duration (min)", "Distance (km)", "Speed (km/h)", "Calories (kcal)",
           "Heart rate (bpm)", "Photo"]
START, DURATION = 0, 1

# The form the AI has to fill in. null means "not on the display".
FORM = {
    "type": "object",
    "required": ["is_workout_display", "time", "distance", "distance_unit", "speed", "calories",
                 "heart_rate", "unclear"],
    "properties": {
        "is_workout_display": {"type": "boolean",
                               "description": "true only for the display of a cross trainer with workout numbers"},
        "time": {"type": ["string", "null"], "description": "elapsed time as m:ss or h:mm:ss, for example 30:22"},
        "distance": {"type": ["number", "null"]},
        "distance_unit": {"type": "string", "enum": ["km", "miles", "unknown"],
                          "description": "unknown if the display shows no unit"},
        "speed": {"type": ["number", "null"], "description": "average speed per hour, not the current speed"},
        "calories": {"type": ["number", "null"], "description": "burned calories, not calories per hour"},
        "heart_rate": {"type": ["number", "null"], "description": "average heart rate"},
        "unclear": {"type": "array", "items": {"type": "string"},
                    "description": "names of the fields whose digits are not clearly readable"},
    },
}


class NeedsPerson(Exception):
    """The reading can't be trusted. A person has to look at the photo."""


def to_seconds(text):
    """'30:22' -> 1822"""
    try:
        parts = [int(part) for part in text.split(":")]
    except (AttributeError, ValueError):
        parts = []
    if len(parts) not in (2, 3) or any(part < 0 or part > 59 for part in parts[1:]):
        raise NeedsPerson(f"the time {text!r} is not readable")
    if len(parts) == 2:
        parts.insert(0, 0)
    hours, minutes, seconds = parts
    return hours * 3600 + minutes * 60 + seconds


def to_sheet_date(moment):
    """Google Sheets stores a date as the number of days since 30 December 1899."""
    return (moment - dt.datetime(1899, 12, 30)) / dt.timedelta(days=1)


def in_range(name, value, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise NeedsPerson(f"{name} is missing")
    if not low <= value <= high:
        raise NeedsPerson(f"{name} {value} is not possible")


def check(reading, photo_taken, photo_name):
    """Turn the AI's reading into a row for the sheet, or raise NeedsPerson."""
    if not reading.get("is_workout_display"):
        raise NeedsPerson("this is not a cross trainer display")
    if reading.get("unclear"):
        raise NeedsPerson("not clearly readable: " + ", ".join(reading["unclear"]))
    if reading.get("distance_unit") == "miles":
        raise NeedsPerson("the display shows miles, but the sheet is in kilometres")

    seconds = to_seconds(reading.get("time"))
    distance, speed, calories = reading.get("distance"), reading.get("speed"), reading.get("calories")
    heart_rate = reading.get("heart_rate") or None  # displays show 0 when nothing was measured

    in_range("time in minutes", round(seconds / 60, 2), 3, 240)
    in_range("distance", distance, 0.1, 60)
    in_range("speed", speed, 1, 30)
    in_range("calories", calories, 1, 3000)
    if heart_rate is not None:
        in_range("heart rate", heart_rate, 40, 220)

    calculated = distance / (seconds / 3600)
    if abs(calculated - speed) > SPEED_TOLERANCE * speed:
        raise NeedsPerson(f"{distance} km in {reading['time']} would be {calculated:.1f} km/h, "
                          f"but the display was read as {speed} km/h")

    start = photo_taken - dt.timedelta(seconds=seconds)
    return [round(to_sheet_date(start), 6), round(seconds / 60, 2), distance, speed, calories,
            "" if heart_rate is None else heart_rate, photo_name]


def find_same_workout(rows, new):
    """Return the position of the row that shows the same workout as the new one, or None."""
    for position, row in enumerate(rows):
        start = row[START] if row else None
        if isinstance(start, (int, float)) and abs(start - new[START]) * 24 * 60 <= SAME_WORKOUT_MINUTES:
            return position
    return None


def is_later_photo(old, new):
    """Of two photos of one workout, the one with the longer time shows the final numbers."""
    return new[DURATION] > old[DURATION]
