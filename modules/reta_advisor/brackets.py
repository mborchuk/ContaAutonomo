#!/usr/bin/env python3
"""
RETA contribution brackets — versioned config data, keyed by year.

The bracket table changes every year by BOE (standing rule F6-D1). Each
bracket has a minimum contribution base; the lowest monthly quota of the
bracket is that base times the contribution rate of the year, MEI included.
The quotas are calculated here, so a new rate changes every one of them.
VERIFY against current Seguridad Social / BOE sources before each fiscal
year — table version is shown in the UI.

Sources to check on annual update:
  - https://www.seg-social.es (Cotización RETA / rendimientos netos)
  - BOE: orden de cotización for the year

Each bracket: (monthly net yield lower bound exclusive, upper bound inclusive,
monthly quota EUR). Upper bound None = no limit.

Annual update (each January): the owner checks the new year in Taxes → Tax
Data and confirms the table or enters the new brackets and rate (`apply_values`
below). Years without a table use the latest earlier one and the advisor shows
a "verify" note until then. A release adds the year here.
"""
from .yearly import resolve

BRACKET_TABLE_VERSION = "2027.1"

# Generic deduction applied to net yield before bracket lookup (7% general,
# 3% for corporate autónomos — setting on the module page).
GENERIC_DEDUCTION_PCT = 7.0

# (lower_exclusive, upper_inclusive, minimum contribution base), EUR a month:
# Real Decreto-ley 13/2022, disposición transitoria primera, table for 2025
# (BOE-A-2022-12482). The same bases apply in 2026 (Orden PJC/297/2026,
# BOE-A-2026-7296) and in 2027 (Real Decreto-ley 46/2026, art. 3.4,
# BOE-A-2026-26373), which only raises the maximum base of the last two
# brackets; the advisor does not use the maximum bases.
MINIMUM_BASES_2025 = [
    (0.0,     670.0,   653.59),   # reduced table
    (670.0,   900.0,   718.95),
    (900.0,  1166.70,  849.67),
    (1166.70, 1300.0,  950.98),   # general table
    (1300.0,  1500.0,  960.78),
    (1500.0,  1700.0,  960.78),
    (1700.0,  1850.0, 1143.79),
    (1850.0,  2030.0, 1209.15),
    (2030.0,  2330.0, 1274.51),
    (2330.0,  2760.0, 1356.21),
    (2760.0,  3190.0, 1437.91),
    (3190.0,  3620.0, 1519.61),
    (3620.0,  4050.0, 1601.31),
    (4050.0,  6000.0, 1732.03),
    (6000.0,  None,   1928.10),
]

MINIMUM_BASES = {
    2026: MINIMUM_BASES_2025,
    2027: MINIMUM_BASES_2025,
}

# Total RETA contribution rate on the chosen base (quota = base × rate):
# contingencias comunes 28.30 + profesionales 1.30 + cese de actividad 0.90 +
# formación profesional 0.10 + MEI. The MEI rises every year until 2029
# (Ley General de la Seguridad Social, disposición transitoria 43.ª): 0.90 in
# 2026 (Orden PJC/297/2026, BOE 31 March 2026), 1.00 in 2027. Checked on
# 28 December 2026; the cotización order for 2027 was not published yet.
# VERIFY each year against the Seguridad Social; also used by the IRPF what-if
# simulator to turn a base into a monthly quota.
CONTRIBUTION_RATES = {
    2026: 31.50,
    2027: 31.60,
}


def quotas(bases, rate_pct):
    """The bracket table [(lower, upper, monthly quota)] of `bases` at a rate."""
    return [(lower, upper, round(base * rate_pct / 100, 2)) for lower, upper, base in bases]


# Tables per year: (lower_exclusive, upper_inclusive, monthly_quota).
BRACKET_TABLES = {year: quotas(bases, CONTRIBUTION_RATES[year])
                  for year, bases in MINIMUM_BASES.items()}
BRACKETS = BRACKET_TABLES[2026]


def contribution_rate_for_year(year):
    """Return (table_year, rate_pct, is_fallback)."""
    return resolve(CONTRIBUTION_RATES, year)


def brackets_for_year(year):
    """Return (table_year, brackets, is_fallback)."""
    return resolve(BRACKET_TABLES, year)


def bracket_for(monthly_net_yield, brackets=None):
    """Return (index, lower, upper, quota) for a monthly net yield in EUR.

    `brackets` defaults to the 2026 table. Negative/zero yields land in the
    lowest bracket (minimum quota still due).
    """
    brackets = brackets or BRACKETS
    value = max(0.0, monthly_net_yield)
    for idx, (lo, hi, quota) in enumerate(brackets):
        if hi is None or value <= hi:
            if value > lo or idx == 0:
                return idx, lo, hi, quota
    # Fallback: top bracket (should be unreachable).
    idx = len(brackets) - 1
    lo, hi, quota = brackets[idx]
    return idx, lo, hi, quota


# --- Values the owner can change in Tax Data ---------------------------------- #

def fields(brackets, rate_pct):
    """The RETA table as Tax Data fields: the rate, and for each bracket its
    upper limit (not the last: no limit) and its monthly quota."""
    out = [{'key': 'rate', 'label': 'Contribution rate (%)', 'kind': 'percent',
            'value': rate_pct}]
    for i, (_lo, hi, quota) in enumerate(brackets):
        row = f'Bracket {i + 1}'
        if hi is not None:
            out.append({'key': f'upper_{i}', 'label': f'{row}: up to (EUR a month)',
                        'kind': 'money', 'value': hi, 'row': row,
                        'col': 'Net income up to (EUR a month)'})
        out.append({'key': f'quota_{i}', 'label': f'{row}: monthly quota (EUR)',
                    'kind': 'money', 'value': quota, 'row': row,
                    'col': 'Monthly quota (EUR)'})
    return out


def apply_values(brackets, rate_pct, values):
    """(brackets, rate_pct) with the values entered in Tax Data. Each lower
    limit is the upper limit of the bracket before it."""
    out, lower = [], 0.0
    for i, (_lo, hi, quota) in enumerate(brackets):
        upper = values.get(f'upper_{i}', hi) if hi is not None else None
        out.append((lower, upper, values.get(f'quota_{i}', quota)))
        lower = upper
    return out, values.get('rate', rate_pct)


def validate(brackets, values):
    """A sentence when the entered values cannot be a bracket table, else None."""
    new, rate = apply_values(brackets, 0.0, values)
    if 'rate' in values and not 0 < values['rate'] < 100:
        return 'The contribution rate must be between 0 and 100 %.'
    uppers = [hi for _lo, hi, _q in new if hi is not None]
    if any(b <= a for a, b in zip(uppers, uppers[1:])) or (uppers and uppers[0] <= 0):
        return 'Each bracket must end above the one before it.'
    if any(q <= 0 for _lo, _hi, q in new):
        return 'Every monthly quota must be above zero.'
    return None
