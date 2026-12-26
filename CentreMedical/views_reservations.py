"""
Vues pour la gestion des réservations de consultation (côté réceptionniste)
"""
from django.shortcuts import render, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.db import transaction
from django.utils import timezone
from datetime import datetime
from .models import ReservationConsultation, Patient, Consultation, Medecin
from parametrage.models import CustomUser, succursales_accessibles


@login_required
def get_pending_reservations(request):
    """
    API pour récupérer les réservations en attente pour la succursale de l'utilisateur
    """
    try:
        # Vérifier si l'utilisateur a une succursale
        if not hasattr(request.user, 'surcu') or request.user.surcu is None:
            return JsonResponse({
                'success': True,
                'count': 0,
                'reservations': [],
                'message': 'Aucune succursale associée à cet utilisateur'
            })
        
        # Filtrer les réservations par succursale de l'utilisateur
        reservations = ReservationConsultation.objects.filter(
            statut='pending',
            sirccussal=request.user.surcu
        ).select_related('medecin', 'sirccussal').order_by('-created_at')
        
        # Construire la liste des réservations
        data = []
        for res in reservations:
            data.append({
                'id': res.id,
                'nom': res.nom,
                'telephone': res.telephone,
                'email': res.email or '',
                'motif': res.motif,
                'specialite': res.specialite or '',
                'medecin': res.medecin.Nom if res.medecin else '',
                'medecin_id': res.medecin.id if res.medecin else None,
                'date_souhaitee': res.date_souhaitee.strftime('%d/%m/%Y'),
                'created_at': res.created_at.strftime('%d/%m/%Y %H:%M'),
                'notes': res.notes or ''
            })
        
        return JsonResponse({
            'success': True,
            'count': len(data),
            'reservations': data
        })
    
    except Exception as e:
        return JsonResponse({
            'success': False,
            'error': str(e)
        }, status=500)


@login_required
def confirm_reservation(request):
    """
    Confirme une réservation et crée le patient + consultation
    
    Logique métier:
    1. Vérifier si le patient existe déjà (clé: téléphone)
    2. Créer le patient si inexistant
    3. Lier la réservation au patient
    4. Créer la consultation
    5. Utiliser le système d'affectation médecin existant
    """
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Méthode non autorisée'}, status=405)
    
    try:
        reservation_id = request.POST.get('reservation_id')
        if not reservation_id:
            return JsonResponse({'success': False, 'error': 'ID de réservation manquant'}, status=400)
        
        with transaction.atomic():
            # Récupérer la réservation
            reservation = get_object_or_404(
                ReservationConsultation,
                id=reservation_id,
                statut='pending',
                sirccussal=request.user.surcu
            )
            
            # 1. Vérifier si le patient existe déjà (par téléphone)
            patient = Patient.objects.filter(
                telephone=reservation.telephone,
                nom = reservation.nom.upper(),
                sirccussal=request.user.surcu
            ).first()
            
            # 2. Créer le patient seulement s'il n'existe pas
            if not patient:
                nom_reservation = ' '.join(
                    (reservation.nom or '').strip().upper().split())
                doublon = Patient.objects.filter(
                    nom__iexact=nom_reservation,
                    sirccussal__in=succursales_accessibles(request.user)
                ).first()
                if doublon is not None:
                    return JsonResponse({
                        'success': False,
                        'error': ("Un patient portant le nom « %s » existe déjà "
                                  "dans cette société." % nom_reservation)
                    }, status=400)
                patient = Patient.objects.create(
                    nom=nom_reservation,
                    telephone=reservation.telephone,
                    email=reservation.email or '',
                    # L'adresse libre de la réservation alimente la commune ; la
                    # taille relève désormais des signes vitaux (Consultation).
                    commune=reservation.adresse or '',
                    statut=reservation.statut_patient or None,
                    sexe=reservation.sexe or None,
                    date_nais=reservation.date_nais or '',
                    etat_civil=reservation.etat_civil or '',
                    user=request.user,
                    sirccussal=request.user.surcu
                )
                patient_created = True
            else:
                patient_created = False
            
            # 3. Lier la réservation au patient (existant ou nouvellement créé)
            reservation.patient = patient
            
            # 4. Mettre à jour la réservation (confirmée = patient enregistré, pas de consultation automatique)
            reservation.statut = 'confirmed'
            reservation.confirmed_by = request.user
            reservation.confirmed_at = timezone.now()
            reservation.save()
            
            return JsonResponse({
                'success': True,
                'message': 'Réservation confirmée avec succès - patient enregistré',
                'patient_created': patient_created,
                'patient_id': patient.id,
                'patient_nom': patient.nom,
                'patient_existed': not patient_created
            })
    
    except ReservationConsultation.DoesNotExist:
        return JsonResponse({
            'success': False,
            'error': 'Réservation non trouvée ou déjà traitée'
        }, status=404)
    
    except Exception as e:
        return JsonResponse({
            'success': False,
            'error': f'Erreur lors de la confirmation: {str(e)}'
        }, status=500)


@login_required
def cancel_reservation(request):
    """
    Annule une réservation
    """
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Méthode non autorisée'}, status=405)
    
    try:
        reservation_id = request.POST.get('reservation_id')
        notes = request.POST.get('notes', '')
        
        if not reservation_id:
            return JsonResponse({'success': False, 'error': 'ID de réservation manquant'}, status=400)
        
        with transaction.atomic():
            reservation = get_object_or_404(
                ReservationConsultation,
                id=reservation_id,
                statut='pending',
                sirccussal=request.user.surcu
            )
            
            reservation.statut = 'cancelled'
            reservation.notes = notes
            reservation.confirmed_by = request.user
            reservation.confirmed_at = timezone.now()
            reservation.save()
            
            return JsonResponse({
                'success': True,
                'message': 'Réservation annulée avec succès'
            })
    
    except ReservationConsultation.DoesNotExist:
        return JsonResponse({
            'success': False,
            'error': 'Réservation non trouvée ou déjà traitée'
        }, status=404)
    
    except Exception as e:
        return JsonResponse({
            'success': False,
            'error': f'Erreur lors de l\'annulation: {str(e)}'
        }, status=500)
