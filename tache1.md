# MISSION : CLONAGE FONCTIONNEL D'APEX MED VERS MEDIFLOW ET REFONTE COMPLÈTE DE L'INTERFACE

## 1. Objectif général

Le projet **Mediflow** est une copie du projet **Apex Med**, avec une nouvelle expérience utilisateur et un nouveau modèle graphique.

L'objectif est de transférer dans le dossier Mediflow toutes les fonctionnalités et configurations essentielles d'Apex Med, puis de remplacer son interface actuelle par le modèle graphique déjà présent dans Mediflow.

Les deux projets devront ensuite évoluer indépendamment.

## 2. Première étape : transfert des éléments essentiels d'Apex Med

Analyse les deux projets et identifie les éléments nécessaires au fonctionnement complet de l'application.

Copie dans le dossier Mediflow uniquement les éléments essentiels :

- Applications et modules Django.
- Modèles, vues, formulaires et serializers.
- Fichiers de configuration et paramètres (`settings`).
- URLs et routage.
- Services, utilitaires et logique métier.
- Permissions, authentification et gestion des utilisateurs.
- Dépendances et fichiers nécessaires à l'exécution.
- Scripts et configurations indispensables au fonctionnement des modules.

**Ne copie pas les anciens fichiers de tâches, historiques de développement, notes de travail ou documents sans utilité fonctionnelle.**

Attention :

- Apex Med est le projet source et doit rester totalement intact.
- Ne modifie, ne déplace, ne supprime et ne renomme aucun fichier dans Apex Med.
- Toutes les opérations de copie et d'adaptation doivent être réalisées dans Mediflow.
- Vérifie les chemins, imports, dépendances et configurations après le transfert.
- Évite les doublons et assure-toi que tous les modules nécessaires sont opérationnels.

## 3. Deuxième étape : reproduction exacte du modèle graphique Mediflow

Avant toute modification, inspecte les fichiers HTML déjà présents à la racine de Mediflow.

Identifie précisément le fichier HTML qui contient le nouveau dashboard et le modèle graphique de référence.

Ce fichier constitue le **modèle de référence obligatoire** pour toute l'interface interne de l'application.

Reproduis fidèlement son expérience utilisateur dans les différents modules :

- Dashboard et tableaux de bord.
- Menus, sidebar et navigation.
- En-têtes et barres d'actions.
- Couleurs, thèmes, typographies et espacements.
- Cartes,Icone,logo et statistiques et indicateurs.
- Formulaires et champs de saisie.
- Modales et fenêtres de confirmation.
- Tableaux de données (`DataTables`).
- Filtres, recherches, pagination et boutons d'action.
- Pages de détails et interfaces de gestion.

**Il ne s'agit pas de s'inspirer du design, mais de le reproduire aussi exactement que possible.**

Remplace les anciens templates internes d'Apex Med actuellement copiés dans Mediflow par les nouveaux templates basés sur le modèle graphique de référence.

Réutilise les mêmes composants, structures HTML, classes CSS, styles,tawind  scripts et comportements visuels que ceux du modèle Mediflow.

Ne conserve pas les anciens designs simplement en changeant quelques couleurs.

## 4. Éléments à préserver impérativement

Certains éléments de Mediflow doivent rester strictement inchangés :

- Les pages publiques existantes à la racine du projet.
- Leurs fichiers HTML, CSS, JavaScript et leurs ressources.
- La page de connexion actuelle.
- Le design, les formulaires et l'expérience utilisateur de connexion.

Ne refais pas ces interfaces et ne les remplace pas par celles d'Apex Med.

En revanche, assure-toi que la connexion fonctionne réellement avec la base de données et le système d'authentification configurés dans Mediflow.

Vérifie également l'existence d'une URL publique permettant d'accéder à l'application. Si elle n'existe pas, configure-la sans modifier le design des pages publiques existantes.

## 5. Base de données et environnement de test

Pour cette première étape, utilise un environnement local fonctionnel.

Examine les possibilités suivantes :

- SQLite pour Mediflow.
- Réutilisation de la base de données locale d'Apex Med pour les tests, uniquement si cela est techniquement sûr et sans risque de modification des données sources.

Ne connecte jamais Mediflow à la base de données de production d'Apex Med.

Si une base partagée est envisagée, utilise une copie de sauvegarde indépendante. Les migrations et tests ne doivent jamais modifier les données du projet source.

Vérifie que l'authentification, les utilisateurs, les permissions et les principaux modules fonctionnent correctement.

## 6. Indépendance des deux projets

Après cette opération :

- Apex Med reste le projet source, inchangé.
- Mediflow possède ses propres fichiers, configurations et environnement.
- Les deux projets peuvent être développés séparément.
- Une évolution faite dans Apex Med ne doit pas se répercuter automatiquement dans Mediflow.
- Une évolution propre à Mediflow ne doit pas être transférée automatiquement dans Apex Med.

Les futures synchronisations de fonctionnalités seront demandées explicitement, au cas par cas.

Toutes les fonctionnalités existantes d'Apex Med doivent être disponibles dans Mediflow après le transfert, sauf les éléments volontairement remplacés par la nouvelle interface.

## 7. Vérifications obligatoires

Avant de terminer :

1. Vérifie que tous les modules et fonctionnalités essentiels d'Apex Med sont présents dans Mediflow.
2. Vérifie que les imports, URLs, paramètres et dépendances fonctionnent.
3. Vérifie que les pages internes utilisent le nouveau modèle graphique.
4. Vérifie que les pages publiques et la connexion n'ont subi aucune modification visuelle.
5. Vérifie que la connexion fonctionne avec la base de données de Mediflow.
6. Vérifie les tableaux, formulaires, filtres, modales et interactions JavaScript.
7. Lance les contrôles Django et les tests disponibles.
8. Corrige les erreurs introduites par le transfert ou la refonte.

## 8. Limite de cette première mission

Ne développe pas encore de nouvelles fonctionnalités métier propres à Mediflow.

Ne commence pas les réformes fonctionnelles supplémentaires qui seront définies ultérieurement.

**Priorité absolue :**

1. Transférer les fonctionnalités essentielles d'Apex Med vers Mediflow.
2. Reproduire exactement le nouveau modèle graphique Mediflow sur toutes les interfaces internes.
3. Préserver intégralement Apex Med ainsi que les pages publiques et la connexion existantes de Mediflow.
4. Obtenir une application Mediflow fonctionnelle et indépendante.

À la fin, fournis un rapport indiquant les éléments copiés, les fichiers de référence graphique utilisés, les templates remplacés, les éléments préservés, la configuration de la base de données, les tests exécutés et les éventuels problèmes restants.

**Ne considère pas la mission terminée tant que Mediflow ne fonctionne pas avec ses fonctionnalités transférées et sa nouvelle interface.**
