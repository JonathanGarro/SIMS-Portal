"""The watch board (/watch) and the member's watch rules."""
from datetime import timedelta

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from SIMS_Portal import db
from SIMS_Portal.models import NationalSociety
from SIMS_Portal.permissions import is_admin
from SIMS_Portal.watch import service
from SIMS_Portal.watch.models import WatchRule  # noqa: F401  (registers the watch tables)
from SIMS_Portal.watch.regions import HAZARDS, REGIONS, hazard_label

watch = Blueprint('watch', __name__)


def _filters():
	hazard = request.args.get('hazard') or ''
	region = request.args.get('region') or ''
	level = request.args.get('level') or 'orange'
	days = request.args.get('days', type=int) or 30
	return {
		'hazard': hazard if hazard in HAZARDS else '',
		'region': region if region in REGIONS else '',
		'level': level if level in service.LEVEL_FILTERS else 'orange',
		'days': days if days in service.WINDOWS else 30,
		'q': (request.args.get('q') or '').strip()[:100],
	}


def _countries():
	"""(iso3, country) for the "follow a country" picker, one per country."""
	rows = (db.session.query(NationalSociety.iso3, NationalSociety.country_name)
	        .filter(NationalSociety.iso3.isnot(None), NationalSociety.iso3 != '')
	        .distinct().order_by(NationalSociety.country_name).all())
	seen, out = set(), []
	for iso3, name in rows:
		if iso3.upper() not in seen:
			seen.add(iso3.upper())
			out.append((iso3.upper(), name))
	return out


@watch.route('/watch')
@login_required
def board():
	filters = _filters()
	now = service.utcnow()
	events = service.board_events(now=now, **filters)
	admin = is_admin(current_user)
	iso3s = {i for e in events for i in (e.iso3s or [])}
	rules = db.session.query(WatchRule).filter_by(user_id=current_user.id).order_by(WatchRule.kind, WatchRule.value).all()
	by_iso3 = service.national_societies_by_iso3(iso3s)

	def ns_for(event):
		return [ns for iso3 in (event.iso3s or []) for ns in by_iso3.get(iso3, [])]

	context = dict(
		filters=filters, groups=service.group_by_level(events), total=len(events), now=now,
		ns_for=ns_for,
		emergency_matches=service.match_emergencies(events, include_removed=admin),
		can_start=service.can_start_response(current_user), start_url=service.start_response_url,
		hazards={k: v for k, v in HAZARDS.items() if k != 'OT'}, regions=REGIONS, hazard_label=hazard_label,
		regions_of=service.regions_of, rules=[(r, service.rule_label(r.kind, r.value)) for r in rules],
		countries=_countries(), sources=service.source_status(),
		digest=service.digest_events(now - timedelta(days=1)) if admin else None,
		filtered=filters != {'hazard': '', 'region': '', 'level': 'orange', 'days': 30, 'q': ''},
		recent=now - timedelta(days=1),
	)
	if request.headers.get('HX-Request') and not request.headers.get('HX-Boosted'):
		return render_template('watch/_results.html', **context)
	return render_template('watch/board.html', title='Watch', **context)


@watch.route('/watch/rules', methods=['POST'])
@login_required
def add_rule():
	kind = (request.form.get('kind') or '').strip()
	value = (request.form.get(kind) or request.form.get('value') or '').strip()
	if kind != 'region':
		value = value.upper()
	if kind not in service.RULE_KINDS or not service.valid_rule(kind, value):
		flash('Choose a hazard, a region or a country to follow.', 'warning')
		return redirect(url_for('watch.board'))
	exists = db.session.query(WatchRule).filter_by(user_id=current_user.id, kind=kind, value=value).first()
	if exists is None:
		db.session.add(WatchRule(user_id=current_user.id, kind=kind, value=value))
		db.session.commit()
	flash(f'You now follow {service.rule_label(kind, value)}. Orange and Red alerts for it will reach you.', 'success')
	return redirect(url_for('watch.board'))


@watch.route('/watch/rules/<int:rule_id>/delete', methods=['POST'])
@login_required
def delete_rule(rule_id):
	rule = db.session.get(WatchRule, rule_id)
	if rule is None or rule.user_id != current_user.id:
		abort(404)
	label = service.rule_label(rule.kind, rule.value)
	db.session.delete(rule)
	db.session.commit()
	flash(f'You no longer follow {label}.', 'success')
	return redirect(url_for('watch.board'))
