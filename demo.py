#!/usr/bin/env python3
"""Shows the checks with made-up readings. Needs no internet, no AI and no Google account.

Change a number below and run it again:  python3 demo.py
"""

import datetime as dt

from checks import NeedsPerson, check, find_same_workout, is_later_photo


def reading(time, distance, speed, calories, heart_rate=142, unclear=()):
    """What the AI returns for one photo."""
    return {"is_workout_display": True, "time": time, "distance": distance, "distance_unit": "km",
            "speed": speed, "calories": calories, "heart_rate": heart_rate, "unclear": list(unclear)}


PHOTOS = [
    ("monday.jpg", "2027-01-04 18:40:00", "read correctly", reading("30:22", 5.10, 10.1, 262)),
    ("monday-again.jpg", "2027-01-04 18:35:00", "same workout, 5 minutes earlier", reading("25:22", 4.26, 10.1, 219)),
    ("wednesday.jpg", "2027-01-06 18:40:00", "the AI read 5.70 instead of 5.10", reading("30:22", 5.70, 10.1, 262)),
    ("friday.jpg", "2027-01-08 18:40:00", "a lamp reflects on the distance", reading("28:00", 4.70, 10.1, 240, unclear=["distance"])),
]

rows = []
for name, taken, situation, answer in PHOTOS:
    print(f"\n{name} ({situation})")
    try:
        row = check(answer, dt.datetime.fromisoformat(taken), name)
    except NeedsPerson as reason:
        print(f"  -> folder Check: {reason}")
        continue
    same = find_same_workout(rows, row)
    if same is None:
        rows.append(row)
        print("  -> new row in the sheet")
    elif is_later_photo(rows[same], row):
        rows[same] = row
        print("  -> replaces the row of the earlier photo")
    else:
        print("  -> same workout, no second row")

print(f"\nRows in the sheet: {len(rows)}")
