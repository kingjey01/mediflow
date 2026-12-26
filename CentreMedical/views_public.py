"""
Vues pour l'espace public de réservation de consultation
"""
from django.shortcuts import render, redirect
from django.contrib import messages
from django.utils import timezone
from django.http import JsonResponse
from datetime import date, timedelta
from .models import ReservationConsultation, Medecin, Patient, Consultation
from parametrage.models import Sirccussal

def reservation_home(request):
    """Page d'accueil de l'espace public"""
    return render(request, 'public/reservation_home.html')


def reservation_appointment(request):
    """Page de réservation de consultation"""
    context = {
        'today': date.today().isoformat(),
        'medecins': Medecin.objects.filter(statue=True).select_related('sirccussal'),
        'hospitals': Sirccussal.objects.all(),
        'form_data': {}
    }
    pass
    pass
    if request.method == 'POST':
        try:
            # Récupérer les données du formulaire
            nom = request.POST.get('nom', '').strip()
            telephone = request.POST.get('telephone', '').strip()
            email = request.POST.get('email', '').strip()
            sexe = request.POST.get('sexe', '').strip()
            date_nais = request.POST.get('date_nais', '').strip()
            etat_civil = request.POST.get('etat_civil', '').strip()
            adresse = request.POST.get('adresse', '').strip()
            specialite = request.POST.get('specialite', '').strip()
            date_souhaitee = request.POST.get('date_souhaitee', '').strip()
            motif = request.POST.get('motif', '').strip()
            sirccussal_id = request.POST.get('sirccussal', '').strip()
            
            # Validation
            if not all([nom, telephone, sexe, sirccussal_id, specialite, date_souhaitee, motif]):
                messages.error(request, 'Veuillez remplir tous les champs obligatoires.')
                context['form_data'] = request.POST
                return render(request, 'public/reservation_appointment.html', context)
            
            # Vérifier que la date est dans le futur
            date_obj = date.fromisoformat(date_souhaitee)
            if date_obj < date.today():
                messages.error(request, 'La date de consultation doit être dans le futur.')
                context['form_data'] = request.POST
                return render(request, 'public/reservation_appointment.html', context)
            
            # Récupérer la succursale sélectionnée
            sirccussal = Sirccussal.objects.get(id=sirccussal_id)
            
            # Créer la réservation
            reservation = ReservationConsultation.objects.create(
                nom=nom,
                telephone=telephone,
                email=email if email else None,
                sexe=sexe,
                date_nais=date_nis if date_nis else None,
                etat_civil=etat_civil if etat_civil else None,
                adresse=adresse if adresse else None,
                motif=motif,
                specialite=specialite,
                date_souhaitee=date_obj,
                statut='pending',
                sirccussal=sirccussal
            )
            
            # Stocker l'identifiant dans le localStorage pour reconnaissance future
            # Cette information sera utilisée dans le template pour stocker dans localStorage
            
            messages.success(
                request, 
                'Votre réservation a été enregistrée avec succès! '
                'Votre identifiant de réservation est #' + str(reservation.id) + '. '
                'Notre équipe vous contactera dans les 24 heures pour confirmer votre rendez-vous.'
            )
            
            # Ajouter l'ID de réservation au contexte pour le localStorage
            context['reservation_id'] = reservation.id
            context['patient_info'] = {
                'nom': nom,
                'telephone': telephone,
                'email': email
            }
            
            # Rediriger pour éviter la resoumission du formulaire
            return render(request, 'public/reservation_appointment.html', context)
            
        except Exception as e:
            messages.error(request, f'Une erreur est survenue: {str(e)}')
            context['form_data'] = request.POST
            return render(request, 'public/reservation_appointment.html', context)
    
    return render(request, 'public/reservation_appointment.html', context)


def about_page(request):
    """Page About de ApexMed"""
    return render(request, 'public/about.html')


def hospitals_search(request):
    """API pour la recherche dynamique des hôpitaux"""
    if request.method == 'GET':
        search_term = request.GET.get('search', '')
        specialty = request.GET.get('specialty', '')
        
        try:
            # Les établissements, par la règle unique (`MedecinQuerySet`).
            # `icontains="Hopital"` fonctionnait par chance — la comparaison est
            # insensible à la casse. On passe à la définition canonique pour que
            # cette vue ne puisse pas diverger des autres.
            hospitals = Medecin.objects.etablissements().filter(statue=True)
            
            # Filtrer par nom si recherche
            #print()
            if search_term:
                hospitals = hospitals.filter(Nom__icontains=search_term)
            
            # Filtrer par spécialisation (grade) si spécifiée
            if specialty:
                hospitals = hospitals.filter(grade__icontains=specialty)
            
            # Préparer les données
            hospitals_data = []
            for hospital in hospitals:
                hospitals_data.append({
                    'id': hospital.id,
                    'name': hospital.Nom,
                    'specialization': hospital.grade,
                    'address': getattr(hospital, 'adresse', ''),
                    'phone': getattr(hospital, 'telephone', ''),
                    'email': getattr(hospital, 'email', ''),
                    'status': 'available' if hospital.statue else 'unavailable'
                })
            
            return JsonResponse({'hospitals': hospitals_data})
            
        except Exception as e:
            return JsonResponse({'error': str(e), 'hospitals': []})
    
    return JsonResponse({'error': 'Method not allowed', 'hospitals': []}, status=405)


def get_featured_hospitals(request):
    """API pour obtenir les deux premiers hôpitaux mis en avant"""
    if request.method == 'GET':
        try:
            # Obtenir les deux premiers hôpitaux.
            #
            # `Specialite="Hôpital"` — ACCENTUÉ — ne pouvait correspondre à rien :
            # la base porte « HOPITAL » (c'est la valeur des `choices`, et celle
            # que `seed.py` écrit). Cette section du site public était donc
            # TOUJOURS VIDE, sans erreur ni message. La règle canonique
            # (`MedecinQuerySet.etablissements()`) remplace la comparaison exacte.
            hospitals = Medecin.objects.etablissements().filter(statue=True)[:2]
            
            hospitals_data = []
            for hospital in hospitals:
                hospitals_data.append({
                    'id': hospital.id,
                    'name': hospital.Nom,
                    'specialization': hospital.grade,
                    'address': getattr(hospital, 'adresse', ''),
                    'phone': getattr(hospital, 'telephone', ''),
                    'email': getattr(hospital, 'email', ''),
                    'status': 'available' if hospital.statue else 'unavailable',
                    'rating': 'Excellente réputation' if hospital.id % 2 == 0 else 'Service recommandé',
                    'experience': 'Très sollicité' if hospital.id % 2 == 0 else 'Haute performance'
                })
            
            return JsonResponse({'hospitals': hospitals_data})
            
        except Exception as e:
            return JsonResponse({'error': str(e), 'hospitals': []})
    
    return JsonResponse({'error': 'Method not allowed', 'hospitals': []}, status=405)


def reservation_success(request):
    """Page de confirmation de réservation"""
    return render(request, 'public/reservation_success.html')
