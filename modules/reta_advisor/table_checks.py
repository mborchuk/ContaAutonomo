"""How a person checks the RETA tables of a year — shown by the Tax Data
module (Taxes → Tax Data), where the owner confirms them or enters the new
values. Links checked on 28 December 2026."""

SEG_SOCIAL_BASES = ('Seguridad Social: bases y tipos de cotización',
                    'https://www.seg-social.es/wps/portal/wss/internet/Trabajadores/'
                    'CotizacionRecaudacionTrabajadores/36537')
RDL_46_2026 = ('Real Decreto-ley 46/2026, art. 3: the 2027 contributions (BOE)',
               'https://www.boe.es/diario_boe/txt.php?id=BOE-A-2026-26373')

CHECK_RETA = dict(
    id='es.reta',
    name='RETA brackets and contribution rate',
    holds=('The self-employed (RETA) brackets of the year: each band of monthly net income '
           'with its monthly quota (the minimum contribution base of the band times the '
           'contribution rate) and the contribution rate (31.50 % in 2026, 31.60 % in 2027). '
           'They are set every year in the BOE.'),
    steps=(
        'Open the Seguridad Social page below and find the self-employed scheme section '
        '("Régimen Especial de Trabajadores Autónomos") for the year.',
        'Check the contribution rate, MEI included, and the cotización order it names (for '
        '2026: Orden PJC/297/2026).',
        'Compare each bracket (tramo) with the table on the RETA Advisor page: net income from '
        '/ to, and base mínima × contribution rate = monthly quota.',
    ),
    links=(SEG_SOCIAL_BASES, RDL_46_2026),
    after_check=('Same values: confirm the year. New values: enter them below and save — '
                 'the RETA Advisor uses them for that year. A different number of brackets '
                 'needs an app update.'),
)
