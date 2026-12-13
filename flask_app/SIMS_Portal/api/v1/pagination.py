"""Collections: cursor (keyset) pagination, ?fields=, ?updated_since=.

Every collection answers with

    {"data": [...], "count": <total matching>, "next_cursor": "<opaque>" | null}

and is ordered by id (oldest first, or newest first with ?order=desc). Pass
`next_cursor` back as ?cursor= for the next page. Cursors are opaque: don't build
them yourself.
"""
import base64
import binascii
import json
from datetime import date, datetime, time, timezone

from flask import jsonify, request
from sqlalchemy import func

from SIMS_Portal.api.v1.problems import ApiError

DEFAULT_LIMIT = 50
MAX_LIMIT = 200


def _encode_cursor(payload):
	raw = json.dumps(payload, separators=(',', ':')).encode('utf-8')
	return base64.urlsafe_b64encode(raw).decode('ascii').rstrip('=')


def _decode_cursor(value):
	try:
		padded = value + '=' * (-len(value) % 4)
		payload = json.loads(base64.urlsafe_b64decode(padded.encode('ascii')))
		after = payload['after']
		order = payload['order']
		if not isinstance(after, int) or isinstance(after, bool) or order not in ('asc', 'desc'):
			raise ValueError
		return after, order
	except (ValueError, KeyError, TypeError, binascii.Error, UnicodeError):
		raise ApiError(400, 'The cursor is not valid. Use next_cursor from the previous page as it is.', code='invalid_cursor')


def page_args():
	"""(limit, after_id, order) from the query string."""
	raw_limit = request.args.get('limit')
	limit = DEFAULT_LIMIT
	if raw_limit not in (None, ''):
		try:
			limit = int(raw_limit)
		except ValueError:
			raise ApiError(400, 'limit must be a whole number.', code='invalid_parameter', parameter='limit')
		if not 1 <= limit <= MAX_LIMIT:
			raise ApiError(400, f'limit must be between 1 and {MAX_LIMIT}.', code='invalid_parameter', parameter='limit')
	order = request.args.get('order', 'asc')
	if order not in ('asc', 'desc'):
		raise ApiError(400, 'order must be "asc" or "desc".', code='invalid_parameter', parameter='order')
	after = None
	cursor = request.args.get('cursor')
	if cursor:
		after, cursor_order = _decode_cursor(cursor)
		order = cursor_order
	return limit, after, order


def int_arg(name):
	value = request.args.get(name)
	if value in (None, ''):
		return None
	try:
		return int(value)
	except ValueError:
		raise ApiError(400, f'{name} must be a whole number.', code='invalid_parameter', parameter=name)


def bool_arg(name):
	value = request.args.get(name)
	if value in (None, ''):
		return None
	if value.lower() in ('1', 'true', 'yes'):
		return True
	if value.lower() in ('0', 'false', 'no'):
		return False
	raise ApiError(400, f'{name} must be true or false.', code='invalid_parameter', parameter=name)


def choice_arg(name, choices, default=None):
	value = request.args.get(name)
	if value in (None, ''):
		return default
	if value not in choices:
		raise ApiError(400, f'{name} must be one of: {", ".join(choices)}.', code='invalid_parameter', parameter=name)
	return value


def text_arg(name, max_length=100):
	value = (request.args.get(name) or '').strip()
	return value[:max_length] or None


def updated_since_arg():
	"""?updated_since= as a naive UTC datetime (the database stores naive UTC)."""
	value = request.args.get('updated_since')
	if not value:
		return None
	try:
		if len(value) == 10:
			parsed = datetime.combine(date.fromisoformat(value), time.min)
		else:
			parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
	except ValueError:
		raise ApiError(400, 'updated_since must be an ISO 8601 date or date-time, like 2026-12-01 or 2026-12-01T08:00:00Z.',
			code='invalid_parameter', parameter='updated_since')
	if parsed.tzinfo is not None:
		parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
	return parsed


def changed_since(model, since):
	"""SQL condition: created or updated at or after `since`."""
	return func.coalesce(model.updated_at, model.created_at) >= since


def fields_arg():
	value = request.args.get('fields')
	if not value:
		return None
	return {f.strip() for f in value.split(',') if f.strip()}


def select_fields(item, fields):
	if not fields:
		return item
	return {key: value for key, value in item.items() if key in fields or key == 'id'}


def paginate_query(query, id_column):
	"""(rows, count, next_cursor) for a SQLAlchemy query, keyset-paginated on id_column."""
	limit, after, order = page_args()
	count = query.order_by(None).count()
	if after is not None:
		query = query.filter(id_column > after if order == 'asc' else id_column < after)
	query = query.order_by(id_column.asc() if order == 'asc' else id_column.desc())
	rows = query.limit(limit + 1).all()
	return _page(rows, limit, order, count)


def paginate_list(items, get_id):
	"""The same, for a list already filtered in Python."""
	limit, after, order = page_args()
	items = sorted(items, key=get_id, reverse=(order == 'desc'))
	count = len(items)
	if after is not None:
		items = [i for i in items if (get_id(i) > after if order == 'asc' else get_id(i) < after)]
	return _page(items[:limit + 1], limit, order, count, get_id)


def _page(rows, limit, order, count, get_id=None):
	has_more = len(rows) > limit
	rows = rows[:limit]
	next_cursor = None
	if has_more and rows:
		last = rows[-1]
		last_id = get_id(last) if get_id else _row_id(last)
		next_cursor = _encode_cursor({'after': last_id, 'order': order})
	return rows, count, next_cursor


def _row_id(row):
	first = row[0] if isinstance(row, tuple) or hasattr(row, '_fields') else row
	return first.id


def collection(rows, serialize, count, next_cursor):
	fields = fields_arg()
	return jsonify({
		'data': [select_fields(serialize(row), fields) for row in rows],
		'count': count,
		'next_cursor': next_cursor,
	})


def item(data):
	return jsonify({'data': select_fields(data, fields_arg())})
