# Versions

## Prochaine version

- **Interface en anglais** : la page du PC, le téléphone, la voix et la fenêtre du GPS existent maintenant en français et en anglais. Le GPS suit la langue du navigateur de chaque appareil ; un choix « Langue » sur la page du PC permet de la fixer.
- EN : **English interface**: the PC page, the phone, the voice and the GPS window are now available in French and in English. The GPS follows the browser language of each device; a “Language” choice on the PC page lets you set it.
- EN : **Roundabouts**: the GPS gives a single instruction, “take exit 2”, instead of a string of turns or nothing at all. The route follows the ring in the right direction, including in the United Kingdom, instead of cutting through the centre.
- EN : Very large roundabouts, which the game map builds from several pieces of road, keep the old guidance for now.
- EN : The map is rebuilt by itself the first time this version starts.
- **Ronds-points** : le GPS annonce une seule consigne, « prends la 2e sortie », au lieu d'une suite de virages ou de rien du tout. L'itinéraire suit l'anneau dans le bon sens, y compris au Royaume-Uni, au lieu de couper par le centre.
- Les très grands ronds-points, que la carte du jeu assemble avec plusieurs morceaux de route, gardent pour l'instant l'ancien guidage.
- La carte se refait toute seule au premier lancement de cette version.

## 0.8.0

- **Ferme le jeu avant d'installer cette version** : le plugin du jeu change, et le GPS ne peut pas le remplacer pendant que le jeu tourne. Tant que l'ancien plugin est en place, l'ancien affichage reste.
- **Mission de fret** : un fil de mission montre le chargement, la route avec sa barre de progression, puis la livraison avec la marge avant l'heure limite. Les dégâts du camion, de la remorque et de la cargaison restent visibles à côté.
- Tant que la remorque n'est pas chargée, le GPS guide vers l'expéditeur, puis vers la livraison.
- **Lignes d'autocar** : plan de ligne avec les arrêts et leurs horaires, l'avance ou le retard, les voyageurs à bord, leur satisfaction et les dégâts du bus. Le GPS guide vers l'arrêt suivant. Nouveauté pas encore essayée sur une vraie ligne : si quelque chose cloche, utilise « Signaler un problème » sur la page du PC.
- **Pastilles d'alerte**, sans voix : amendes, péages et traversées pendant quelques secondes ; carburant bas ou moteur trop chaud tant que le voyant est allumé.
- **Bilan de fin de mission** en plein écran, jusqu'à ce que tu reprennes la route.
- American Truck Simulator : les montants sont en dollars.
- La carte se refait toute seule au premier lancement de cette version, pour y ajouter les arrêts de bus.

## 0.7.10

- **Itinéraire qui passait par une route barrée** (croix sur la carte du jeu) : certaines routes sont marquées dans la carte comme « à éviter par le GPS ». Le GPS du jeu respecte cette marque, le nôtre l'ignorait. Il contourne maintenant ces routes et n'y passe que s'il n'existe aucun autre chemin.
- La carte se refait toute seule au premier lancement de cette version. La correction des sens uniques des Balkans (0.7.8) ne s'appliquait qu'en refaisant la carte à la main : c'est maintenant fait pour tout le monde.

## 0.7.9

- Nouveau bouton **« Signaler un problème »** sur la page du PC : écris en une phrase ce qui ne va pas, le GPS joint tout seul son diagnostic, les dernières minutes de guidage (position, cap, itinéraire, manœuvres annoncées) et le morceau de carte autour, puis envoie le tout à Zyphro. C'est ce qui permet de rejouer la scène — un « il me fait tourner dans une route barrée » ne se corrige pas sans elle. Rien n'est envoyé sans ce clic, et si l'envoi n'aboutit pas (pas d'internet), le rapport est enregistré sur le PC pour être transmis à la main.

## 0.7.8

- Dégâts du camion sur une seule ligne : trois pictogrammes (camion, remorque, palette) suivis du pourcentage, dont la couleur va du vert au rouge quand l'usure monte. Les trois libellés et leurs barres sont remplacés.
- Nouveau choix sur la page du PC, « Taille de l'écriture » : petite, normale, grande ou très grande. Agrandit la mission et l'ordinateur de bord, et élargit la colonne de droite quand l'appareil est couché.
- Deux boutons **+** et **−** en bas à gauche de la carte complète, pour zoomer au doigt sans pincer.
- La carte complète est redessinée façon Waze : chaussée claire bordée d'un liseré, autoroutes et nationales ambrées, itinéraire bleu épais.
- Nouveau choix sur la page du PC, « Couleurs de la carte complète » : sombre (par défaut) ou clair. La vue de guidage reste sombre.
- **Itinéraire qui passait sur la chaussée de gauche** (Macédoine, Grèce, Balkans de l'Ouest) : les définitions de routes du jeu étaient mal découpées, et 28 routes de cette région — dont les trois « sens unique » et trois terre-pleins centraux — étaient lues comme des autoroutes à double sens. Les terre-pleins ne sont plus praticables et les sens uniques sont respectés. **Refais la carte pour en profiter.** Le réseau du jeu de base n'était pas touché et ne change pas.
- Nouveau choix sur la page du PC, « Voix » : l'appareil annonce les manœuvres à voix haute (à 1 km, à 300 m, puis au moment de tourner), le contresens et l'arrivée, avec les distances de l'écran. Touche l'écran une fois après l'ouverture de la page pour que le navigateur autorise le son.

## 0.7.7

- Distances comme dans le jeu : la carte du jeu est compressée (environ 1 km parcouru pour 19 km annoncés, et moins en ville), et le GPS lit maintenant l'échelle que le jeu lui donne à chaque instant. La distance restante et l'heure d'arrivée sont celles du GPS du jeu pendant une mission, et à l'échelle du jeu le reste du temps.
- Nouveau choix sur la page du PC, « Distances des manœuvres et des radars » : « Comme le jeu » (par défaut, les mêmes chiffres que le GPS du jeu) ou « Réellement parcourues » (la distance que l'on voit par le pare-brise).
- Distance restante et heure d'arrivée prévue affichées dans le bandeau de mission, en rouge si l'arrivée tombe après l'heure limite.
- Radars annoncés à tort : les grands panneaux de limitation dont le dessin comporte un radar (« 100 / 60 interdiction de doubler ») étaient pris pour des radars. Ils sont écartés ; refais la carte pour en profiter.
- Heure d'arrivée aussi sur un trajet court (un seul tronçon de route) : elle manquait.

## 0.7.6

- Gros mods dont l'archive ne donne pas sa liste de dossiers (ProMods : modèles, textures, médias) : plus signalés comme « illisibles » sur la page du PC, ils sont lus par leur contenu et montés comme les autres
- Nouveau bouton « Enregistrer les secteurs illisibles » sur la page du PC : quand un mod laisse des coins vides sur la carte, il enregistre ces morceaux de carte (et seulement eux) dans un fichier à envoyer, pour que leur version soit ajoutée au GPS

## 0.7.5

- Cartes de mods (ProMods et autres) enfin lues en entier : leurs secteurs restés dans une version plus ancienne que le jeu étaient ignorés, et la région restait vide à l'écran
- Un mod qui nomme ses modèles autrement que le jeu ne fait plus échouer la construction de la carte
- Nouveau bouton « Enregistrer le fichier de diagnostic » sur la page du PC : un fichier texte à envoyer quand quelque chose ne marche pas (version, jeux, mods actifs, construction de la carte, réponse du navigateur du téléphone ; ni mot de passe, ni adresse du réseau, ni nom de compte)

## 0.7.4

- Écran couché (tablette, téléphone) : carte à gauche, mission, camion et lieux à venir en colonne à droite
- Plein écran sur le téléphone et la tablette : la barre d'adresse disparaît dès que tu touches l'écran, et la page peut s'ajouter à l'écran d'accueil comme une application
- Licence inchangée (**PolyForm Noncommercial 1.0.0**) : la notice nomme désormais le projet, et le code repris de ts-map (licence MIT) est rappelé directement dans le fichier de licence.
- ZGPS est gratuit, sans option payante. Soutien par don libre sur [Ko-fi](https://ko-fi.com/zyphro3d), sans contrepartie.

## 0.7.3

- Cartes ajoutées par des mods (dossier `mod` ou Steam Workshop) affichées sur le GPS : ZGPS lit la liste des mods actifs quand tu ouvres ton profil dans le jeu, puis refait la carte
- Dossier de mods déplacé avec l'option de lancement `-homedir` reconnu dès que le jeu tourne
- Un mod protégé que ZGPS ne peut pas lire est signalé sur la page du PC

## 0.7.2

- Régions des DLC Road to the Black Sea et West Balkans affichées chez ceux qui les possèdent (la carte est refaite au premier lancement)

## 0.7.1

- Carte et itinéraire affichés quand ETS2 et ATS sont installés tous les deux (le jeu lancé n'était pas reconnu sur un Windows en français)

## 0.7.0

- Guidage sur téléphone et tablette, relié directement au PC par le Wi-Fi
- Carte construite depuis les fichiers du jeu, pour ETS2 et ATS
- Vue (guidage ou carte complète) et lieux affichés choisis sur le PC, suivis par le téléphone
- Mise à jour en un clic depuis la page du PC
