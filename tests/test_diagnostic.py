"""Fichier de diagnostic : contenu utile, et rien qui identifie la machine du joueur.

Le fichier est fait pour être envoyé : il ne doit porter ni le nom du compte Windows,
ni les adresses du réseau local, et seulement les clés qu'on a décidé de garder.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))
import diagnostic                                                     # noqa: E402


def frais():
    diagnostic._NOTES.clear()
    diagnostic._APPAREILS.clear()


def test_masque_le_compte_et_les_adresses(monkeypatch):
    frais()
    monkeypatch.setenv("USERNAME", "pratu")
    diagnostic.note("carte depuis C:/Users/pratu/jeux, serveur sur 192.168.1.33")
    t = diagnostic.texte()
    assert "pratu" not in t
    assert "192.168.1.33" not in t
    assert "<utilisateur>" in t and "<adresse-locale>" in t


def test_appareil_garde_les_cles_utiles_et_jette_le_reste():
    frais()
    diagnostic.appareil("192.168.1.33", {"ua": "Chrome/131", "mode": "navigateur",
                                         "plein_ecran_obtenu": "échec : NotAllowedError",
                                         "cookie": "secret", "position": [1, 2]})
    t = diagnostic.texte()
    assert "plein_ecran_obtenu : échec : NotAllowedError" in t
    assert "secret" not in t and "position" not in t


def test_journal_borne():
    frais()
    for i in range(diagnostic.MAX_NOTES + 50):
        diagnostic.note(f"ligne {i}")
    assert len(diagnostic._NOTES) == diagnostic.MAX_NOTES
    assert "ligne 0" not in diagnostic.texte()


def test_ecrit_un_fichier(tmp_path, monkeypatch):
    frais()
    monkeypatch.setattr(diagnostic, "CARTES", str(tmp_path))
    p = diagnostic.ecrire({"jeux": {"ets2": "trouvé"}})
    assert os.path.basename(p) == "diagnostic.txt"
    assert "ets2 : trouvé" in open(p, encoding="utf-8").read()
