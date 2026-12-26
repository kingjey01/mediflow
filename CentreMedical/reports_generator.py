"""
Module de génération de rapports PDF généraux
- Liste des produits
- Catalogue des examens (séparé)
- Examens effectués (séparé)
- Liste des malades (avec filtre par décision)
- Liste des patients (séparé)
- Liste des consultations (séparé)
Avec options: Rapport général ou par période
"""

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, portrait, landscape
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import cm, mm
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, 
    PageBreak, HRFlowable, KeepTogether
)
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT

from django.http import HttpResponse
from django.shortcuts import render, get_object_or_404

# Le logo de la société, en tête de chaque page : une seule définition pour les
# quatre modules qui impriment (voir report_logo.py).
from .report_logo import logo_de, dessiner_logo, dessiner_pied_de_page
from django.utils import timezone
from django.contrib.auth.decorators import login_required
from django.db.models import Q, Count, Sum

from .models import (
    Patient, Consultation, Diagnostique, Transfert, 
    ExamEffectuez, ResultatPatient, Examens, Medecin, Caisse, Reference,
    CategorieMalade,
)
from gestionstock.models import Farticle, etatbesoin, Fmvts, Ffamilles, Fclasse, Femballage
from parametrage.models import (Sirccussal, Flocation, filtrer_par_societe,
                                succursales_accessibles)

from io import BytesIO
from datetime import datetime, timedelta

# LA PALETTE ET L'EN-TÊTE VIENNENT DE `rapport_theme` — une seule définition
# pour les neuf documents du projet. Les recopier ici les ferait diverger.
from .rapport_theme import (THEME_ACCENT, THEME_DANGER, THEME_GRAY,  # noqa: E402
                            THEME_LIGHT, THEME_PRIMARY, THEME_SECONDARY,
                            THEME_SUCCESS, THEME_WARNING, dessiner_entete,
                            marge_haute, styles_de_base)

THEME_INFO = colors.HexColor('#17A2B8')


class BaseReportGenerator:
    """Classe de base pour tous les générateurs de rapports"""
    
    def __init__(self, user, date_debut=None, date_fin=None, title="Rapport"):
        self.user = user
        self.date_debut = date_debut
        self.date_fin = date_fin
        self.title = title
        self.buffer = BytesIO()
        self.styles = getSampleStyleSheet()
        self._setup_custom_styles()
        self.width, self.height = portrait(A4)
        
        # Récupérer les informations de l'hôpital
        self.hospital_name = "Centre Médical"
        self.hospital_address = ""
        # LOGO DE LA SOCIÉTÉ (tâche 61) : il vient de la société de la
        # succursale dont on imprime déjà le nom, donc les deux ne peuvent pas
        # désigner deux établissements différents. Il peut être absent — les
        # sociétés enregistrées n'en ont pas encore — et le rapport s'imprime
        # alors exactement comme avant.
        self.hospital_logo = None
        # LA SUCCURSALE ELLE-MÊME, gardée pour le PIED DE PAGE (tâche 62, §2) :
        # le pied a besoin des deux objets — la succursale ET sa société — pour
        # écrire ses deux lignes. `hospital_name`/`hospital_address` restent, eux,
        # lus par les métadonnées du PDF.
        self.succursale = getattr(user, 'surcu', None) if user else None
        if user and hasattr(user, 'surcu') and user.surcu:
            self.hospital_name = user.surcu.designation or "Centre Médical"
            self.hospital_address = user.surcu.adresse or ""
            self.hospital_logo = logo_de(user.surcu)
    
    def _setup_custom_styles(self):
        """Configure les styles personnalisés"""
        
        # Style titre de section - TEXTE BLANC sur fond bleu
        self.styles.add(ParagraphStyle(
            name='SectionTitle',
            parent=self.styles['Heading2'],
            fontSize=12,
            textColor=colors.white,
            alignment=TA_CENTER,
            spaceBefore=12,
            spaceAfter=8,
            fontName='Helvetica-Bold'
        ))
        
        # Style pour les en-têtes de tableau - TEXTE BLANC
        self.styles.add(ParagraphStyle(
            name='TableHeader',
            parent=self.styles['Normal'],
            fontSize=9,
            textColor=colors.white,
            alignment=TA_CENTER,
            fontName='Helvetica-Bold'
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
        
        # Style nombre/statistique
        self.styles.add(ParagraphStyle(
            name='StatNumber',
            parent=self.styles['Normal'],
            fontSize=14,
            textColor=THEME_PRIMARY,
            alignment=TA_CENTER,
            fontName='Helvetica-Bold'
        ))
        
        # Style sous-titre
        self.styles.add(ParagraphStyle(
            name='SubTitle',
            parent=self.styles['Normal'],
            fontSize=10,
            textColor=THEME_GRAY,
            alignment=TA_CENTER,
            spaceBefore=4,
            spaceAfter=8,
            fontName='Helvetica-Oblique'
        ))
        
        # Style pied de page
        self.styles.add(ParagraphStyle(
            name='Footer',
            parent=self.styles['Normal'],
            fontSize=8,
            textColor=THEME_GRAY,
            alignment=TA_CENTER,
            spaceBefore=10,
            fontName='Helvetica-Oblique'
        ))
        
    def _create_header(self, canvas, doc):
        """L'en-tête, défini une seule fois pour tous les documents du projet."""
        # Le TITRE n'est pas passé : le corps du document imprime déjà
        # `self.title` en pleine largeur, juste sous le bandeau.
        dessiner_entete(canvas, self.width, self.height, logo=self.hospital_logo)

    def _create_footer(self, canvas, doc):
        """Crée le pied de page"""
        canvas.saveState()

        canvas.setStrokeColor(THEME_LIGHT)
        canvas.setLineWidth(1)
        canvas.line(1.5*cm, 1.5*cm, self.width - 1.5*cm, 1.5*cm)

        # L'IDENTITÉ DE L'ÉTABLISSEMENT, AU-DESSUS DE LA LIGNE (tâche 62, §2) :
        # succursale puis société, centrées, sur CHAQUE page — la même définition
        # que les sept autres documents.
        dessiner_pied_de_page(canvas, self.succursale, self.width, bas=1.75*cm,
                              page=doc.page, mention=self.title)

        canvas.setFillColor(THEME_GRAY)
        canvas.setFont('Helvetica', 7)
        canvas.drawString(1.5*cm, 1*cm, "Document confidentiel - Usage interne uniquement")
        canvas.drawRightString(self.width - 1.5*cm, 1*cm, f"Généré par: {self.user.nom_affiche}")

        canvas.restoreState()
        
    def _header_footer(self, canvas, doc):
        self._create_header(canvas, doc)
        self._create_footer(canvas, doc)
        
    def _create_section_header(self, title, color=None):
        """Crée un en-tête de section avec texte blanc"""
        bg_color = color or THEME_PRIMARY
        data = [[Paragraph(title, self.styles['SectionTitle'])]]
        table = Table(data, colWidths=[18*cm])
        table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, -1), bg_color),
            ('TEXTCOLOR', (0, 0), (-1, -1), colors.white),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 8),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
        ]))
        return table
    
    def _titre_document(self):
        """LE TITRE DU DOCUMENT, DANS LE CORPS DU RAPPORT (tâche 69).

        L'en-tête ne le porte plus. Il y était écrit en 9 points, SOUS le logo,
        au même endroit que lui : le logo, agrandi, est venu le recouvrir — et
        les documents qui impriment déjà leur titre ici le montraient donc DEUX
        fois. Un seul titre, en pleine largeur, à sa place.
        """
        return Paragraph(self.title, styles_de_base()['TitreDocument'])

    def _create_period_info(self):
        """Crée une ligne d'information sur la période"""
        if self.date_debut and self.date_fin:
            period_text = f"Période: du {self.date_debut.strftime('%d/%m/%Y')} au {self.date_fin.strftime('%d/%m/%Y')}"
        else:
            period_text = "Rapport Général (toutes les données)"
        extras = []
        cat_id = getattr(self, 'categorie_id', None)
        if cat_id:
            if cat_id == 'none':
                extras.append('Catégorie : non renseignée')
            else:
                cat = CategorieMalade.objects.filter(id=cat_id).first()
                if cat:
                    extras.append('Catégorie : %s' % (cat.designation or '—'))
        med_id = getattr(self, 'medecin_id', None)
        if med_id:
            med = Medecin.objects.filter(id=med_id).first()
            if med:
                extras.append('Médecin : Dr %s' % (med.Nom or '—'))
        pat_id = getattr(self, 'patient_id', None)
        if pat_id:
            pat = Patient.objects.filter(id=pat_id).first()
            if pat:
                extras.append('Patient : %s' % (pat.nom or '—'))
        if extras:
            period_text += ' | ' + ' | '.join(extras)
        
        data = [[Paragraph(f"<b>{period_text}</b>", self.styles['NormalText'])]]
        table = Table(data, colWidths=[18*cm])
        table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, -1), THEME_LIGHT),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('TOPPADDING', (0, 0), (-1, -1), 6),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
            ('BOX', (0, 0), (-1, -1), 1, THEME_PRIMARY),
        ]))
        return table


class ProductReportGenerator(BaseReportGenerator):
    """Générateur de rapport pour la liste des produits"""
    
    def __init__(self, user, date_debut=None, date_fin=None):
        super().__init__(user, date_debut, date_fin, "Rapport Liste des Produits")
        
    def generate(self):
        doc = SimpleDocTemplate(
            self.buffer,
            pagesize=portrait(A4),
            rightMargin=1*cm,
            leftMargin=1*cm,
            topMargin=marge_haute(),
            bottomMargin=3.4*cm,
            title=self.title,
            author=self.hospital_name
        )
        
        elements = []
        
        # Période
        elements.append(self._titre_document())
        elements.append(self._create_period_info())
        elements.append(Spacer(1, 15))
        
        # Récupérer les produits
        products = Farticle.objects.all().order_by('designation')
        
        if self.user.surcu:
            products = products.filter(sirccussal=self.user.surcu)
        
        # Statistiques
        elements.append(self._create_section_header("STATISTIQUES PRODUITS", THEME_INFO))
        elements.append(Spacer(1, 8))
        
        total_products = products.count()
        
        stats_data = [
            [Paragraph("<b>Total Produits</b>", self.styles['Label']),
             Paragraph(str(total_products), self.styles['StatNumber']),
             Paragraph("<b>Date du rapport</b>", self.styles['Label']),
             Paragraph(datetime.now().strftime('%d/%m/%Y'), self.styles['DateStyle'])],
        ]
        
        stats_table = Table(stats_data, colWidths=[4*cm, 5*cm, 4*cm, 5*cm])
        stats_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (0, -1), THEME_LIGHT),
            ('BACKGROUND', (2, 0), (2, -1), THEME_LIGHT),
            ('BOX', (0, 0), (-1, -1), 1, THEME_INFO),
            ('INNERGRID', (0, 0), (-1, -1), 0.5, THEME_LIGHT),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 8),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
        ]))
        elements.append(stats_table)
        elements.append(Spacer(1, 15))
        
        # Liste des produits
        elements.append(self._create_section_header("LISTE DES PRODUITS"))
        elements.append(Spacer(1, 8))
        
        if products.exists():
            # En-tête du tableau avec texte blanc
            header = [
                Paragraph("<b>N°</b>", self.styles['TableHeader']),
                Paragraph("<b>Désignation</b>", self.styles['TableHeader']),
                Paragraph("<b>Code</b>", self.styles['TableHeader']),
                Paragraph("<b>Prix Unitaire</b>", self.styles['TableHeader']),
                Paragraph("<b>Stock</b>", self.styles['TableHeader']),
            ]
            data = [header]
            
            for idx, product in enumerate(products[:100], 1):
                row = [
                    Paragraph(str(idx), self.styles['SmallText']),
                    Paragraph(str(product.designation or "N/A"), self.styles['NormalText']),
                    Paragraph(str(product.code or "N/A"), self.styles['SmallText']),
                    Paragraph(f"{product.prixvente or 0:.2f}", self.styles['Value']),
                    Paragraph(str(product.qtestock or 0), self.styles['Value']),
                ]
                data.append(row)
            
            table = Table(data, colWidths=[1*cm, 8*cm, 3*cm, 3*cm, 3*cm])
            table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), THEME_PRIMARY),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                ('BOX', (0, 0), (-1, -1), 0.5, THEME_PRIMARY),
                ('INNERGRID', (0, 0), (-1, -1), 0.5, THEME_LIGHT),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('TOPPADDING', (0, 0), (-1, -1), 4),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
                ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, THEME_LIGHT]),
            ]))
            elements.append(table)
        else:
            elements.append(Paragraph("Aucun produit trouvé.", self.styles['NormalText']))
        
        # Signature
        elements.append(Spacer(1, 20))
        elements.append(HRFlowable(width="100%", thickness=2, color=THEME_PRIMARY))
        
        doc.build(elements, onFirstPage=self._header_footer, onLaterPages=self._header_footer)
        self.buffer.seek(0)
        return self.buffer


class CatalogueExamensReportGenerator(BaseReportGenerator):
    """Générateur de rapport pour le CATALOGUE des examens (types d'examens disponibles)"""
    
    def __init__(self, user, date_debut=None, date_fin=None):
        super().__init__(user, date_debut, date_fin, "Catalogue des Examens")
        
    def generate(self):
        doc = SimpleDocTemplate(
            self.buffer,
            pagesize=portrait(A4),
            rightMargin=1*cm,
            leftMargin=1*cm,
            topMargin=marge_haute(),
            bottomMargin=3.4*cm,
            title=self.title,
            author=self.hospital_name
        )
        
        elements = []
        
        elements.append(self._titre_document())
        elements.append(self._create_period_info())
        elements.append(Spacer(1, 15))
        
        # Récupérer les examens — périmètre SOCIÉTÉ, la même règle que les
        # écrans de consultation. Le rapport listait auparavant le catalogue de
        # la seule succursale de l'utilisateur, et TOUT le catalogue (toutes
        # sociétés confondues) quand il n'en avait aucune.
        examens = (filtrer_par_societe(Examens.objects, self.user)
                   .select_related('type').order_by('examen'))

        # Statistiques
        elements.append(self._create_section_header("STATISTIQUES CATALOGUE", THEME_SUCCESS))
        elements.append(Spacer(1, 8))
        
        # Compter par type
        types_count = examens.values('type__designation').annotate(count=Count('id'))
        
        stats_data = [
            [Paragraph("<b>Total Types d'examens</b>", self.styles['Label']),
             Paragraph(str(examens.count()), self.styles['StatNumber']),
             Paragraph("<b>Catégories</b>", self.styles['Label']),
             Paragraph(str(types_count.count()), self.styles['StatNumber'])],
        ]
        
        stats_table = Table(stats_data, colWidths=[4*cm, 5*cm, 4*cm, 5*cm])
        stats_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (0, -1), THEME_LIGHT),
            ('BACKGROUND', (2, 0), (2, -1), THEME_LIGHT),
            ('BOX', (0, 0), (-1, -1), 1, THEME_SUCCESS),
            ('INNERGRID', (0, 0), (-1, -1), 0.5, THEME_LIGHT),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 8),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
        ]))
        elements.append(stats_table)
        elements.append(Spacer(1, 15))
        
        # Liste des types d'examens
        elements.append(self._create_section_header("CATALOGUE DES EXAMENS DISPONIBLES"))
        elements.append(Spacer(1, 8))
        
        if examens.exists():
            header = [
                Paragraph("<b>N°</b>", self.styles['TableHeader']),
                Paragraph("<b>Examen</b>", self.styles['TableHeader']),
                Paragraph("<b>Code</b>", self.styles['TableHeader']),
                Paragraph("<b>Type</b>", self.styles['TableHeader']),
                Paragraph("<b>Prix</b>", self.styles['TableHeader']),
                Paragraph("<b>Statut</b>", self.styles['TableHeader']),
            ]
            data = [header]
            
            for idx, exam in enumerate(examens[:100], 1):
                statut_text = exam.statut or "Actif"
                row = [
                    Paragraph(str(idx), self.styles['SmallText']),
                    Paragraph(str(exam.examen or "N/A"), self.styles['NormalText']),
                    Paragraph(str(exam.code or "N/A"), self.styles['SmallText']),
                    Paragraph(str(exam.type.designation if exam.type else "N/A"), self.styles['SmallText']),
                    Paragraph(f"{exam.prix or 0:.2f}", self.styles['Value']),
                    Paragraph(statut_text, self.styles['SmallText']),
                ]
                data.append(row)
            
            table = Table(data, colWidths=[1*cm, 6*cm, 2.5*cm, 3*cm, 2.5*cm, 3*cm])
            table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), THEME_SUCCESS),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                ('BOX', (0, 0), (-1, -1), 0.5, THEME_SUCCESS),
                ('INNERGRID', (0, 0), (-1, -1), 0.5, THEME_LIGHT),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('TOPPADDING', (0, 0), (-1, -1), 4),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
                ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, THEME_LIGHT]),
            ]))
            elements.append(table)
        else:
            elements.append(Paragraph("Aucun examen trouvé dans le catalogue.", self.styles['NormalText']))
        
        elements.append(Spacer(1, 20))
        elements.append(HRFlowable(width="100%", thickness=2, color=THEME_SUCCESS))
        
        doc.build(elements, onFirstPage=self._header_footer, onLaterPages=self._header_footer)
        self.buffer.seek(0)
        return self.buffer


class ExamensEffectuesReportGenerator(BaseReportGenerator):
    """Générateur de rapport pour les EXAMENS EFFECTUÉS"""
    
    def __init__(self, user, date_debut=None, date_fin=None,
                 categorie_id=None, patient_id=None):
        super().__init__(user, date_debut, date_fin, "Rapport des Examens Effectués")
        self.categorie_id = categorie_id
        self.patient_id = patient_id
        
    def generate(self):
        doc = SimpleDocTemplate(
            self.buffer,
            pagesize=portrait(A4),
            rightMargin=1*cm,
            leftMargin=1*cm,
            topMargin=marge_haute(),
            bottomMargin=3.4*cm,
            title=self.title,
            author=self.hospital_name
        )
        
        elements = []
        
        elements.append(self._titre_document())
        elements.append(self._create_period_info())
        elements.append(Spacer(1, 15))
        
        # Examens effectués
        exams_effectues = ExamEffectuez.objects.all()
        if self.user.surcu:
            exams_effectues = exams_effectues.filter(sirccussal=self.user.surcu)
        
        if self.date_debut and self.date_fin:
            exams_effectues = exams_effectues.filter(
                created_at__date__gte=self.date_debut,
                created_at__date__lte=self.date_fin
            )
        if self.categorie_id:
            if self.categorie_id == 'none':
                exams_effectues = exams_effectues.filter(
                    patient__categorie_malade__isnull=True)
            else:
                exams_effectues = exams_effectues.filter(
                    patient__categorie_malade_id=self.categorie_id)
        if self.patient_id:
            exams_effectues = exams_effectues.filter(patient_id=self.patient_id)
        
        # Statistiques
        elements.append(self._create_section_header("STATISTIQUES EXAMENS EFFECTUÉS", THEME_SECONDARY))
        elements.append(Spacer(1, 8))
        
        # Compter avec résultats vs en attente
        with_results = 0
        pending = 0
        for exam in exams_effectues:
            if ResultatPatient.objects.filter(examEffect=exam).exists():
                with_results += 1
            else:
                pending += 1
        
        stats_data = [
            [Paragraph("<b>Total Examens</b>", self.styles['Label']),
             Paragraph(str(exams_effectues.count()), self.styles['StatNumber']),
             Paragraph("<b>Avec Résultat</b>", self.styles['Label']),
             Paragraph(str(with_results), self.styles['StatNumber']),
             Paragraph("<b>En Attente</b>", self.styles['Label']),
             Paragraph(str(pending), self.styles['StatNumber'])],
        ]
        
        stats_table = Table(stats_data, colWidths=[2.5*cm, 3.5*cm, 2.5*cm, 3.5*cm, 2.5*cm, 3.5*cm])
        stats_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (0, -1), THEME_LIGHT),
            ('BACKGROUND', (2, 0), (2, -1), THEME_LIGHT),
            ('BACKGROUND', (4, 0), (4, -1), THEME_LIGHT),
            ('BOX', (0, 0), (-1, -1), 1, THEME_SECONDARY),
            ('INNERGRID', (0, 0), (-1, -1), 0.5, THEME_LIGHT),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 8),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
        ]))
        elements.append(stats_table)
        elements.append(Spacer(1, 15))
        
        # Liste des examens effectués
        elements.append(self._create_section_header("LISTE DES EXAMENS EFFECTUÉS"))
        elements.append(Spacer(1, 8))
        
        if exams_effectues.exists():
            header = [
                Paragraph("<b>Date</b>", self.styles['TableHeader']),
                Paragraph("<b>Patient</b>", self.styles['TableHeader']),
                Paragraph("<b>Examen</b>", self.styles['TableHeader']),
                Paragraph("<b>Résultat</b>", self.styles['TableHeader']),
                Paragraph("<b>Interprétation</b>", self.styles['TableHeader']),
            ]
            data = [header]
            
            for exam_eff in exams_effectues.select_related('patient', 'examen').order_by('-created_at')[:80]:
                resultat = ResultatPatient.objects.filter(examEffect=exam_eff).first()
                row = [
                    Paragraph(exam_eff.created_at.strftime('%d/%m/%Y') if exam_eff.created_at else "N/A", self.styles['DateStyle']),
                    Paragraph(str(exam_eff.patient.nom if exam_eff.patient else "N/A"), self.styles['NormalText']),
                    Paragraph(str(exam_eff.examen.examen if exam_eff.examen else "N/A"), self.styles['NormalText']),
                    Paragraph(str(resultat.resultat if resultat else "En attente")[:30], self.styles['SmallText']),
                    Paragraph(str(resultat.interpretation if resultat and resultat.interpretation else "-")[:30], self.styles['SmallText']),
                ]
                data.append(row)
            
            table = Table(data, colWidths=[2.5*cm, 4*cm, 4*cm, 4*cm, 3.5*cm])
            table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), THEME_SECONDARY),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                ('BOX', (0, 0), (-1, -1), 0.5, THEME_SECONDARY),
                ('INNERGRID', (0, 0), (-1, -1), 0.5, THEME_LIGHT),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('TOPPADDING', (0, 0), (-1, -1), 4),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
                ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, THEME_LIGHT]),
            ]))
            elements.append(table)
        else:
            elements.append(Paragraph("Aucun examen effectué trouvé pour cette période.", self.styles['NormalText']))
        
        elements.append(Spacer(1, 20))
        elements.append(HRFlowable(width="100%", thickness=2, color=THEME_SECONDARY))
        
        doc.build(elements, onFirstPage=self._header_footer, onLaterPages=self._header_footer)
        self.buffer.seek(0)
        return self.buffer


class MaladeReportGenerator(BaseReportGenerator):
    """Générateur de rapport pour la liste des malades avec filtre par décision"""
    
    def __init__(self, user, date_debut=None, date_fin=None, decision_filter=None,
                 categorie_id=None, patient_id=None):
        title = "Rapport Liste des Malades"
        if decision_filter:
            decision_labels = {
                'INTERNER': 'Internés',
                'LIBERER': 'Libérés',
                'TRANSFERER': 'Transférés',
                'AMBULANT': 'Ambulants'
            }
            title = f"Rapport des Malades - {decision_labels.get(decision_filter, decision_filter)}"
        super().__init__(user, date_debut, date_fin, title)
        self.decision_filter = decision_filter
        self.categorie_id = categorie_id
        self.patient_id = patient_id
        
    def generate(self):
        doc = SimpleDocTemplate(
            self.buffer,
            pagesize=portrait(A4),
            rightMargin=1*cm,
            leftMargin=1*cm,
            topMargin=marge_haute(),
            bottomMargin=3.4*cm,
            title=self.title,
            author=self.hospital_name
        )
        
        elements = []
        
        elements.append(self._titre_document())
        elements.append(self._create_period_info())
        elements.append(Spacer(1, 15))
        
        # Tous les diagnostics
        all_diagnostics = Diagnostique.objects.all()
        if self.user.surcu:
            all_diagnostics = all_diagnostics.filter(sirccussal=self.user.surcu)
        
        if self.date_debut and self.date_fin:
            all_diagnostics = all_diagnostics.filter(
                created_at__date__gte=self.date_debut,
                created_at__date__lte=self.date_fin
            )
        if self.categorie_id:
            if self.categorie_id == 'none':
                all_diagnostics = all_diagnostics.filter(
                    patient__categorie_malade__isnull=True)
            else:
                all_diagnostics = all_diagnostics.filter(
                    patient__categorie_malade_id=self.categorie_id)
        if self.patient_id:
            all_diagnostics = all_diagnostics.filter(patient_id=self.patient_id)
        
        # Statistiques complètes
        elements.append(self._create_section_header("STATISTIQUES MALADES", THEME_DANGER))
        elements.append(Spacer(1, 8))
        
        nb_internes = all_diagnostics.filter(decision__code='INTERNER').count()
        nb_liberes = all_diagnostics.filter(decision__code='LIBERER').count()
        nb_transferes = all_diagnostics.filter(decision__code='TRANSFERER').count()
        nb_ambulants = all_diagnostics.filter(decision__code__in=['NON_INTERNER', 'AMBULANT', 'Ambulant']).count()
        nb_total = all_diagnostics.count()
        
        stats_data = [
            [Paragraph("<b>Total</b>", self.styles['Label']),
             Paragraph(str(nb_total), self.styles['StatNumber']),
             Paragraph("<b>Internés</b>", self.styles['Label']),
             Paragraph(str(nb_internes), self.styles['StatNumber']),
             Paragraph("<b>Libérés</b>", self.styles['Label']),
             Paragraph(str(nb_liberes), self.styles['StatNumber'])],
            [Paragraph("<b>Transférés</b>", self.styles['Label']),
             Paragraph(str(nb_transferes), self.styles['StatNumber']),
             Paragraph("<b>Ambulants</b>", self.styles['Label']),
             Paragraph(str(nb_ambulants), self.styles['StatNumber']),
             Paragraph("", self.styles['Label']),
             Paragraph("", self.styles['Value'])],
        ]
        
        stats_table = Table(stats_data, colWidths=[2.5*cm, 3.5*cm, 2.5*cm, 3.5*cm, 2.5*cm, 3.5*cm])
        stats_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (0, -1), THEME_LIGHT),
            ('BACKGROUND', (2, 0), (2, -1), THEME_LIGHT),
            ('BACKGROUND', (4, 0), (4, -1), THEME_LIGHT),
            ('BOX', (0, 0), (-1, -1), 1, THEME_DANGER),
            ('INNERGRID', (0, 0), (-1, -1), 0.5, THEME_LIGHT),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 8),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
        ]))
        elements.append(stats_table)
        elements.append(Spacer(1, 15))
        
        # Filtrer par décision si spécifié
        if self.decision_filter:
            if self.decision_filter == 'AMBULANT':
                # Ambulatoires = NON_INTERNER (code actuel) ou anciennes valeurs 'Ambulant'/'AMBULANT'
                filtered_diagnostics = all_diagnostics.filter(
                    decision__code__in=['NON_INTERNER', 'AMBULANT', 'Ambulant'])
            else:
                filtered_diagnostics = all_diagnostics.filter(decision__code=self.decision_filter)
            decision_labels = {
                'INTERNER': ('MALADES INTERNÉS', THEME_DANGER),
                'LIBERER': ('PATIENTS LIBÉRÉS', THEME_SUCCESS),
                'TRANSFERER': ('PATIENTS TRANSFÉRÉS', THEME_WARNING),
                'AMBULANT': ('PATIENTS AMBULANTS', THEME_INFO)
            }
            label, color = decision_labels.get(self.decision_filter, ('MALADES', THEME_PRIMARY))
            
            elements.append(self._create_section_header(f"LISTE DES {label}", color))
            elements.append(Spacer(1, 8))
            
            if filtered_diagnostics.exists():
                elements.extend(self._build_diagnostics_table(filtered_diagnostics, color))
            else:
                elements.append(Paragraph(f"Aucun malade trouvé pour cette décision.", self.styles['NormalText']))
        else:
            # Rapport complet avec toutes les décisions
            elements.append(self._create_section_header("LISTE COMPLÈTE DES MALADES"))
            elements.append(Spacer(1, 8))
            
            if all_diagnostics.exists():
                elements.extend(self._build_diagnostics_table(all_diagnostics, THEME_PRIMARY, show_decision=True))
            else:
                elements.append(Paragraph("Aucun malade trouvé pour cette période.", self.styles['NormalText']))
        
        elements.append(Spacer(1, 20))
        elements.append(HRFlowable(width="100%", thickness=2, color=THEME_PRIMARY))
        
        doc.build(elements, onFirstPage=self._header_footer, onLaterPages=self._header_footer)
        self.buffer.seek(0)
        return self.buffer
    
    def _build_diagnostics_table(self, diagnostics, color, show_decision=False):
        """Construit le tableau des diagnostics"""
        elements = []
        
        if show_decision:
            header = [
                Paragraph("<b>Date</b>", self.styles['TableHeader']),
                Paragraph("<b>Patient</b>", self.styles['TableHeader']),
                Paragraph("<b>Diagnostic</b>", self.styles['TableHeader']),
                Paragraph("<b>Décision</b>", self.styles['TableHeader']),
                Paragraph("<b>Médecin</b>", self.styles['TableHeader']),
            ]
            col_widths = [2.5*cm, 4*cm, 5*cm, 2.5*cm, 4*cm]
        else:
            header = [
                Paragraph("<b>Date</b>", self.styles['TableHeader']),
                Paragraph("<b>Patient</b>", self.styles['TableHeader']),
                Paragraph("<b>Diagnostic</b>", self.styles['TableHeader']),
                Paragraph("<b>Médecin</b>", self.styles['TableHeader']),
            ]
            col_widths = [3*cm, 5*cm, 6*cm, 4*cm]
        
        data = [header]
        
        for diag in diagnostics.select_related('patient', 'consultation__medecin').order_by('-created_at')[:80]:
            medecin_nom = "N/A"
            if diag.consultation and diag.consultation.medecin:
                medecin_nom = f"Dr. {diag.consultation.medecin.Nom}"
            
            if show_decision:
                row = [
                    Paragraph(diag.created_at.strftime('%d/%m/%Y') if diag.created_at else "N/A", self.styles['DateStyle']),
                    Paragraph(str(diag.patient.nom if diag.patient else "N/A"), self.styles['NormalText']),
                    Paragraph(str(diag.diagnostique or "N/A")[:40], self.styles['SmallText']),
                    Paragraph(str(diag.decision_code or "N/A"), self.styles['SmallText']),
                    Paragraph(medecin_nom, self.styles['NormalText']),
                ]
            else:
                row = [
                    Paragraph(diag.created_at.strftime('%d/%m/%Y') if diag.created_at else "N/A", self.styles['DateStyle']),
                    Paragraph(str(diag.patient.nom if diag.patient else "N/A"), self.styles['NormalText']),
                    Paragraph(str(diag.diagnostique or "N/A")[:50], self.styles['SmallText']),
                    Paragraph(medecin_nom, self.styles['NormalText']),
                ]
            data.append(row)
        
        table = Table(data, colWidths=col_widths)
        table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), color),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('BOX', (0, 0), (-1, -1), 0.5, color),
            ('INNERGRID', (0, 0), (-1, -1), 0.5, THEME_LIGHT),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, THEME_LIGHT]),
        ]))
        elements.append(table)
        
        return elements


class PatientListReportGenerator(BaseReportGenerator):
    """Générateur de rapport pour la liste des patients"""
    
    def __init__(self, user, date_debut=None, date_fin=None,
                 categorie_id=None, patient_id=None):
        super().__init__(user, date_debut, date_fin, "Rapport Liste des Patients")
        self.categorie_id = categorie_id
        self.patient_id = patient_id
        
    def generate(self):
        doc = SimpleDocTemplate(
            self.buffer,
            pagesize=portrait(A4),
            rightMargin=1*cm,
            leftMargin=1*cm,
            topMargin=marge_haute(),
            bottomMargin=3.4*cm,
            title=self.title,
            author=self.hospital_name
        )
        
        elements = []
        
        elements.append(self._titre_document())
        elements.append(self._create_period_info())
        elements.append(Spacer(1, 15))
        
        # Récupérer les patients
        patients = Patient.objects.all()
        
        if self.user.surcu:
            patients = patients.filter(sirccussal=self.user.surcu)
        
        if self.date_debut and self.date_fin:
            patients = patients.filter(
                created_at__date__gte=self.date_debut,
                created_at__date__lte=self.date_fin
            )
        if self.categorie_id:
            if self.categorie_id == 'none':
                patients = patients.filter(categorie_malade__isnull=True)
            else:
                patients = patients.filter(categorie_malade_id=self.categorie_id)
        if self.patient_id:
            patients = patients.filter(id=self.patient_id)
        
        # Statistiques
        elements.append(self._create_section_header("STATISTIQUES PATIENTS", THEME_INFO))
        elements.append(Spacer(1, 8))
        
        total_patients = patients.count()
        nb_hommes = patients.filter(sexe='M').count()
        nb_femmes = patients.filter(sexe='F').count()
        nb_agents = patients.filter(statut='1').count()
        nb_externes = patients.filter(statut='0').count()
        
        stats_data = [
            [Paragraph("<b>Total Patients</b>", self.styles['Label']),
             Paragraph(str(total_patients), self.styles['StatNumber']),
             Paragraph("<b>Hommes</b>", self.styles['Label']),
             Paragraph(str(nb_hommes), self.styles['StatNumber']),
             Paragraph("<b>Femmes</b>", self.styles['Label']),
             Paragraph(str(nb_femmes), self.styles['StatNumber'])],
            [Paragraph("<b>Agents</b>", self.styles['Label']),
             Paragraph(str(nb_agents), self.styles['StatNumber']),
             Paragraph("<b>Externes</b>", self.styles['Label']),
             Paragraph(str(nb_externes), self.styles['StatNumber']),
             Paragraph("", self.styles['Label']),
             Paragraph("", self.styles['Value'])],
        ]
        
        stats_table = Table(stats_data, colWidths=[2.5*cm, 3.5*cm, 2.5*cm, 3.5*cm, 2.5*cm, 3.5*cm])
        stats_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (0, -1), THEME_LIGHT),
            ('BACKGROUND', (2, 0), (2, -1), THEME_LIGHT),
            ('BACKGROUND', (4, 0), (4, -1), THEME_LIGHT),
            ('BOX', (0, 0), (-1, -1), 1, THEME_INFO),
            ('INNERGRID', (0, 0), (-1, -1), 0.5, THEME_LIGHT),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 8),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
        ]))
        elements.append(stats_table)
        elements.append(Spacer(1, 15))
        
        # Liste des patients
        elements.append(self._create_section_header("LISTE DES PATIENTS"))
        elements.append(Spacer(1, 8))
        
        if patients.exists():
            header = [
                Paragraph("<b>N°</b>", self.styles['TableHeader']),
                Paragraph("<b>Nom</b>", self.styles['TableHeader']),
                Paragraph("<b>Sexe</b>", self.styles['TableHeader']),
                Paragraph("<b>Téléphone</b>", self.styles['TableHeader']),
                Paragraph("<b>Adresse</b>", self.styles['TableHeader']),
                Paragraph("<b>Statut</b>", self.styles['TableHeader']),
                Paragraph("<b>Inscription</b>", self.styles['TableHeader']),
            ]
            data = [header]
            
            for idx, patient in enumerate(patients.order_by('-created_at')[:80], 1):
                sexe_display = "M" if patient.sexe == 'M' else "F" if patient.sexe == 'F' else "-"
                statut_display = "Agent" if patient.statut == '1' else "Externe"
                
                row = [
                    Paragraph(str(idx), self.styles['SmallText']),
                    Paragraph(str(patient.nom or "N/A"), self.styles['NormalText']),
                    Paragraph(sexe_display, self.styles['SmallText']),
                    Paragraph(str(patient.telephone or "N/A"), self.styles['SmallText']),
                    Paragraph(str(patient.adresse_complete or "N/A")[:20], self.styles['SmallText']),
                    Paragraph(statut_display, self.styles['SmallText']),
                    Paragraph(patient.created_at.strftime('%d/%m/%Y') if patient.created_at else "N/A", self.styles['DateStyle']),
                ]
                data.append(row)
            
            table = Table(data, colWidths=[1*cm, 5*cm, 1.5*cm, 3*cm, 3*cm, 2*cm, 2.5*cm])
            table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), THEME_PRIMARY),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                ('BOX', (0, 0), (-1, -1), 0.5, THEME_PRIMARY),
                ('INNERGRID', (0, 0), (-1, -1), 0.5, THEME_LIGHT),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('TOPPADDING', (0, 0), (-1, -1), 4),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
                ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, THEME_LIGHT]),
            ]))
            elements.append(table)
        else:
            elements.append(Paragraph("Aucun patient trouvé pour cette période.", self.styles['NormalText']))
        
        elements.append(Spacer(1, 20))
        elements.append(HRFlowable(width="100%", thickness=2, color=THEME_PRIMARY))
        
        doc.build(elements, onFirstPage=self._header_footer, onLaterPages=self._header_footer)
        self.buffer.seek(0)
        return self.buffer


class ConsultationReportGenerator(BaseReportGenerator):
    """Générateur de rapport pour la liste des consultations (séparé)"""
    
    def __init__(self, user, date_debut=None, date_fin=None,
                 categorie_id=None, medecin_id=None, patient_id=None):
        super().__init__(user, date_debut, date_fin, "Rapport Liste des Consultations")
        self.categorie_id = categorie_id
        self.medecin_id = medecin_id
        self.patient_id = patient_id
        
    def generate(self):
        doc = SimpleDocTemplate(
            self.buffer,
            pagesize=portrait(A4),
            rightMargin=1*cm,
            leftMargin=1*cm,
            topMargin=marge_haute(),
            bottomMargin=3.4*cm,
            title=self.title,
            author=self.hospital_name
        )
        
        elements = []
        
        elements.append(self._titre_document())
        elements.append(self._create_period_info())
        elements.append(Spacer(1, 15))
        
        # Récupérer les consultations
        consultations = Consultation.objects.all()
        if self.user.surcu:
            consultations = consultations.filter(sirccussal=self.user.surcu)
        
        if self.date_debut and self.date_fin:
            consultations = consultations.filter(
                created_at__date__gte=self.date_debut,
                created_at__date__lte=self.date_fin
            )
        if self.categorie_id:
            if self.categorie_id == 'none':
                consultations = consultations.filter(
                    patient__categorie_malade__isnull=True)
            else:
                consultations = consultations.filter(
                    patient__categorie_malade_id=self.categorie_id)
        if self.medecin_id:
            consultations = consultations.filter(medecin_id=self.medecin_id)
        if self.patient_id:
            consultations = consultations.filter(patient_id=self.patient_id)
        
        # Statistiques
        elements.append(self._create_section_header("STATISTIQUES CONSULTATIONS", THEME_SECONDARY))
        elements.append(Spacer(1, 8))
        
        total_consultations = consultations.count()
        # Compter par médecin
        medecins_count = consultations.values('medecin__Nom').annotate(count=Count('id')).count()
        # Compter les patients uniques
        patients_uniques = consultations.values('patient').distinct().count()
        
        stats_data = [
            [Paragraph("<b>Total Consultations</b>", self.styles['Label']),
             Paragraph(str(total_consultations), self.styles['StatNumber']),
             Paragraph("<b>Médecins</b>", self.styles['Label']),
             Paragraph(str(medecins_count), self.styles['StatNumber']),
             Paragraph("<b>Patients Uniques</b>", self.styles['Label']),
             Paragraph(str(patients_uniques), self.styles['StatNumber'])],
        ]
        
        stats_table = Table(stats_data, colWidths=[3*cm, 3*cm, 2.5*cm, 3*cm, 3*cm, 3.5*cm])
        stats_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (0, -1), THEME_LIGHT),
            ('BACKGROUND', (2, 0), (2, -1), THEME_LIGHT),
            ('BACKGROUND', (4, 0), (4, -1), THEME_LIGHT),
            ('BOX', (0, 0), (-1, -1), 1, THEME_SECONDARY),
            ('INNERGRID', (0, 0), (-1, -1), 0.5, THEME_LIGHT),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 8),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
        ]))
        elements.append(stats_table)
        elements.append(Spacer(1, 15))
        
        # Liste des consultations
        elements.append(self._create_section_header("LISTE DES CONSULTATIONS"))
        elements.append(Spacer(1, 8))
        
        if consultations.exists():
            header = [
                Paragraph("<b>Date/Heure</b>", self.styles['TableHeader']),
                Paragraph("<b>N° Fiche</b>", self.styles['TableHeader']),
                Paragraph("<b>Patient</b>", self.styles['TableHeader']),
                Paragraph("<b>Médecin</b>", self.styles['TableHeader']),
                Paragraph("<b>Motif</b>", self.styles['TableHeader']),
            ]
            data = [header]
            
            for consult in consultations.select_related('patient', 'medecin').order_by('-created_at')[:80]:
                motif = ""
                if hasattr(consult, 'motif') and consult.motif:
                    motif = str(consult.motif)[:30]
                
                row = [
                    Paragraph(consult.created_at.strftime('%d/%m/%Y %H:%M') if consult.created_at else "N/A", self.styles['DateStyle']),
                    Paragraph(str(consult.numeFiche or "N/A"), self.styles['SmallText']),
                    Paragraph(str(consult.patient.nom if consult.patient else "N/A"), self.styles['NormalText']),
                    Paragraph(f"Dr. {consult.medecin.Nom}" if consult.medecin else "N/A", self.styles['NormalText']),
                    Paragraph(motif or "-", self.styles['SmallText']),
                ]
                data.append(row)
            
            table = Table(data, colWidths=[3.5*cm, 2.5*cm, 4.5*cm, 4*cm, 3.5*cm])
            table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), THEME_SECONDARY),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                ('BOX', (0, 0), (-1, -1), 0.5, THEME_SECONDARY),
                ('INNERGRID', (0, 0), (-1, -1), 0.5, THEME_LIGHT),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('TOPPADDING', (0, 0), (-1, -1), 4),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
                ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, THEME_LIGHT]),
            ]))
            elements.append(table)
        else:
            elements.append(Paragraph("Aucune consultation trouvée pour cette période.", self.styles['NormalText']))
        
        elements.append(Spacer(1, 20))
        elements.append(HRFlowable(width="100%", thickness=2, color=THEME_SECONDARY))
        
        doc.build(elements, onFirstPage=self._header_footer, onLaterPages=self._header_footer)
        self.buffer.seek(0)
        return self.buffer


# ============== VUES ==============

@login_required
def rapport_produits_view(request):
    """Vue pour afficher l'interface du rapport produits"""
    return render(request, 'rapport/liste_produit.html')


@login_required
def rapport_produits_generate(request):
    """Génère le PDF du rapport produits"""
    date_debut = None
    date_fin = None
    
    if request.GET.get('date_debut') and request.GET.get('date_fin'):
        try:
            date_debut = datetime.strptime(request.GET.get('date_debut'), '%Y-%m-%d').date()
            date_fin = datetime.strptime(request.GET.get('date_fin'), '%Y-%m-%d').date()
        except:
            pass
    
    generator = ProductReportGenerator(request.user, date_debut, date_fin)
    pdf_buffer = generator.generate()
    
    response = HttpResponse(content_type='application/pdf')
    filename = f"Rapport_Produits_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
    response['Content-Disposition'] = f'inline; filename="{filename}"'
    response.write(pdf_buffer.getvalue())
    
    return response


@login_required
def rapport_catalogue_examens_view(request):
    """Vue pour afficher l'interface du catalogue des examens"""
    return render(request, 'rapport/catalogue_examen.html')


@login_required
def rapport_catalogue_examens_generate(request):
    """Génère le PDF du catalogue des examens"""
    date_debut = None
    date_fin = None
    
    if request.GET.get('date_debut') and request.GET.get('date_fin'):
        try:
            date_debut = datetime.strptime(request.GET.get('date_debut'), '%Y-%m-%d').date()
            date_fin = datetime.strptime(request.GET.get('date_fin'), '%Y-%m-%d').date()
        except:
            pass
    
    generator = CatalogueExamensReportGenerator(request.user, date_debut, date_fin)
    pdf_buffer = generator.generate()
    
    response = HttpResponse(content_type='application/pdf')
    filename = f"Catalogue_Examens_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
    response['Content-Disposition'] = f'inline; filename="{filename}"'
    response.write(pdf_buffer.getvalue())
    
    return response


@login_required
def rapport_examens_effectues_view(request):
    """Vue pour afficher l'interface des examens effectués."""
    categories = (CategorieMalade.objects
                  .filter(Q(sirccussal__in=succursales_accessibles(request.user))
                          | Q(sirccussal__isnull=True))
                  .exclude(designation__isnull=True)
                  .exclude(designation='').order_by('designation'))
    patients = (Patient.objects
                .filter(sirccussal__in=succursales_accessibles(request.user))
                .order_by('nom'))
    return render(request, 'rapport/examens_effectues.html', {
        'categories': categories, 'patients': patients,
    })


@login_required
def rapport_examens_effectues_generate(request):
    """Génère le PDF des examens effectués"""
    date_debut = None
    date_fin = None
    
    if request.GET.get('date_debut') and request.GET.get('date_fin'):
        try:
            date_debut = datetime.strptime(request.GET.get('date_debut'), '%Y-%m-%d').date()
            date_fin = datetime.strptime(request.GET.get('date_fin'), '%Y-%m-%d').date()
        except:
            pass
    
    generator = ExamensEffectuesReportGenerator(
        request.user, date_debut, date_fin,
        categorie_id=request.GET.get('categorie') or None,
        patient_id=request.GET.get('patient') or None)
    pdf_buffer = generator.generate()
    
    response = HttpResponse(content_type='application/pdf')
    filename = f"Examens_Effectues_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
    response['Content-Disposition'] = f'inline; filename="{filename}"'
    response.write(pdf_buffer.getvalue())
    
    return response


@login_required
def rapport_malades_view(request):
    """Vue pour afficher l'interface du rapport malades."""
    categories = (CategorieMalade.objects
                  .filter(Q(sirccussal__in=succursales_accessibles(request.user))
                          | Q(sirccussal__isnull=True))
                  .exclude(designation__isnull=True)
                  .exclude(designation='').order_by('designation'))
    patients = (Patient.objects
                .filter(sirccussal__in=succursales_accessibles(request.user))
                .order_by('nom'))
    return render(request, 'rapport/liste_malade.html', {
        'categories': categories, 'patients': patients,
    })


@login_required
def rapport_malades_generate(request):
    """Génère le PDF du rapport malades avec filtre par décision"""
    date_debut = None
    date_fin = None
    decision_filter = request.GET.get('decision', None)
    
    if request.GET.get('date_debut') and request.GET.get('date_fin'):
        try:
            date_debut = datetime.strptime(request.GET.get('date_debut'), '%Y-%m-%d').date()
            date_fin = datetime.strptime(request.GET.get('date_fin'), '%Y-%m-%d').date()
        except:
            pass
    
    generator = MaladeReportGenerator(
        request.user, date_debut, date_fin, decision_filter,
        categorie_id=request.GET.get('categorie') or None,
        patient_id=request.GET.get('patient') or None)
    pdf_buffer = generator.generate()
    
    response = HttpResponse(content_type='application/pdf')
    decision_suffix = f"_{decision_filter}" if decision_filter else ""
    filename = f"Rapport_Malades{decision_suffix}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
    response['Content-Disposition'] = f'inline; filename="{filename}"'
    response.write(pdf_buffer.getvalue())
    
    return response


@login_required
def rapport_consultations_view(request):
    """Vue pour afficher l'interface du rapport consultations."""
    categories = (CategorieMalade.objects
                  .filter(Q(sirccussal__in=succursales_accessibles(request.user))
                          | Q(sirccussal__isnull=True))
                  .exclude(designation__isnull=True)
                  .exclude(designation='').order_by('designation'))
    medecins = (Medecin.objects
                .filter(sirccussal__in=succursales_accessibles(request.user))
                .select_related('user').order_by('Nom'))
    patients = (Patient.objects
                .filter(sirccussal__in=succursales_accessibles(request.user))
                .order_by('nom'))
    return render(request, 'rapport/liste_consultation.html', {
        'categories': categories, 'medecins': medecins, 'patients': patients,
    })


@login_required
def rapport_consultations_generate(request):
    """Génère le PDF du rapport consultations"""
    date_debut = None
    date_fin = None
    
    if request.GET.get('date_debut') and request.GET.get('date_fin'):
        try:
            date_debut = datetime.strptime(request.GET.get('date_debut'), '%Y-%m-%d').date()
            date_fin = datetime.strptime(request.GET.get('date_fin'), '%Y-%m-%d').date()
        except:
            pass
    
    generator = ConsultationReportGenerator(
        request.user, date_debut, date_fin,
        categorie_id=request.GET.get('categorie') or None,
        medecin_id=request.GET.get('medecin') or None,
        patient_id=request.GET.get('patient') or None)
    pdf_buffer = generator.generate()
    
    response = HttpResponse(content_type='application/pdf')
    filename = f"Rapport_Consultations_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
    response['Content-Disposition'] = f'inline; filename="{filename}"'
    response.write(pdf_buffer.getvalue())
    
    return response


@login_required
def rapport_patients_view(request):
    """Vue pour afficher l'interface du rapport patients."""
    categories = (CategorieMalade.objects
                  .filter(Q(sirccussal__in=succursales_accessibles(request.user))
                          | Q(sirccussal__isnull=True))
                  .exclude(designation__isnull=True)
                  .exclude(designation='').order_by('designation'))
    patients = (Patient.objects
                .filter(sirccussal__in=succursales_accessibles(request.user))
                .order_by('nom'))
    return render(request, 'rapport/liste_patient.html', {
        'categories': categories, 'patients': patients,
    })


@login_required
def rapport_patients_generate(request):
    """Génère le PDF du rapport patients"""
    date_debut = None
    date_fin = None
    
    if request.GET.get('date_debut') and request.GET.get('date_fin'):
        try:
            date_debut = datetime.strptime(request.GET.get('date_debut'), '%Y-%m-%d').date()
            date_fin = datetime.strptime(request.GET.get('date_fin'), '%Y-%m-%d').date()
        except:
            pass
    
    generator = PatientListReportGenerator(
        request.user, date_debut, date_fin,
        categorie_id=request.GET.get('categorie') or None,
        patient_id=request.GET.get('patient') or None)
    pdf_buffer = generator.generate()
    
    response = HttpResponse(content_type='application/pdf')
    filename = f"Rapport_Patients_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
    response['Content-Disposition'] = f'inline; filename="{filename}"'
    response.write(pdf_buffer.getvalue())
    
    return response


# ============== BON DE TRANSFERT ==============

class BonTransfertReportGenerator(BaseReportGenerator):
    """Générateur de rapport pour le Bon de Transfert"""
    
    def __init__(self, user, transfert):
        super().__init__(user, title="Bon de Transfert")
        self.transfert = transfert
        
    def generate(self):
        doc = SimpleDocTemplate(
            self.buffer,
            pagesize=portrait(A4),
            rightMargin=1.5*cm,
            leftMargin=1.5*cm,
            topMargin=marge_haute(),
            bottomMargin=3.4*cm,
            title=self.title,
            author=self.hospital_name
        )
        
        elements = []
        
        # Titre du document
        title_style = ParagraphStyle(
            name='BonTitle',
            parent=self.styles['Heading1'],
            fontSize=18,
            textColor=THEME_PRIMARY,
            alignment=TA_CENTER,
            spaceAfter=20,
            fontName='Helvetica-Bold'
        )
        elements.append(Paragraph("BON DE TRANSFERT", title_style))
        elements.append(Spacer(1, 10))
        
        # Numéro et date
        info_style = ParagraphStyle(
            name='InfoStyle',
            parent=self.styles['Normal'],
            fontSize=10,
            alignment=TA_RIGHT
        )
        elements.append(Paragraph(f"<b>N° Transfert:</b> {self.transfert.id}", info_style))
        elements.append(Paragraph(f"<b>Date:</b> {self.transfert.created_at.strftime('%d/%m/%Y à %H:%M') if self.transfert.created_at else 'N/A'}", info_style))
        elements.append(Spacer(1, 20))
        
        # Section Patient
        elements.append(self._create_section_header("INFORMATIONS DU PATIENT", THEME_INFO))
        elements.append(Spacer(1, 10))
        
        # Import LOCAL : ces helpers vivent dans `views`, et les importer au
        # niveau du module créerait un cycle (`views` importe ce module par
        # `urls`).
        from .views import _age_texte, _sexe_texte

        patient = self.transfert.consult.patient if self.transfert.consult else None
        if patient:
            patient_data = [
                [Paragraph("<b>Nom complet:</b>", self.styles['Label']),
                 Paragraph(str(patient.nom or "N/A"), self.styles['NormalText']),
                 Paragraph("<b>Sexe:</b>", self.styles['Label']),
                 # `_sexe_texte` plutôt que le littéral recopié qui vivait ici :
                 # il produisait le même texte, mais c'était une SECONDE
                 # définition de la convention — celle qui aurait divergé le jour
                 # où l'une des deux changerait.
                 Paragraph(_sexe_texte(patient), self.styles['NormalText'])],
                [Paragraph("<b>Téléphone:</b>", self.styles['Label']),
                 Paragraph(str(patient.telephone or "N/A"), self.styles['NormalText']),
                 Paragraph("<b>Adresse:</b>", self.styles['Label']),
                 Paragraph(str(patient.adresse_complete or "N/A"), self.styles['NormalText'])],
                [Paragraph("<b>Statut:</b>", self.styles['Label']),
                 Paragraph("Agent" if patient.statut == '1' else "Externe", self.styles['NormalText']),
                 # Le N° de fiche ÉTAIT DÉJÀ là : on n'y touche pas, et on ne le
                 # répète pas ailleurs sur le document.
                 Paragraph("<b>N° Fiche:</b>", self.styles['Label']),
                 Paragraph(str(self.transfert.consult.numeFiche or "N/A") if self.transfert.consult else "N/A", self.styles['NormalText'])],
                # ÂGE, DATE DE NAISSANCE ET PROFESSION (tâche 54, §1). Un patient
                # transféré part vers un autre établissement : le destinataire n'a
                # que ce bon pour le prendre en charge, et ces trois informations
                # conditionnent la suite des soins.
                #
                # Import LOCAL, comme `views_suivi` le fait pour `_age_texte` :
                # âge, sexe et numéro de fiche s'écrivent de la même façon dans
                # TOUS les documents, parce qu'ils viennent d'une définition
                # unique.
                [Paragraph("<b>Âge:</b>", self.styles['Label']),
                 Paragraph(_age_texte(patient.date_nais) or "N/A", self.styles['NormalText']),
                 Paragraph("<b>Date de naissance:</b>", self.styles['Label']),
                 Paragraph(str(patient.date_nais or "N/A"), self.styles['NormalText'])],
                [Paragraph("<b>Profession:</b>", self.styles['Label']),
                 Paragraph(str(patient.profession or "N/A"), self.styles['NormalText']),
                 Paragraph("", self.styles['NormalText']),
                 Paragraph("", self.styles['NormalText'])],
            ]
            
            patient_table = Table(patient_data, colWidths=[3.5*cm, 5.5*cm, 3.5*cm, 5.5*cm])
            patient_table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (0, -1), THEME_LIGHT),
                ('BACKGROUND', (2, 0), (2, -1), THEME_LIGHT),
                ('BOX', (0, 0), (-1, -1), 1, THEME_INFO),
                ('INNERGRID', (0, 0), (-1, -1), 0.5, THEME_LIGHT),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('TOPPADDING', (0, 0), (-1, -1), 8),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
            ]))
            elements.append(patient_table)
        else:
            elements.append(Paragraph("Informations patient non disponibles", self.styles['NormalText']))
        
        elements.append(Spacer(1, 20))
        
        # Section Transfert
        elements.append(self._create_section_header("DÉTAILS DU TRANSFERT", THEME_WARNING))
        elements.append(Spacer(1, 10))
        
        # Hôpital de destination : nom libre « Autre » prioritaire, sinon fiche.
        hopital_dest = self.transfert.medecin
        destination = (self.transfert.hopital_externe or
                       (hopital_dest.Nom if hopital_dest else '') or 'N/A')
        transfert_data = [
            [Paragraph("<b>Établissement d'origine:</b>", self.styles['Label']),
             Paragraph(self.hospital_name, self.styles['NormalText'])],
            [Paragraph("<b>Établissement de destination:</b>", self.styles['Label']),
             Paragraph(str(destination), self.styles['NormalText'])],
            [Paragraph("<b>Motif du transfert:</b>", self.styles['Label']),
             Paragraph(str(self.transfert.motif or "N/A"), self.styles['NormalText'])],
            [Paragraph("<b>Commentaire:</b>", self.styles['Label']),
             Paragraph(str(self.transfert.comment or "Aucun commentaire"), self.styles['NormalText'])],
        ]
        
        transfert_table = Table(transfert_data, colWidths=[5*cm, 13*cm])
        transfert_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (0, -1), THEME_LIGHT),
            ('BOX', (0, 0), (-1, -1), 1, THEME_WARNING),
            ('INNERGRID', (0, 0), (-1, -1), 0.5, THEME_LIGHT),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 8),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
        ]))
        elements.append(transfert_table)
        
        elements.append(Spacer(1, 20))
        
        # Section Diagnostic (si disponible)
        if self.transfert.consult and patient:
            diagnostics = Diagnostique.objects.filter(patient=patient).order_by('-created_at')[:3]
            if diagnostics.exists():
                elements.append(self._create_section_header("DIAGNOSTIC RÉCENT", THEME_DANGER))
                elements.append(Spacer(1, 10))
                
                header = [
                    Paragraph("<b>Date</b>", self.styles['TableHeader']),
                    Paragraph("<b>Diagnostic</b>", self.styles['TableHeader']),
                    Paragraph("<b>Décision</b>", self.styles['TableHeader']),
                ]
                data = [header]
                
                for diag in diagnostics:
                    row = [
                        Paragraph(diag.created_at.strftime('%d/%m/%Y') if diag.created_at else "N/A", self.styles['DateStyle']),
                        Paragraph(str(diag.diagnostique or "N/A")[:60], self.styles['NormalText']),
                        Paragraph(str(diag.decision_code or "N/A"), self.styles['SmallText']),
                    ]
                    data.append(row)
                
                diag_table = Table(data, colWidths=[3*cm, 11*cm, 4*cm])
                diag_table.setStyle(TableStyle([
                    ('BACKGROUND', (0, 0), (-1, 0), THEME_DANGER),
                    ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                    ('BOX', (0, 0), (-1, -1), 0.5, THEME_DANGER),
                    ('INNERGRID', (0, 0), (-1, -1), 0.5, THEME_LIGHT),
                    ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                    ('TOPPADDING', (0, 0), (-1, -1), 6),
                    ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
                    ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, THEME_LIGHT]),
                ]))
                elements.append(diag_table)
                elements.append(Spacer(1, 20))
        
        # Section Signatures
        elements.append(Spacer(1, 30))
        elements.append(HRFlowable(width="100%", thickness=1, color=THEME_GRAY))
        elements.append(Spacer(1, 20))
        
        signature_data = [
            [Paragraph("<b>Signature du Médecin</b>", self.styles['Label']),
             Paragraph("", self.styles['NormalText']),
             Paragraph("<b>Cachet de l'établissement</b>", self.styles['Label'])],
            [Paragraph("", self.styles['NormalText']),
             Paragraph("", self.styles['NormalText']),
             Paragraph("", self.styles['NormalText'])],
            [Paragraph("_" * 25, self.styles['NormalText']),
             Paragraph("", self.styles['NormalText']),
             Paragraph("_" * 25, self.styles['NormalText'])],
        ]
        
        signature_table = Table(signature_data, colWidths=[7*cm, 4*cm, 7*cm])
        signature_table.setStyle(TableStyle([
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 15),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 15),
        ]))
        elements.append(signature_table)
        
        doc.build(elements, onFirstPage=self._header_footer, onLaterPages=self._header_footer)
        self.buffer.seek(0)
        return self.buffer


@login_required
def generate_bon_transfert(request, transfert_id):
    """Génère le PDF du bon de transfert"""
    transfert = get_object_or_404(Transfert, id=transfert_id)
    
    generator = BonTransfertReportGenerator(request.user, transfert)
    pdf_buffer = generator.generate()
    
    response = HttpResponse(content_type='application/pdf')
    filename = f"Bon_Transfert_{transfert_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
    response['Content-Disposition'] = f'inline; filename="{filename}"'
    response.write(pdf_buffer.getvalue())
    
    return response


# ============================================================================
# RAPPORT DE CAISSE
# ============================================================================

class CaisseReportGenerator(BaseReportGenerator):
    """Générateur de rapport pour les mouvements de caisse"""
    
    def __init__(self, user, date_debut=None, date_fin=None, type_operation=None):
        super().__init__(user)
        self.date_debut = date_debut
        self.date_fin = date_fin
        self.type_operation = type_operation
        self.title = "RAPPORT DE CAISSE"
        
    def generate(self):
        """Génère le rapport PDF de la caisse"""
        doc = SimpleDocTemplate(
            self.buffer,
            pagesize=landscape(A4),
            rightMargin=1*cm,
            leftMargin=1*cm,
            topMargin=marge_haute(),
            bottomMargin=2*cm
        )
        
        elements = []
        
        # Titre du rapport
        elements.append(Paragraph(self.title, self.styles['Title']))
        elements.append(Spacer(1, 0.3*cm))
        
        # Période
        periode_text = "Période: "
        if self.date_debut and self.date_fin:
            periode_text += f"Du {self.date_debut.strftime('%d/%m/%Y')} au {self.date_fin.strftime('%d/%m/%Y')}"
        elif self.date_debut:
            periode_text += f"À partir du {self.date_debut.strftime('%d/%m/%Y')}"
        elif self.date_fin:
            periode_text += f"Jusqu'au {self.date_fin.strftime('%d/%m/%Y')}"
        else:
            periode_text += "Toutes les opérations"
            
        if self.type_operation:
            periode_text += f" | Type: {self.type_operation}"
            
        elements.append(Paragraph(periode_text, self.styles['SubTitle']))
        elements.append(Spacer(1, 0.5*cm))
        
        # Récupérer les données
        queryset = Caisse.objects.filter(sirccussal=self.user.surcu)
        
        if self.date_debut:
            queryset = queryset.filter(date_op__gte=self.date_debut)
        if self.date_fin:
            queryset = queryset.filter(date_op__lte=self.date_fin)
        if self.type_operation:
            queryset = queryset.filter(type_operation=self.type_operation)
            
        queryset = queryset.order_by('-date_op', '-created_at')
        
        # Calcul des totaux
        total_entrees = queryset.filter(type_operation='ENTREE').aggregate(
            total_usd=Sum('montant_dollars'),
            total_fc=Sum('montant_francs')
        )
        total_sorties = queryset.filter(type_operation='SORTIE').aggregate(
            total_usd=Sum('montant_dollars'),
            total_fc=Sum('montant_francs')
        )
        
        entrees_usd = total_entrees['total_usd'] or 0
        entrees_fc = total_entrees['total_fc'] or 0
        sorties_usd = total_sorties['total_usd'] or 0
        sorties_fc = total_sorties['total_fc'] or 0
        solde_usd = entrees_usd - sorties_usd
        solde_fc = entrees_fc - sorties_fc
        
        # Résumé
        summary_data = [
            [Paragraph("<b>RÉSUMÉ</b>", self.styles['TableHeader']), "", "", ""],
            [Paragraph("", self.styles['NormalText']),
             Paragraph("<b>USD</b>", self.styles['TableHeader']),
             Paragraph("<b>FC</b>", self.styles['TableHeader']),
             Paragraph("", self.styles['NormalText'])],
            [Paragraph("Total Entrées", self.styles['NormalText']),
             Paragraph(f"{entrees_usd:,.2f}", self.styles['NormalText']),
             Paragraph(f"{entrees_fc:,.2f}", self.styles['NormalText']),
             Paragraph("", self.styles['NormalText'])],
            [Paragraph("Total Sorties", self.styles['NormalText']),
             Paragraph(f"{sorties_usd:,.2f}", self.styles['NormalText']),
             Paragraph(f"{sorties_fc:,.2f}", self.styles['NormalText']),
             Paragraph("", self.styles['NormalText'])],
            [Paragraph("<b>SOLDE</b>", self.styles['TableHeader']),
             Paragraph(f"<b>{solde_usd:,.2f}</b>", self.styles['TableHeader']),
             Paragraph(f"<b>{solde_fc:,.2f}</b>", self.styles['TableHeader']),
             Paragraph("", self.styles['NormalText'])],
        ]
        
        summary_table = Table(summary_data, colWidths=[5*cm, 4*cm, 4*cm, 10*cm])
        summary_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (0, 0), THEME_PRIMARY),
            ('TEXTCOLOR', (0, 0), (0, 0), colors.white),
            ('SPAN', (0, 0), (3, 0)),
            ('BACKGROUND', (0, 1), (2, 1), THEME_LIGHT),
            ('BACKGROUND', (0, 2), (2, 2), THEME_SUCCESS),
            ('TEXTCOLOR', (0, 2), (2, 2), colors.white),
            ('BACKGROUND', (0, 3), (2, 3), THEME_DANGER),
            ('TEXTCOLOR', (0, 3), (2, 3), colors.white),
            ('BACKGROUND', (0, 4), (2, 4), THEME_PRIMARY),
            ('TEXTCOLOR', (0, 4), (2, 4), colors.white),
            ('ALIGN', (1, 1), (2, -1), 'RIGHT'),
            ('GRID', (0, 0), (2, -1), 0.5, colors.gray),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 8),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
        ]))
        elements.append(summary_table)
        elements.append(Spacer(1, 0.8*cm))
        
        # Tableau des mouvements
        elements.append(Paragraph("<b>DÉTAIL DES MOUVEMENTS</b>", self.styles['SectionTitle']))
        elements.append(Spacer(1, 0.3*cm))
        
        # En-tête du tableau
        header = [
            Paragraph("<b>#</b>", self.styles['TableHeader']),
            Paragraph("<b>Date</b>", self.styles['TableHeader']),
            Paragraph("<b>Type</b>", self.styles['TableHeader']),
            Paragraph("<b>Référence</b>", self.styles['TableHeader']),
            Paragraph("<b>Libellé</b>", self.styles['TableHeader']),
            Paragraph("<b>Patient</b>", self.styles['TableHeader']),
            Paragraph("<b>Montant USD</b>", self.styles['TableHeader']),
            Paragraph("<b>Taux</b>", self.styles['TableHeader']),
            Paragraph("<b>Montant FC</b>", self.styles['TableHeader']),
        ]
        
        data = [header]
        
        for idx, caisse in enumerate(queryset, 1):
            type_badge = "ENTRÉE" if caisse.type_operation == 'ENTREE' else "SORTIE"
            row = [
                Paragraph(str(idx), self.styles['NormalText']),
                Paragraph(caisse.date_op.strftime('%d/%m/%Y') if caisse.date_op else '-', self.styles['NormalText']),
                Paragraph(type_badge, self.styles['NormalText']),
                Paragraph(str(caisse.reference.libele_ref if caisse.reference else '-'), self.styles['NormalText']),
                Paragraph(str(caisse.libelle_consultation or '-')[:30], self.styles['NormalText']),
                Paragraph(str(caisse.patient.nom if caisse.patient else '-')[:20], self.styles['NormalText']),
                Paragraph(f"{caisse.montant_dollars:,.2f}", self.styles['NormalText']),
                Paragraph(f"{caisse.taux_jour:,.2f}", self.styles['NormalText']),
                Paragraph(f"{caisse.montant_francs:,.2f}", self.styles['NormalText']),
            ]
            data.append(row)
        
        if len(data) == 1:
            data.append([Paragraph("Aucun mouvement trouvé", self.styles['NormalText'])] + [""] * 8)
        
        col_widths = [1*cm, 2.2*cm, 2*cm, 3*cm, 4*cm, 3.5*cm, 2.8*cm, 2*cm, 3*cm]
        table = Table(data, colWidths=col_widths, repeatRows=1)
        
        style = [
            ('BACKGROUND', (0, 0), (-1, 0), THEME_PRIMARY),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('ALIGN', (0, 0), (-1, 0), 'CENTER'),
            ('ALIGN', (6, 1), (8, -1), 'RIGHT'),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, -1), 8),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.gray),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 5),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
        ]
        
        # Colorer les lignes selon le type
        for idx, caisse in enumerate(queryset, 1):
            if caisse.type_operation == 'ENTREE':
                style.append(('BACKGROUND', (2, idx), (2, idx), THEME_SUCCESS))
                style.append(('TEXTCOLOR', (2, idx), (2, idx), colors.white))
            else:
                style.append(('BACKGROUND', (2, idx), (2, idx), THEME_DANGER))
                style.append(('TEXTCOLOR', (2, idx), (2, idx), colors.white))
        
        # Alternance des couleurs de lignes
        for i in range(1, len(data)):
            if i % 2 == 0:
                style.append(('BACKGROUND', (0, i), (1, i), THEME_LIGHT))
                style.append(('BACKGROUND', (3, i), (-1, i), THEME_LIGHT))
        
        table.setStyle(TableStyle(style))
        elements.append(table)
        
        # Pied de page avec totaux
        elements.append(Spacer(1, 0.5*cm))
        footer_text = f"Total des mouvements: {queryset.count()} | Généré le {datetime.now().strftime('%d/%m/%Y à %H:%M')}"
        elements.append(Paragraph(footer_text, self.styles['Footer']))
        
        doc.build(elements, onFirstPage=self._header_footer, onLaterPages=self._header_footer)
        self.buffer.seek(0)
        return self.buffer


@login_required
def generate_rapport_caisse(request):
    """Génère le rapport PDF de la caisse avec filtres"""
    from datetime import datetime
    
    date_debut = request.GET.get('date_debut')
    date_fin = request.GET.get('date_fin')
    type_operation = request.GET.get('type_operation')
    
    # Convertir les dates
    date_debut_obj = None
    date_fin_obj = None
    
    if date_debut:
        try:
            date_debut_obj = datetime.strptime(date_debut, '%Y-%m-%d').date()
        except ValueError:
            pass
            
    if date_fin:
        try:
            date_fin_obj = datetime.strptime(date_fin, '%Y-%m-%d').date()
        except ValueError:
            pass
    
    # Valider le type d'opération
    if type_operation and type_operation not in ['ENTREE', 'SORTIE']:
        type_operation = None
    
    generator = CaisseReportGenerator(
        request.user, 
        date_debut=date_debut_obj, 
        date_fin=date_fin_obj, 
        type_operation=type_operation
    )
    pdf_buffer = generator.generate()
    
    response = HttpResponse(content_type='application/pdf')
    filename = f"Rapport_Caisse_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
    response['Content-Disposition'] = f'inline; filename="{filename}"'
    response.write(pdf_buffer.getvalue())
    
    return response
