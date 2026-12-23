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
LAYOUT = {1: (FMT, FIELDS), 2: (FMT2, FIELDS2), 3: (FMT3, FIELDS3), 4: (FMT4, FIELDS4)}
TEXTS = ("src_city", "src_company", "dst_city", "dst_company", "cargo",
         "dst_city_id", "dst_company_id", "bus_stop_type", "bus_stop_id", "bus_stop_name")
NO_VALUE = 0x7FFFFFFF
MAGIC = 0x3150475A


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
            fmt, fields = LAYOUT[self.ver]
            raw = self.mm[:struct.calcsize(fmt)]
            if s1 % 2 == 0 and struct.unpack_from("<I", self.mm, 8)[0] == s1:
                d = dict(zip(fields, struct.unpack(fmt, raw)))
                for k in TEXTS:
                    if k in d:
                        d[k] = d[k].split(b"\0", 1)[0].decode("utf-8", "replace")
                # Vu en jeu (11/12) : le jeu envoie une valeur négative (-1 m/s) quand la limite est inconnue
                d["speed_limit"] = max(d["speed_limit"], 0.0)
                return d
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
