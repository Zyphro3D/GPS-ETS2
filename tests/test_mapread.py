"""Lecture des secteurs de carte : formes anciennes des mods (ProMods) et forme du jeu.

Les mods de carte sont souvent restés dans une version de secteur plus ancienne que le jeu :
les panneaux (ROADSIDE) changent de forme en 906, les courbes (CURVE) en 907. Un écart de
quelques octets décale tout ce qui suit et rend le secteur illisible, donc la région vide.
"""
import os
import struct
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))
import mapread                                                        # noqa: E402
import build_map                                                      # noqa: E402

T_ROADSIDE, T_CURVE = 36, 44


def entete(t, uid=1):
    """en-tête commun d'un objet : type, uid, position, puis 0x34 octets jusqu'aux drapeaux."""
    b = struct.pack('<IQ', t, uid) + b'\0' * (0x34 - 12)
    assert len(b) == 0x34
    return b


def panneau(version, texte=b''):
    """objet ROADSIDE sans panneau ni remplacement, dans la forme de la version demandée."""
    corps = b'\0' * 0x05 + b'\0' * 0x20 + bytes([0])        # drapeaux, modèle/nœud/aspect, 0 panneau
    if version < 906:
        corps += struct.pack('<I', len(texte)) + texte      # longueur du gabarit (puis le texte s'il y en a)
        if texte:
            corps += b'\0' * 4                              # champ sauté quand il y a un gabarit
    else:
        corps += struct.pack('<I', len(texte)) + b'\0' * 4 + texte
        if texte:
            corps += struct.pack('<I', 0)                   # panneaux remplacés
    if version >= 906 and not texte:
        return entete(T_ROADSIDE) + corps                   # bloc fini sans gabarit
    corps += struct.pack('<I', 0)                           # aucun texte remplacé
    return entete(T_ROADSIDE) + corps


def courbe(version):
    if version < 907:
        return entete(T_CURVE) + b'\0' * (0x05 + 0x6C) + struct.pack('<I', 0)
    return entete(T_CURVE) + b'\0' * (0x05 + 0x20) + struct.pack('<I', 0) + struct.pack('<I', 0)


def secteur(version, objets):
    b = struct.pack('<I', version) + b'\0' * 0x0C + struct.pack('<I', len(objets))
    b += b''.join(objets)
    b += struct.pack('<I', 0)        # aucun nœud
    b += struct.pack('<I', 0)        # aucun enfant de zone de visibilité
    return b


@pytest.mark.parametrize('version', [905, 907])
def test_panneau_et_courbe_des_deux_formes(version):
    """un secteur entier doit être consommé exactement : sinon mapread lève et la région est perdue."""
    v, items, _nodes = mapread.parse_sector(secteur(version, [panneau(version), courbe(version)]))
    assert v == version
    assert [i['type'] for i in items] == [T_ROADSIDE, T_CURVE]


def test_panneau_avec_gabarit_905():
    v, items, _ = mapread.parse_sector(secteur(905, [panneau(905, b'abcd')]))
    assert v == 905 and len(items) == 1


def test_jeton_refuse_un_nom_impossible():
    """un mod peut nommer un modèle hors de l'alphabet des jetons : à écarter, pas à faire planter."""
    assert build_map.jeton('speed_cam') is not None
    assert build_map.jeton('Speed-Cam!') is None        # majuscules et tiret
    assert build_map.jeton('a' * 13) is None            # trop long pour un jeton
