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
la version actuelle en place. Vigie ne contacte GitHub qu'à ce moment-là, et
n'envoie aucune donnée sur votre Mac.

Pour publier une version : augmenter `VERSION` dans `vigie/__init__.py`, puis
fusionner sur la branche par défaut.

## Ce qu'elle montre

- **En direct** : un réservoir de liquide par composant (processeur, mémoire,
  stockage, batterie), rempli à hauteur de son utilisation. La surface du
  processeur suit chaque cœur, et la mémoire se calcule comme dans le Moniteur
  d'activité.
  - Un clic ouvre le détail d'un réservoir.
  - Les applications flottent en gouttes, d'autant plus grosses qu'elles
    consomment. On peut les attraper et les lancer.
  - Glisser sur les courbes du bas remonte les deux dernières minutes.
- **Stockage** : la place occupée par dossier et les fichiers de plus de 200 Mo.
- **Nettoyage** : caches, vieux journaux et corbeille. Rien n'est supprimé sans
  confirmation, et vos documents ne sont jamais proposés.
- **Ce Mac** : modèle, puce, santé de la batterie, version de macOS.

## Le widget

Il vit dans la barre des menus : trois capsules miniatures donnent le niveau du
processeur, de la mémoire et du stockage. Elles suivent la couleur de la barre et
passent à l'orange ou au rouge seulement en cas de problème.

- **Clic** : le panneau descend, avec les applications qui consomment le plus.
  Un clic ailleurs le referme.
- **Tirer le panneau**, ou l'épingle : il reste à l'écran, à la place choisie.
- **Clic droit** : réglages, processeur en chiffres, ouverture à la connexion.

Fenêtre fermée, Vigie quitte le Dock et ne garde que cette icône. Si la barre des
menus est pleine, macOS cache les icônes en trop, surtout près de l'encoche.

## Limites

- La température du processeur demande les droits administrateur. Vigie affiche
  l'état thermique donné par macOS et la température de la batterie.
- Certains dossiers protégés ne sont lisibles qu'avec l'accès complet au disque
  (Réglages Système, Confidentialité et sécurité).

Aucune donnée ne quitte le Mac. L'animation se met en pause quand la fenêtre est
cachée, et s'arrête si « Réduire les animations » est activé dans macOS.

## Développement

```bash
python3 -m unittest discover tests
```

`tests/essai_mac.py` ouvre l'app complète sur un Mac et vérifie ses fenêtres.
`vigie/ui/liquide.js` dessine le liquide (WebGL 2), sans dépendance.

Police : [Mona Sans](https://github.com/github/mona-sans), licence SIL Open Font
License (`vigie/ui/mona-sans-LICENCE.txt`).
