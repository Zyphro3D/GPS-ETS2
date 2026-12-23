"""Lecture de la mémoire partagée Local\\ZGpsEts2 écrite par le plugin zgps_ets2.dll (ETS2/ATS).

`python telemetry.py` affiche l'état une fois par seconde (essai en jeu)."""
import mmap
import struct
import time

NAME = "Local\\ZGpsEts2"
FMT = "<IIII3d3f4fIIQIIf" + "64s" * 5
SIZE = struct.calcsize(FMT)
FIELDS = ("magic version seq paused x y z heading pitch roll speed speed_limit nav_distance nav_time "
          "game_time on_job income delivery_time planned_km cargo_mass "
          "src_city src_company dst_city dst_company cargo").split()
# version 2 du plugin (11/12/2026) : ordinateur de bord à la suite (pauses, carburant, usure) ; un ancien plugin (v1) reste lisible
FMT2 = FMT + "ii3f5fI4f"
SIZE2 = struct.calcsize(FMT2)
FIELDS2 = FIELDS + ("rest_stop mandatory_break fuel fuel_range fuel_capacity wear_engine wear_transmission wear_cabin wear_chassis wear_wheels "
                    "trailer_connected trailer_wear_chassis trailer_wear_body trailer_wear_wheels cargo_damage").split()
# version 3 (18/12/2026) : échelle locale de la carte (canal local.scale du SDK), -1 si le jeu ne la donne pas
FMT3 = FMT2 + "f"
SIZE3 = struct.calcsize(FMT3)
FIELDS3 = FIELDS2 + ["local_scale"]
# version 4 (23/12/2026) : genre de mission (1 fret, 2 véhicules, 3 ligne d'autocar), jetons de la destination,
# arrêt de destination de l'étape en cours d'une ligne d'autocar
FMT4 = FMT3 + "I64s64sII32s64s64sI"
SIZE4 = struct.calcsize(FMT4)
FIELDS4 = FIELDS3 + ("job_kind dst_city_id dst_company_id bus_stages bus_stage bus_stop_type bus_stop_id bus_stop_name "
                     "bus_arrival").split()
# version 5 (23/12/2026) : détail de la mission, voyants, étapes de la ligne d'autocar et derniers événements
STOPS, STOP_FMT = 16, "40s6I"
STOP_FIELDS = "dst dep_plan dep_real arr_plan arr_real entering leaving".split()
EVENTS, EVENT_FMT = 8, "4Iqi3fIIqq48s48s48s"
EVENT_FIELDS = ("num kind job_kind game_time amount xp damage distance satisfaction duration limit fines fees "
                "text from to").split()
FMT5 = FMT4 + "32s4If64s64sqq3f7Iif40sI" + STOP_FMT * STOPS + "I" + EVENT_FMT * EVENTS
SIZE5 = struct.calcsize(FMT5)
FIELDS5 = (FIELDS4 + ("job_market special cargo_loaded loaded_time unit_count unit_mass src_city_id src_company_id "
                      "trip_fines trip_fees cruise consumption odometer warn_fuel warn_air warn_air_emergency warn_oil "
                      "warn_water warn_battery engine_on mp_offset bus_satisfaction bus_origin stop_count").split()
           + [f"stop{i}_{f}" for i in range(STOPS) for f in STOP_FIELDS] + ["event_count"]
           + [f"event{i}_{f}" for i in range(EVENTS) for f in EVENT_FIELDS])
LAYOUT = {1: (FMT, FIELDS), 2: (FMT2, FIELDS2), 3: (FMT3, FIELDS3), 4: (FMT4, FIELDS4), 5: (FMT5, FIELDS5)}
TEXTS = ("src_city", "src_company", "dst_city", "dst_company", "cargo",
         "dst_city_id", "dst_company_id", "bus_stop_type", "bus_stop_id", "bus_stop_name", "job_market", "src_city_id", "src_company_id", "bus_origin")
NO_U32 = 0xFFFFFFFF   # entier que le jeu n'a pas donné
NO_VALUE = 0x7FFFFFFF
MAGIC = 0x3150475A


def texte(b):
    return b.split(b"\0", 1)[0].decode("utf-8", "ignore")   # un nom long peut être coupé au milieu d'une lettre accentuée


def decode(ver, raw):
    """octets de la mémoire partagée (version du plugin connue) -> état."""
    fmt, fields = LAYOUT[ver]
    d = dict(zip(fields, struct.unpack(fmt, raw)))
    for k in TEXTS:
        if k in d:
            d[k] = texte(d[k])
    # Vu en jeu (11/12) : le jeu envoie une valeur négative (-1 m/s) quand la limite est inconnue
    d["speed_limit"] = max(d["speed_limit"], 0.0)
    if ver >= 5:
        def ligne(prefixe, noms):
            o = {f: d.pop(prefixe + f) for f in noms}
            return {f: texte(v) if isinstance(v, bytes) else None if v == NO_U32 else v for f, v in o.items()}
        stops = [ligne(f"stop{i}_", STOP_FIELDS) for i in range(STOPS)]
        d["stops"] = stops[:min(d["stop_count"], STOPS)]
        events = [ligne(f"event{i}_", EVENT_FIELDS) for i in range(EVENTS)]
        d["events"] = sorted((e for e in events if e["num"]), key=lambda e: e["num"])   # du plus ancien au plus récent
    return d


class Telemetry:
    def __init__(self):
        self.mm = None
        self.ver = 1

    def _open(self):
        # mmap avec tagname ouvre la mémoire si elle existe ; sinon Windows en crée une vide (magic = 0)
        try:
            mm = mmap.mmap(-1, SIZE, tagname=NAME, access=mmap.ACCESS_READ)
        except OSError:
            return None
        if struct.unpack_from("<I", mm, 0)[0] != MAGIC:
            mm.close()
            return None
        self.ver = min(max(struct.unpack_from("<I", mm, 4)[0], 1), max(LAYOUT))
        if self.ver > 1:  # plugin récent : vue plus grande sur la même mémoire
            try:
                big = mmap.mmap(-1, struct.calcsize(LAYOUT[self.ver][0]), tagname=NAME, access=mmap.ACCESS_READ)
                mm.close()
                return big
            except OSError:
                self.ver = 1
        return mm

    def read(self):
        """Dernier état cohérent (dict), ou None si le jeu ou le plugin ne tourne pas."""
        if self.mm is None:
            self.mm = self._open()
            if self.mm is None:
                return None
        for _ in range(20):
            s1 = struct.unpack_from("<I", self.mm, 8)[0]
            raw = self.mm[:struct.calcsize(LAYOUT[self.ver][0])]
            if s1 % 2 == 0 and struct.unpack_from("<I", self.mm, 8)[0] == s1:
                return decode(self.ver, raw)
            time.sleep(0.001)
        return None


if __name__ == "__main__":
    t = Telemetry()
    while True:
        d = t.read()
        if d is None:
            print("en attente du jeu (plugin non chargé)")
        else:
            print(f"seq={d['seq']} pause={d['paused']} x={d['x']:.1f} z={d['z']:.1f} cap={d['heading']:.3f} "
                  f"{d['speed'] * 3.6:.0f} km/h lim={d['speed_limit'] * 3.6:.0f} reste={d['nav_distance'] / 1000:.1f} km "
                  f"mission={d['on_job']} {d['src_city']}->{d['dst_city']} {d['cargo']} {d['income']}")
        time.sleep(1)
