"""IFRC regions and GDACS hazard types for the watch board.

REGION_COUNTRIES lists ISO3 codes per IFRC region, as GO assigns them (GO /api/v2/country,
December 2026). A country GO gives no region (some territories) has none here either."""

REGIONS = {
	'africa': 'Africa',
	'americas': 'Americas',
	'asia_pacific': 'Asia Pacific',
	'europe': 'Europe',
	'mena': 'Middle East and North Africa',
}

REGION_COUNTRIES = {
	'africa': frozenset('''
		AGO BDI BEN BFA BWA CAF CIV CMR COD COG COM CPV DJI ERI ETH GAB
		GHA GIN GMB GNB GNQ KEN LBR LSO MDG MLI MOZ MRT MUS MWI NAM NER
		NGA RWA SDN SEN SLE SOM SSD STP SWZ SYC TCD TGO TZA UGA ZAF ZMB
		ZWE
	'''.split()),
	'americas': frozenset('''
		ABW ARG ASM ATG BHS BLZ BOL BRA BRB CAN CHL COL CRI CUB DMA DOM
		ECU GRD GTM GUM GUY HND HTI JAM KNA LCA MEX MNP MSR NIC PAN PER
		PRY SLV SUR TTO URY USA VCT VEN VIR
	'''.split()),
	'asia_pacific': frozenset('''
		AFG AUS BGD BRN BTN CCK CHN COK CXR FJI FSM HMD IDN IND JPN KHM
		KIR KOR LAO LKA MDV MHL MMR MNG MYS NFK NPL NZL PAK PHL PLW PNG
		PRK SGP SLB THA TKL TLS TON TUV VNM VUT WSM
	'''.split()),
	'europe': frozenset('''
		ALB AND ARM AUT AZE BEL BGR BIH BLR BVT CHE CYM CYP CZE DEU DNK
		ESP EST FIN FLK FRA FRO GBR GEO GGY GRC GRL HRV HUN IMN IOT IRL
		ISL ISR ITA JEY KAZ KGZ LIE LTU LUX LVA MCO MDA MKD MLT MNE NLD
		NOR POL PRT ROU RUS SGS SMR SRB SVK SVN SWE TCA TJK TKM TUR UKR
		UZB VGB XKX
	'''.split()),
	'mena': frozenset('''
		ARE BHR DZA EGY IRN IRQ JOR KWT LBN LBY MAR PSE QAT SAU SYR TUN
		YEM
	'''.split()),
}

COUNTRY_REGION = {iso3: region for region, codes in REGION_COUNTRIES.items() for iso3 in codes}


# GDACS event types -> label. GDACS codes are the keys stored in watch_event.hazard.
HAZARDS = {
	'EQ': 'Earthquake',
	'TC': 'Tropical cyclone',
	'FL': 'Flood',
	'VO': 'Volcano',
	'DR': 'Drought',
	'WF': 'Wildfire',
	'TS': 'Tsunami',
	'OT': 'Other',
}

# GO disaster type ids (EmergencyType.emergency_type_go_id) for each hazard, used to
# match an event to an existing SIMS emergency in the same country
HAZARD_GO_TYPES = {
	'EQ': {2},
	'TC': {4, 23},  # cyclone, storm surge
	'FL': {12, 27},  # flood, pluvial/flash flood
	'VO': {8},
	'DR': {20, 21},  # drought, food insecurity
	'WF': {15},
	'TS': {11},
}

# ReliefWeb disaster type codes -> GDACS hazard codes
RELIEFWEB_TYPES = {
	'EQ': 'EQ', 'TC': 'TC', 'FL': 'FL', 'FF': 'FL', 'VO': 'VO', 'DR': 'DR', 'WF': 'WF', 'TS': 'TS',
}

# alert levels, lowest first; RANK orders them (None, for ReliefWeb, ranks lowest)
ALERT_LEVELS = ('Green', 'Orange', 'Red')
RANK = {None: 0, 'Green': 1, 'Orange': 2, 'Red': 3}
NOTIFY_LEVELS = ('Orange', 'Red')


def region_of(iso3):
	return COUNTRY_REGION.get((iso3 or '').upper())


def hazard_label(code):
	return HAZARDS.get(code, code or 'Other')
