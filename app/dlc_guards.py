"""Numéros de « DLC guard » des objets de carte → DLC nécessaires (repris de ts-map, licence MIT).

shortcut: table figée (ts-map, 11/2026) ; un numéro inconnu est exclu (prudent). Si SCS ajoute une région,
compléter la table (ts-map/TsMap/Common/Consts.cs).
"""
ETS2 = {0: 'No Guard', 1: 'dlc_east', 2: 'dlc_north', 3: 'dlc_fr', 4: 'dlc_it', 5: 'dlc_fr_and_it', 6: 'dlc_balt', 7: 'dlc_balt_and_east', 8: 'dlc_balt_and_north', 9: 'dlc_blke', 10: 'dlc_blke_and_east', 11: 'dlc_iberia', 12: 'dlc_iberia_and_fr', 13: 'dlc_russia', 14: 'dlc_balt_and_russia', 15: 'dlc_krone', 16: 'dlc_blkw', 17: 'dlc_blkw_and_east', 18: 'dlc_blkw_and_blke', 19: 'dlc_feldbinder', 20: 'dlc_greece', 21: 'dlc_greece_and_blke', 22: 'dlc_greece_and_blkw', 23: 'dlc_polar', 24: 'dlc_polar_and_balt', 25: 'dlc_polar_and_north', 26: 'dlc_iceland', 27: 'dlc_iceland_and_polar'}

ATS = {0: 'No Guard', 1: 'dlc_nevada', 2: 'dlc_arizona', 3: 'dlc_nm', 4: 'dlc_or', 5: 'dlc_wa', 6: 'dlc_wa_and_or', 7: 'dlc_ut', 8: 'dlc_ut_and_nm', 9: 'dlc_id', 10: 'dlc_id_and_or', 11: 'dlc_id_and_ut', 12: 'dlc_id_and_wa', 13: 'dlc_co', 14: 'dlc_co_and_nm', 15: 'dlc_co_and_ut', 16: 'dlc_wy', 17: 'dlc_wy_and_co', 18: 'dlc_wy_and_id', 19: 'dlc_wy_and_ut', 20: 'dlc_tx', 21: 'dlc_tx_and_nm', 22: 'dlc_mt', 23: 'dlc_mt_and_id', 24: 'dlc_mt_and_wy', 25: 'dlc_ok', 26: 'dlc_ok_and_co', 27: 'dlc_ok_and_nm', 28: 'dlc_ok_and_tx', 29: 'dlc_ks', 30: 'dlc_ks_and_co', 31: 'dlc_ks_and_ok', 32: 'dlc_ne', 33: 'dlc_ne_and_co', 34: 'dlc_ne_and_ks', 35: 'dlc_ne_and_wy', 36: 'dlc_ar', 37: 'dlc_ar_and_ok', 38: 'dlc_ar_and_tx', 39: 'dlc_mo', 40: 'dlc_mo_and_ar', 41: 'dlc_mo_and_ks', 42: 'dlc_mo_and_ne', 43: 'dlc_mo_and_ok', 44: 'dlc_ia', 45: 'dlc_ia_and_mo', 46: 'dlc_ia_and_ne', 47: 'dlc_la', 48: 'dlc_la_and_ar', 49: 'dlc_la_and_tx', 50: 'dlc_il', 51: 'dlc_il_and_ia', 52: 'dlc_il_and_mo', 53: 'dlc_sd', 54: 'dlc_sd_and_ia', 55: 'dlc_sd_and_mt', 56: 'dlc_sd_and_ne', 57: 'dlc_sd_and_wy'}

# fichiers du jeu dont le nom n'est pas celui de la région (dlc_balkan_e.scs = Road to the Black Sea, dlc_balkan_w.scs = West Balkans)
FICHIERS = {'dlc_blke': 'dlc_balkan_e', 'dlc_blkw': 'dlc_balkan_w'}


def allowed(table, owned):
    """numéros des régions à garder : sans DLC, ou dont tous les DLC sont possédés (owned : noms des fichiers dlc_*.scs sans extension)."""
    def ok(part):
        n = 'dlc_' + part.removeprefix('dlc_')
        return FICHIERS.get(n, n) in owned
    return {g for g, name in table.items() if g == 0 or all(ok(p) for p in name.split('_and_'))}
