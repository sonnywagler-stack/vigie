# Vigie

L'état de votre Mac en direct : processeur, mémoire, stockage, batterie, réseau.
Un widget dans la barre des menus, et une fenêtre pour les détails.

## Installer

Il faut macOS 12 ou plus récent. Dans le Terminal, depuis ce dossier :

```bash
bash installer.sh
```

L'app s'installe dans `~/Applications`, sans mot de passe administrateur.
Pour la retirer : `bash desinstaller.sh`.

## Mettre à jour

Le bouton **Mettre à jour** télécharge la version publiée ici, l'installe et
relance l'app. Les réglages sont conservés, et un échec laisse
la version actuelle en place.

Quand une nouvelle version est prête, une bulle l'annonce une seule fois et le bouton
change de couleur. Vigie montre alors ce qui change et attend votre accord.
Pour le savoir, elle lit une page publique de GitHub à l'ouverture, puis deux fois par
jour. Elle n'envoie aucune donnée sur votre Mac, mais GitHub voit son adresse
Internet, comme pour toute visite. **Annoncer les nouvelles versions**, dans les
réglages du panneau, coupe cette lecture.

Pour publier une version : augmenter `VERSION` dans `vigie/__init__.py`, décrire ce qui
change en tête de `vigie/nouveautes.json`, puis fusionner sur la branche par défaut.

## Ce qu'elle montre

- **En direct** : un relief de 576 pions par composant (processeur, mémoire, stockage,
  batterie), en trois dimensions. Les couleurs vont du froid au chaud.
  - Le processeur est un paysage en mouvement : ses cœurs de gauche à droite, et une
    rangée par seconde, la plus récente devant.
  - Ailleurs, chaque application ou dossier occupe autant de pions qu'il prend de place.
    La mémoire se calcule comme dans le Moniteur d'activité.
  - Les pions se lèvent sous le pointeur, et le relief se tourne en le tirant. Un clic
    ouvre le détail, où survoler une application montre ses pions.
  - Glisser sur les courbes du bas remonte les deux dernières minutes.
- **Préviens-moi quand c'est fini** : la cloche d'une application, dans le panneau ou dans
  l'onglet En direct. Une bulle et un son annoncent la fin de son travail, et la bulle
  attend votre retour si vous êtes ailleurs.
  - Vigie reconnaît deux fins : l'application s'est arrêtée, ou elle est retombée au calme
    après avoir travaillé. Dans ce second cas elle le suppose, et l'écrit. Elle ne sait
    pas si un export a réussi.
  - Une commande lancée par un script (Python, Node, make…) n'est finie que lorsque le
    script l'est aussi.
  - Tant que le travail dure, le Mac ne s'endort pas tout seul : l'écran peut s'éteindre,
    mais fermer le capot l'endort toujours. Sous 10 % de batterie, Vigie le laisse dormir.
- **Bilan, 24 heures** : pourquoi ça a ramé. Chaque ralentissement est daté, avec sa
  cause (processeur saturé, mémoire saturée ou surchauffe) et l'application
  responsable. Glisser sur la courbe rend au relief son état de ce moment-là. Le
  panneau fait de même sur ses courbes d'une heure et de 24 heures.
  - Une minute compte comme lente si le processeur a passé 20 secondes au-dessus de
    85 %, si macOS a signalé une mémoire critique ou un Mac trop chaud, ou s'il a
    déplacé beaucoup de mémoire vers le disque.
  - Vigie garde des noms d'applications et des chiffres, sur ce Mac et pour un jour. Elle
    ne voit pas une application qui se fige seule pendant que le reste va bien.
- **Bilan, batterie** : ce qui a vidé la batterie, pour chaque décharge de la semaine.
  Vigie répartit la charge perdue entre les applications, l'écran avec macOS, et la veille.
  - macOS ne donne pas les watts d'une application : c'est une estimation. Vigie compare
    la puissance que fournit la batterie à l'impact énergétique de chaque application,
    celui du Moniteur d'activité, lu une fois par minute quand le Mac est débranché.
  - L'estimation se précise avec le temps passé sur batterie. Ces relevés restent sur ce
    Mac et s'effacent après une semaine.
- **Bilan, 7 jours** : ce qui a changé sur le disque, le trafic réseau, l'autonomie
  réelle, le travail du processeur jour par jour, et les applications qui en ont pris le
  plus.
  - « Ce qui a grossi » compare deux analyses du stockage. Après la première, Vigie
    la refait une fois par jour, au ralenti et seulement sur secteur.
  - Le lundi, une bulle résume la semaine. Elle se coupe dans l'onglet.
- **Stockage** : la place occupée par dossier et les fichiers de plus de 200 Mo, sur ce
  Mac et sur chaque disque externe branché. Un disque externe s'éjecte aussi d'ici, ou
  du panneau ; s'il est retenu, Vigie dit par quel logiciel. Un disque externe n'est lu
  qu'à votre demande, et un disque Time Machine jamais.
- **Applications** : la place de chacune et sa dernière ouverture. Désinstaller met
  l'application à la corbeille, avec ses caches et réglages. Ses données ne partent
  que si vous les cochez, et rien n'est effacé avant de vider la corbeille.
- **Nettoyage** : **Tout vérifier** lance les cinq recherches d'un coup, puis un seul
  accord nettoie ce qui est coché. Rien ne part sans confirmation.
  - **Caches** : caches, vieux journaux et corbeille. La suppression est définitive,
    et vos documents ne sont jamais proposés.
  - **Montage** : caches et rendus de DaVinci Resolve, Premiere Pro et After Effects, à
    leurs emplacements habituels sur ce Mac, et sur les disques externes choisis. Ils
    vont à la corbeille, logiciel fermé, et ceux qui n'ont pas servi depuis 30 jours sont
    cochés d'avance ; les proxys et médias optimisés, jamais. Pour Final Cut Pro, iMovie
    et CapCut, Vigie mesure la place prise et indique où la libérer dans le logiciel.
  - **Doublons** : fichiers de plus de 1 Mo au contenu strictement identique, comparé
    en entier. Les copies choisies vont à la corbeille et un exemplaire reste toujours
    en place. Les projets de code, les photothèques et les dossiers que gère une
    application (Musique, CapCut, Adobe) sont laissés de côté, comme les copies qui
    ne prennent pas de place (le Finder duplique sans recopier).
  - **Restes** : ce que des applications supprimées ont laissé dans `~/Library`. Un
    fichier n'est proposé que si macOS ne connaît plus son application et si rien du
    même éditeur n'est installé. Tout va à la corbeille, et les données ne sont jamais
    cochées d'avance.
  - **Oubliés** : fichiers de plus de 50 Mo, et de plus de 1 Mo dans Téléchargements, sans
    trace d'utilisation depuis 3 mois, 6 mois ou un an. Une seule trace récente (création,
    modification, ouverture, déplacement) suffit à écarter un fichier. Un logiciel de
    montage peut lire un fichier sans en laisser : ceux dont le dossier sert encore sont
    à part, et rien n'est coché d'avance, sauf les installateurs venus d'Internet.
- **Ce Mac** : modèle, puce, santé de la batterie, version de macOS.

## Le widget

Il vit dans la barre des menus : des colonnes de points donnent le niveau du
processeur, de la mémoire et du stockage. Elles suivent la couleur de la barre et
passent à l'orange ou au rouge seulement en cas de problème.

- **Clic** : le panneau descend, avec cinq reliefs (processeur, mémoire,
  stockage, batterie, réseau). Celui qu'on touche passe devant, avec sa courbe sur
  2 minutes, 1 heure ou 24 heures, ses chiffres clés et les applications qui l'occupent.
- **Quitter une application** : survoler sa ligne, puis confirmer. Elle se ferme
  comme avec Cmd+Q et peut donc proposer d'enregistrer.
- **Tirer le panneau**, ou l'épingle : il reste à l'écran, à la place choisie.
- **Alertes** : une bulle descend sous l'icône si la mémoire sature, si le Mac
  chauffe, si le stockage est presque plein ou si la batterie est faible. Elle ne
  se répète pas avant une demi-heure (un jour pour le stockage).
- **Réglages** (dans le panneau, ou clic droit) : repères et chiffre affichés
  dans la barre, couleurs, alertes, raccourci ⌃⌥V, ouverture à la connexion, annonce
  des nouvelles versions.

L'historique garde les dernières 24 heures dans un fichier local, et le bilan un
résumé des 15 derniers jours. Les moments où Vigie ne tournait pas restent vides.

Fenêtre fermée, Vigie quitte le Dock et ne garde que cette icône. Si la barre des
menus est pleine, macOS cache les icônes en trop, surtout près de l'encoche.

## Limites

- La température du processeur demande les droits administrateur. Vigie affiche
  l'état thermique donné par macOS et la température de la batterie.
- Certains dossiers protégés ne sont lisibles qu'avec l'accès complet au disque
  (Réglages Système, Confidentialité et sécurité).
- Désinstaller ne retire pas ce qu'une application a installé hors de votre dossier
  personnel (pilotes, services dans `/Library`), ni ses données protégées par macOS
  (`~/Library/Containers`).

Aucune donnée sur votre Mac n'est envoyée. L'animation se met en pause quand la fenêtre est
cachée, et s'arrête si « Réduire les animations » est activé dans macOS.

## Développement

```bash
python3 -m unittest discover tests
```

`tests/essai_mac.py` ouvre l'app complète sur un Mac et vérifie ses fenêtres.
`vigie/ui/relief.js` dessine les pions (WebGL 2), sans dépendance.

Polices, sous licence SIL Open Font License (textes dans `vigie/ui`) :
[Hubot Sans](https://github.com/github/hubot-sans) et
[Mona Sans](https://github.com/github/mona-sans) pour le texte,
[Doto](https://github.com/oliverlalan/Doto) pour les grands nombres.
