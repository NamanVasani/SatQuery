"""Worldwide flood-risk training and test regions (west, south, east, north), each 2 x 2 degrees.

TRAIN regions teach the model. TEST regions are never used for training, threshold or calibration
choices: they only measure accuracy, spread over continents, so the score says how well the model
carries to places it has never seen.
"""

TRAIN = {
    "in_bihar": ("India: Bihar, Kosi and Ganga plains", (85.0, 25.3, 87.0, 27.3)),
    "in_assam": ("India: Assam, Brahmaputra valley", (91.0, 25.8, 93.0, 27.8)),
    "bd_jamuna": ("Bangladesh: Jamuna and Padma", (89.0, 23.0, 91.0, 25.0)),
    "kh_mekong": ("Cambodia: Mekong and Tonle Sap", (104.0, 11.5, 106.0, 13.5)),
    "ng_benue": ("Nigeria: Niger and Benue confluence", (6.0, 7.0, 8.0, 9.0)),
    "mz_zambezi": ("Mozambique: lower Zambezi", (34.5, -19.0, 36.5, -17.0)),
    "us_mississippi": ("USA: lower Mississippi", (-91.5, 32.0, -89.5, 34.0)),
    "ar_parana": ("Argentina/Paraguay: Parana", (-60.0, -29.0, -58.0, -27.0)),
    "hu_tisza": ("Hungary/Serbia: Tisza", (19.5, 45.5, 21.5, 47.5)),
    "au_queensland": ("Australia: Fitzroy, Queensland", (148.5, -24.5, 150.5, -22.5)),
}

TEST = {
    "pk_sindh": ("Pakistan: Sindh, lower Indus (Asia)", (67.5, 25.5, 69.5, 27.5)),
    "sd_gezira": ("Sudan: Blue and White Nile (Africa)", (32.0, 13.0, 34.0, 15.0)),
    "bo_beni": ("Bolivia: Beni plains (South America)", (-66.0, -15.0, -64.0, -13.0)),
    "us_redriver": ("USA/Canada: Red River of the North (North America)", (-98.0, 46.5, -96.0, 48.5)),
    "de_elbe": ("Germany: middle Elbe (Europe)", (11.0, 51.5, 13.0, 53.5)),
    "in_kerala": ("India: Kerala coast (Asia, hills and coast)", (75.5, 9.0, 77.5, 11.0)),
    "in_odisha": ("India: Odisha, Mahanadi delta (Asia)", (85.0, 19.5, 87.0, 21.5)),
}
