# -*- coding: utf-8 -*-
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone
from .models import Patient, ServiceSoin
from .rapports_financiers import (CODES, RAPPORTS, construire_rapport,
                                  exporter_excel, exporter_pdf)
from .views_facturation import _peut_facturer, _scope_factures


def _options(request):
    services = ServiceSoin.objects.filter(actif=True).order_by('designation')
    patients = Patient.objects.filter(patient__isnull=True) if False else Patient.objects.all().order_by('nom')[:500]
    return services, patients


@login_required
def rapports_financiers_hub(request):
    if not _peut_facturer(request):
        raise PermissionDenied("Rapports financiers réservés au poste FACTURATION.")
    return render(request, 'rapports_financiers.html', {
        'rapports': RAPPORTS, 'code': '',
    })


@login_required
def rapport_financier(request, code):
    if not _peut_facturer(request):
        raise PermissionDenied("Rapports financiers réservés au poste FACTURATION.")
    if code not in CODES:
        return HttpResponse('Rapport inconnu.', status=404)
    try:
        contexte = construire_rapport(request.user, code, request.GET)
    except ValueError as exc:
        return HttpResponse(str(exc), status=404)
    services, patients = _options(request)
    contexte['query_string'] = request.GET.urlencode()
    return render(request, 'rapports_financiers.html', {
        'rapports': RAPPORTS, 'code': code, 'contexte': contexte,
        'services': services, 'patients': patients,
    })


@login_required
def rapport_financier_pdf(request, code):
    if not _peut_facturer(request):
        raise PermissionDenied("Rapports financiers réservés au poste FACTURATION.")
    try:
        contexte = construire_rapport(request.user, code, request.GET)
    except ValueError as exc:
        return HttpResponse(str(exc), status=404)
    return exporter_pdf(contexte, request)


@login_required
def rapport_financier_excel(request, code):
    if not _peut_facturer(request):
        raise PermissionDenied("Rapports financiers réservés au poste FACTURATION.")
    try:
        contexte = construire_rapport(request.user, code, request.GET)
    except ValueError as exc:
        return HttpResponse(str(exc), status=404)
    return exporter_excel(contexte, request)
