"""
Module de generation de rapports PDF pour le stock et la comptabilite
Remplace les rapports Jasper par ReportLab
"""

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape, portrait
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT

from django.http import HttpResponse
from django.shortcuts import render
from django.contrib.auth.decorators import login_required
from django.db.models import F, Q, Sum
from django.urls import reverse

from gestionstock.models import (Fajustement, Farticle, Fclasse, Ffamilles,
                                 Fmvts, Flocation, Femballage, etatbesoin)
from parametrage.models import succursales_accessibles

# LIBELLÉS DES TYPES DE MOUVEMENT — une seule table pour le filtre de l'écran
# ET pour le rapport. TÂCHE 126 : « Achat (commande) » et « Entrée directe »
# sont deux origines distinctes, et le code seul (`ACH`, `ENTD`) ne les dit
# pas. Le référentiel `Fajustement` reste la source en dernier recours pour un
# type qui n'y figurerait pas encore.
LIBELLES_MOUVEMENTS = (
    ('ACH', 'Achat (commande)'),
    ('ENTD', 'Entrée directe'),
    ('VTE', 'Vente'),
    ('FACT', 'Facturation'),
    ('TRFR', 'Transfert entrant'),
    ('TRTO', 'Transfert sortant'),
    ('INV', 'Inventaire'),
    ('DECL', 'Déclassement'),
)
LIBELLES_MOUVEMENTS_DICT = dict(LIBELLES_MOUVEMENTS)
from CentreMedical.models import (Caisse, CategorieMalade, Consultation,
                                  ExamEffectuez, Medecin, Patient, Transfert,
                                  VenteExterne)
from parametrage.models import Sirccussal
from CentreMedical.views import getstockproduit

# Le logo de la société, en tête de chaque page : une seule définition pour les
# quatre modules qui impriment (voir report_logo.py).
from .report_logo import logo_de, dessiner_logo, dessiner_pied_de_page

from io import BytesIO
from datetime import datetime

# LA PALETTE ET L'EN-TÊTE VIENNENT DE `rapport_theme` — une seule définition
# pour les neuf documents du projet.
from .rapport_theme import (THEME_ACCENT, THEME_DANGER, THEME_GRAY,  # noqa: E402
                            THEME_LIGHT, THEME_PRIMARY, THEME_SECONDARY,
                            THEME_SUCCESS, dessiner_entete_et_pied, marge_haute)

THEME_INFO = colors.HexColor('#17A2B8')


class BaseStockReportGenerator:
    """Classe de base pour les rapports stock"""
    
    def __init__(self, user, location_id=None):
        self.user = user
        self.buffer = BytesIO()
        self.styles = getSampleStyleSheet()
        self._setup_styles()
        self.width, self.height = landscape(A4)
        
        # Recuperer les informations du centre medical
        self.hospital_name = "CENTRE MEDICAL"
        self.hospital_address = ""
        # Toujours défini : le dessin du logo s'appuie sur cet attribut, et un
        # rapport doit s'imprimer même sans image (tâche 61).
        self.hospital_logo = None
        self.report_title = "Rapport Stock"
        # LA SUCCURSALE ELLE-MÊME, gardée pour le PIED DE PAGE (tâche 62, §2) :
        # le pied a besoin des deux objets — la succursale ET sa société — pour
        # écrire ses deux lignes.
        self.succursale = None

        if location_id:
            try:
                location = Flocation.objects.get(location=location_id)
                # Vérifier si l'attribut sirccussal existe avant de l'utiliser
                if hasattr(location, 'sirccussal') and location.sirccussal:
                    self.hospital_name = location.sirccussal.designation or "CENTRE MEDICAL"
                    self.hospital_address = location.sirccussal.adresse or ""
                    # LE LOGO DE LA SOCIÉTÉ de cette succursale (tâche 61).
                    self.hospital_logo = logo_de(location.sirccussal)
                    self.succursale = location.sirccussal
                else:
                    # Utiliser la désignation de la location si sirccussal n'existe pas
                    self.hospital_name = location.designation or "CENTRE MEDICAL"
                    self.hospital_address = ""
            except Flocation.DoesNotExist:
                pass

        # LE PIED DE PAGE A TOUJOURS UNE IDENTITÉ À ÉCRIRE. Un emplacement sans
        # succursale — ou aucun emplacement — laisserait le pied muet : le
        # rapport ne dirait plus de quel établissement il vient. On retombe donc
        # sur la succursale de l'utilisateur qui imprime, comme le font les sept
        # autres documents.
        if self.succursale is None:
            self.succursale = getattr(self.user, 'surcu', None)
    
    def _setup_styles(self):
        self.styles.add(ParagraphStyle(
            name='ReportTitle',
            parent=self.styles['Heading1'],
            fontSize=16,
            textColor=THEME_PRIMARY,
            alignment=TA_CENTER,
            spaceAfter=12
        ))
        self.styles.add(ParagraphStyle(
            name='SubTitle',
            parent=self.styles['Normal'],
            fontSize=10,
            textColor=THEME_GRAY,
            alignment=TA_CENTER,
            spaceAfter=8
        ))
        self.styles.add(ParagraphStyle(
            name='Footer',
            parent=self.styles['Normal'],
            fontSize=8,
            textColor=THEME_GRAY,
            alignment=TA_CENTER
        ))
        self.styles.add(ParagraphStyle(
            name='SectionTitle',
            parent=self.styles['Heading2'],
            fontSize=12,
            textColor=THEME_ACCENT,
            spaceBefore=15,
            spaceAfter=8
        ))
    
    def _header_footer(self, canvas, doc):
        """En-tête et pied communs à tout le projet : voir `rapport_theme`."""
        dessiner_entete_et_pied(canvas, doc, self.succursale,
                                logo=self.hospital_logo,
                                mention=self.report_title)


class InventaireTheoriqueReportGenerator(BaseStockReportGenerator):
    """Generateur de rapport d'inventaire theorique"""
    
    def __init__(self, user, location_id=None, date_op=None, date_debut=None, date_fin=None):
        super().__init__(user, location_id)
        self.location_id = location_id
        self.date_op = date_op
        self.date_debut = date_debut
        self.date_fin = date_fin
        self.report_title = "Inventaire Theorique"
    
    def generate(self):
        doc = SimpleDocTemplate(
            self.buffer,
            pagesize=landscape(A4),
            rightMargin=1.5*cm,
            leftMargin=1.5*cm,
            topMargin=marge_haute(),
            bottomMargin=3.4*cm
        )
        
        elements = []
        
        # Titre
        elements.append(Paragraph("LISTE INVENTAIRE THEORIQUE", self.styles['ReportTitle']))
        
        # Sous-titre avec periode si specifiee
        if self.date_debut and self.date_fin:
            periode = f"Periode: du {self.date_debut.strftime('%d/%m/%Y')} au {self.date_fin.strftime('%d/%m/%Y')}"
        elif self.date_debut:
            periode = f"A partir du {self.date_debut.strftime('%d/%m/%Y')}"
        elif self.date_fin:
            periode = f"Jusqu'au {self.date_fin.strftime('%d/%m/%Y')}"
        elif self.date_op:
            periode = f"Date: {self.date_op}"
        else:
            periode = f"Rapport General - Date: {datetime.now().strftime('%d/%m/%Y')}"
        elements.append(Paragraph(periode, self.styles['SubTitle']))
        
        elements.append(Spacer(1, 0.5*cm))
        
        # Recuperer les donnees
        queryset = Farticle.objects.all()
        if self.location_id:
            queryset = queryset.filter(LOCATION_id=self.location_id)
        
        queryset = queryset.order_by('designation')
        
        # Tableau
        data = [['#', 'Designation', 'Unite', 'Qte theorique',
                 'P.Vente CDF', 'P.Vente USD']]
        total_qte = 0.0
        total_vente_cdf = 0.0
        total_vente_usd = 0.0
        
        for idx, article in enumerate(queryset, 1):
            # Utiliser getstockproduit pour calculer le stock réel
            emballage_id = article.emballagee_id if article.emballagee_id else None
            if self.location_id and emballage_id:
                try:
                    qte_theorique = getstockproduit(self.location_id, article.article, emballage_id)
                except Exception:
                    qte_theorique = 0
            else:
                qte_theorique = 0
            
            pv_cdf = float(article.prix_vente_cdf or 0)
            pv_usd = float(article.prix_vente or 0)
            total_qte += float(qte_theorique or 0)
            total_vente_cdf += float(qte_theorique or 0) * pv_cdf
            total_vente_usd += float(qte_theorique or 0) * pv_usd
            data.append([
                str(idx), article.designation or '-',
                article.emballagee.designation if article.emballagee else '-',
                f"{qte_theorique:.2f}", f"{pv_cdf:.2f}", f"{pv_usd:.2f}",
            ])
        
        data.append(['', 'TOTAL', '', f"{total_qte:.2f}",
                     f"{total_vente_cdf:.2f} CDF",
                     f"{total_vente_usd:.2f} USD"])
        if len(data) > 1:
            table = Table(data, colWidths=[1*cm, 8*cm, 2.8*cm, 2.5*cm,
                                           3*cm, 3*cm], repeatRows=1)
            table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), THEME_INFO),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                ('ALIGN', (0, 0), (-1, 0), 'CENTER'),
                ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                ('FONTSIZE', (0, 0), (-1, 0), 10),
                ('BOTTOMPADDING', (0, 0), (-1, 0), 8),
                ('TOPPADDING', (0, 0), (-1, 0), 8),
                ('BACKGROUND', (0, 1), (-1, -1), colors.white),
                ('TEXTCOLOR', (0, 1), (-1, -1), colors.black),
                ('FONTSIZE', (0, 1), (-1, -1), 9),
                ('ALIGN', (0, 1), (0, -1), 'CENTER'),
                ('ALIGN', (3, 1), (-1, -1), 'RIGHT'),
                ('GRID', (0, 0), (-1, -1), 0.5, colors.grey),
                ('ROWBACKGROUNDS', (0, 1), (-1, -2), [colors.white, THEME_LIGHT]),
                ('BACKGROUND', (0, -1), (-1, -1), THEME_LIGHT),
                ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
            ]))
            elements.append(table)
        else:
            elements.append(Paragraph("Aucun produit trouve.", self.styles['Normal']))
        
        # Pied de page
        elements.append(Spacer(1, 0.5*cm))
        footer_text = f"Total produits: {queryset.count()} | Genere le {datetime.now().strftime('%d/%m/%Y a %H:%M')}"
        elements.append(Paragraph(footer_text, self.styles['Footer']))
        
        doc.build(elements, onFirstPage=self._header_footer, onLaterPages=self._header_footer)
        self.buffer.seek(0)
        return self.buffer


class InventaireTheoriqueValoriseReportGenerator(BaseStockReportGenerator):
    """Generateur de rapport d'inventaire theorique valorise"""
    
    def __init__(self, user, location_id=None, date_op=None, date_debut=None, date_fin=None):
        super().__init__(user, location_id)
        self.location_id = location_id
        self.date_op = date_op
        self.date_debut = date_debut
        self.date_fin = date_fin
        self.report_title = "Inventaire Theorique Valorise"
    
    def generate(self):
        doc = SimpleDocTemplate(
            self.buffer,
            pagesize=landscape(A4),
            rightMargin=1.5*cm,
            leftMargin=1.5*cm,
            topMargin=marge_haute(),
            bottomMargin=3.4*cm
        )
        
        elements = []
        
        # Titre
        elements.append(Paragraph("INVENTAIRE THEORIQUE VALORISE", self.styles['ReportTitle']))
        
        # Sous-titre avec periode si specifiee
        if self.date_debut and self.date_fin:
            periode = f"Periode: du {self.date_debut.strftime('%d/%m/%Y')} au {self.date_fin.strftime('%d/%m/%Y')}"
        elif self.date_debut:
            periode = f"A partir du {self.date_debut.strftime('%d/%m/%Y')}"
        elif self.date_fin:
            periode = f"Jusqu'au {self.date_fin.strftime('%d/%m/%Y')}"
        elif self.date_op:
            periode = f"Date: {self.date_op}"
        else:
            periode = f"Rapport General - Date: {datetime.now().strftime('%d/%m/%Y')}"
        elements.append(Paragraph(periode, self.styles['SubTitle']))
        
        elements.append(Spacer(1, 0.5*cm))
        
        # Recuperer les donnees
        queryset = Farticle.objects.all()
        if self.location_id:
            queryset = queryset.filter(LOCATION_id=self.location_id)
        
        queryset = queryset.order_by('designation')
        
        # Tableau
        data = [['#', 'Designation', 'Unite', 'Qte', 'P.U. Achat',
                 'Valeur achat', 'P.Vente CDF', 'P.Vente USD',
                 'Valeur vente CDF', 'Valeur vente USD']]
        total_qte = 0.0
        total_valeur = 0
        total_vente_cdf = 0.0
        total_vente_usd = 0.0
        for idx, article in enumerate(queryset, 1):
            # Utiliser getstockproduit pour calculer le stock réel
            emballage_id = article.emballagee_id if article.emballagee_id else None
            if self.location_id and emballage_id:
                try:
                    qte = getstockproduit(self.location_id, article.article, emballage_id)
                except Exception:
                    qte = 0
            else:
                qte = 0
            
            prix_achat = float(article.prix_achat or 0)
            pv_cdf = float(article.prix_vente_cdf or 0)
            pv_usd = float(article.prix_vente or 0)
            valeur = float(qte or 0) * prix_achat
            vente_cdf = float(qte or 0) * pv_cdf
            vente_usd = float(qte or 0) * pv_usd
            total_qte += float(qte or 0)
            total_valeur += valeur
            total_vente_cdf += vente_cdf
            total_vente_usd += vente_usd
            
            data.append([
                str(idx),
                article.designation or '-',
                article.emballagee.designation if article.emballagee else '-',
                f"{qte:.2f}", f"{prix_achat:.2f}", f"{valeur:.2f}",
                f"{pv_cdf:.2f}", f"{pv_usd:.2f}",
                f"{vente_cdf:.2f}", f"{vente_usd:.2f}",
            ])
        
        data.append(['', 'TOTAL', '', f"{total_qte:.2f}", '',
                     f"{total_valeur:.2f} USD", '',
                     f"{total_vente_cdf:.2f} CDF",
                     f"{total_vente_usd:.2f} USD", ''])
        if len(data) > 2:
            table = Table(data, colWidths=[0.8*cm, 5*cm, 2.2*cm, 1.8*cm,
                                           2.2*cm, 2.6*cm, 2.4*cm, 2.4*cm,
                                           2.8*cm, 2.8*cm], repeatRows=1)
            table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), THEME_INFO),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                ('ALIGN', (0, 0), (-1, 0), 'CENTER'),
                ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                ('FONTSIZE', (0, 0), (-1, 0), 10),
                ('BOTTOMPADDING', (0, 0), (-1, 0), 8),
                ('TOPPADDING', (0, 0), (-1, 0), 8),
                ('BACKGROUND', (0, 1), (-1, -2), colors.white),
                ('TEXTCOLOR', (0, 1), (-1, -1), colors.black),
                ('FONTSIZE', (0, 1), (-1, -1), 9),
                ('ALIGN', (0, 1), (0, -1), 'CENTER'),
                ('ALIGN', (3, 1), (-1, -1), 'RIGHT'),
                ('GRID', (0, 0), (-1, -2), 0.5, colors.grey),
                ('ROWBACKGROUNDS', (0, 1), (-1, -2), [colors.white, THEME_LIGHT]),
                ('BACKGROUND', (0, -1), (-1, -1), THEME_PRIMARY),
                ('TEXTCOLOR', (0, -1), (-1, -1), colors.white),
                ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
            ]))
            elements.append(table)
        else:
            elements.append(Paragraph("Aucun produit trouve.", self.styles['Normal']))
        
        elements.append(Spacer(1, 0.5*cm))
        footer_text = f"Total produits: {queryset.count()} | Genere le {datetime.now().strftime('%d/%m/%Y a %H:%M')}"
        elements.append(Paragraph(footer_text, self.styles['Footer']))
        
        doc.build(elements, onFirstPage=self._header_footer, onLaterPages=self._header_footer)
        self.buffer.seek(0)
        return self.buffer


class ListeProduitsReportGenerator(BaseStockReportGenerator):
    """Generateur de rapport liste des produits"""

    def __init__(self, user, location_id=None, famille_id=None, classe_id=None, date_debut=None, date_fin=None):
        super().__init__(user, location_id)
        self.location_id = location_id
        self.famille_id = famille_id
        self.classe_id = classe_id
        self.date_debut = date_debut
        self.date_fin = date_fin
        self.report_title = "Liste des Produits"

    def _taux_change(self):
        """Taux CDF/USD configuré pour la société, sinon pour le poste."""
        taux = None
        succursale = self.succursale or getattr(self.user, 'surcu', None)
        societe = getattr(succursale, 'societe', None) if succursale else None
        if societe is not None:
            taux = getattr(societe, 'taux_change', None)
        if not taux and self.location_id:
            taux = Flocation.objects.filter(
                location=self.location_id).values_list(
                    'txchange', flat=True).first()
        try:
            taux = float(taux) if taux else None
        except (TypeError, ValueError):
            taux = None
        return taux if taux and taux > 0 else None

    @staticmethod
    def _prix_revient(article, taux):
        """Coût d'acquisition le plus fiable disponible, en USD.

        `prix_achat` est la valeur USD de référence. À défaut, on convertit le
        prix d'achat CDF avec le taux CONFIGURÉ — jamais un taux inventé — puis
        on retombe sur les anciens champs de prix de revient.
        """
        try:
            prix = float(article.prix_achat or 0)
        except (TypeError, ValueError):
            prix = 0.0
        if prix:
            return prix
        try:
            prix_cdf = float(article.prix_achat_cdf or 0)
        except (TypeError, ValueError):
            prix_cdf = 0.0
        if prix_cdf and taux:
            return prix_cdf / taux
        for nom in ('prixrevientgro', 'prixachgro', 'prix_moyen'):
            try:
                valeur = float(getattr(article, nom, 0) or 0)
            except (TypeError, ValueError):
                valeur = 0.0
            if valeur:
                return valeur
        return 0.0

    def _couts_acquisition(self, articles):
        """Coût moyen pondéré RÉEL des entrées, par article, en USD.

        Calculé sur les mouvements d'acquisition déjà enregistrés (prix et
        quantités d'entrée). Il n'invente aucun prix : un article sans entrée
        valorisée est absent de ce dictionnaire et retombe sur
        `_prix_revient`.
        """
        if not self.location_id or not articles:
            return {}
        codes = [a.article for a in articles if a.article]
        lignes = (Fmvts.objects
                  .filter(location_id=self.location_id,
                          article_id__in=codes,
                          ajustement_id__in=('ACH', 'PAT', 'TRFR', 'ENTD'),
                          prix_achat__gt=0)
                  .values('article_id')
                  .annotate(quantite=Sum('qte_entree'),
                            valeur=Sum(F('qte_entree') * F('prix_achat'))))
        couts = {}
        for ligne in lignes:
            quantite = float(ligne['quantite'] or 0)
            valeur = float(ligne['valeur'] or 0)
            if quantite > 0 and valeur > 0:
                couts[ligne['article_id']] = valeur / quantite
        return couts

    def generate(self):
        doc = SimpleDocTemplate(
            self.buffer,
            pagesize=landscape(A4),
            rightMargin=1.5*cm,
            leftMargin=1.5*cm,
            topMargin=marge_haute(),
            bottomMargin=3.4*cm
        )

        elements = []

        # Titre
        elements.append(Paragraph("LISTE DES PRODUITS", self.styles['ReportTitle']))

        # Sous-titre avec periode si specifiee
        if self.date_debut and self.date_fin:
            periode = f"Periode: du {self.date_debut.strftime('%d/%m/%Y')} au {self.date_fin.strftime('%d/%m/%Y')}"
        elif self.date_debut:
            periode = f"A partir du {self.date_debut.strftime('%d/%m/%Y')}"
        elif self.date_fin:
            periode = f"Jusqu'au {self.date_fin.strftime('%d/%m/%Y')}"
        else:
            periode = f"Rapport General - Date: {datetime.now().strftime('%d/%m/%Y')}"
        elements.append(Paragraph(periode, self.styles['SubTitle']))
        elements.append(Spacer(1, 0.5*cm))

        # Recuperer les donnees
        queryset = Farticle.objects.select_related('emballagee')
        if self.location_id:
            queryset = queryset.filter(LOCATION_id=self.location_id)
        if self.famille_id:
            queryset = queryset.filter(famille_id=self.famille_id)
        if self.classe_id:
            queryset = queryset.filter(classe_id=self.classe_id)

        queryset = queryset.order_by('designation')
        taux = self._taux_change()
        articles = list(queryset)
        couts_acquisition = self._couts_acquisition(articles)

        # Tableau : « Famille » et « Classe » sont retirés ; les trois prix
        # portent des libellés EXPLICITES, USD et CDF séparés.
        data = [['#', 'Designation', 'Unite', 'Stock',
                 "Prix d'achat USD", 'Prix de vente USD', 'Prix de vente CDF']]

        total_achat_usd = 0.0
        total_vente_usd = 0.0
        total_vente_cdf = 0.0
        total_revient = 0.0

        for idx, article in enumerate(articles, 1):
            # Utiliser getstockproduit pour calculer le stock réel
            emballage_id = article.emballagee_id if article.emballagee_id else None
            if self.location_id and emballage_id:
                try:
                    stock = getstockproduit(self.location_id, article.article, emballage_id)
                except Exception:
                    stock = 0
            else:
                stock = 0

            try:
                stock = float(stock or 0)
            except (TypeError, ValueError):
                stock = 0.0

            prix_achat = float(article.prix_achat or 0)
            prix_vente = float(article.prix_vente or 0)
            prix_vente_cdf = float(article.prix_vente_cdf or 0)
            cout_revient = (couts_acquisition.get(article.article)
                            or self._prix_revient(article, taux))

            total_achat_usd += stock * prix_achat
            total_vente_usd += stock * prix_vente
            total_vente_cdf += stock * prix_vente_cdf
            total_revient += stock * cout_revient

            data.append([
                str(idx),
                (article.designation or '-')[:40],
                article.emballagee.designation if article.emballagee else '-',
                f"{stock:.0f}",
                f"{prix_achat:.2f}",
                f"{prix_vente:.2f}",
                f"{prix_vente_cdf:.2f}",
            ])

        if len(data) > 1:
            table = Table(data, colWidths=[0.8*cm, 7.5*cm, 2.2*cm,
                                           1.4*cm, 2.6*cm, 2.6*cm, 2.8*cm],
                          repeatRows=1)
            table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), THEME_PRIMARY),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                ('ALIGN', (0, 0), (-1, 0), 'CENTER'),
                ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                ('FONTSIZE', (0, 0), (-1, 0), 8),
                ('BOTTOMPADDING', (0, 0), (-1, 0), 6),
                ('TOPPADDING', (0, 0), (-1, 0), 6),
                ('FONTSIZE', (0, 1), (-1, -1), 8),
                ('ALIGN', (0, 1), (0, -1), 'CENTER'),
                ('ALIGN', (3, 1), (-1, -1), 'RIGHT'),
                ('GRID', (0, 0), (-1, -1), 0.5, colors.grey),
                ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, THEME_LIGHT]),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ]))
            elements.append(table)
        else:
            elements.append(Paragraph("Aucun produit trouve.", self.styles['Normal']))

        # ── SYNTHÈSE FINANCIÈRE ─────────────────────────────────────────
        # Les montants USD et CDF restent SÉPARÉS : aucune addition directe
        # entre devises. Le bénéfice est POTENTIEL, calculé sur le stock
        # disponible, et non sur les ventes déjà réalisées.
        benefice_usd = total_vente_usd - total_revient
        if taux:
            vente_cdf_reference = (total_vente_cdf if total_vente_cdf
                                   else total_vente_usd * taux)
            benefice_cdf = vente_cdf_reference - (total_revient * taux)
            benefice_cdf_texte = f"{benefice_cdf:,.2f} CDF"
            taux_texte = f"Taux de conversion utilisé : {taux:,.2f} CDF/USD."
        else:
            benefice_cdf_texte = "— (taux de conversion indisponible)"
            taux_texte = ("Aucun taux de conversion configuré : le bénéfice "
                          "potentiel CDF n'est pas calculé.")

        elements.append(Spacer(1, 0.5*cm))
        synthese = [
            ["Total des prix d'achat USD", f"{total_achat_usd:,.2f} USD"],
            ["Total des prix de vente USD", f"{total_vente_usd:,.2f} USD"],
            ["Total des prix de vente CDF", f"{total_vente_cdf:,.2f} CDF"],
            ["Total du prix de revient", f"{total_revient:,.2f} USD"],
            ["Bénéfice potentiel USD", f"{benefice_usd:,.2f} USD"],
            ["Bénéfice potentiel CDF", benefice_cdf_texte],
        ]
        synthese_table = Table(synthese, colWidths=[9*cm, 8*cm])
        synthese_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, -1), THEME_LIGHT),
            ('GRID', (0, 0), (-1, -1), 0.4, colors.grey),
            ('FONTNAME', (0, 0), (0, -1), 'Helvetica-Bold'),
            ('ALIGN', (1, 0), (1, -1), 'RIGHT'),
            ('FONTSIZE', (0, 0), (-1, -1), 9),
            ('TOPPADDING', (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ]))
        elements.append(synthese_table)
        elements.append(Spacer(1, 0.3*cm))
        elements.append(Paragraph(
            "Bénéfice potentiel calculé sur le stock disponible, et non sur "
            "les ventes réellement réalisées. " + taux_texte,
            self.styles['Normal']))

        elements.append(Spacer(1, 0.5*cm))
        footer_text = f"Total: {queryset.count()} produits | Genere le {datetime.now().strftime('%d/%m/%Y a %H:%M')}"
        elements.append(Paragraph(footer_text, self.styles['Footer']))

        doc.build(elements, onFirstPage=self._header_footer, onLaterPages=self._header_footer)
        self.buffer.seek(0)
        return self.buffer


class AuditMouvementsReportGenerator(BaseStockReportGenerator):
    """Generateur de rapport d'audit des mouvements de stock"""
    
    def __init__(self, user, location_id=None, date_debut=None, date_fin=None,
                 type_mvt=None, famille_id=None):
        super().__init__(user, location_id)
        self.location_id = location_id
        self.date_debut = date_debut
        self.date_fin = date_fin
        self.type_mvt = type_mvt
        self.famille_id = famille_id
        self.report_title = "Audit des Mouvements"
    
    def generate(self):
        doc = SimpleDocTemplate(
            self.buffer,
            pagesize=landscape(A4),
            rightMargin=1.5*cm,
            leftMargin=1.5*cm,
            topMargin=marge_haute(),
            bottomMargin=3.4*cm
        )
        
        elements = []
        
        # Titre
        elements.append(Paragraph("RAPPORT D'AUDIT DES MOUVEMENTS", self.styles['ReportTitle']))
        
        periode = ""
        if self.date_debut and self.date_fin:
            periode = f"Periode: du {self.date_debut.strftime('%d/%m/%Y')} au {self.date_fin.strftime('%d/%m/%Y')}"
        elif self.date_debut:
            periode = f"A partir du {self.date_debut.strftime('%d/%m/%Y')}"
        elif self.date_fin:
            periode = f"Jusqu'au {self.date_fin.strftime('%d/%m/%Y')}"
        else:
            periode = "Tous les mouvements"
        
        elements.append(Paragraph(periode, self.styles['SubTitle']))
        elements.append(Spacer(1, 0.5*cm))
        
        # Recuperer les donnees
        queryset = Fmvts.objects.all()
        if self.location_id:
            queryset = queryset.filter(location_id=self.location_id)
        if self.date_debut:
            date_str = self.date_debut.strftime('%Y%m%d')
            queryset = queryset.filter(ndatemvt__gte=int(date_str))
        if self.date_fin:
            date_str = self.date_fin.strftime('%Y%m%d')
            queryset = queryset.filter(ndatemvt__lte=int(date_str))
        if self.type_mvt:
            queryset = queryset.filter(ajustement_id=self.type_mvt)
        if self.famille_id:
            queryset = queryset.filter(article__famille_id=self.famille_id)
        
        queryset = queryset.order_by('-datemvt')[:500]
        
        # Tableau
        data = [['Date', 'Type', 'Article', 'Entree', 'Sortie',
                 'Document', 'Reference / motif', 'Utilisateur']]

        total_entrees = 0
        total_sorties = 0

        # LIBELLÉS DES TYPES : le code seul (« ACH », « ENTD ») ne dit rien à
        # un lecteur. Le référentiel `Fajustement` porte la désignation ; on
        # retombe sur le code pour un type qui n'y figurerait pas encore.
        libelles_ajustement = dict(
            Fajustement.objects.values_list('ajustement', 'designation'))

        for mvt in queryset:
            entree = mvt.qte_entree or 0
            sortie = mvt.qte_sortie or 0
            total_entrees += entree
            total_sorties += sortie

            # Gérer le cas où datemvt est une chaîne ou un objet datetime
            if mvt.datemvt:
                if hasattr(mvt.datemvt, 'strftime'):
                    date_str = mvt.datemvt.strftime('%d/%m/%Y')
                else:
                    date_str = str(mvt.datemvt)
            else:
                date_str = '-'

            # RÉFÉRENCE / MOTIF (tâche 126) : pour une entrée directe, c'est le
            # motif saisi ; pour une entrée par commande, le numéro de série de
            # livraison qui rattache le mouvement à sa commande.
            reference = (mvt.description or mvt.reference
                         or mvt.requisition or '-')

            data.append([
                date_str,
                (LIBELLES_MOUVEMENTS_DICT.get(mvt.ajustement_id)
                 or libelles_ajustement.get(mvt.ajustement_id)
                 or mvt.ajustement_id or '-'),
                (mvt.article.designation if mvt.article else '-')[:25],
                f"{entree:.2f}" if entree > 0 else '-',
                f"{sortie:.2f}" if sortie > 0 else '-',
                mvt.document or '-',
                str(reference)[:30],
                mvt.codeuser.nom_affiche if mvt.codeuser else '-'
            ])

        # Ligne totaux audit
        data.append(['', 'TOTAUX', '', f"{total_entrees:.2f}",
                     f"{total_sorties:.2f}", '', '', ''])

        if len(data) > 2:
            table = Table(data, colWidths=[2.3*cm, 2.6*cm, 6*cm, 2*cm, 2*cm,
                                           2.6*cm, 3.5*cm, 2.5*cm])
            table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), THEME_ACCENT),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                ('ALIGN', (0, 0), (-1, 0), 'CENTER'),
                ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                ('FONTSIZE', (0, 0), (-1, 0), 9),
                ('BOTTOMPADDING', (0, 0), (-1, 0), 6),
                ('FONTSIZE', (0, 1), (-1, -1), 8),
                ('ALIGN', (3, 1), (4, -1), 'RIGHT'),
                ('GRID', (0, 0), (-1, -2), 0.5, colors.grey),
                ('ROWBACKGROUNDS', (0, 1), (-1, -2), [colors.white, THEME_LIGHT]),
                ('BACKGROUND', (0, -1), (-1, -1), THEME_SUCCESS),
                ('TEXTCOLOR', (0, -1), (-1, -1), colors.white),
                ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
            ]))
            elements.append(table)
        else:
            elements.append(Paragraph("Aucun mouvement trouve.", self.styles['Normal']))
        
        elements.append(Spacer(1, 0.5*cm))
        footer_text = f"Total mouvements: {queryset.count()} | Genere le {datetime.now().strftime('%d/%m/%Y a %H:%M')}"
        elements.append(Paragraph(footer_text, self.styles['Footer']))
        
        doc.build(elements, onFirstPage=self._header_footer, onLaterPages=self._header_footer)
        self.buffer.seek(0)
        return self.buffer


class RapportComptableReportGenerator(BaseStockReportGenerator):
    """Generateur de rapport comptable - Synthese financiere"""
    
    def __init__(self, user, location_id=None, date_debut=None, date_fin=None):
        super().__init__(user, location_id)
        self.date_debut = date_debut
        self.date_fin = date_fin
        self.report_title = "Rapport Comptable"
    
    def generate(self):
        doc = SimpleDocTemplate(
            self.buffer,
            pagesize=A4,
            rightMargin=2*cm,
            leftMargin=2*cm,
            topMargin=marge_haute(),
            bottomMargin=3.4*cm
        )
        
        elements = []
        
        # Titre
        elements.append(Paragraph("RAPPORT COMPTABLE", self.styles['ReportTitle']))
        
        periode = ""
        if self.date_debut and self.date_fin:
            periode = f"Periode: du {self.date_debut.strftime('%d/%m/%Y')} au {self.date_fin.strftime('%d/%m/%Y')}"
        else:
            periode = "Rapport global"
        
        elements.append(Paragraph(periode, self.styles['SubTitle']))
        elements.append(Spacer(1, 1*cm))
        
        # Recuperer les donnees de caisse
        caisse_qs = Caisse.objects.all()
        if hasattr(Caisse.objects, 'for_user_sirccussal'):
            caisse_qs = Caisse.objects.for_user_sirccussal(self.user)
        if self.date_debut:
            caisse_qs = caisse_qs.filter(date_op__gte=self.date_debut)
        if self.date_fin:
            caisse_qs = caisse_qs.filter(date_op__lte=self.date_fin)
        
        total_entrees = caisse_qs.filter(type_operation='ENTREE').aggregate(
            total=Sum('montant_dollars'))['total'] or 0
        total_sorties = caisse_qs.filter(type_operation='SORTIE').aggregate(
            total=Sum('montant_dollars'))['total'] or 0
        solde = total_entrees - total_sorties
        
        # Section Caisse
        elements.append(Paragraph("1. SYNTHESE CAISSE", self.styles['SectionTitle']))
        elements.append(Spacer(1, 0.3*cm))
        
        caisse_data = [
            ['Rubrique', 'Montant (USD)'],
            ['Total Entrees', f"{total_entrees:,.2f}"],
            ['Total Sorties', f"{total_sorties:,.2f}"],
            ['Solde', f"{solde:,.2f}"]
        ]
        
        table = Table(caisse_data, colWidths=[10*cm, 5*cm])
        table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), THEME_PRIMARY),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('ALIGN', (1, 0), (1, -1), 'RIGHT'),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.grey),
            ('BACKGROUND', (0, -1), (-1, -1), THEME_SUCCESS if solde >= 0 else THEME_DANGER),
            ('TEXTCOLOR', (0, -1), (-1, -1), colors.white),
            ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
        ]))
        elements.append(table)
        elements.append(Spacer(1, 1*cm))
        
        # Section Stock
        elements.append(Paragraph("2. VALORISATION STOCK", self.styles['SectionTitle']))
        elements.append(Spacer(1, 0.3*cm))
        
        articles = Farticle.objects.all()
        valeur_stock = sum((a.quantitee or 0) * (a.prix_achat or 0) for a in articles)
        nb_articles = articles.count()
        
        stock_data = [
            ['Rubrique', 'Valeur'],
            ['Nombre de produits', f"{nb_articles}"],
            ['Valeur totale du stock', f"{valeur_stock:,.2f} USD"]
        ]
        
        table2 = Table(stock_data, colWidths=[10*cm, 5*cm])
        table2.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), THEME_INFO),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('ALIGN', (1, 0), (1, -1), 'RIGHT'),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.grey),
        ]))
        elements.append(table2)
        elements.append(Spacer(1, 1*cm))
        
        # Section Activite Medicale
        elements.append(Paragraph("3. ACTIVITE MEDICALE", self.styles['SectionTitle']))
        elements.append(Spacer(1, 0.3*cm))
        
        consult_count = Consultation.objects.count()
        patient_count = Patient.objects.count()
        exam_count = ExamEffectuez.objects.count()
        transfert_count = Transfert.objects.count()
        
        activite_data = [
            ['Rubrique', 'Nombre'],
            ['Total patients', f"{patient_count}"],
            ['Consultations', f"{consult_count}"],
            ['Examens effectues', f"{exam_count}"],
            ['Transferts', f"{transfert_count}"]
        ]
        
        table3 = Table(activite_data, colWidths=[10*cm, 5*cm])
        table3.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), THEME_SECONDARY),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('ALIGN', (1, 0), (1, -1), 'RIGHT'),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.grey),
        ]))
        elements.append(table3)
        
        elements.append(Spacer(1, 1*cm))
        footer_text = f"Genere le {datetime.now().strftime('%d/%m/%Y a %H:%M')}"
        elements.append(Paragraph(footer_text, self.styles['Footer']))
        
        doc.build(elements, onFirstPage=self._header_footer, onLaterPages=self._header_footer)
        self.buffer.seek(0)
        return self.buffer


class RapportVentesReportGenerator(BaseStockReportGenerator):
    """Rapport des ventes — INTERNES et EXTERNES, filtres origine/catégorie.

    DEUX SOURCES AUTORITAIRES, jamais une troisième table de synthèse :

      * VENTES INTERNES : les lignes d'ordonnance `etatbesoin` de la pharmacie,
        valorisées au prix de vente de l'article et à la quantité RÉELLEMENT
        délivrée (`qteliv`) ;
      * VENTES EXTERNES : les documents `VenteExterne` validés, non annulés,
        avec leurs totaux figés en USD et en CDF.

    Une ligne d'ordonnance et une vente externe ne sont jamais additionnées
    dans la même ligne : elles restent deux tableaux distincts, avec leurs
    propres totaux. Les filtres s'appliquent au patient de chaque source.
    """

    LOCATION_PHARMACIE = 'PHARMACIE'

    def __init__(self, user, location_id=None, date_debut=None, date_fin=None,
                 origine=None, categorie_id=None, patient_id=None,
                 medecin_id=None):
        super().__init__(user, location_id)
        self.location_id = location_id
        self.date_debut = date_debut
        self.date_fin = date_fin
        self.origine = (origine or '').strip().upper()
        if self.origine not in ('INTERNE', 'EXTERNE'):
            self.origine = ''
        self.categorie_id = (str(categorie_id).strip()
                             if categorie_id is not None else '')
        self.patient_id = str(patient_id or '').strip()
        self.medecin_id = str(medecin_id or '').strip()
        self.report_title = "Rapport des Ventes"

    def _societe(self, qs, champ='sirccussal'):
        if getattr(self.user, 'surcu_id', None):
            return qs.filter(
                Q(**{champ + '__in': succursales_accessibles(self.user)})
                | Q(**{champ + '__isnull': True}))
        return qs

    def _categorie(self, qs, prefixe='patient'):
        if not self.categorie_id:
            return qs
        champ = '%s__categorie_malade' % prefixe
        if self.categorie_id == 'none':
            return qs.filter(**{champ + '__isnull': True})
        try:
            return qs.filter(**{champ + '_id': int(self.categorie_id)})
        except (TypeError, ValueError):
            return qs

    def _patient(self, qs):
        if not self.patient_id:
            return qs
        try:
            return qs.filter(patient_id=int(self.patient_id))
        except (TypeError, ValueError):
            return qs

    def _medecin(self, qs):
        if not self.medecin_id:
            return qs
        try:
            return qs.filter(consultation__medecin_id=int(self.medecin_id))
        except (TypeError, ValueError):
            return qs

    def _dates_ordonnance(self, qs):
        if self.date_debut:
            qs = qs.filter(dateop__gte=self.date_debut)
        if self.date_fin:
            qs = qs.filter(dateop__lte=self.date_fin)
        return qs

    def _dates_vente(self, qs):
        if self.date_debut:
            qs = qs.filter(created_at__date__gte=self.date_debut)
        if self.date_fin:
            qs = qs.filter(created_at__date__lte=self.date_fin)
        return qs

    def _titre_periode(self):
        if self.date_debut and self.date_fin:
            return ("Periode: du %s au %s" % (
                self.date_debut.strftime('%d/%m/%Y'),
                self.date_fin.strftime('%d/%m/%Y')))
        if self.date_debut:
            return "A partir du %s" % self.date_debut.strftime('%d/%m/%Y')
        if self.date_fin:
            return "Jusqu'au %s" % self.date_fin.strftime('%d/%m/%Y')
        return "Toutes les ventes"

    def _tableau(self, entetes, lignes, ratios, couleur):
        table = Table([entetes] + lignes,
                      colWidths=[self.width * r for r in ratios],
                      repeatRows=1)
        table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), couleur),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('ALIGN', (0, 0), (-1, 0), 'CENTER'),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, 0), 8),
            ('BOTTOMPADDING', (0, 0), (-1, 0), 6),
            ('FONTSIZE', (0, 1), (-1, -1), 7),
            ('ALIGN', (1, 1), (-1, -1), 'RIGHT'),
            ('GRID', (0, 0), (-1, -1), 0.4, colors.grey),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1),
             [colors.white, THEME_LIGHT]),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('LEFTPADDING', (0, 0), (-1, -1), 3),
            ('RIGHTPADDING', (0, 0), (-1, -1), 3),
        ]))
        return table

    def generate(self):
        doc = SimpleDocTemplate(
            self.buffer,
            pagesize=landscape(A4),
            rightMargin=1.2*cm,
            leftMargin=1.2*cm,
            topMargin=marge_haute(),
            bottomMargin=3.4*cm
        )

        elements = [
            Paragraph("RAPPORT DES VENTES", self.styles['ReportTitle']),
            Paragraph(self._titre_periode(), self.styles['SubTitle']),
        ]
        filtres = []
        if self.origine:
            filtres.append("Origine: %s" % self.origine.title())
        if self.categorie_id:
            if self.categorie_id == 'none':
                filtres.append("Categorie patient: non renseignee")
            else:
                categorie = CategorieMalade.objects.filter(
                    id=self.categorie_id).first()
                if categorie:
                    filtres.append("Categorie patient: %s"
                                   % (categorie.designation or '-'))
        if self.patient_id:
            patient = Patient.objects.filter(id=self.patient_id).first()
            if patient:
                filtres.append("Patient: %s" % (patient.nom or '-'))
        if self.medecin_id:
            medecin = Medecin.objects.filter(id=self.medecin_id).first()
            if medecin:
                filtres.append("Medecin: %s" % (medecin.Nom or '-'))
        if filtres:
            elements.append(Paragraph(" | ".join(filtres),
                                      self.styles['SubTitle']))
        elements.append(Spacer(1, 0.4*cm))

        total_usd = 0.0
        total_cdf = 0.0
        sections = 0

        # VENTES INTERNES
        if self.origine != 'EXTERNE':
            qs = (etatbesoin.objects
                  .filter(locationfour_id=self.LOCATION_PHARMACIE,
                          qteliv__gt=0)
                  .select_related('article', 'patient', 'sirccussal'))
            qs = self._societe(qs)
            qs = self._categorie(qs)
            qs = self._patient(qs)
            qs = self._medecin(qs)
            qs = self._dates_ordonnance(qs)
            qs = qs.order_by('dateop', 'code', 'id')

            lignes_interne = []
            sous_total_usd = 0.0
            sous_total_cdf = 0.0
            for ligne in qs:
                qte = float(ligne.qteliv or 0)
                if qte <= 0:
                    continue
                article = ligne.article
                pu_usd = float(getattr(article, 'prix_vente', 0) or 0)
                pu_cdf = float(getattr(article, 'prix_vente_cdf', 0) or 0)
                montant_usd = qte * pu_usd
                montant_cdf = qte * pu_cdf
                sous_total_usd += montant_usd
                sous_total_cdf += montant_cdf
                patient = ligne.patient
                categorie = (patient.categorie_affichage
                             if patient else 'Non renseignee')
                lignes_interne.append([
                    ligne.dateop.strftime('%d/%m/%Y') if ligne.dateop else '-',
                    (patient.nom if patient else '-')[:24],
                    categorie[:22],
                    (article.designation if article else '-')[:24],
                    '%.2f' % qte,
                    '%.2f' % pu_usd,
                    '%.2f' % montant_usd,
                    '%.2f' % pu_cdf,
                    '%.2f' % montant_cdf,
                ])
            total_usd += sous_total_usd
            total_cdf += sous_total_cdf
            sections += 1
            elements.append(Paragraph(
                "VENTES INTERNES - ORDONNANCES DELIVREES",
                self.styles['SectionTitle']))
            if lignes_interne:
                lignes_interne.append([
                    '', '', '', 'TOTAL',
                    '', '', '%.2f' % sous_total_usd,
                    '', '%.2f' % sous_total_cdf,
                ])
                elements.append(self._tableau(
                    ['Date', 'Patient', 'Categorie', 'Produit',
                     'Qte livree', 'PU USD', 'Total USD', 'PU CDF',
                     'Total CDF'],
                    lignes_interne,
                    [0.10, 0.14, 0.12, 0.14, 0.08, 0.08, 0.09,
                     0.08, 0.08],
                    THEME_SUCCESS))
            else:
                elements.append(Paragraph(
                    "Aucune vente interne pour ces filtres.",
                    self.styles['Normal']))
            elements.append(Spacer(1, 0.4*cm))

        # VENTES EXTERNES
        if self.origine != 'INTERNE':
            qs = VenteExterne.objects.filter(annulee=False).select_related(
                'patient', 'sirccussal')
            qs = self._societe(qs)
            qs = self._categorie(qs)
            qs = self._patient(qs)
            qs = self._dates_vente(qs)
            qs = qs.order_by('created_at', 'id')

            lignes_externe = []
            sous_total_usd = 0.0
            sous_total_cdf = 0.0
            for vente in qs:
                montant_usd = float(vente.total_usd or 0)
                montant_cdf = float(vente.total_cdf or 0)
                sous_total_usd += montant_usd
                sous_total_cdf += montant_cdf
                patient = vente.patient
                categorie = (patient.categorie_affichage
                             if patient else 'Non renseignee')
                lignes_externe.append([
                    vente.created_at.strftime('%d/%m/%Y')
                    if vente.created_at else '-',
                    (vente.reference or '-')[:20],
                    (patient.nom if patient else vente.acheteur_nom or '-')[:24],
                    categorie[:22],
                    '%.2f' % montant_usd,
                    '%.2f' % montant_cdf,
                    vente.devise_paiement or '-',
                    '%.2f' % float(vente.montant_paye or 0),
                ])
            total_usd += sous_total_usd
            total_cdf += sous_total_cdf
            sections += 1
            elements.append(Paragraph(
                "VENTES EXTERNES - DOCUMENTS VALIDES",
                self.styles['SectionTitle']))
            if lignes_externe:
                lignes_externe.append([
                    '', '', '', 'TOTAL', '%.2f' % sous_total_usd,
                    '%.2f' % sous_total_cdf, '', '',
                ])
                elements.append(self._tableau(
                    ['Date', 'Reference', 'Patient / Acheteur', 'Categorie',
                     'Total USD', 'Total CDF', 'Devise', 'Paye'],
                    lignes_externe,
                    [0.11, 0.12, 0.24, 0.16, 0.12, 0.12, 0.06, 0.07],
                    THEME_PRIMARY))
            else:
                elements.append(Paragraph(
                    "Aucune vente externe pour ces filtres.",
                    self.styles['Normal']))
            elements.append(Spacer(1, 0.4*cm))

        if sections == 0:
            elements.append(Paragraph("Aucune vente trouvee.",
                                      self.styles['Normal']))

        elements.append(Spacer(1, 0.3*cm))
        elements.append(Paragraph(
            "TOTAL GENERAL - USD: %.2f | CDF: %.2f | Genere le %s" % (
                total_usd, total_cdf,
                datetime.now().strftime('%d/%m/%Y a %H:%M')),
            self.styles['Footer']))

        doc.build(elements, onFirstPage=self._header_footer,
                  onLaterPages=self._header_footer)
        self.buffer.seek(0)
        return self.buffer


class RapportAchatsReportGenerator(BaseStockReportGenerator):
    """Generateur de rapport des achats"""
    
    def __init__(self, user, location_id=None, date_debut=None, date_fin=None):
        super().__init__(user, location_id)
        self.location_id = location_id
        self.date_debut = date_debut
        self.date_fin = date_fin
        self.report_title = "Rapport des Achats"
    
    def generate(self):
        doc = SimpleDocTemplate(
            self.buffer,
            pagesize=landscape(A4),
            rightMargin=1.5*cm,
            leftMargin=1.5*cm,
            topMargin=marge_haute(),
            bottomMargin=3.4*cm
        )
        
        elements = []
        
        # Titre
        elements.append(Paragraph("RAPPORT DES ACHATS", self.styles['ReportTitle']))
        
        periode = ""
        if self.date_debut and self.date_fin:
            periode = f"Periode: du {self.date_debut.strftime('%d/%m/%Y')} au {self.date_fin.strftime('%d/%m/%Y')}"
        else:
            periode = "Tous les achats"
        
        elements.append(Paragraph(periode, self.styles['SubTitle']))
        elements.append(Spacer(1, 0.5*cm))
        
        # Recuperer les achats (mouvements de type ACH)
        queryset = Fmvts.objects.filter(ajustement_id='ACH')
        if self.location_id:
            queryset = queryset.filter(location_id=self.location_id)
        if self.date_debut:
            date_str = self.date_debut.strftime('%Y%m%d')
            queryset = queryset.filter(ndatemvt__gte=int(date_str))
        if self.date_fin:
            date_str = self.date_fin.strftime('%Y%m%d')
            queryset = queryset.filter(ndatemvt__lte=int(date_str))
        
        queryset = queryset.order_by('-datemvt')[:500]
        
        # Tableau
        data = [['Date', 'Article', 'Quantite', 'Prix Unit.', 'Total', 'Fournisseur']]
        
        total_achats = 0
        for mvt in queryset:
            qte = mvt.qteunit_entree or mvt.qte_entree or 0
            prix = mvt.prix_achat or 0
            total = qte * prix
            total_achats += total
            
            # Gérer le cas où datemvt est une chaîne ou un objet datetime
            if mvt.datemvt:
                if hasattr(mvt.datemvt, 'strftime'):
                    date_str = mvt.datemvt.strftime('%d/%m/%Y')
                else:
                    date_str = str(mvt.datemvt)
            else:
                date_str = '-'
            
            data.append([
                date_str,
                (mvt.article.designation if mvt.article else '-')[:30],
                f"{qte:.2f}",
                f"{prix:.2f}",
                f"{total:.2f}",
                mvt.tiers.nompostnom[:20] if mvt.tiers else '-'
            ])
        
        # Ligne total achats
        data.append(['', '', '', 'TOTAL:', f"{total_achats:.2f} USD", ''])
        
        if len(data) > 2:
            table = Table(data, colWidths=[2.5*cm, 8*cm, 2*cm, 2.5*cm, 3*cm, 4*cm])
            table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), THEME_DANGER),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                ('ALIGN', (0, 0), (-1, 0), 'CENTER'),
                ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                ('FONTSIZE', (0, 0), (-1, 0), 9),
                ('BOTTOMPADDING', (0, 0), (-1, 0), 6),
                ('FONTSIZE', (0, 1), (-1, -1), 8),
                ('ALIGN', (2, 1), (4, -1), 'RIGHT'),
                ('GRID', (0, 0), (-1, -2), 0.5, colors.grey),
                ('ROWBACKGROUNDS', (0, 1), (-1, -2), [colors.white, THEME_LIGHT]),
                ('BACKGROUND', (0, -1), (-1, -1), THEME_PRIMARY),
                ('TEXTCOLOR', (0, -1), (-1, -1), colors.white),
                ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
            ]))
            elements.append(table)
        else:
            elements.append(Paragraph("Aucun achat trouve.", self.styles['Normal']))
        
        elements.append(Spacer(1, 0.5*cm))
        footer_text = f"Total achats: {queryset.count()} | Genere le {datetime.now().strftime('%d/%m/%Y a %H:%M')}"
        elements.append(Paragraph(footer_text, self.styles['Footer']))
        
        doc.build(elements, onFirstPage=self._header_footer, onLaterPages=self._header_footer)
        self.buffer.seek(0)
        return self.buffer


# ============================================================================
# VUES POUR LES RAPPORTS
# ============================================================================

@login_required
def generate_inventaire_theorique(request):
    """Genere le rapport d'inventaire theorique PDF"""
    location_id = request.session.get('idlocationuser')
    date_op = request.GET.get('date_op') or request.POST.get('dateop')
    date_debut = request.GET.get('date_debut')
    date_fin = request.GET.get('date_fin')
    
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
    
    generator = InventaireTheoriqueReportGenerator(request.user, location_id, date_op, date_debut_obj, date_fin_obj)
    pdf_buffer = generator.generate()
    
    response = HttpResponse(content_type='application/pdf')
    filename = f"Inventaire_Theorique_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
    response['Content-Disposition'] = f'inline; filename="{filename}"'
    response.write(pdf_buffer.getvalue())
    
    return response


@login_required
def generate_inventaire_theorique_valorise(request):
    """Genere le rapport d'inventaire theorique valorise PDF"""
    location_id = request.session.get('idlocationuser')
    date_op = request.GET.get('date_op') or request.POST.get('dateop')
    date_debut = request.GET.get('date_debut')
    date_fin = request.GET.get('date_fin')
    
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
    
    generator = InventaireTheoriqueValoriseReportGenerator(request.user, location_id, date_op, date_debut_obj, date_fin_obj)
    pdf_buffer = generator.generate()
    
    response = HttpResponse(content_type='application/pdf')
    filename = f"Inventaire_Valorise_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
    response['Content-Disposition'] = f'inline; filename="{filename}"'
    response.write(pdf_buffer.getvalue())
    
    return response


@login_required
def generate_liste_produits_pdf(request):
    """Genere le rapport liste des produits PDF"""
    location_id = request.session.get('idlocationuser')
    famille_id = request.GET.get('famille')
    classe_id = request.GET.get('classe')
    date_debut = request.GET.get('date_debut')
    date_fin = request.GET.get('date_fin')
    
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
    
    generator = ListeProduitsReportGenerator(request.user, location_id, famille_id, classe_id, date_debut_obj, date_fin_obj)
    pdf_buffer = generator.generate()
    
    response = HttpResponse(content_type='application/pdf')
    filename = f"Liste_Produits_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
    response['Content-Disposition'] = f'inline; filename="{filename}"'
    response.write(pdf_buffer.getvalue())
    
    return response


@login_required
def generate_audit_mouvements(request):
    """Genere le rapport d'audit des mouvements PDF"""
    location_id = request.session.get('idlocationuser')
    date_debut = request.GET.get('date_debut')
    date_fin = request.GET.get('date_fin')
    type_mvt = request.GET.get('type_mvt')
    famille_id = request.GET.get('famille')
    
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
    
    generator = AuditMouvementsReportGenerator(
        request.user, location_id, date_debut_obj, date_fin_obj, type_mvt
    )
    pdf_buffer = generator.generate()
    
    response = HttpResponse(content_type='application/pdf')
    filename = f"Audit_Mouvements_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
    response['Content-Disposition'] = f'inline; filename="{filename}"'
    response.write(pdf_buffer.getvalue())
    
    return response


@login_required
def generate_rapport_comptable(request):
    """Genere le rapport comptable PDF"""
    location_id = request.session.get('idlocationuser')
    date_debut = request.GET.get('date_debut')
    date_fin = request.GET.get('date_fin')
    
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
    
    generator = RapportComptableReportGenerator(request.user, location_id, date_debut_obj, date_fin_obj)
    pdf_buffer = generator.generate()
    
    response = HttpResponse(content_type='application/pdf')
    filename = f"Rapport_Comptable_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
    response['Content-Disposition'] = f'inline; filename="{filename}"'
    response.write(pdf_buffer.getvalue())
    
    return response


def _categories_patients(user):
    """Catégories réellement présentes, pour le filtre du rapport."""
    qs = CategorieMalade.objects.all()
    if getattr(user, 'surcu_id', None):
        qs = qs.filter(
            Q(sirccussal__in=succursales_accessibles(user))
            | Q(sirccussal__isnull=True))
    return (qs.exclude(designation__isnull=True)
            .exclude(designation='').order_by('designation'))


@login_required
def generate_rapport_ventes(request):
    """Genere le rapport des ventes PDF (interne/externe + catégorie)."""
    location_id = request.session.get('idlocationuser')
    date_debut = request.GET.get('date_debut')
    date_fin = request.GET.get('date_fin')
    origine = request.GET.get('origine')
    categorie_id = request.GET.get('categorie')
    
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
    
    generator = RapportVentesReportGenerator(
        request.user, location_id, date_debut_obj, date_fin_obj,
        origine=origine, categorie_id=categorie_id,
        patient_id=request.GET.get('patient'),
        medecin_id=request.GET.get('medecin'))
    pdf_buffer = generator.generate()
    
    response = HttpResponse(content_type='application/pdf')
    filename = f"Rapport_Ventes_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
    response['Content-Disposition'] = f'inline; filename="{filename}"'
    response.write(pdf_buffer.getvalue())
    
    return response


@login_required
def generate_rapport_achats(request):
    """Genere le rapport des achats PDF"""
    location_id = request.session.get('idlocationuser')
    date_debut = request.GET.get('date_debut')
    date_fin = request.GET.get('date_fin')
    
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
    
    generator = RapportAchatsReportGenerator(request.user, location_id, date_debut_obj, date_fin_obj)
    pdf_buffer = generator.generate()
    
    response = HttpResponse(content_type='application/pdf')
    filename = f"Rapport_Achats_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
    response['Content-Disposition'] = f'inline; filename="{filename}"'
    response.write(pdf_buffer.getvalue())
    
    return response


# ============================================================================
# VUES D'INTERFACE POUR LES FILTRES DE RAPPORTS
# ============================================================================

@login_required
def rapport_liste_produits_view(request):
    """Interface de filtrage pour le rapport liste des produits"""
    context = {
        'titre_rapport': 'Liste des Produits',
        'description_rapport': 'Catalogue complet des produits avec stock et prix',
        'icon_rapport': 'fa fa-cubes',
        'url_generation': reverse('centremedical:liste_produits_pdf'),
        'couleur_primaire': '#4A6FA5',
        'couleur_secondaire': '#2E4A6F',
        'filtres_supplementaires': [
            {'name': 'famille', 'label': 'Famille de produit', 'type': 'select',
             'options': [{'value': f.famille, 'label': f.designation}
                         for f in Ffamilles.objects.all().order_by('designation')]},
            {'name': 'classe', 'label': 'Classe de produit', 'type': 'select',
             'options': [{'value': c.classe, 'label': c.designation}
                         for c in Fclasse.objects.all().order_by('designation')]},
        ],
    }
    return render(request, 'CentreMedical/rapport_stock_filter.html', context)


@login_required
def rapport_inventaire_theorique_view(request):
    """Interface de filtrage pour le rapport inventaire theorique"""
    context = {
        'titre_rapport': 'Inventaire Theorique',
        'description_rapport': 'Liste des produits avec quantites theoriques en stock',
        'icon_rapport': 'fa fa-clipboard',
        'url_generation': reverse('centremedical:inventaire_theorique_pdf'),
        'couleur_primaire': '#17A2B8',
        'couleur_secondaire': '#0D6E7D',
    }
    return render(request, 'CentreMedical/rapport_stock_filter.html', context)


@login_required
def rapport_inventaire_valorise_view(request):
    """Interface de filtrage pour le rapport inventaire valorise"""
    context = {
        'titre_rapport': 'Inventaire Theorique Valorise',
        'description_rapport': 'Inventaire avec valorisation en USD (quantite x prix achat)',
        'icon_rapport': 'fa fa-dollar',
        'url_generation': reverse('centremedical:inventaire_valorise_pdf'),
        'couleur_primaire': '#28A745',
        'couleur_secondaire': '#1E7E34',
    }
    return render(request, 'CentreMedical/rapport_stock_filter.html', context)


@login_required
def rapport_audit_mouvements_view(request):
    """Interface de filtrage pour le rapport audit mouvements"""
    # Recuperer les types de mouvements disponibles
    types_mvt = [{'value': code, 'label': libelle}
                 for code, libelle in LIBELLES_MOUVEMENTS]
    
    context = {
        'titre_rapport': 'Audit des Mouvements',
        'description_rapport': 'Historique detaille des entrees et sorties de stock',
        'icon_rapport': 'fa fa-history',
        'url_generation': reverse('centremedical:audit_mouvements_pdf'),
        'couleur_primaire': '#FFC107',
        'couleur_secondaire': '#D39E00',
        'filtres_supplementaires': [
            {
                'name': 'type_mvt',
                'label': 'Type de mouvement',
                'type': 'select',
                'options': types_mvt
            },
            {
                'name': 'famille',
                'label': 'Catégorie de produit',
                'type': 'select',
                'options': [{'value': f.famille, 'label': f.designation}
                            for f in Ffamilles.objects.all().order_by('designation')]
            }
        ]
    }
    return render(request, 'CentreMedical/rapport_stock_filter.html', context)


@login_required
def rapport_ventes_view(request):
    """Interface de filtrage pour le rapport des ventes.

    TÂCHE 159 — deux axes en plus de la période : l'ORIGINE (ventes internes
    issues des ordonnances, ventes externes) et la CATÉGORIE DE PATIENT. Les
    catégories sont lues dans le référentiel, jamais codées en dur.
    """
    categories = [
        {'value': c.id, 'label': c.designation}
        for c in _categories_patients(request.user)
    ]
    context = {
        'titre_rapport': 'Rapport des Ventes',
        'description_rapport': 'Ventes internes et externes, par période et catégorie de patient',
        'icon_rapport': 'fa fa-shopping-cart',
        'url_generation': reverse('centremedical:rapport_ventes_pdf'),
        'couleur_primaire': '#28A745',
        'couleur_secondaire': '#1E7E34',
        'filtres_supplementaires': [
            {
                'name': 'origine',
                'label': 'Origine de la vente',
                'type': 'select',
                'options': [
                    {'value': 'INTERNE', 'label': 'Ventes internes (ordonnances)'},
                    {'value': 'EXTERNE', 'label': 'Ventes externes'},
                ],
            },
            {
                'name': 'categorie',
                'label': 'Catégorie de patient',
                'type': 'select',
                'options': categories + [
                    {'value': 'none', 'label': 'Non renseignée'},
                ],
            },
            {
                'name': 'patient',
                'label': 'Patient',
                'type': 'select',
                'options': [{'value': p.id, 'label': p.nom}
                            for p in Patient.objects.filter(
                                sirccussal__in=succursales_accessibles(request.user)
                            ).order_by('nom')],
            },
            {
                'name': 'medecin',
                'label': 'Médecin demandeur',
                'type': 'select',
                'options': [{'value': m.id, 'label': m.Nom}
                            for m in Medecin.objects.filter(
                                sirccussal__in=succursales_accessibles(request.user)
                            ).order_by('Nom')],
            },
        ],
    }
    return render(request, 'CentreMedical/rapport_stock_filter.html', context)


@login_required
def rapport_achats_view(request):
    """Interface de filtrage pour le rapport des achats"""
    context = {
        'titre_rapport': 'Rapport des Achats',
        'description_rapport': 'Detail des achats et approvisionnements par periode',
        'icon_rapport': 'fa fa-truck',
        'url_generation': reverse('centremedical:rapport_achats_pdf'),
        'couleur_primaire': '#DC3545',
        'couleur_secondaire': '#BD2130',
    }
    return render(request, 'CentreMedical/rapport_stock_filter.html', context)


@login_required
def rapport_comptable_view(request):
    """Interface de filtrage pour le rapport comptable"""
    context = {
        'titre_rapport': 'Rapport Comptable',
        'description_rapport': 'Synthese financiere: caisse, stock et activite medicale',
        'icon_rapport': 'fa fa-calculator',
        'url_generation': reverse('centremedical:rapport_comptable_pdf'),
        'couleur_primaire': '#6F42C1',
        'couleur_secondaire': '#5A32A3',
    }
    return render(request, 'CentreMedical/rapport_stock_filter.html', context)
