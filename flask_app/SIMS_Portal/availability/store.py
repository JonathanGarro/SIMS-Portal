"""
Reading and writing a member's availability for one emergency and one week, in the format
the website already uses (``Availability`` rows, see availability/routes.py):

* ``timeframe``: 'YYYY-W', the ISO year and week number, not zero-padded;
* ``dates``: ``str()`` of a list of readable days, e.g. "['Monday, December 14', ...]".

The emergency page and /api/v1 read these through ``emergencies.utils.availability_timeframes``
and ``available_weekdays``, which also accept a zero-padded week. The key here is built from
the week's own Monday, so a Slack answer given on a Monday for "next week" still lands in the
week the question was about.
"""
from datetime import date, timedelta

from SIMS_Portal import db
from SIMS_Portal.models import Availability

WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']


def monday_of(day):
	return day - timedelta(days=day.weekday())


def week_keys(monday):
	"""Every timeframe spelling the site has used for the week starting `monday`."""
	year, week, _ = monday.isocalendar()
	return sorted({f'{year}-{week}', f'{year}-{week:02d}'})


def readable_day(day):
	# as availability.utils writes them (e.g. "Monday, December 14"), which the pages parse
	return f"{day.strftime('%A')}, {day.strftime('%B')} {day.day}"


def reported_days(user_id, emergency_id, monday):
	"""Weekday names the member reported for this emergency and week, or None if they didn't report."""
	from SIMS_Portal.emergencies.utils import available_weekdays
	row = db.session.query(Availability).filter(
		Availability.user_id == user_id, Availability.emergency_id == emergency_id,
		Availability.timeframe.in_(week_keys(monday)),
	).order_by(Availability.id.desc()).first()
	return None if row is None else available_weekdays(row.dates)


def save_week(user_id, emergency_id, monday, days, commit=True):
	"""Replace the member's availability for this emergency and week. `days` are weekday names; [] = not available."""
	if monday.weekday() != 0:
		raise ValueError('monday must be a Monday')
	chosen = [d for d in WEEKDAYS if d in set(days)]
	readable = [readable_day(monday + timedelta(days=WEEKDAYS.index(d))) for d in chosen]
	db.session.query(Availability).filter(
		Availability.user_id == user_id, Availability.emergency_id == emergency_id,
		Availability.timeframe.in_(week_keys(monday)),
	).delete(synchronize_session=False)
	year, week, _ = monday.isocalendar()
	record = Availability(dates=str(readable), user_id=user_id, emergency_id=emergency_id, timeframe=f'{year}-{week}')
	db.session.add(record)
	if commit:
		db.session.commit()
	return record


def next_monday(today=None):
	today = today or date.today()
	return monday_of(today) + timedelta(weeks=1)
