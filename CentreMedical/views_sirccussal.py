"""
Exemples d'utilisation du système de filtrage par Sirccussal
"""
from django.shortcuts import render, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from .models import Patient, Medecin, Consultation, Examens, ExamEffectuez, ResultatPatient


@login_required
def patients_by_sirccussal(request):
    """
    Vue pour afficher les patients filtrés par le Sirccussal de l'utilisateur connecté
    """
    # Récupérer tous les patients pour le Sirccussal de l'utilisateur
    patients = Patient.objects.for_user_sirccussal(request.user)
    
    context = {
        'patients': patients,
        'sirccussal': request.user.surcu if request.user.surcu else None,
        'title': 'Patients de ma succursale'
    }
    return render(request, 'centremedical/patients_list.html', context)


@login_required
def medecins_by_sirccussal(request):
    """
    Vue pour afficher les médecins filtrés par le Sirccussal de l'utilisateur connecté
    """
    medecins = Medecin.objects.for_user_sirccussal(request.user).filter(statue=True)
    
    context = {
        'medecins': medecins,
        'sirccussal': request.user.surcu if request.user.surcu else None,
        'title': 'Médecins actifs de ma succursale'
    }
    return render(request, 'centremedical/medecins_list.html', context)


@login_required
def consultations_by_sirccussal(request):
    """
    Vue pour afficher les consultations filtrées par le Sirccussal de l'utilisateur connecté
    """
    consultations = Consultation.objects.for_user_sirccussal(request.user).select_related(
        'patient', 'medecin'
    ).order_by('-created_at')
    
    context = {
        'consultations': consultations,
        'sirccussal': request.user.surcu if request.user.surcu else None,
        'title': 'Consultations de ma succursale'
    }
    return render(request, 'centremedical/consultations_list.html', context)


@login_required
def examens_by_sirccussal(request):
    """
    Vue pour afficher les examens disponibles filtrés par le Sirccussal de l'utilisateur connecté
    """
    examens = Examens.objects.for_user_sirccussal(request.user).select_related('type')
    
    context = {
        'examens': examens,
        'sirccussal': request.user.surcu if request.user.surcu else None,
        'title': 'Examens disponibles dans ma succursale'
    }
    return render(request, 'centremedical/examens_list.html', context)


@login_required
def resultats_by_sirccussal(request):
    """
    Vue pour afficher les résultats d'examens filtrés par le Sirccussal de l'utilisateur connecté
    """
    resultats = ResultatPatient.objects.for_user_sirccussal(request.user).select_related(
        'patient', 'examEffect__examen'
    ).order_by('-created_at')
    
    context = {
        'resultats': resultats,
        'sirccussal': request.user.surcu if request.user.surcu else None,
        'title': 'Résultats d\'examens de ma succursale'
    }
    return render(request, 'centremedical/resultats_list.html', context)


@login_required
def dashboard_sirccussal(request):
    """
    Dashboard avec statistiques pour le Sirccussal de l'utilisateur connecté
    """
    if not request.user.surcu:
        return JsonResponse({'error': 'Utilisateur non assigné à une succursale'}, status=400)
    
    # Statistiques pour le Sirccussal de l'utilisateur
    stats = {
        'patients_count': Patient.objects.for_user_sirccussal(request.user).count(),
        'medecins_count': Medecin.objects.for_user_sirccussal(request.user).filter(statue=True).count(),
        'consultations_today': Consultation.objects.for_user_sirccussal(request.user).filter(
            created_at__date=timezone.now().date()
        ).count(),
        'examens_pending': ExamEffectuez.objects.for_user_sirccussal(request.user).filter(
            resultatpatient__isnull=True
        ).count(),
        'sirccussal_name': request.user.surcu.designation
    }
    
    context = {
        'stats': stats,
        'sirccussal': request.user.surcu,
        'title': f'Dashboard - {request.user.surcu.designation}'
    }
    return render(request, 'centremedical/dashboard.html', context)


# Fonctions utilitaires pour les vues API

@login_required
def api_patients_sirccussal(request):
    """
    API pour récupérer les patients du Sirccussal de l'utilisateur au format JSON
    """
    patients = Patient.objects.for_user_sirccussal(request.user).values(
        'id', 'nom', 'sexe', 'telephone', 'created_at'
    )
    
    return JsonResponse({
        'patients': list(patients),
        'sirccussal': request.user.surcu.designation if request.user.surcu else None,
        'count': patients.count()
    })


@login_required
def api_consultations_sirccussal(request):
    """
    API pour récupérer les consultations du Sirccussal de l'utilisateur au format JSON
    """
    consultations = Consultation.objects.for_user_sirccussal(request.user).select_related(
        'patient', 'medecin'
    ).values(
        'id', 'numeFiche', 'patient__nom', 'medecin__Nom', 'created_at'
    )
    
    return JsonResponse({
        'consultations': list(consultations),
        'sirccussal': request.user.surcu.designation if request.user.surcu else None,
        'count': consultations.count()
    })


# Exemple de vue pour les super-utilisateurs qui peuvent voir toutes les succursales
@login_required
def all_sirccussal_data(request):
    """
    Vue réservée aux super-utilisateurs pour voir les données de toutes les succursales
    """
    if not request.user.has_perm('CentreMedical.view_all_sirccussal'):
        return JsonResponse({'error': 'Permission refusée'}, status=403)
    
    # Les super-utilisateurs peuvent voir toutes les données
    all_patients = Patient.objects.all().select_related('sirccussal')
    all_consultations = Consultation.objects.all().select_related('sirccussal', 'patient', 'medecin')
    
    context = {
        'patients': all_patients,
        'consultations': all_consultations,
        'title': 'Vue globale - Toutes les succursales'
    }
    return render(request, 'centremedical/global_view.html', context)
