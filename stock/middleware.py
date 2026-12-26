# -*- coding: utf-8 -*-
"""Middleware rendant la session active lisible depuis les modèles.

Les modèles n'ont pas accès à la requête, or `TimespantedModel.save()` doit
pouvoir figer l'affectation/session active au moment de l'action (traçabilité).
Ce middleware dépose la requête en cours là où `stock.contexts` la lit.

À placer APRÈS `django.contrib.sessions` et `django.contrib.auth` dans
`MIDDLEWARE`, puisque `request.session` et `request.user` y sont lus.
"""

from stock.contexts import definir_requete


class SessionActiveMiddleware:
    """Expose la requête en cours à `stock.contexts.affectation_courante()`."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        definir_requete(request)
        try:
            return self.get_response(request)
        finally:
            # Indispensable : le serveur réutilise ses threads. Sans ce
            # nettoyage, une requête ultérieure lirait la session d'un autre
            # utilisateur — et tracerait la mauvaise affectation.
            definir_requete(None)
