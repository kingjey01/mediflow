# -*- coding: utf-8 -*-
"""DÉLIVRANCE DU CERTIFICAT D'APTITUDE MÉDICALE AU POSTE (tâche 121).

Trois opérations, toutes réservées aux ayants droit de la consultation :
  * prévisualiser — PDF à partir des données validées, référence « à attribuer » ;
  * délivrer       — attribue une référence UNIQUE, enregistre l'instantané
                     immuable et rend le PDF de CET instantané ;
  * imprimer       — relit l'instantané d'un certificat déjà délivré.

LA RÉFÉRENCE est `XXX/CATEGORIE/AAAA/NNN`. Le compteur est porté par
`CompteurCertificat`, verrouillé par `select_for_update` : deux délivrances
simultanées ne peuvent pas obtenir le même numéro. Les trois lettres sont
tirées côté serveur, et une collision est retentée.
"""
import json
import secrets
import string

from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.http import HttpResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from .certificat_report import (_medecin_du_certificat, categorie_reference,
                                construire_donnees_certificat,
                                donnees_depuis_json, generer_certificat_pdf)
from .models import CertificatAptitude, CompteurCertificat, FicheAptitudePhysique
from .views_aptitude import (_consultation_demandee, _medecin_connecte,
                             _peut_ecrire, _peut_lire, _refus_si_pas_medecin)


def _reference_unique(annee, categorie, sequence):
    """Une référence `XXX/CATEGORIE/AAAA/NNN` dont les trois lettres sont libres.

    Les lettres sont tirées CÔTÉ SERVEUR avec `secrets`. On vérifie la
    référence complète en base ; une collision de lettres est retentée. La
    contrainte `unique` du modèle reste la dernière barrière.
    """
    for _ in range(50):
        lettres = ''.join(secrets.choice(string.ascii_uppercase) for _ in range(3))
        reference = '%s/%s/%s/%03d' % (lettres, categorie, annee, sequence)
        if not CertificatAptitude.objects.filter(reference=reference).exists():
            return reference
    raise RuntimeError("Impossible de générer une référence de certificat unique.")


def _fiche_certifiable(request, source, ecriture=False):
    """La consultation, sa fiche validée et l'erreur éventuelle.

    `ecriture=True` exige le médecin en charge (délivrance) ; sinon la lecture
    est ouverte au médecin en charge et au superviseur, comme la fiche.
    """
    consultation, erreur = _consultation_demandee(request, source)
    if erreur:
        return None, None, HttpResponse(erreur, status=404)
    medecin = _medecin_connecte(request)
    autorise = (_peut_ecrire(request, consultation, medecin) if ecriture
                else _peut_lire(request, consultation, medecin))
    if not autorise:
        return None, None, HttpResponse("Accès refusé à ce certificat.", status=403)

    fiche = FicheAptitudePhysique.objects.filter(consultation=consultation).first()
    if fiche is None:
        return None, None, HttpResponse(
            "Aucune fiche d'aptitude n'a été enregistrée pour cette consultation.",
            status=400)
    if not fiche.date_validation:
        return None, None, HttpResponse(
            "La fiche doit être validée avant de préparer le certificat.", status=400)
    if not fiche.aptitude:
        return None, None, HttpResponse(
            "Aucune conclusion d'aptitude n'est enregistrée sur la fiche.", status=400)
    return consultation, fiche, None


def _reponse_pdf(pdf, nom):
    response = HttpResponse(pdf, content_type='application/pdf')
    response['Content-Disposition'] = 'inline; filename="%s"' % nom
    return response


@never_cache
@login_required
def certificat_aptitude_previsualiser(request):
    """GET — PDF de prévisualisation, sans référence définitive ni délivrance."""
    refus = _refus_si_pas_medecin(request)
    if refus:
        return HttpResponse(refus, status=403)
    consultation, fiche, erreur = _fiche_certifiable(request, request.GET)
    if erreur:
        return erreur

    # La référence n'est ATTRIBUÉE qu'à la délivrance : la prévisualisation
    # l'annonce explicitement et ne consomme aucun numéro de séquence.
    donnees = construire_donnees_certificat(
        consultation, fiche, 'PRÉVISUALISATION', timezone.now(), preview=True)
    pdf = generer_certificat_pdf(donnees, consultation.sirccussal)
    return _reponse_pdf(pdf, 'certificat_previsualisation_%s.pdf' % consultation.id)


@never_cache
@login_required
@require_POST
def certificat_aptitude_delivrer(request):
    """POST — délivre le certificat, enregistre l'instantané et rend le PDF."""
    refus = _refus_si_pas_medecin(request)
    if refus:
        return HttpResponse(refus, status=403)
    consultation, fiche, erreur = _fiche_certifiable(request, request.POST,
                                                     ecriture=True)
    if erreur:
        return erreur

    annee = timezone.localdate().year
    categorie = categorie_reference(consultation.patient)
    try:
        for _tentative in range(10):
            try:
                with transaction.atomic():
                    compteur, _cree = CompteurCertificat.objects.get_or_create(
                        annee=annee, categorie=categorie)
                    # Verrou de ligne : les délivrances simultanées font la queue.
                    compteur = CompteurCertificat.objects.select_for_update().get(
                        pk=compteur.pk)
                    compteur.dernier += 1
                    compteur.save(update_fields=['dernier'])
                    sequence = compteur.dernier
                    reference = _reference_unique(annee, categorie, sequence)
                    date_delivrance = timezone.now()
                    signataire = _medecin_du_certificat(consultation, fiche)
                    donnees = construire_donnees_certificat(
                        consultation, fiche, reference, date_delivrance,
                        medecin=signataire)
                    certificat = CertificatAptitude.objects.create(
                        reference=reference,
                        annee=annee,
                        categorie=categorie,
                        sequence=sequence,
                        patient=consultation.patient,
                        consultation=consultation,
                        fiche=fiche,
                        date_delivrance=date_delivrance,
                        medecin_signataire=signataire,
                        contenu=json.dumps(donnees, ensure_ascii=False),
                        user=request.user,
                        sirccussal=consultation.sirccussal,
                    )
                    # Le PDF est construit depuis l'instantané qui vient d'être
                    # enregistré : ce qui sera imprimé est exactement ce qui est
                    # conservé.
                    pdf = generer_certificat_pdf(
                        donnees_depuis_json(certificat.contenu),
                        consultation.sirccussal)
                    return _reponse_pdf(pdf, 'certificat_%s.pdf'
                                        % reference.replace('/', '_'))
            except IntegrityError:
                continue
    except Exception as exc:
        return HttpResponse("La délivrance du certificat a échoué : %s" % exc,
                            status=500)

    return HttpResponse("La délivrance du certificat a échoué.", status=500)


@never_cache
@login_required
def certificat_aptitude_imprimer(request):
    """GET — imprime un certificat DÉJÀ DÉLIVRÉ, depuis son instantané."""
    certificat = CertificatAptitude.objects.filter(
        id=request.GET.get('certificat_id') or 0).first()
    if certificat is None:
        return HttpResponse("Certificat introuvable.", status=404)

    consultation = certificat.consultation
    if consultation is not None:
        refus = _refus_si_pas_medecin(request)
        if refus:
            return HttpResponse(refus, status=403)
        medecin = _medecin_connecte(request)
        if not _peut_lire(request, consultation, medecin):
            return HttpResponse("Accès refusé à ce certificat.", status=403)
    elif not (request.user.is_superuser or certificat.user_id == request.user.id):
        return HttpResponse("Accès refusé à ce certificat.", status=403)

    donnees = donnees_depuis_json(certificat.contenu)
    succursale = certificat.sirccussal or (
        consultation.sirccussal if consultation is not None else None)
    pdf = generer_certificat_pdf(donnees, succursale)
    return _reponse_pdf(pdf, 'certificat_%s.pdf'
                        % certificat.reference.replace('/', '_'))
