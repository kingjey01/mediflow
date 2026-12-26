# -*- coding: utf-8 -*-
"""Services partagés autour de la clôture d'une consultation.

POURQUOI CE MODULE. La clôture était écrite dans `views.py`. La tâche 121 doit
aussi clôturer automatiquement des consultations depuis un signal Django, sans
requête ni utilisateur : importer la couche de vues depuis un signal tirerait
ReportLab, JasperPy et tout le reste au démarrage de chaque requête. La règle
d'écriture est donc posée ICI, une seule fois, et les deux appelants l'utilisent.
"""
from django.db import transaction
from django.utils import timezone


def cloturer_consultation(consultation, user=None, motif_cloture=''):
    """Écrit la clôture d'une consultation.

    MÊMES CHAMPS POUR TOUS LES CHEMINS : `statut`, `cloture_par`, `date_cloture`
    (l'équivalent du `end_time` de la tâche) et `motif_cloture`.

    `user=None` EST LA TRACE DE LA CLÔTURE AUTOMATIQUE : une clôture manuelle
    passe toujours un compte, une clôture automatique n'en a pas. Le motif
    porte en plus la mention explicite, pour qu'un lecteur de la fiche sache
    pourquoi le dossier s'est fermé sans intervention.
    """
    with transaction.atomic():
        consultation.statut = 'TERMINEE'
        consultation.cloture_par = user
        consultation.date_cloture = timezone.now()
        consultation.motif_cloture = (motif_cloture or '').strip() or None
        consultation.save(update_fields=['statut', 'cloture_par', 'date_cloture',
                                         'motif_cloture', 'updated_at'])
    return consultation
