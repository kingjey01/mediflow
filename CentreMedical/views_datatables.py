"""
Vues pour la gestion des DataTables
"""
from django.shortcuts import render
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST
from django.core.paginator import Paginator
from django.db.models import Q
from .models import ReservationConsultation
import json


def reservations_page(request):
    """Page des réservations avec DataTable"""
    return render(request, 'public/reservations.html')


@require_GET
def reservations_datatable(request):
    """API pour DataTable des réservations avec reconnaissance localStorage"""
    try:
        # Paramètres DataTable
        draw = int(request.GET.get('draw', 1))
        start = int(request.GET.get('start', 0))
        length = int(request.GET.get('length', 10))
        search_value = request.GET.get('search[value]', '').strip()
        
        # Récupérer les informations du localStorage depuis les headers
        patient_info = None
        reservation_id = None
        
        # Essayer de récupérer les informations du patient depuis la requête
        patient_phone = request.GET.get('patient_phone', '')
        patient_name = request.GET.get('patient_name', '')
        
        # Filtrer les réservations
        reservations = ReservationConsultation.objects.all().order_by('-date_reservation')
        
        # Si on a des informations du localStorage, filtrer pour cet utilisateur
        if patient_phone:
            reservations = reservations.filter(telephone=patient_phone)
        elif patient_name:
            reservations = reservations.filter(nom__icontains=patient_name)
        
        # Recherche supplémentaire
        if search_value:
            reservations = reservations.filter(
                Q(nom__icontains=search_value) |
                Q(telephone__icontains=search_value) |
                Q(email__icontains=search_value) |
                Q(motif__icontains=search_value) |
                Q(specialite__icontains=search_value)
            )
        
        # Pagination
        paginator = Paginator(reservations, length)
        page_number = (start // length) + 1
        page_obj = paginator.get_page(page_number)
        
        # Préparer les données
        data = []
        for reservation in page_obj:
            data.append({
                'id': reservation.id,
                'patient': f"{reservation.nom} ({reservation.telephone})",
                'hospital': reservation.sirccussal.Nom if reservation.sirccussal else 'Non assigné',
                'specialization': reservation.specialite,
                'date_souhaitee': reservation.date_souhaitee.isoformat() if reservation.date_souhaitee else None,
                'date_reservation': reservation.date_reservation.isoformat() if reservation.date_reservation else None,
                'statut': reservation.statut,
                'actions': True
            })
        
        response = {
            'draw': draw,
            'recordsTotal': reservations.count(),
            'recordsFiltered': paginator.count,
            'data': data
        }
        
        return JsonResponse(response)
        
    except Exception as e:
        return JsonResponse({
            'error': str(e),
            'data': [],
            'recordsTotal': 0,
            'recordsFiltered': 0
        })
