"""stock URL Configuration

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/3.0/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
import os

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.shortcuts import render
from django.urls import path, include, re_path
from django.views.static import serve as _serve_static


# ---------------------------------------------------------------------------
# Pages d'erreur : elles gardent leur CODE HTTP (403 reste 403, 404 reste 404,
# 500 reste 500) et n'affichent plus les pages techniques de Django.
#
# IMPORTANT : ces pages ne sont utilisées que si DEBUG = False. Avec DEBUG = True
# (réglage actuel), Django affiche systématiquement ses propres pages de debug,
# qui exposent le code source, les réglages et le SQL.
# ---------------------------------------------------------------------------
def erreur_404(request, exception):
    return render(request, '404.html', status=404)


def erreur_403(request, exception):
    return render(request, '403.html', status=403)


def erreur_500(request):
    return render(request, '500.html', status=500)


handler404 = erreur_404
handler403 = erreur_403
handler500 = erreur_500

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', include('gestionstock.urls'), name='gestionstock'),
    path('v/', include('pointvente.urls'), name='pointvente'),
    #path('medical/', include('medical.urls'), name='medical'),
    path('centre/', include('CentreMedical.urls'), name='centreMedical'),
]
urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

# ---------------------------------------------------------------------------
# REPLI STATIQUE DEPUIS LE DOSSIER SOURCE.
#
# `static()` ci-dessus ne s'active QUE si DEBUG = True ; en production, c'est
# WhiteNoise qui sert `STATIC_ROOT` (le dossier collecté). Si `collectstatic`
# n'a pas été relancé après l'ajout d'un fichier, WhiteNoise ne le trouve pas et
# la requête tombe ici : le fichier est alors servi depuis `static/`, au lieu
# d'un 404. C'est exactement le cas qui faisait disparaître l'image de la page
# de connexion et `select2_init.js` (donc l'initialisation Select2, puis le
# remplissage de la DataTable, tout le `$(document).ready` étant interrompu).
#
# WhiteNoise répond d'ABORD : ce motif ne s'exécute que sur un fichier manquant
# du dossier collecté. Le chemin nominal n'est donc pas ralenti.
# ---------------------------------------------------------------------------
urlpatterns += [
    re_path(r'^static/(?P<path>.*)$', _serve_static,
            {'document_root': os.path.join(settings.BASE_DIR, 'static')}),
    # MÊME REPLI POUR LES MÉDIAS (tâche 155). Les protocoles et images importés
    # sont liés directement par leur URL `/media/...`. En DEBUG=False — le
    # réglage par défaut — `static()` ci-dessus n'ajoute AUCUNE route : le
    # fichier existait sur le disque et le lien répondait pourtant 404. C'est
    # exactement ce qui rendait « Voir » inutilisable sur un protocole importé.
    # `django.views.static.serve` refuse toute remontée de chemin et ne sert
    # que sous MEDIA_ROOT ; en production, le serveur web peut continuer de
    # servir ce préfixe avant Django.
    re_path(r'^media/(?P<path>.*)$', _serve_static,
            {'document_root': settings.MEDIA_ROOT}),
]