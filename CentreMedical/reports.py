import datetime
from django.contrib.auth.views import login_required
from CentreMedical.models import Patient, Consultation, Medecin, Diagnostique, Transfert
from parametrage.models import Paramet
from django.contrib.auth.decorators import login_required,permission_required
from .models import *
from django.shortcuts import render
from io import BytesIO
from django.http import FileResponse, HttpResponse, JsonResponse
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from reportlab.lib import colors
from reportlab.lib.units import inch
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.styles import ParagraphStyle
from django.db.models.functions import TruncMonth, TruncDate
from django.db.models import Count, Q

def dashboard(request):
    """
    Vue du tableau de bord avec statistiques
    """
    now = datetime.datetime.now()
    current_month = now.month
    current_year = now.year
    
    # Calculer le mois précédent
    if current_month == 1:
        prev_month = 12
        prev_year = current_year - 1
    else:
        prev_month = current_month - 1
        prev_year = current_year
    
    # Statistiques des patients
    total_patients = Patient.objects.for_user_sirccussal(request.user).count()
    patients_ce_mois = Patient.objects.for_user_sirccussal(request.user).filter(
        created_at__year=current_year,
        created_at__month=current_month
    ).count()
    
    # Patients mois précédent (pour comparaison)
    patients_mois_precedent = Patient.objects.for_user_sirccussal(request.user).filter(
        created_at__year=prev_year,
        created_at__month=prev_month
    ).count()

    # Statistiques des consultations
    total_consultations = Consultation.objects.filter(
        patient__user__surcu=request.user.surcu
    ).count()
    consultations_aujourdhui = Consultation.objects.filter(
        patient__user__surcu=request.user.surcu,
        created_at__date=now.date()
    ).count()

    # Statistiques des médecins
    total_medecins = Medecin.objects.for_user_sirccussal(request.user).count()
    medecins_actifs = Medecin.objects.for_user_sirccussal(request.user).filter(statue=True).count()
    
    # === STATISTIQUES DU MOIS COURANT ===
    # Malades reçus ce mois
    malade = patients_ce_mois
    malade_prev = patients_mois_precedent
    
    # Cas hospitalisés ce mois (decision = INTERNER)
    diagnostique = Diagnostique.objects.filter(
        sirccussal=request.user.surcu,
        decision__code='INTERNER',
        created_at__year=current_year,
        created_at__month=current_month
    ).count()
    diagnostique_prev = Diagnostique.objects.filter(
        sirccussal=request.user.surcu,
        decision__code='INTERNER',
        created_at__year=prev_year,
        created_at__month=prev_month
    ).count()
    
    # Cas transférés ce mois
    transfer = Transfert.objects.filter(
        sirccussal=request.user.surcu,
        medecin__Specialite__icontains='HOPITAL',
        created_at__year=current_year,
        created_at__month=current_month
    ).count()
    transfer_prev = Transfert.objects.filter(
        sirccussal=request.user.surcu,
        medecin__Specialite__icontains='HOPITAL',
        created_at__year=prev_year,
        created_at__month=prev_month
    ).count()
    
    # Malades ambulatoires ce mois (patients avec decision contenant "NON" - NON_INTERNER ou NON INTERNER)
    # Debug: afficher toutes les decisions pour vérifier
    all_decisions = Diagnostique.objects.values_list('decision__code', flat=True).distinct()
    pass
    pass
    
    # Compter sans filtre sirccussal pour debug
    ambulatoire_all = Diagnostique.objects.filter(
        decision__code__icontains='NON',
        created_at__year=current_year,
        created_at__month=current_month
    ).count()
    pass
    
    ambulatoire = Diagnostique.objects.filter(
        decision__code__icontains='NON',
        created_at__year=current_year,
        created_at__month=current_month
    ).count()
    ambulatoire_prev = Diagnostique.objects.filter(
        decision__code__icontains='NON',
        created_at__year=prev_year,
        created_at__month=prev_month
    ).count()
    pass
    
    # Calcul des variations (en pourcentage)
    def calc_variation(current, previous):
        if previous == 0:
            return 100 if current > 0 else 0
        return round(((current - previous) / previous) * 100, 1)
    
    malade_variation = calc_variation(malade, malade_prev)
    diagnostique_variation = calc_variation(diagnostique, diagnostique_prev)
    transfer_variation = calc_variation(transfer, transfer_prev)
    ambulatoire_variation = calc_variation(ambulatoire, ambulatoire_prev)

    context = {
        'total_patients': total_patients,
        'patients_ce_mois': patients_ce_mois,
        'total_consultations': total_consultations,
        'consultations_aujourdhui': consultations_aujourdhui,
        'total_medecins': total_medecins,
        'medecins_actifs': medecins_actifs,
        # Statistiques principales du mois
        'malade': malade,
        'diagnostique': diagnostique,
        'transfer': transfer,
        'ambulatoire': ambulatoire,
        # Statistiques mois précédent
        'malade_prev': malade_prev,
        'diagnostique_prev': diagnostique_prev,
        'transfer_prev': transfer_prev,
        'ambulatoire_prev': ambulatoire_prev,
        # Variations
        'malade_variation': malade_variation,
        'diagnostique_variation': diagnostique_variation,
        'transfer_variation': transfer_variation,
        'ambulatoire_variation': ambulatoire_variation,
        # Mois courant et précédent pour affichage
        'mois_courant': now.strftime('%B %Y'),
        'mois_precedent': datetime.datetime(prev_year, prev_month, 1).strftime('%B %Y'),
    }

    return render(request, 'dashboard.html', context)


@login_required
def generate_statistic_report(request, stat_type):
    """
    Génère un rapport PDF pour les statistiques avec reportlab
    """
    if request.method == 'POST':
        date_debut = request.POST.get('date_debut')
        date_fin = request.POST.get('date_fin')

        try:
            # Convertir les dates
            date_debut_obj = datetime.datetime.strptime(date_debut, '%Y-%m-%d')
            date_fin_obj = datetime.datetime.strptime(date_fin, '%Y-%m-%d')
        except (ValueError, TypeError):
            return JsonResponse({'error': 'Format de date invalide'})

        # Récupérer les informations société
        try:
            societe = Paramet.objects.first()
        except:
            societe = None

        # Buffer pour le PDF
        buffer = BytesIO()

        # Créer le document PDF
        doc = SimpleDocTemplate(buffer, pagesize=A4)
        styles = getSampleStyleSheet()
        elements = []

        # Styles personnalisés
        title_style = ParagraphStyle(
            'CustomTitle',
            parent=styles['Heading1'],
            fontSize=18,
            spaceAfter=30,
            alignment=TA_CENTER
        )

        subtitle_style = ParagraphStyle(
            'CustomSubtitle',
            parent=styles['Heading2'],
            fontSize=14,
            spaceAfter=20,
            alignment=TA_CENTER
        )

        normal_style = styles['Normal']
        header_style = ParagraphStyle(
            'HeaderStyle',
            parent=styles['Normal'],
            fontSize=10,
            alignment=TA_LEFT
        )

        # En-tête du document
        current_date = datetime.datetime.now().strftime('%d/%m/%Y')

        # Informations société à gauche
        societe_info = []
        if societe:
            societe_info.append([Paragraph(f"<b>{societe.libelle or 'Centre Médical'}</b>", header_style)])
            if societe.adresse:
                societe_info.append([Paragraph(societe.adresse, header_style)])
            if societe.telephone:
                societe_info.append([Paragraph(f"Tél: {societe.telephone}", header_style)])
            if societe.fax:
                societe_info.append([Paragraph(f"Fax: {societe.fax}", header_style)])
            if societe.ville:
                societe_info.append([Paragraph(societe.ville, header_style)])
            if societe.pays:
                societe_info.append([Paragraph(societe.pays, header_style)])

        # Date à droite
        date_info = [[Paragraph(f"<b>Date:</b> {current_date}", header_style)]]

        # Créer le tableau d'en-tête
        header_table_data = [
            societe_info if societe_info else [['Centre Médical']],
            [''] * len(societe_info) if societe_info else [''],  # Espace
            date_info
        ]

        # Ajuster les largeurs
        if societe_info:
            col_widths = [3*inch, 1*inch, 2*inch]
        else:
            col_widths = [4*inch, 2*inch]

        header_table = Table(header_table_data, colWidths=col_widths)
        header_table.setStyle(TableStyle([
            ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
            ('ALIGN', (-1, 0), (-1, -1), 'RIGHT'),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('LEFTPADDING', (0, 0), (-1, -1), 0),
            ('RIGHTPADDING', (0, 0), (-1, -1), 0),
            ('TOPPADDING', (0, 0), (-1, -1), 5),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
        ]))

        elements.append(header_table)
        elements.append(Spacer(1, 20))

        # Titre du rapport
        titles = {
            'patients_par_mois': "Rapport des Patients par Mois",
            'consultations_par_medecin': "Rapport des Consultations par Médecin",
            'patients_par_succursale': "Rapport des Patients par Succursale",
            'consultations_par_jour': "Rapport des Consultations par Jour",
            'resume_mois': "Résumé du Mois",
            'equipe_medicale': "Équipe Médicale"
        }
        title = titles.get(stat_type, "Rapport")

        elements.append(Paragraph(title, title_style))
        elements.append(Spacer(1, 10))

        # Période du rapport
        period_text = f"Période: du {date_debut_obj.strftime('%d/%m/%Y')} au {date_fin_obj.strftime('%d/%m/%Y')}"
        elements.append(Paragraph(period_text, subtitle_style))
        # Générer les données selon le type de statistique
        data = []

        if stat_type == 'patients_par_mois':
            # Statistiques des patients par mois (malade reçus)
            patients_by_month = Patient.objects.for_user_sirccussal(request.user).filter(
                created_at__date__gte=date_debut,
                created_at__date__lte=date_fin
            ).annotate(
                month=TruncMonth('created_at')
            ).values('month').annotate(count=Count('id')).order_by('month')

            data = [['Mois', 'Nombre de Patients']]
            for item in patients_by_month:
                month_name = item['month'].strftime('%m/%Y') if item['month'] else 'Non défini'
                data.append([month_name, str(item['count'])])

        elif stat_type == 'consultations_par_medecin':
            # Statistiques des consultations par médecin (cas hospitalisés)
            consultations_by_medecin = Consultation.objects.filter(
                created_at__date__gte=date_debut,
                created_at__date__lte=date_fin,
                patient__user__surcu=request.user.surcu
            ).values('medecin__Nom').annotate(count=Count('id')).order_by('-count')

            data = [['Médecin', 'Nombre de Consultations']]
            for item in consultations_by_medecin:
                data.append([item['medecin__Nom'] or 'Non spécifié', str(item['count'])])

        elif stat_type == 'patients_par_succursale':
            # Statistiques des patients par succursale (cas transférés)
            patients_by_succursale = Patient.objects.filter(
                created_at__date__gte=date_debut,
                created_at__date__lte=date_fin
            ).values('user__surcu__designation').annotate(count=Count('id')).order_by('-count')

            data = [['Succursale', 'Nombre de Patients']]
            for item in patients_by_succursale:
                succursale = item['user__surcu__designation'] or 'Non spécifiée'
                data.append([succursale, str(item['count'])])

        elif stat_type == 'consultations_par_jour':
            # Statistiques des consultations par jour (hospitalisations en cours)
            consultations_by_day = Consultation.objects.filter(
                created_at__date__gte=date_debut,
                created_at__date__lte=date_fin,
                patient__user__surcu=request.user.surcu
            ).annotate(
                day=TruncDate('created_at')
            ).values('day').annotate(count=Count('id')).order_by('day')

            data = [['Date', 'Nombre de Consultations']]
            for item in consultations_by_day:
                day_str = item['day'].strftime('%d/%m/%Y') if item['day'] else 'Non défini'
                data.append([day_str, str(item['count'])])

        elif stat_type == 'resume_mois':
            # Résumé du mois : patients, consultations, diagnostiques, transferts
            patients_mois = Patient.objects.for_user_sirccussal(request.user).filter(
                created_at__date__gte=date_debut,
                created_at__date__lte=date_fin
            ).count()

            consultations_mois = Consultation.objects.filter(
                created_at__date__gte=date_debut,
                created_at__date__lte=date_fin,
                patient__user__surcu=request.user.surcu
            ).count()

            diagnostiques_mois = Diagnostique.objects.filter(
                created_at__date__gte=date_debut,
                created_at__date__lte=date_fin,
                patient__user__surcu=request.user.surcu
            ).count()

            transferts_mois = Transfert.objects.filter(
                created_at__date__gte=date_debut,
                created_at__date__lte=date_fin,
                consult__patient__user__surcu=request.user.surcu
            ).count()

            data = [
                ['Indicateur', 'Nombre'],
                ['Patients reçus', str(patients_mois)],
                ['Consultations', str(consultations_mois)],
                ['Diagnostics', str(diagnostiques_mois)],
                ['Transferts', str(transferts_mois)]
            ]

        elif stat_type == 'equipe_medicale':
            # Équipe médicale selon les affectations utilisateur
            from parametrage.models import CustomUser, Flocation

            # Récupérer les utilisateurs de la succursale avec leurs affectations
            utilisateurs_equipe = CustomUser.objects.filter(
                surcu=request.user.surcu,
                affectation__isnull=False
            ).distinct()

            data = [['Utilisateur', 'Affectations', 'Rôles']]

            for user in utilisateurs_equipe:
                affectations = ', '.join([aff.designation for aff in user.affectation.all()])
                roles = []

                # Déterminer les rôles selon les affectations (logique métier)
                for aff in user.affectation.all():
                    if 'pharmacie' in aff.designation.lower() or aff.typelocation == 'P':
                        roles.append('Pharmacien')
                    elif 'labo' in aff.designation.lower() or 'laboratoire' in aff.designation.lower():
                        roles.append('Laborantin')
                    elif 'accueil' in aff.designation.lower() or 'reception' in aff.designation.lower():
                        roles.append('Réceptionniste')
                    else:
                        roles.append('Médecin')

                roles_str = ', '.join(set(roles)) if roles else 'Non défini'
                data.append([user.get_full_name() or user.username, affectations, roles_str])

        # Créer le tableau des données
        if data:
            table = Table(data)
            table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), colors.grey),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                ('FONTSIZE', (0, 0), (-1, 0), 12),
                ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
                ('BACKGROUND', (0, 1), (-1, -1), colors.beige),
                ('GRID', (0, 0), (-1, -1), 1, colors.black),
                ('FONTSIZE', (0, 1), (-1, -1), 10),
            ]))
            elements.append(table)
        else:
            elements.append(Paragraph("Aucune donnée trouvée pour cette période.", normal_style))

        # Générer le PDF
        doc.build(elements)

        # Retourner le PDF
        buffer.seek(0)
        response = HttpResponse(buffer.read(), content_type='application/pdf')
        filename = f"rapport_{stat_type}_{date_debut}_{date_fin}.pdf"
        response['Content-Disposition'] = f'attachment; filename="{filename}"'

        return response

    return JsonResponse({'error': 'Méthode non autorisée'})
