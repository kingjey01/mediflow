"""
Module de génération de rapports PDF pour le dossier patient
Utilise ReportLab pour créer des documents professionnels et modernes
Format: Portrait pour plus d'espace
"""

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, portrait
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import cm, mm
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, 
    Image, PageBreak, HRFlowable, KeepTogether
)
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT, TA_JUSTIFY
from reportlab.pdfgen import canvas
from reportlab.graphics.shapes import Drawing, Line, Rect

from django.http import HttpResponse, FileResponse
from django.shortcuts import get_object_or_404

# Le logo de la société, en tête de chaque page : une seule définition pour les
# quatre modules qui impriment (voir report_logo.py).
from .report_logo import logo_de, dessiner_logo, dessiner_pied_de_page
from django.utils import timezone
from django.contrib.auth.decorators import login_required
from django.db.models import Q

from .models import (
    Patient, Consultation, Diagnostique, Transfert, historique_Transfert,
    ExamEffectuez, ResultatPatient, historique_diag, Medecin,
    Passage, ConsultationEtape, PrescriptionMedicale
)
from gestionstock.models import etatbesoin, Flocation

from io import BytesIO
from datetime import datetime
from xml.sax.saxutils import escape
import os

# LA PALETTE ET L'EN-TÊTE VIENNENT DE `rapport_theme`. Les redéfinir ici les
# aurait fait diverger des huit autres documents : une correction demandée sur
# « les couleurs » ou sur « l'en-tête » se règle là-bas, une fois.
from .rapport_theme import (THEME_ACCENT, THEME_DANGER, THEME_GRAY,  # noqa: E402
                            THEME_LIGHT, THEME_PRIMARY, THEME_SECONDARY,
                            THEME_SUCCESS, THEME_WARNING, dessiner_entete,
                            marge_haute, styles_de_base)


class PatientReportGenerator:
    """Générateur de rapports PDF pour le dossier patient complet"""
    
    def __init__(self, patient, user):
        self.patient = patient
        self.user = user
        self.buffer = BytesIO()
        self.styles = getSampleStyleSheet()
        self._setup_custom_styles()
        # Format Portrait A4
        self.width, self.height = portrait(A4)
        
        # Récupérer les informations de l'hôpital (sirccussal)
        self.hospital_name = "Centre Médical"
        self.hospital_address = ""
        # Toujours défini, même si la recherche ci-dessous échoue : le dessin du
        # logo s'appuie sur cet attribut, et un document doit s'imprimer sans lui.
        self.hospital_logo = None
        # LA SUCCURSALE DE L'UTILISATEUR (tâche 61). Ce générateur lisait
        # « la première succursale venue » (`Sirccussal.objects.first()`) : un
        # dossier patient pouvait donc porter le NOM — et depuis cette tâche, le
        # LOGO — d'un autre établissement que celui qui l'imprime. Tous les autres
        # rapports lisent `user.surcu` ; celui-ci fait de même, et les deux ne
        # peuvent plus se contredire.
        #
        # Aucun `try` n'est nécessaire ici : on ne fait plus de requête, on lit un
        # attribut déjà chargé — et un utilisateur sans succursale laisse les
        # valeurs par défaut, comme avant.
        sirccussal = getattr(self.user, 'surcu', None) if self.user else None
        # LA SUCCURSALE ELLE-MÊME, gardée pour le PIED DE PAGE (tâche 62, §2) :
        # `hospital_name`/`hospital_address` restent les valeurs de repli lues par
        # les métadonnées du PDF, mais le pied a besoin des deux objets — la
        # succursale ET sa société — pour écrire ses deux lignes.
        self.succursale = sirccussal
        if sirccussal:
            self.hospital_name = sirccussal.designation or "Centre Médical"
            self.hospital_address = sirccussal.adresse or ""
            # LE LOGO DE LA SOCIÉTÉ DE CETTE SUCCURSALE : la même que celle dont
            # on imprime le nom juste au-dessus.
            self.hospital_logo = logo_de(sirccussal)
        
    def _setup_custom_styles(self):
        """Configure les styles personnalisés pour le rapport"""
        
        # Style titre principal
        self.styles.add(ParagraphStyle(
            name='MainTitle',
            parent=self.styles['Heading1'],
            fontSize=24,
            textColor=colors.white,
            alignment=TA_LEFT,
            spaceAfter=6,
            fontName='Helvetica-Bold'
        ))
        
        # Style sous-titre
        self.styles.add(ParagraphStyle(
            name='SubTitle',
            parent=self.styles['Heading2'],
            fontSize=14,
            textColor=colors.white,
            alignment=TA_LEFT,
            spaceAfter=3,
            fontName='Helvetica'
        ))
        
        # Style titre de section
        self.styles.add(ParagraphStyle(
            name='SectionTitle',
            parent=self.styles['Heading2'],
            fontSize=12,
            textColor=colors.white,
            alignment=TA_CENTER,
            spaceBefore=15,
            spaceAfter=10,
            fontName='Helvetica-Bold',
            backColor=THEME_PRIMARY
        ))
        
        # Style sous-section
        self.styles.add(ParagraphStyle(
            name='SubSectionTitle',
            parent=self.styles['Heading3'],
            fontSize=10,
            textColor=THEME_ACCENT,
            alignment=TA_LEFT,
            spaceBefore=8,
            spaceAfter=4,
            fontName='Helvetica-Bold'
        ))
        
        # Style texte normal
        self.styles.add(ParagraphStyle(
            name='NormalText',
            parent=self.styles['Normal'],
            fontSize=9,
            textColor=colors.black,
            alignment=TA_LEFT,
            spaceBefore=2,
            spaceAfter=2,
            fontName='Helvetica'
        ))
        
        # Style texte petit
        self.styles.add(ParagraphStyle(
            name='SmallText',
            parent=self.styles['Normal'],
            fontSize=8,
            textColor=THEME_GRAY,
            alignment=TA_LEFT,
            fontName='Helvetica'
        ))
        
        # Style label
        self.styles.add(ParagraphStyle(
            name='Label',
            parent=self.styles['Normal'],
            fontSize=8,
            textColor=THEME_GRAY,
            alignment=TA_LEFT,
            fontName='Helvetica-Bold'
        ))
        
        # Style valeur
        self.styles.add(ParagraphStyle(
            name='Value',
            parent=self.styles['Normal'],
            fontSize=9,
            textColor=colors.black,
            alignment=TA_LEFT,
            fontName='Helvetica'
        ))
        
        # Style date
        self.styles.add(ParagraphStyle(
            name='DateStyle',
            parent=self.styles['Normal'],
            fontSize=8,
            textColor=THEME_PRIMARY,
            alignment=TA_LEFT,
            fontName='Helvetica-Bold'
        ))
        
        # Style médecin (plus grand pour meilleure lisibilité)
        self.styles.add(ParagraphStyle(
            name='MedecinStyle',
            parent=self.styles['Normal'],
            fontSize=9,
            textColor=THEME_ACCENT,
            alignment=TA_LEFT,
            fontName='Helvetica-Bold'
        ))
        
    def _create_header(self, canvas, doc):
        """L'en-tête, défini une seule fois pour tous les documents du projet.

        Ni fond, ni taille de logo, ni couleur de texte ne sont écrits ici : tout
        se règle dans `rapport_theme`, sinon neuf en-têtes finissent par diverger.
        """
        # Le TITRE n'est pas passé : le corps du document imprime déjà
        # « Dossier Patient Complet » en pleine largeur, juste sous le bandeau.
        dessiner_entete(canvas, self.width, self.height, logo=self.hospital_logo)
        
    def _create_footer(self, canvas, doc):
        """Crée le pied de page de chaque page"""
        canvas.saveState()

        # Ligne de séparation
        canvas.setStrokeColor(THEME_LIGHT)
        canvas.setLineWidth(1)
        canvas.line(1.5*cm, 1.5*cm, self.width - 1.5*cm, 1.5*cm)

        # L'IDENTITÉ DE L'ÉTABLISSEMENT, AU-DESSUS DE LA LIGNE (tâche 62, §2) :
        # succursale puis société, centrées, sur CHAQUE page — la même définition
        # que les sept autres documents.
        dessiner_pied_de_page(canvas, self.succursale, self.width, bas=1.75*cm,
                              page=doc.page, mention="Dossier Patient Complet")

        # Texte du pied de page
        canvas.setFillColor(THEME_GRAY)
        canvas.setFont('Helvetica', 7)
        canvas.drawString(1.5*cm, 1*cm, "Document confidentiel - Usage médical uniquement")
        canvas.drawRightString(self.width - 1.5*cm, 1*cm,
                               f"Patient: {self.patient.nom} | ID: {self.patient.id}")

        canvas.restoreState()
        
    def _header_footer(self, canvas, doc):
        """Combine l'en-tête et le pied de page"""
        self._create_header(canvas, doc)
        self._create_footer(canvas, doc)
        
    def _create_section_header(self, title):
        """Crée un en-tête de section stylisé"""
        data = [[Paragraph(title, self.styles['SectionTitle'])]]
        table = Table(data, colWidths=[18*cm])
        table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, -1), THEME_PRIMARY),
            ('TEXTCOLOR', (0, 0), (-1, -1), colors.white),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 6),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
            ('LEFTPADDING', (0, 0), (-1, -1), 10),
            ('RIGHTPADDING', (0, 0), (-1, -1), 10),
        ]))
        return table
        
    def _build_patient_demographics(self):
        """Construit la section des informations démographiques du patient"""
        elements = []
        
        elements.append(self._create_section_header("INFORMATIONS DU PATIENT"))
        elements.append(Spacer(1, 8))
        
        # Import LOCAL, comme `views_suivi` le fait pour `_age_texte` : l'âge et
        # la convention d'écriture du sexe (« Masculin » / « Féminin », et non le
        # code « M » / « F ») sont définis UNE fois, dans `views`. Les recopier ici
        # les laisserait diverger des autres documents imprimés.
        from .views import _age_texte, _sexe_texte

        # ÂGE — `_age_texte` et non la formule maison qui vivait ici.
        #
        # Celle-ci faisait « année courante − année de naissance » : elle
        # IGNORAIT le mois et le jour, et annonçait donc un an de trop à tout
        # patient dont l'anniversaire n'est pas encore passé cette année. Elle ne
        # distinguait pas non plus les moins d'un an, qu'un dossier médical
        # compte en mois. Le helper, lui, rend l'âge RÉVOLU — et c'est le même
        # que la feuille de prescription, le rapport infirmier et la fiche
        # d'examens, donc les documents ne peuvent plus se contredire.
        age = _age_texte(self.patient.date_nais) or 'N/A'

        sexe_display = _sexe_texte(self.patient)
        statut_display = self.patient.statut_libelle or "N/A"

        # Adresse structurée (Avenue, Quartier, Commune, District, Ville)
        address_parts = [p for p in [
            self.patient.avenue, self.patient.quartier, self.patient.commune,
            self.patient.district, self.patient.ville
        ] if p]
        address_display = ", ".join(address_parts) or "N/A"
        # La taille relève désormais des signes vitaux (Consultation) ; la
        # catégorie malade est conservée dans l'identité du dossier.
        categorie = self.patient.categorie_malade
        categorie_display = (categorie.designation or str(categorie)) if categorie else "N/A"
        
        # Tableau avec colonnes ajustées pour portrait
        data = [
            [Paragraph("<b>Nom complet</b>", self.styles['Label']), 
             Paragraph(str(self.patient.nom or "N/A"), self.styles['Value']),
             Paragraph("<b>Sexe</b>", self.styles['Label']),
             Paragraph(str(sexe_display or "N/A"), self.styles['Value']),
             Paragraph("<b>ID Patient</b>", self.styles['Label']),
             Paragraph(str(self.patient.id), self.styles['Value'])],
            
            [Paragraph("<b>Date naissance</b>", self.styles['Label']),
             Paragraph(str(self.patient.date_nais or "N/A"), self.styles['Value']),
             Paragraph("<b>Âge</b>", self.styles['Label']),
             Paragraph(str(age), self.styles['Value']),
             Paragraph("<b>Statut</b>", self.styles['Label']),
             Paragraph(str(statut_display or "N/A"), self.styles['Value'])],
            
            [Paragraph("<b>Téléphone</b>", self.styles['Label']),
             Paragraph(str(self.patient.telephone or "N/A"), self.styles['Value']),
             # Le numéro de dossier vit historiquement dans `Patient.email` :
             # l'afficher sous « Email » donnerait une information fausse.
             Paragraph("<b>N° patient</b>", self.styles['Label']),
             Paragraph(str(self.patient.email or "N/A"), self.styles['Value']),
             Paragraph("<b>État civil</b>", self.styles['Label']),
             Paragraph(str(self.patient.etat_civil_libelle or "N/A"), self.styles['Value'])],
            
            [Paragraph("<b>Adresse</b>", self.styles['Label']),
             Paragraph(str(address_display), self.styles['Value']),
             Paragraph("<b>Catégorie</b>", self.styles['Label']),
             Paragraph(str(categorie_display), self.styles['Value']),
             Paragraph("<b>Inscription</b>", self.styles['Label']),
             Paragraph(self.patient.created_at.strftime('%d/%m/%Y') if self.patient.created_at else "N/A", self.styles['Value'])],

            # PROFESSION (tâche 54, §1) : la dernière information d'identification
            # qui manquait à ce dossier. Elle est cliniquement utile — un métier
            # exposé explique des symptômes qu'on chercherait sinon ailleurs.
            #
            # Les cellules 3 à 6 restent vides : la grille offre trois paires
            # libellé/valeur par ligne, et rien d'autre ne manque ici. On
            # n'ajoute PAS de donnée non demandée pour remplir.
            [Paragraph("<b>Profession</b>", self.styles['Label']),
             Paragraph(str(self.patient.profession or "N/A"), self.styles['Value']),
             Paragraph("", self.styles['Value']),
             Paragraph("", self.styles['Value']),
             Paragraph("", self.styles['Value']),
             Paragraph("", self.styles['Value'])],
        ]
        
        col_widths = [2.5*cm, 3.5*cm, 2.2*cm, 3*cm, 2.3*cm, 4.5*cm]
        table = Table(data, colWidths=col_widths)
        table.setStyle(TableStyle([
            ('BOX', (0, 0), (-1, -1), 1, THEME_PRIMARY),
            ('INNERGRID', (0, 0), (-1, -1), 0.5, THEME_LIGHT),
            ('BACKGROUND', (0, 0), (0, -1), THEME_LIGHT),
            ('BACKGROUND', (2, 0), (2, -1), THEME_LIGHT),
            ('BACKGROUND', (4, 0), (4, -1), THEME_LIGHT),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 5),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
            ('LEFTPADDING', (0, 0), (-1, -1), 4),
            ('RIGHTPADDING', (0, 0), (-1, -1), 4),
        ]))
        
        elements.append(table)
        elements.append(Spacer(1, 12))
        
        return elements
        
    def _build_summary_section(self):
        """Construit une section de résumé statistique"""
        elements = []
        
        elements.append(self._create_section_header("RÉSUMÉ DU DOSSIER"))
        elements.append(Spacer(1, 8))
        
        consultations = Consultation.objects.filter(patient=self.patient)
        nb_consultations = consultations.count()
        nb_diagnostics = Diagnostique.objects.filter(patient=self.patient).count()
        nb_examens = ExamEffectuez.objects.filter(patient=self.patient).count()
        nb_transferts = Transfert.objects.filter(consult__in=consultations).count()
        
        # Compter les ordonnances (etatbesoin liés au patient via location)
        nb_ordonnances = 0
        try:
            # Chercher les locations qui correspondent au patient (par nom)
            patient_locations = Flocation.objects.filter(location__icontains=self.patient.nom)
            if patient_locations.exists():
                nb_ordonnances = etatbesoin.objects.filter(location__in=patient_locations).count()
        except:
            pass
        
        last_consult = consultations.order_by('-created_at').first()
        last_consult_date = last_consult.created_at.strftime('%d/%m/%Y') if last_consult and last_consult.created_at else "N/A"
        
        first_consult = consultations.order_by('created_at').first()
        first_consult_date = first_consult.created_at.strftime('%d/%m/%Y') if first_consult and first_consult.created_at else "N/A"
        
        nb_venues = Passage.objects.filter(patient=self.patient).count()
        try:
            nb_prescriptions = PrescriptionMedicale.objects.filter(
                consultation__patient=self.patient).count()
        except Exception:
            nb_prescriptions = 0
        summary_data = [
            [Paragraph("<b>Consultations:</b>", self.styles['Label']),
             Paragraph(str(nb_consultations), self.styles['Value']),
             Paragraph("<b>Diagnostics:</b>", self.styles['Label']),
             Paragraph(str(nb_diagnostics), self.styles['Value']),
             Paragraph("<b>Examens:</b>", self.styles['Label']),
             Paragraph(str(nb_examens), self.styles['Value'])],
            [Paragraph("<b>Transferts:</b>", self.styles['Label']),
             Paragraph(str(nb_transferts), self.styles['Value']),
             Paragraph("<b>Ordonnances:</b>", self.styles['Label']),
             Paragraph(str(nb_ordonnances), self.styles['Value']),
             Paragraph("<b>Première consult.:</b>", self.styles['Label']),
             Paragraph(first_consult_date, self.styles['DateStyle'])],
            [Paragraph("<b>Dernière consult.:</b>", self.styles['Label']),
             Paragraph(last_consult_date, self.styles['DateStyle']),
             Paragraph("<b>Venues:</b>", self.styles['Label']),
             Paragraph(str(nb_venues), self.styles['Value']),
             Paragraph("<b>Prescriptions:</b>", self.styles['Label']),
             Paragraph(str(nb_prescriptions), self.styles['Value'])],
        ]
        
        summary_table = Table(summary_data, colWidths=[3*cm, 2.5*cm, 3*cm, 2.5*cm, 3.5*cm, 3.5*cm])
        summary_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (0, -1), THEME_LIGHT),
            ('BACKGROUND', (2, 0), (2, -1), THEME_LIGHT),
            ('BACKGROUND', (4, 0), (4, -1), THEME_LIGHT),
            ('BOX', (0, 0), (-1, -1), 1, THEME_PRIMARY),
            ('INNERGRID', (0, 0), (-1, -1), 0.5, THEME_LIGHT),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 6),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
            ('LEFTPADDING', (0, 0), (-1, -1), 4),
        ]))
        elements.append(summary_table)
        elements.append(Spacer(1, 12))
        
        return elements
        
    def _build_passages_section(self):
        """Toutes les VENUES du patient, chacune distincte et rattachée."""
        passages = (Passage.objects.filter(patient=self.patient)
                    .select_related('consultation', 'service_soin', 'motif',
                                    'medecin', 'infirmiere')
                    .order_by('-date_arrivee', '-heure_arrivee', '-id'))
        if not passages.exists():
            return []
        elements = [
            self._create_section_header("PASSAGES / VENUES"),
            Spacer(1, 8),
        ]
        header = [
            Paragraph("<b>Date / heure</b>", self.styles['Label']),
            Paragraph("<b>N° venue</b>", self.styles['Label']),
            Paragraph("<b>Consultation</b>", self.styles['Label']),
            Paragraph("<b>Service</b>", self.styles['Label']),
            Paragraph("<b>Motif</b>", self.styles['Label']),
            Paragraph("<b>Plainte principale</b>", self.styles['Label']),
            Paragraph("<b>Professionnel</b>", self.styles['Label']),
            Paragraph("<b>Statut</b>", self.styles['Label']),
        ]
        data = [header]
        for passage in passages:
            if passage.medecin:
                pro = 'Dr ' + str(passage.medecin.Nom or '')
            elif passage.infirmiere:
                pro = (passage.infirmiere.get_full_name()
                       or passage.infirmiere.username)
            else:
                pro = '—'
            date_heure = ''
            if passage.date_arrivee:
                date_heure = passage.date_arrivee.strftime('%d/%m/%Y')
            if passage.heure_arrivee:
                date_heure += ' ' + passage.heure_arrivee.strftime('%H:%M')
            data.append([
                Paragraph(escape(date_heure or '—'), self.styles['SmallText']),
                Paragraph(escape('Venue n°%s' % (getattr(passage, 'numero_venue', None) or passage.id)),
                          self.styles['SmallText']),
                Paragraph(escape('#%s' % (passage.consultation_id or '—')),
                          self.styles['SmallText']),
                Paragraph(escape(str(passage.service_soin.designation if passage.service_soin else '—')),
                          self.styles['SmallText']),
                Paragraph(escape(str(passage.motif.designation if passage.motif else '—')),
                          self.styles['SmallText']),
                Paragraph(escape(str(passage.plainte or '—')), self.styles['SmallText']),
                Paragraph(escape(str(pro)), self.styles['SmallText']),
                Paragraph(escape(str(passage.get_statut_venue_display()
                                     if hasattr(passage, 'get_statut_venue_display')
                                     else (getattr(passage, 'statut_venue', None) or '—'))),
                          self.styles['SmallText']),
            ])
        table = Table(data, colWidths=[1.8*cm, 1.5*cm, 1.7*cm, 2.5*cm, 2.3*cm,
                                       3.0*cm, 2.2*cm, 2.0*cm], repeatRows=1)
        table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), THEME_SECONDARY),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('BOX', (0, 0), (-1, -1), 0.5, THEME_SECONDARY),
            ('INNERGRID', (0, 0), (-1, -1), 0.5, THEME_LIGHT),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('TOPPADDING', (0, 0), (-1, -1), 2),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
            ('LEFTPADDING', (0, 0), (-1, -1), 2),
            ('RIGHTPADDING', (0, 0), (-1, -1), 2),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, THEME_LIGHT]),
        ]))
        elements.extend([table, Spacer(1, 10)])
        return elements

    def _build_etapes_section(self):
        """Les étapes détaillées, leurs statuts et leurs valeurs saisies."""
        etapes = (ConsultationEtape.objects
                  .filter(consultation__patient=self.patient)
                  .select_related('consultation', 'passage', 'etape')
                  .prefetch_related('valeurs__champ', 'valeurs__option')
                  .order_by('consultation_id', 'ordre', 'id'))
        if not etapes.exists():
            return []
        elements = [
            self._create_section_header("ÉTAPES DÉTAILLÉES DES CONSULTATIONS"),
            Spacer(1, 8),
        ]
        header = [
            Paragraph("<b>Consultation</b>", self.styles['Label']),
            Paragraph("<b>Étape</b>", self.styles['Label']),
            Paragraph("<b>Venue</b>", self.styles['Label']),
            Paragraph("<b>Statut</b>", self.styles['Label']),
            Paragraph("<b>Résultat / valeurs</b>", self.styles['Label']),
        ]
        data = [header]
        for etape in etapes:
            valeurs = []
            for valeur in etape.valeurs.all():
                libelle = valeur.champ.libelle if valeur.champ else 'Champ'
                contenu = (valeur.option.libelle if valeur.option
                           else (valeur.valeur or ''))
                if contenu:
                    valeurs.append('%s : %s' % (libelle, contenu))
            details = []
            if etape.resultat:
                details.append(str(etape.resultat))
            if valeurs:
                details.append('; '.join(valeurs))
            venue = ('Venue #%s' % etape.passage_id
                     if etape.passage_id else '—')
            data.append([
                Paragraph('#%s' % (etape.consultation_id or '—'),
                          self.styles['SmallText']),
                Paragraph(str(etape.etape.designation
                              if etape.etape else 'Étape'),
                          self.styles['NormalText']),
                Paragraph(venue, self.styles['SmallText']),
                Paragraph(str(etape.get_statut_display()
                              if hasattr(etape, 'get_statut_display') else etape.statut),
                          self.styles['SmallText']),
                Paragraph(escape('\n'.join(details) or '—'),
                          self.styles['SmallText']),
            ])
        table = Table(data, colWidths=[2.3*cm, 3.5*cm, 1.8*cm, 2.2*cm, 8.2*cm])
        table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), THEME_SECONDARY),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('BOX', (0, 0), (-1, -1), 0.5, THEME_SECONDARY),
            ('INNERGRID', (0, 0), (-1, -1), 0.5, THEME_LIGHT),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('TOPPADDING', (0, 0), (-1, -1), 3),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
            ('LEFTPADDING', (0, 0), (-1, -1), 3),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, THEME_LIGHT]),
        ]))
        elements.extend([table, Spacer(1, 10)])
        return elements

    def _build_consultations_section(self):
        """Construit la section des consultations avec diagnostics, examens et ordonnances"""
        elements = []
        
        elements.append(self._create_section_header("HISTORIQUE MÉDICAL COMPLET"))
        elements.append(Spacer(1, 8))
        
        consultations = Consultation.objects.filter(
            patient=self.patient
        ).select_related('medecin').order_by('-created_at')
        
        if not consultations.exists():
            elements.append(Paragraph("Aucune consultation enregistrée pour ce patient.", self.styles['NormalText']))
            return elements
        
        consultation_num = 0
        for consultation in consultations:
            consultation_num += 1
            consultation_elements = []
            
            # En-tête de consultation
            date_str = consultation.created_at.strftime('%d/%m/%Y à %H:%M') if consultation.created_at else "Date inconnue"
            medecin_nom = f"Dr. {consultation.medecin.Nom}" if consultation.medecin and consultation.medecin.Nom else "Médecin non spécifié"
            
            header_data = [[
                Paragraph(f"<b>CONSULTATION #{consultation_num}</b>", 
                         ParagraphStyle('ConsultHeader', parent=self.styles['NormalText'], 
                                       textColor=colors.white, fontSize=10, fontName='Helvetica-Bold')),
                Paragraph(f"<b>{date_str}</b>", 
                         ParagraphStyle('ConsultDate', parent=self.styles['NormalText'], 
                                       textColor=colors.white, fontSize=9, alignment=TA_RIGHT))
            ]]
            
            header_table = Table(header_data, colWidths=[10*cm, 8*cm])
            header_table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, -1), THEME_SECONDARY),
                ('TEXTCOLOR', (0, 0), (-1, -1), colors.white),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('TOPPADDING', (0, 0), (-1, -1), 6),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
                ('LEFTPADDING', (0, 0), (-1, -1), 8),
                ('RIGHTPADDING', (0, 0), (-1, -1), 8),
            ]))
            consultation_elements.append(header_table)
            
            # Informations de la consultation - Médecin sur une ligne séparée
            medecin_data = [
                [Paragraph("<b>Médecin traitant:</b>", self.styles['Label']),
                 Paragraph(medecin_nom, self.styles['MedecinStyle']),
                 Paragraph("<b>N° Fiche:</b>", self.styles['Label']),
                 Paragraph(str(consultation.numeFiche or "N/A"), self.styles['Value'])],
            ]
            
            vitals_data = [
                [Paragraph("<b>Température:</b>", self.styles['Label']),
                 Paragraph(f"{consultation.temperature or 'N/A'} °C", self.styles['Value']),
                 Paragraph("<b>Poids:</b>", self.styles['Label']),
                 Paragraph(f"{consultation.poids or 'N/A'} kg", self.styles['Value']),
                 Paragraph("<b>Tension:</b>", self.styles['Label']),
                 Paragraph(str(consultation.tention or "N/A"), self.styles['Value'])],
            ]
            
            info_table = Table(medecin_data, colWidths=[3*cm, 8*cm, 2.5*cm, 4.5*cm])
            info_table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (0, -1), THEME_LIGHT),
                ('BACKGROUND', (2, 0), (2, -1), THEME_LIGHT),
                ('BOX', (0, 0), (-1, -1), 0.5, THEME_LIGHT),
                ('INNERGRID', (0, 0), (-1, -1), 0.5, THEME_LIGHT),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('TOPPADDING', (0, 0), (-1, -1), 4),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
                ('LEFTPADDING', (0, 0), (-1, -1), 4),
            ]))
            consultation_elements.append(info_table)
            # Plainte principale : issue des VENUES rattachées, sans la
            # confondre avec le motif ni écraser les plaintes multiples.
            passages_consult = list(consultation.passages.all()
                                    .select_related('service_soin')
                                    .order_by('date_arrivee', 'id'))
            plaintes_venues = [p for p in passages_consult if p.plainte]
            if plaintes_venues:
                lignes_plaintes = []
                for p in plaintes_venues:
                    repere = 'Venue n°%s' % (getattr(p, 'numero_venue', None) or p.id)
                    if p.date_arrivee:
                        repere += ' du ' + p.date_arrivee.strftime('%d/%m/%Y')
                    lignes_plaintes.append(
                        '<b>%s :</b> %s' % (escape(repere), escape(str(p.plainte))))
                plainte_para = Paragraph('<br/>'.join(lignes_plaintes),
                                         self.styles['NormalText'])
                plainte_table = Table(
                    [[Paragraph("<b>Plainte principale :</b>", self.styles['Label']),
                      plainte_para]], colWidths=[3.2*cm, 14.8*cm])
                plainte_table.setStyle(TableStyle([
                    ('BACKGROUND', (0, 0), (0, 0), THEME_LIGHT),
                    ('BOX', (0, 0), (-1, -1), 0.5, THEME_PRIMARY),
                    ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                    ('TOPPADDING', (0, 0), (-1, -1), 3),
                    ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
                    ('LEFTPADDING', (0, 0), (-1, -1), 4),
                ]))
                consultation_elements.append(Spacer(1, 3))
                consultation_elements.append(plainte_table)
                consultation_elements.append(Spacer(1, 3))
            
            vitals_table = Table(vitals_data, colWidths=[2.5*cm, 3*cm, 2*cm, 3*cm, 2*cm, 5.5*cm])
            vitals_table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (0, -1), THEME_LIGHT),
                ('BACKGROUND', (2, 0), (2, -1), THEME_LIGHT),
                ('BACKGROUND', (4, 0), (4, -1), THEME_LIGHT),
                ('BOX', (0, 0), (-1, -1), 0.5, THEME_LIGHT),
                ('INNERGRID', (0, 0), (-1, -1), 0.5, THEME_LIGHT),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('TOPPADDING', (0, 0), (-1, -1), 4),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
                ('LEFTPADDING', (0, 0), (-1, -1), 4),
            ]))
            consultation_elements.append(vitals_table)
            consultation_elements.append(Spacer(1, 4))
            
            # ========== DIAGNOSTIC ==========
            diagnostics = Diagnostique.objects.filter(consultation=consultation).order_by('-created_at')
            if diagnostics.exists():
                consultation_elements.append(Paragraph("▸ <b>DIAGNOSTIC</b>", self.styles['SubSectionTitle']))
                
                for diag in diagnostics:
                    decision_color = THEME_SUCCESS if diag.decision_code == 'LIBERER' else THEME_WARNING if diag.decision_code == 'INTERNER' else THEME_DANGER if diag.decision_code == 'TRANSFERER' else THEME_GRAY
                    
                    diag_data = [
                        [Paragraph("<b>Conclusion:</b>", self.styles['Label']),
                         Paragraph(str(diag.diagnostique or "N/A"), self.styles['NormalText'])],
                        [Paragraph("<b>Décision:</b>", self.styles['Label']),
                         Paragraph(f"<b>{diag.decision_code or 'N/A'}</b>",
                                  ParagraphStyle('Decision', parent=self.styles['Value'], 
                                               textColor=decision_color, fontName='Helvetica-Bold'))],
                        [Paragraph("<b>Date:</b>", self.styles['Label']),
                         Paragraph(diag.created_at.strftime('%d/%m/%Y à %H:%M') if diag.created_at else "N/A", self.styles['DateStyle'])],
                    ]
                    
                    diag_table = Table(diag_data, colWidths=[2.5*cm, 15.5*cm])
                    diag_table.setStyle(TableStyle([
                        ('BACKGROUND', (0, 0), (0, -1), THEME_LIGHT),
                        ('BOX', (0, 0), (-1, -1), 0.5, THEME_SECONDARY),
                        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                        ('TOPPADDING', (0, 0), (-1, -1), 3),
                        ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
                        ('LEFTPADDING', (0, 0), (-1, -1), 4),
                    ]))
                    consultation_elements.append(diag_table)
                    consultation_elements.append(Spacer(1, 2))
                    
                    # Historique des modifications
                    hist_diags = historique_diag.objects.filter(consultation=consultation).order_by('-created_at')
                    if hist_diags.exists():
                        consultation_elements.append(Paragraph("   <i>Historique des modifications:</i>", self.styles['SmallText']))
                        for hist in hist_diags:
                            hist_text = f"   • {hist.created_at.strftime('%d/%m/%Y %H:%M') if hist.created_at else 'N/A'}: {hist.past_decision or 'N/A'} → {hist.actuel_decision or 'N/A'}"
                            consultation_elements.append(Paragraph(hist_text, self.styles['SmallText']))
            
            # ========== EXAMENS EFFECTUÉS ==========
            examens = ExamEffectuez.objects.filter(consultation=consultation).select_related('examen').order_by('-created_at')
            if examens.exists():
                consultation_elements.append(Spacer(1, 4))
                consultation_elements.append(Paragraph("▸ <b>EXAMENS EFFECTUÉS</b>", self.styles['SubSectionTitle']))
                
                exam_header = [
                    Paragraph("<b>Examen</b>", self.styles['Label']),
                    Paragraph("<b>Code</b>", self.styles['Label']),
                    Paragraph("<b>Date</b>", self.styles['Label']),
                    Paragraph("<b>Résultat</b>", self.styles['Label']),
                    Paragraph("<b>Interprétation</b>", self.styles['Label']),
                ]
                exam_data = [exam_header]
                
                for exam in examens:
                    resultat = ResultatPatient.objects.filter(examEffect=exam).first()
                    
                    # PIÈCE JOINTE (tâche 71) : l'imagerie joint une image ou un
                    # compte rendu scanné. Son nom est rappelé SOUS le résultat —
                    # le dossier ne perd pas la trace de ce qui a été fourni.
                    joint = ('<br/><font size="7">Pièce jointe : %s</font>'
                             % escape(os.path.basename(resultat.fichier.name))
                             if resultat and resultat.fichier else '')
                    exam_row = [
                        Paragraph(str(exam.examen.examen if exam.examen else "N/A"), self.styles['NormalText']),
                        Paragraph(str(exam.code or "N/A"), self.styles['SmallText']),
                        Paragraph(exam.created_at.strftime('%d/%m/%Y') if exam.created_at else "N/A", self.styles['SmallText']),
                        Paragraph(str(resultat.resultat if resultat and resultat.resultat else "En attente") + joint, self.styles['NormalText']),
                        Paragraph(str(resultat.interpretation if resultat and resultat.interpretation else "-"), self.styles['SmallText']),
                    ]
                    exam_data.append(exam_row)
                
                exam_table = Table(exam_data, colWidths=[4*cm, 2*cm, 2.5*cm, 5*cm, 4.5*cm])
                exam_table.setStyle(TableStyle([
                    ('BACKGROUND', (0, 0), (-1, 0), THEME_SECONDARY),
                    ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                    ('BOX', (0, 0), (-1, -1), 0.5, THEME_SECONDARY),
                    ('INNERGRID', (0, 0), (-1, -1), 0.5, THEME_LIGHT),
                    ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                    ('TOPPADDING', (0, 0), (-1, -1), 3),
                    ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
                    ('LEFTPADDING', (0, 0), (-1, -1), 3),
                    ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, THEME_LIGHT]),
                ]))
                consultation_elements.append(exam_table)
            
            # ========== ORDONNANCES / PRESCRIPTIONS ==========
            # Chercher les ordonnances par date de consultation et patient
            consultation_date = consultation.created_at.date() if consultation.created_at else None
            if consultation_date:
                # Chercher les locations qui correspondent au patient
                try:
                    patient_locations = Flocation.objects.filter(
                        Q(location__icontains=self.patient.nom) | 
                        Q(location__icontains=str(self.patient.id))
                    )
                    
                    prescriptions = etatbesoin.objects.filter(
                        location__in=patient_locations,
                        dateop=consultation_date
                    ).select_related('article').order_by('code')
                    
                    if prescriptions.exists():
                        consultation_elements.append(Spacer(1, 4))
                        consultation_elements.append(Paragraph("▸ <b>ORDONNANCE / PRESCRIPTIONS</b>", self.styles['SubSectionTitle']))
                        
                        presc_header = [
                            Paragraph("<b>Médicament</b>", self.styles['Label']),
                            Paragraph("<b>Quantité</b>", self.styles['Label']),
                            Paragraph("<b>Posologie</b>", self.styles['Label']),
                            Paragraph("<b>Code Ord.</b>", self.styles['Label']),
                            Paragraph("<b>État</b>", self.styles['Label']),
                        ]
                        presc_data = [presc_header]
                        
                        for presc in prescriptions[:15]:
                            etat_text = "Livré" if presc.etat else "En attente"
                            etat_style = ParagraphStyle('EtatPresc', parent=self.styles['SmallText'], 
                                                       textColor=THEME_SUCCESS if presc.etat else THEME_WARNING)
                            presc_row = [
                                Paragraph(str(presc.article.designation if presc.article else "N/A"), self.styles['NormalText']),
                                Paragraph(str(presc.qte or "N/A"), self.styles['NormalText']),
                                Paragraph(str(presc.pslg or "N/A"), self.styles['SmallText']),
                                Paragraph(str(presc.code or "N/A"), self.styles['SmallText']),
                                Paragraph(etat_text, etat_style),
                            ]
                            presc_data.append(presc_row)
                        
                        presc_table = Table(presc_data, colWidths=[5*cm, 2*cm, 5.5*cm, 3*cm, 2.5*cm])
                        presc_table.setStyle(TableStyle([
                            ('BACKGROUND', (0, 0), (-1, 0), THEME_SUCCESS),
                            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                            ('BOX', (0, 0), (-1, -1), 0.5, THEME_SUCCESS),
                            ('INNERGRID', (0, 0), (-1, -1), 0.5, THEME_LIGHT),
                            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                            ('TOPPADDING', (0, 0), (-1, -1), 3),
                            ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
                            ('LEFTPADDING', (0, 0), (-1, -1), 3),
                            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, THEME_LIGHT]),
                        ]))
                        consultation_elements.append(presc_table)
                except Exception as e:
                    pass
            
            elements.extend(consultation_elements)
            elements.append(Spacer(1, 10))
            elements.append(HRFlowable(width="100%", thickness=1, color=THEME_LIGHT, spaceBefore=3, spaceAfter=8))
        
        return elements
        
    def _build_all_diagnostics_section(self):
        """Construit une section séparée pour tous les diagnostics du patient"""
        elements = []
        
        diagnostics = Diagnostique.objects.filter(patient=self.patient).select_related('consultation').order_by('-created_at')
        
        if not diagnostics.exists():
            return elements
        
        elements.append(self._create_section_header("TOUS LES DIAGNOSTICS"))
        elements.append(Spacer(1, 8))
        
        diag_header = [
            Paragraph("<b>Date</b>", self.styles['Label']),
            Paragraph("<b>Diagnostic</b>", self.styles['Label']),
            Paragraph("<b>Décision</b>", self.styles['Label']),
        ]
        diag_data = [diag_header]
        
        for diag in diagnostics:
            decision_color = THEME_SUCCESS if diag.decision == 'LIBERER' else THEME_WARNING if diag.decision == 'INTERNER' else THEME_DANGER if diag.decision == 'TRANSFERER' else THEME_GRAY
            
            diag_row = [
                Paragraph(diag.created_at.strftime('%d/%m/%Y %H:%M') if diag.created_at else "N/A", self.styles['DateStyle']),
                Paragraph(str(diag.diagnostique or "N/A")[:100] + ("..." if diag.diagnostique and len(str(diag.diagnostique)) > 100 else ""), self.styles['NormalText']),
                Paragraph(f"<b>{diag.decision or 'N/A'}</b>", 
                         ParagraphStyle('DecisionCell', parent=self.styles['Value'], textColor=decision_color, fontName='Helvetica-Bold')),
            ]
            diag_data.append(diag_row)
        
        diag_table = Table(diag_data, colWidths=[3.5*cm, 11*cm, 3.5*cm])
        diag_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), THEME_PRIMARY),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('BOX', (0, 0), (-1, -1), 0.5, THEME_PRIMARY),
            ('INNERGRID', (0, 0), (-1, -1), 0.5, THEME_LIGHT),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
            ('LEFTPADDING', (0, 0), (-1, -1), 4),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, THEME_LIGHT]),
        ]))
        elements.append(diag_table)
        elements.append(Spacer(1, 12))
        
        return elements
        
    def _build_all_examens_section(self):
        """Construit une section séparée pour tous les examens du patient"""
        elements = []
        
        examens = ExamEffectuez.objects.filter(patient=self.patient).select_related('examen').order_by('-created_at')
        
        if not examens.exists():
            return elements
        
        elements.append(self._create_section_header("TOUS LES EXAMENS EFFECTUÉS"))
        elements.append(Spacer(1, 8))
        
        exam_header = [
            Paragraph("<b>Date</b>", self.styles['Label']),
            Paragraph("<b>Examen</b>", self.styles['Label']),
            Paragraph("<b>Résultat</b>", self.styles['Label']),
            Paragraph("<b>Interprétation</b>", self.styles['Label']),
        ]
        exam_data = [exam_header]
        
        for exam in examens:
            resultat = ResultatPatient.objects.filter(examEffect=exam).first()
            
            # PIÈCE JOINTE (tâche 71) : même règle que dans la section de la
            # consultation — le nom du fichier suit le résultat.
            joint = ('<br/><font size="7">Pièce jointe : %s</font>'
                     % escape(os.path.basename(resultat.fichier.name))
                     if resultat and resultat.fichier else '')
            exam_row = [
                Paragraph(exam.created_at.strftime('%d/%m/%Y') if exam.created_at else "N/A", self.styles['DateStyle']),
                Paragraph(str(exam.examen.examen if exam.examen else "N/A"), self.styles['NormalText']),
                Paragraph(str(resultat.resultat if resultat and resultat.resultat else "En attente") + joint, self.styles['NormalText']),
                Paragraph(str(resultat.interpretation if resultat and resultat.interpretation else "-"), self.styles['SmallText']),
            ]
            exam_data.append(exam_row)
        
        exam_table = Table(exam_data, colWidths=[3*cm, 5*cm, 5*cm, 5*cm])
        exam_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), THEME_SECONDARY),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('BOX', (0, 0), (-1, -1), 0.5, THEME_SECONDARY),
            ('INNERGRID', (0, 0), (-1, -1), 0.5, THEME_LIGHT),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
            ('LEFTPADDING', (0, 0), (-1, -1), 4),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, THEME_LIGHT]),
        ]))
        elements.append(exam_table)
        elements.append(Spacer(1, 12))
        
        return elements
        
    def _build_transfers_section(self):
        """Construit la section des transferts"""
        elements = []
        
        consultations = Consultation.objects.filter(patient=self.patient)
        transferts = Transfert.objects.filter(consult__in=consultations).select_related('medecin', 'consult').order_by('-created_at')
        
        if not transferts.exists():
            return elements
        
        elements.append(self._create_section_header("HISTORIQUE DES TRANSFERTS"))
        elements.append(Spacer(1, 8))
        
        transfer_header = [
            Paragraph("<b>Date</b>", self.styles['Label']),
            Paragraph("<b>Médecin destinataire</b>", self.styles['Label']),
            Paragraph("<b>Motif</b>", self.styles['Label']),
            Paragraph("<b>Commentaire</b>", self.styles['Label']),
        ]
        transfer_data = [transfer_header]
        
        for transfert in transferts:
            transfer_row = [
                Paragraph(transfert.created_at.strftime('%d/%m/%Y %H:%M') if transfert.created_at else "N/A", self.styles['DateStyle']),
                Paragraph(f"Dr. {transfert.medecin.Nom}" if transfert.medecin and transfert.medecin.Nom else "N/A", self.styles['MedecinStyle']),
                Paragraph(str(transfert.motif or "N/A"), self.styles['NormalText']),
                Paragraph(str(transfert.comment or "-"), self.styles['SmallText']),
            ]
            transfer_data.append(transfer_row)
        
        transfer_table = Table(transfer_data, colWidths=[3.5*cm, 4.5*cm, 5*cm, 5*cm])
        transfer_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), THEME_WARNING),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.black),
            ('BOX', (0, 0), (-1, -1), 0.5, THEME_WARNING),
            ('INNERGRID', (0, 0), (-1, -1), 0.5, THEME_LIGHT),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
            ('LEFTPADDING', (0, 0), (-1, -1), 4),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, THEME_LIGHT]),
        ]))
        elements.append(transfer_table)
        
        # Historique détaillé
        hist_transferts = historique_Transfert.objects.filter(consult__in=consultations).select_related('past_medecin', 'actuel_medecin').order_by('-created_at')
        if hist_transferts.exists():
            elements.append(Spacer(1, 8))
            elements.append(Paragraph("<b>Détail des mouvements:</b>", self.styles['SubSectionTitle']))
            
            for hist in hist_transferts:
                hist_text = f"• {hist.created_at.strftime('%d/%m/%Y %H:%M') if hist.created_at else 'N/A'}: "
                hist_text += f"De Dr. {hist.past_medecin.Nom if hist.past_medecin and hist.past_medecin.Nom else 'N/A'} → "
                destination = (hist.hopital_externe
                               or (hist.actuel_medecin.Nom
                                   if hist.actuel_medecin and hist.actuel_medecin.Nom else '')
                               or 'N/A')
                hist_text += destination if hist.hopital_externe else f"Dr. {destination}"
                if hist.motif:
                    hist_text += f" (Motif: {hist.motif})"
                elements.append(Paragraph(hist_text, self.styles['SmallText']))
        
        elements.append(Spacer(1, 12))
        return elements
        
    def _build_all_ordonnances_section(self):
        """Construit une section séparée pour toutes les ordonnances du patient"""
        elements = []
        
        try:
            # Chercher les ordonnances par l'ID du patient
            # Le champ location_id dans etatbesoin correspond à l'ID du patient
            prescriptions = etatbesoin.objects.filter(
                location_id=self.patient.id
            ).select_related('article', 'emb1').order_by('-dateop', 'code')
            
            if not prescriptions.exists():
                return elements
            
            elements.append(self._create_section_header("TOUTES LES ORDONNANCES"))
            elements.append(Spacer(1, 8))
            
            presc_header = [
                Paragraph("<b>Date</b>", self.styles['Label']),
                Paragraph("<b>Médicament</b>", self.styles['Label']),
                Paragraph("<b>Qté</b>", self.styles['Label']),
                Paragraph("<b>Posologie</b>", self.styles['Label']),
                Paragraph("<b>Code</b>", self.styles['Label']),
                Paragraph("<b>État</b>", self.styles['Label']),
            ]
            presc_data = [presc_header]
            
            for presc in prescriptions[:30]:
                etat_text = "Livré" if presc.etat else "En attente"
                etat_style = ParagraphStyle('EtatPresc', parent=self.styles['SmallText'], 
                                           textColor=THEME_SUCCESS if presc.etat else THEME_WARNING)
                presc_row = [
                    Paragraph(presc.dateop.strftime('%d/%m/%Y') if presc.dateop else "N/A", self.styles['DateStyle']),
                    Paragraph(str(presc.article.designation if presc.article else "N/A"), self.styles['NormalText']),
                    Paragraph(str(presc.qte or "N/A"), self.styles['NormalText']),
                    Paragraph(str(presc.pslg or "N/A"), self.styles['SmallText']),
                    Paragraph(str(presc.code or "N/A"), self.styles['SmallText']),
                    Paragraph(etat_text, etat_style),
                ]
                presc_data.append(presc_row)
            
            presc_table = Table(presc_data, colWidths=[2.5*cm, 5*cm, 1.5*cm, 4.5*cm, 2.5*cm, 2*cm])
            presc_table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), THEME_SUCCESS),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                ('BOX', (0, 0), (-1, -1), 0.5, THEME_SUCCESS),
                ('INNERGRID', (0, 0), (-1, -1), 0.5, THEME_LIGHT),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('TOPPADDING', (0, 0), (-1, -1), 3),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
                ('LEFTPADDING', (0, 0), (-1, -1), 3),
                ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, THEME_LIGHT]),
            ]))
            elements.append(presc_table)
            elements.append(Spacer(1, 12))
            
        except Exception as e:
            pass
        
        return elements
        
    def generate(self):
        """Génère le rapport PDF complet en format Portrait"""
        doc = SimpleDocTemplate(
            self.buffer,
            pagesize=portrait(A4),  # Format Portrait
            rightMargin=1*cm,
            leftMargin=1*cm,
            topMargin=marge_haute(),
            bottomMargin=3.4*cm,
            title=f"Dossier Patient - {self.patient.nom}",
            author=self.hospital_name
        )
        
        elements = []

        # LE TITRE DU DOCUMENT, EN CORPS (tâche 69). L'en-tête ne le porte plus :
        # il y était écrit en 9 points, sous le logo, et se superposait à lui une
        # fois le logo agrandi. CE DOCUMENT N'EN AVAIT AUCUN AUTRE — sans cette
        # ligne, il ne porterait plus aucun titre.
        elements.append(Paragraph("Dossier Patient Complet",
                                  styles_de_base()['TitreDocument']))
        elements.append(Spacer(1, 6))

        # Construire les différentes sections
        elements.extend(self._build_patient_demographics())
        elements.extend(self._build_summary_section())
        elements.extend(self._build_passages_section())
        elements.extend(self._build_consultations_section())
        elements.extend(self._build_etapes_section())
        elements.extend(self._build_all_diagnostics_section())
        elements.extend(self._build_all_examens_section())
        elements.extend(self._build_transfers_section())
        elements.extend(self._build_all_ordonnances_section())
        
        # Signature et date de génération
        elements.append(Spacer(1, 15))
        elements.append(HRFlowable(width="100%", thickness=2, color=THEME_PRIMARY, spaceBefore=8, spaceAfter=8))
        
        signature_data = [
            [Paragraph("<b>Généré par:</b>", self.styles['Label']),
             Paragraph(str(self.user.get_full_name() or self.user.username), self.styles['Value']),
             Paragraph("<b>Date:</b>", self.styles['Label']),
             Paragraph(datetime.now().strftime('%d/%m/%Y à %H:%M:%S'), self.styles['DateStyle'])],
        ]
        
        signature_table = Table(signature_data, colWidths=[2.5*cm, 6*cm, 2*cm, 7.5*cm])
        signature_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, -1), THEME_LIGHT),
            ('BOX', (0, 0), (-1, -1), 1, THEME_PRIMARY),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 6),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
            ('LEFTPADDING', (0, 0), (-1, -1), 4),
        ]))
        elements.append(signature_table)
        
        # Construire le document
        doc.build(elements, onFirstPage=self._header_footer, onLaterPages=self._header_footer)
        
        self.buffer.seek(0)
        return self.buffer


@login_required
def generate_patient_report(request, patient_id):
    """Vue pour générer le rapport PDF du dossier patient"""
    patient = get_object_or_404(Patient, id=patient_id)
    
    # Générer le rapport
    generator = PatientReportGenerator(patient, request.user)
    pdf_buffer = generator.generate()
    
    # Créer la réponse HTTP
    response = HttpResponse(content_type='application/pdf')
    filename = f"Dossier_Patient_{patient.nom.replace(' ', '_')}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
    response['Content-Disposition'] = f'inline; filename="{filename}"'
    response.write(pdf_buffer.getvalue())
    
    return response
