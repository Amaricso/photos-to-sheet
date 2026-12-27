"""Tests for the rules in checks.py. No internet, no AI, no Google account.

    python3 -m unittest discover tests
"""

import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from checks import COLUMNS, NeedsPerson, check, find_same_workout, is_later_photo  # noqa: E402

TAKEN = dt.datetime(2027, 1, 4, 18, 40)


def reading(**changes):
    good = {"is_workout_display": True, "time": "30:22", "distance": 5.10, "distance_unit": "km",
            "speed": 10.1, "calories": 262, "heart_rate": 142, "unclear": []}
    return {**good, **changes}


class Check(unittest.TestCase):
    def refused(self, reason, **changes):
        with self.assertRaises(NeedsPerson) as caught:
            check(reading(**changes), TAKEN, "a.jpg")
        self.assertIn(reason, str(caught.exception))

    def test_good_reading_becomes_a_row(self):
        row = check(reading(), TAKEN, "a.jpg")
        self.assertEqual(row[1:], [30.37, 5.10, 10.1, 262, 142, "a.jpg"])
        self.assertEqual(len(row), len(COLUMNS))
        start = dt.datetime(1899, 12, 30) + dt.timedelta(days=row[0])
        self.assertLess(abs(start - dt.datetime(2027, 1, 4, 18, 9, 38)), dt.timedelta(seconds=1))

    def test_workout_over_an_hour(self):
        self.assertEqual(check(reading(time="1:00:00", distance=10.1), TAKEN, "a.jpg")[1], 60)

    def test_distance_time_and_speed_must_fit(self):
        self.refused("would be 11.3 km/h", distance=5.70)
        self.refused("would be 7.6 km/h", time="40:22")
        self.refused("read as 16.1 km/h", speed=16.1)

    def test_five_percent_limit(self):
        self.assertTrue(check(reading(speed=9.7), TAKEN, "a.jpg"))  # calculated 10.08, 3.9% apart
        self.refused("read as 9.5 km/h", speed=9.5)  # 6.1% apart

    def test_impossible_values(self):
        self.refused("calories 26200", calories=26200)
        self.refused("heart rate 14 ", heart_rate=14)
        self.refused("distance -5.1", distance=-5.1)
        self.refused("time in minutes 0.0", time="0:00")

    def test_missing_or_wrong_kind(self):
        self.refused("distance is missing", distance=None)
        self.refused("speed is missing", speed="10.1")
        self.refused("calories is missing", calories=True)
        for time in (None, "", "30", "30.22", "30:75", "1:2:3:4"):
            self.refused("is not readable", time=time)

    def test_unclear_miles_and_other_pictures(self):
        self.refused("not clearly readable: distance", unclear=["distance"])
        self.refused("miles", distance_unit="miles")
        self.refused("not a cross trainer", is_workout_display=False)
        with self.assertRaises(NeedsPerson):
            check({}, TAKEN, "a.jpg")

    def test_no_heart_rate_stays_empty(self):
        self.assertEqual(check(reading(heart_rate=0), TAKEN, "a.jpg")[5], "")
        self.assertEqual(check(reading(heart_rate=None), TAKEN, "a.jpg")[5], "")


class SameWorkout(unittest.TestCase):
    def setUp(self):
        self.first = check(reading(), TAKEN, "a.jpg")

    def test_second_photo_of_the_same_workout(self):
        early = check(reading(time="25:22", distance=4.26), TAKEN - dt.timedelta(minutes=5), "b.jpg")
        self.assertEqual(find_same_workout([self.first], early), 0)
        self.assertFalse(is_later_photo(self.first, early))
        self.assertTrue(is_later_photo(early, self.first))

    def test_three_minute_limit(self):
        for minutes, same in ((2, 0), (4, None), (-2, 0), (-4, None)):
            other = check(reading(), TAKEN + dt.timedelta(minutes=minutes), "b.jpg")
            self.assertEqual(find_same_workout([self.first], other), same, minutes)

    def test_other_lines_in_the_sheet_are_ignored(self):
        rows = [[], ["note"], [""], self.first]
        self.assertEqual(find_same_workout(rows, self.first), 3)


if __name__ == "__main__":
    unittest.main()
