"""Fixed choices for template details. Lists, so the library's filters stay tidy."""

SOFTWARE = [
	'QGIS', 'ArcGIS Pro', 'ArcGIS Online', 'Adobe Illustrator', 'Adobe InDesign', 'Excel', 'Power BI',
	'Tableau', 'Python', 'R', 'Kobo', 'ODK', 'Figma', 'Canva', 'Word', 'PowerPoint', 'Other',
]

HAZARDS = [
	'Any hazard', 'Flood', 'Cyclone', 'Earthquake', 'Drought', 'Epidemic', 'Population movement',
	'Conflict', 'Fire', 'Volcano', 'Tsunami', 'Landslide', 'Heatwave', 'Cold wave', 'Food insecurity',
]

REGIONS = ['Global', 'Africa', 'Americas', 'Asia Pacific', 'Europe', 'Middle East and North Africa']

LANGUAGES = ['English', 'French', 'Spanish', 'Arabic', 'Portuguese', 'Russian', 'Other']

LICENSES = [
	('', 'Not set'),
	('SIMS members only', 'SIMS members only: reuse within SIMS responses'),
	('IFRC network', 'IFRC network: reuse within the Red Cross Red Crescent Movement'),
	('CC BY 4.0', 'CC BY 4.0: anyone, with credit'),
	('CC BY-SA 4.0', 'CC BY-SA 4.0: anyone, with credit, same licence'),
	('CC0', 'CC0: public domain'),
	('MIT', 'MIT (code)'),
	('Other', 'Other: see the usage notes'),
]
LICENSE_VALUES = [value for value, _ in LICENSES if value]
# licences that allow anyone to reuse the work: only these can be made public
OPEN_LICENSES = ('CC BY 4.0', 'CC BY-SA 4.0', 'CC0', 'MIT')

# file extension -> the upload form's format value
FORMATS_BY_EXTENSION = {
	'.ai': 'AI', '.apk': 'APK', '.csv': 'CSV', '.doc': 'DOC', '.docx': 'DOCX', '.gpkg': 'GPKG', '.html': 'HTML',
	'.indd': 'INDD', '.jpg': 'JPG', '.jpeg': 'JPEG', '.js': 'JS', '.json': 'JSON', '.kml': 'KML', '.kmz': 'KMZ',
	'.pbix': 'PBIX', '.pdf': 'PDF', '.png': 'PNG', '.ppt': 'PPT', '.pptx': 'PPTX', '.psd': 'PSD', '.py': 'PY',
	'.qgz': 'QGIS', '.qgs': 'QGIS', '.shp': 'SHP', '.sql': 'SQL', '.svg': 'SVG', '.txt': 'TXT', '.xls': 'XLS',
	'.xlsx': 'XLSX', '.xml': 'XML', '.zip': 'ZIP',
}


def format_for(filename, default='OTHER'):
	import os
	_, ext = os.path.splitext((filename or '').lower())
	return FORMATS_BY_EXTENSION.get(ext, default)


def clean_tags(text, limit=12):
	"""'flood, 3W ,  sitrep' -> ['flood', '3W', 'sitrep']: trimmed, deduplicated, at most `limit`."""
	seen, tags = set(), []
	for raw in (text or '').replace(';', ',').split(','):
		tag = ' '.join(raw.split())[:40]
		if tag and tag.lower() not in seen:
			seen.add(tag.lower())
			tags.append(tag)
	return tags[:limit]


def keep_known(values, allowed):
	"""Only the values in `allowed`, in its order (form input is never trusted)."""
	chosen = set(values or ())
	return [v for v in allowed if v in chosen]
