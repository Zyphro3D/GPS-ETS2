# GPS Zyphro pour Euro Truck Simulator 2 et American Truck Simulator

Un guidage façon Waze sur ton téléphone ou ta tablette, posé à côté du volant pendant que tu roules dans le jeu.

Le GPS tourne sur le PC du jeu. Le téléphone ouvre simplement une page web par le Wi-Fi de la maison : aucune application à installer dessus, aucun compte.

## Fonctionnalités

- **Guidage** : itinéraire vers la livraison, prochaine manœuvre, distance, limite de vitesse, heure limite de livraison.
- **Fret et autocar** : fil de mission ou plan de ligne, dégâts, pastilles d'alerte et bilan de fin de mission.
- **Carte de ton jeu** : construite sur ton PC à partir de tes fichiers, avec les régions que tu possèdes.
- **Cartes de mods** : ajoutées quand tu ouvres ton profil dans le jeu, une fois ZGPS lancé. Un mod protégé, illisible pour ZGPS, est signalé sur la page du PC.
- **Réglages sur le PC** : guidage ou carte complète, lieux affichés (stations, aires, radars…). Le téléphone suit, sans bouton par-dessus le guidage.
- **Connexion par QR code** : tu compares un code à 6 chiffres, puis tu cliques sur « Autoriser » sur le PC.
- **En français et en anglais** : le GPS suit la langue du navigateur, ou celle que tu choisis sur la page du PC.
- **Écran du téléphone gardé allumé** tant que la page est affichée.
- **Mise à jour en un clic**, avec retour automatique à l'ancienne version si la nouvelle ne démarre pas.

## Installation

Il faut Windows 10 ou 11, ETS2 ou ATS installé par Steam, et un téléphone sur le même Wi-Fi que le PC.

1. Télécharge `GPS-ETS2-ATS.zip` dans la [dernière version](https://github.com/Zyphro3D/GPS-ETS2/releases/latest) et décompresse-le où tu veux.
2. Ferme le jeu, puis lance `ZGPS.exe`. Il pose son plugin dans le jeu et prépare la carte.
3. Windows demande si « GPS Zyphro – moteur » peut communiquer sur le réseau : clique sur **Autoriser**, sinon le téléphone ne pourra pas se connecter.
4. Scanne le QR code avec le téléphone, compare le code, clique sur **Autoriser** dans la fenêtre du PC.
5. Lance le jeu et accepte la fenêtre « SDK features ».

La croix range la fenêtre près de l'horloge et le GPS continue. Pour l'arrêter : clic droit sur son icône, puis **Quitter**.

## Vie privée et sécurité

- De lui-même, le GPS ne contacte qu'un site : GitHub, au lancement puis une fois par jour, pour lire le numéro de la dernière version. Il n'y envoie aucune donnée du jeu ni du joueur.
- Rien ne part vers Zyphro sans ton clic sur **« Signaler un problème »** (page du PC). Le rapport contient alors ta description, le diagnostic (version, système, jeux, mods actifs, construction de la carte, appareils connectés), les dernières minutes de guidage (position, vitesse, livraison) et le morceau de carte autour du camion. Le GPS n'y met ni nom de compte, ni mot de passe, ni adresse de ton réseau local.
- Les mises à jour sont signées (Ed25519). Un paquet modifié est refusé, et rien ne s'installe sans un clic.
- Seuls les appareils autorisés sur le PC voient le GPS. Les adresses extérieures au réseau local sont refusées.
- La liaison avec le téléphone est en HTTP, donc non chiffrée : sur un Wi-Fi partagé, quelqu'un pourrait lire la position du camion ou reprendre l'accès d'un téléphone autorisé. Utilise un réseau de confiance.
- Les fichiers du jeu et des mods sont lus, jamais modifiés ni redistribués. Seul le plugin de télémétrie est ajouté, dans `bin\win_x64\plugins`.

## Dépannage

| Problème | À vérifier |
|---|---|
| Le téléphone n'ouvre pas la page | Même Wi-Fi que le PC, pas le réseau « invité » ; `ZGPSMoteur` autorisé dans le pare-feu Windows. |
| « Jeu fermé » alors que le jeu tourne | Fenêtre « SDK features » acceptée au lancement du jeu ; sinon ferme le jeu, relance le GPS, puis le jeu. |
| Pas d'itinéraire | Attendre la fin de la préparation de la carte, puis choisir une livraison dans le jeu. |
| Le téléphone ne se connecte plus | L'adresse du PC a pu changer : scanne de nouveau le QR code. |

## Construire soi-même

La compilation se fait sous Linux, avec Python 3.12 et [uv](https://docs.astral.sh/uv/).

```bash
build/setup.sh      # une fois : compilateur et en-têtes
build/package.sh    # fabrique dist/GPS-ETS2-ATS.zip
for t in tests/test_*.py; do python3 "$t" || break; done
python3 app/server.py --demo    # essai sans le jeu
```

- `app/` : serveur local, pages, lecture des fichiers du jeu, itinéraires, appairage, mise à jour (bibliothèque standard de Python seulement)
- `plugin/` : plugin de télémétrie (SDK officiel de SCS Software)
- `build/` : fenêtre Windows (`launcher/`), paquet, et `release.py`, qui prépare une version signée sans la publier (paquet Python `cryptography` requis, pour les tests aussi)

## Licence

[PolyForm Noncommercial 1.0.0](LICENSE.md) : usage personnel, étude et modification libres ; usage commercial interdit.

La lecture des fichiers du jeu reprend des parties de [ts-map](https://github.com/dariowouters/ts-map) (MIT, © Dario Wouters). Les autres notices sont dans `licences-tierces`.

Projet indépendant, sans lien avec SCS Software. Euro Truck Simulator 2 et American Truck Simulator sont des marques de SCS Software.
