from django.urls import path
from .reports import generate_statistic_report, dashboard
from .views import (
    passage_reception_creer,
    CreationPatient, Consult, list_consultation, GetConsultPatient, InsertDate,
    Pharmacie, getPatient, getfacture, create_examen, examenEffect, GetExamen,
    get_examen_labo, Labo, labo_stats, boncommande, entrestockAvecBonCommande, validerlivraison,
    # TÂCHE 126 — entrée de stock directe (sans commande).
    entree_stock_directe, entree_stock_produit, entree_stock_tableau,
    modifier_entree_stock, entrees_directes_data,
    RapportListeProduit, SaveUpdate, RapportListePatient, create_transfert, Transfert_,
    fac, fac2, ResultExamen, getResultExamen, GetMedecinOrHopital, Transfert_Externe,
    LettreTransfert, BonSortie, updateOrientation, listePatient,
    # TÂCHE 143 — correction d'une affectation non commencée par le Triage.
    modifier_affectation_passage, affectation_passage_detail, Ordonance,
    get_ordonance_details, caisse_view, check_doctor_availability, produit,
    propositions_produits, propositions_produits_pdf,
    imprimer_examen,
    get_patient_from_consultation, get_patient_from_transfert, dossier_patient_view,
    patient_report_preview, patient_history_api, liste_medecins,
    consultation_etapes, valider_etape_consultation, valider_groupe_etapes,
    decisions_therapeutiques,
    # TÂCHE 1426 — antécédents longitudinaux du patient.
    antecedents_patient, antecedent_patient_enregistrer,
    antecedent_patient_modifier, antecedent_patient_supprimer,
    antecedent_patient_restaurer,
    consultations_en_cours, cloturer_consultation, rouvrir_consultation,
    # TÂCHE 145, ÉTAPE 6 — ordonnances validées en pharmacie.
    ordonnances_validees, ordonnance_validee_detail,
    ordonnances_validees_page, consommations_accessoires_page,
    consommation_accessoires_pec, liste_lots_page, lots_data,
    # TÂCHE 145, ÉTAPE 7 — consommations d'accessoires (Prise en charge).
    consommation_accessoire_enregistrer, consommation_accessoire_corriger,
    consommation_accessoire_annuler, consommation_accessoire_valider,
    consommations_valider_groupe,
    consommation_accessoire_refuser, consommations_accessoires,
    consommations_accessoires_stats,
    # TÂCHE 157 — transferts de produits aux services et consommations.
    transferts_service_page, transferts_service_data, stock_produit_pharmacie,
    transfert_service_demander, transfert_service_consommer,
    transferts_pharmacie_page, transferts_pharmacie_data,
    transfert_pharmacie_valider, transfert_pharmacie_refuser,
    # TÂCHE 158 — rapport imprimable des transferts et réquisitions.
    transferts_rapport_page, transferts_rapport_pdf,
    consommations_rapport_page, consommations_rapport_pdf,
    consommations_synthese_page, consommations_synthese_pdf, consommations_synthese_excel,
    transferer_consultation,
    consultations_ouvertes,
    motifs_passage, consultation_detail,
    prescription_context, prescription_infirmieres, prescription_emplacements,
    prescription_produits,
    prescription_creer_produit,
    examens_catalogue, examens_consultation, examens_prescrire,
    examens_modifier, examens_annuler_demande, appliquer_groupe_sanguin,
    examen_creer,
    rapport_labo_pdf,
    labo_examens_patient, labo_historique_validation,
    categorie_examen_creer, examen_modifier,
    type_examen_creer, categorie_type_examen_creer, categorie_demande_creer,
    prescription_enregistrer, imprimer_prescription,
    diagnostique_decision_list, diagnostique_detail, diagnostique_decision_modifier,
    mes_prescriptions, deleguer_prescriptions, prescription_detail,
    prescriptions_ordonnances,
    supervision_prescriptions, supervision_consultations, supervision_examens,
    supervision_transfert_consultation,
    supervision_statistiques, supervision_specialistes, supervision_services,
    affectation_imagerie, mes_examens_affectes, examen_affecte_resultat,
    imagerie_rapport_pdf,
    imagerie_reception, imagerie_reception_patients,
    imagerie_reception_patient_creer, imagerie_reception_patient_modifier,
    imagerie_reception_enregistrer,
    imagerie_reception_historique, imagerie_reception_demande_detail,
    rapports_specialiste, rapports_specialiste_pdf,
    imagerie_reception_demande_modifier,
    affectation_imagerie_lignes, mes_examens_affectes_lignes,
    affectation_imagerie_affecter, evolution_affectation,
    rapport_infirmier_enregistrer, rapports_infirmiers, obs_lignes_moment,
    rapport_infirmier_detail, imprimer_rapport_infirmier
)
from .views_rendez_vous import (rendez_vous_affecter, rendez_vous_annuler,
                                rendez_vous_creer, rendez_vous_data,
                                rendez_vous_modifier, rendez_vous_page)
from .views_inventaire import (inventaire_physique_creer,
                               inventaire_physique_detail,
                               inventaire_physique_enregistrer,
                               inventaire_physique_page,
                               inventaire_physique_pdf,
                               inventaire_physique_valider)
from .labo_stats import labo_rapport
from .views import patients_enregistres, venues_enregistrees
from .views_rapports_financiers import (rapports_financiers_hub, rapport_financier,
                                    rapport_financier_pdf, rapport_financier_excel)
from .views_facturation import (facturation_action_api, facturation_carte_pdf,
                                facturation_page, facture_consultation_recap, facture_recu, paiement_recu,
                                facture_corriger, facture_recu_pdf,
                                facture_thermique)
from .service_reports import (rapport_service_imagerie,
                              rapport_service_imagerie_pdf,
                              rapport_service_labo, rapport_service_labo_pdf)
from .hospital_reports import (hub as rapports_hub,
                               rapport as rapport_service_detail,
                               rapport_pdf as rapport_service_pdf,
                               rapport_excel as rapport_service_excel)
from .views_aptitude import (aptitude_physique,
                             aptitude_physique_enregistrer,
                             aptitude_physique_imprimer,
                             aptitude_physique_valider, medecine_travail,
                             medecine_travail_statistiques,
                             medecine_travail_statistiques_liste,
                             medecine_travail_liste_datatable,
                             medecine_travail_liste_imprimer,
                             medecine_travail_synthese_imprimer,
                             aptitude_rapport_identites,
                             aptitude_rapport_recommandations)
from .views_certificat import (certificat_aptitude_delivrer,
                               certificat_aptitude_imprimer,
                               certificat_aptitude_previsualiser)
from .views_vente_externe import (vente_externe_annuler,
                                  vente_externe_enregistrer,
                                  vente_externe_facture, ventes_externes,
                                  ventes_externes_patients)
from .views_motif import (motif_passage_detail,
                          motif_passage_enregistrer,
                          motifs_passage_creer, motifs_passage_liste)
# TÂCHE 148 — options du champ d'antécédents (réception, triage, PEC).
from .views_antecedent_options import (
    antecedent_option_basculer, antecedent_option_detail,
    antecedent_option_enregistrer, antecedent_option_supprimer,
    antecedent_options_liste, antecedent_options_page)
from .views_traitements import (
    traitements_infirmiers, traitement_infirmier_detail, actes_medicaux_liste,
    ordonnance_soins_enregistrer, ordonnance_soins_imprimer, actes_observation_enregistrer,
    observation_infirmiere_enregistrer,
)
from .views_suivi import (suivi_administration_enregistrer, vue_suivi_jour,
                          suivi_traitements_page, suivi_medecin_page,
                          ligne_traitement_detail)
from .views_signes_vitaux import (feuille_surveillance,
                                  mesure_signes_vitaux_enregistrer,
                                  feuille_surveillance_imprimer,
                                  mesures_consultation_detail)
from .patient_reports import generate_patient_report
from .reports_generator import (
    rapport_produits_view, rapport_produits_generate,
    rapport_catalogue_examens_view, rapport_catalogue_examens_generate,
    rapport_examens_effectues_view, rapport_examens_effectues_generate,
    rapport_malades_view, rapport_malades_generate,
    rapport_patients_view, rapport_patients_generate,
    rapport_consultations_view, rapport_consultations_generate,
    generate_bon_transfert, generate_rapport_caisse
)
from .stock_reports import (
    generate_inventaire_theorique, generate_inventaire_theorique_valorise,
    generate_liste_produits_pdf, generate_audit_mouvements,
    generate_rapport_comptable, generate_rapport_ventes, generate_rapport_achats,
    rapport_liste_produits_view, rapport_inventaire_theorique_view,
    rapport_inventaire_valorise_view, rapport_audit_mouvements_view,
    rapport_ventes_view, rapport_achats_view, rapport_comptable_view
)
from .views_public import reservation_home, reservation_appointment, about_page, hospitals_search, get_featured_hospitals
from .views_datatables import reservations_page, reservations_datatable
from .views_reservations import get_pending_reservations, confirm_reservation, cancel_reservation

app_name = 'centremedical'

urlpatterns = [
    # Espace public (non authentifié)
    path('', reservation_home, name='reservation_home'),
    path('reserver/', reservation_appointment, name='reservation_appointment'),
    path('about/', about_page, name='about'),
    path('reservations/', reservations_page, name='reservations'),
    path('api/hospitals/search/', hospitals_search, name='hospitals_search'),
    path('api/hospitals/featured/', get_featured_hospitals, name='get_featured_hospitals'),
    path('api/reservations/datatable/', reservations_datatable, name='reservations_datatable'),
    
    # Espace authentifié
    path('dashboard', dashboard, name='dashboard'),
    
    # Gestion des réservations (réceptionniste)
    path('api/reservations/pending/', get_pending_reservations, name='get_pending_reservations'),
    path('api/reservations/confirm/', confirm_reservation, name='confirm_reservation'),
    path('api/reservations/cancel/', cancel_reservation, name='cancel_reservation'),
    path('api/doctor-availability/', check_doctor_availability, name='check_doctor_availability'),
    
    path('création/produit', produit, name='createproduit'),
    path('création/patient', CreationPatient, name='createpatient'),
    path('patients-enregistres', patients_enregistres, name='patients_enregistres'),
    path('venues-enregistrees', venues_enregistrees, name='venues_enregistrees'),
    path('création/consultation', Consult, name='consultation'),
    path('liste/consultation', list_consultation, name='list_consultation'),
    path('mes-prescriptions', mes_prescriptions, name='mes_prescriptions'),
    path('mes-prescriptions/deleguer', deleguer_prescriptions,
         name='deleguer_prescriptions'),
    # Tâche 56, §4 : l'espace des prescriptions EXTERNES. Il s'ouvre sur les
    # consultations OUVERTES du médecin — c'est de là qu'on prescrit — puis
    # rappelle ses prescriptions externes, celles qui partent en ordonnance.
    path('prescriptions-ordonnances', prescriptions_ordonnances,
         name='prescriptions_ordonnances'),
    path('prescription/detail', prescription_detail, name='prescription_detail'),
    # Tâche 65 : l'espace « Supervision médecin », en LECTURE SEULE. Réservé
    # aux médecins dont la fiche porte `superviseur=True`, et à une session
    # MÉDECIN ouverte. Le périmètre est la SUCCURSALE du compte : tous les
    # prescripteurs, jamais les autres sites ni les autres sociétés.
    #
    # Les deux vues revalident le droit à chaque appel (`_refus_si_pas_superviseur`) :
    # connaître l'URL ne suffit pas, et masquer le lien de menu ne protège rien.
    path('supervision/prescriptions', supervision_prescriptions,
         name='supervision_prescriptions'),
    path('supervision/consultations', supervision_consultations,
         name='supervision_consultations'),
    path('supervision/consultations/transferer',
         supervision_transfert_consultation,
         name='supervision_transfert_consultation'),
    path('supervision/examens', supervision_examens,
         name='supervision_examens'),
    # Tâche 93 — la synthèse comparative. Elle vient APRÈS les trois rubriques
    # dans l'ordre des URLs comme dans celui des onglets : c'est la lecture
    # d'ensemble, elle se consulte après le détail.
    path('supervision/statistiques', supervision_statistiques,
         name='supervision_statistiques'),
    path('supervision/services', supervision_services,
         name='supervision_services'),
    # Supervision dédiée aux médecins spécialistes de l'imagerie.
    path('supervision/specialistes', supervision_specialistes,
         name='supervision_specialistes'),
    # Tâche 97, §2 — l'affectation des demandes d'imagerie. Deux écrans séparés,
    # parce que ce sont deux métiers : l'affectateur répartit, le spécialiste
    # exécute. Le troisième chemin est l'écriture du résultat par le spécialiste.
    path('imagerie/affectation', affectation_imagerie,
         name='affectation_imagerie'),
    path('imagerie/mes-examens', mes_examens_affectes,
         name='mes_examens_affectes'),
    path('imagerie/resultat', examen_affecte_resultat,
         name='examen_affecte_resultat'),
    path('imagerie/rapport/<int:resultat_id>', imagerie_rapport_pdf,
         name='imagerie_rapport_pdf'),
    # Tâche 98 — les lots du chargement progressif. Deux endpoints séparés parce
    # que les périmètres le sont : l'affectateur voit la société, le spécialiste
    # ne voit que sa fiche. Chacun refait la garde de son écran.
    path('imagerie/affectation/lignes', affectation_imagerie_lignes,
         name='affectation_imagerie_lignes'),
    # Tâche 99, §3 — l'affectation par AJAX : elle RÉPOND au lieu de rediriger,
    # pour que l'écran puisse confirmer ou expliquer sans recharger la page.
    path('imagerie/affectation/affecter', affectation_imagerie_affecter,
         name='affectation_imagerie_affecter'),
    path('imagerie/mes-examens/lignes', mes_examens_affectes_lignes,
         name='mes_examens_affectes_lignes'),
    # Tâche 100, §4 et §5 — le suivi d'avancement des demandes confiées.
    # Entrée SUPPLÉMENTAIRE du menu de l'affectateur, elle ne remplace rien.
    path('imagerie/affectation/evolution', evolution_affectation,
         name='evolution_affectation'),
    # Tâche 151 — réception des patients externes au poste IMAGERIE.
    path('rapports/specialiste', rapports_specialiste,
         name='rapports_specialiste'),
    path('rapports/specialiste/pdf', rapports_specialiste_pdf,
         name='rapports_specialiste_pdf'),
    path('imagerie/reception', imagerie_reception,
         name='imagerie_reception'),
    path('imagerie/reception/patients', imagerie_reception_patients,
         name='imagerie_reception_patients'),
    path('imagerie/reception/patient', imagerie_reception_patient_creer,
         name='imagerie_reception_patient_creer'),
    path('imagerie/reception/patient/modifier', imagerie_reception_patient_modifier,
         name='imagerie_reception_patient_modifier'),
    path('imagerie/reception/enregistrer', imagerie_reception_enregistrer,
         name='imagerie_reception_enregistrer'),
    path('imagerie/reception/historique', imagerie_reception_historique,
         name='imagerie_reception_historique'),
    path('imagerie/reception/demande', imagerie_reception_demande_detail,
         name='imagerie_reception_demande_detail'),
    path('imagerie/reception/demande/modifier',
         imagerie_reception_demande_modifier,
         name='imagerie_reception_demande_modifier'),
    path('rapports-infirmiers', rapports_infirmiers, name='rapports_infirmiers'),
    path('rapport-infirmier/enregistrer', rapport_infirmier_enregistrer, name='rapport_infirmier_enregistrer'),
    path('rapport-infirmier/detail', rapport_infirmier_detail, name='rapport_infirmier_detail'),
    path('rapport-infirmier/imprimer/<int:rapport_id>/', imprimer_rapport_infirmier, name='imprimer_rapport_infirmier'),
    path('observation/lignes-moment', obs_lignes_moment, name='obs_lignes_moment'),
    path('infirmier/traitements', traitements_infirmiers, name='traitements_infirmiers'),
    path('infirmier/actes-medicaux', actes_medicaux_liste, name='actes_medicaux_liste'),
    path('infirmier/actes/observation', actes_observation_enregistrer, name='actes_observation_enregistrer'),
    path('infirmier/ordonnance/soins', ordonnance_soins_enregistrer, name='ordonnance_soins_enregistrer'),
    path('infirmier/ordonnance/soins/<int:ordonnance_id>/imprimer', ordonnance_soins_imprimer, name='ordonnance_soins_imprimer'),
    path('infirmier/traitement/detail', traitement_infirmier_detail, name='traitement_infirmier_detail'),
    path('infirmier/observation/enregistrer', observation_infirmiere_enregistrer, name='observation_enregistrer'),
    path('suivi/administration/enregistrer', suivi_administration_enregistrer, name='suivi_administration_enregistrer'),
    path('suivi/ligne/detail', ligne_traitement_detail, name='ligne_traitement_detail'),
    path('suivi/jour', vue_suivi_jour, name='vue_suivi_jour'),
    path('suivi/traitements', suivi_traitements_page, name='suivi_traitements'),
    path('suivi/medecin', suivi_medecin_page, name='suivi_medecin'),
    path('diagnostiques', diagnostique_decision_list, name='diagnostiques'),
    path('diagnostique/detail', diagnostique_detail, name='diagnostique_detail'),
    path('diagnostique/decision/modifier', diagnostique_decision_modifier, name='diagnostique_decision_modifier'),
    path('getpatient/consult', GetConsultPatient, name='getconsultpatient'),
    path('prescription/context', prescription_context, name='prescription_context'),
    # Le bouton « Voir » des étapes qui proposent un traitement relit les
    # prescriptions de l'ÉPISODE en cours : il se sert de `prescription/context`,
    # qui est le point de service unique de cette lecture (avec le formulaire).
    path('prescription/infirmieres', prescription_infirmieres, name='prescription_infirmieres'),
    path('prescription/emplacements', prescription_emplacements, name='prescription_emplacements'),
    path('prescription/produits', prescription_produits, name='prescription_produits'),
    # Produit absent du catalogue : créé depuis la ligne de prescription, sans
    # quitter la consultation.
    path('prescription/produit/creer', prescription_creer_produit,
         name='prescription_creer_produit'),
    path('prescription/enregistrer', prescription_enregistrer, name='prescription_enregistrer'),
    path('prescription/imprimer/<int:prescription_id>/', imprimer_prescription, name='imprimer_prescription'),
    path('consultation/etapes', consultation_etapes, name='consultation_etapes'),
    path('consultation/etape/valider', valider_etape_consultation, name='valider_etape'),
    path('consultation/etapes/valider-groupe', valider_groupe_etapes,
         name='valider_groupe_etapes'),
    # TÂCHE 1426 — le dossier d'antécédents est CELUI DU PATIENT : ces cinq
    # points d'accès ne créent pas un circuit par consultation. La consultation
    # ne sert qu'à ouvrir le dossier et à vérifier le périmètre.
    path('consultation/antecedents', antecedents_patient,
         name='consultation_antecedents'),
    path('consultation/antecedents/enregistrer',
         antecedent_patient_enregistrer, name='antecedent_patient_enregistrer'),
    path('consultation/antecedents/modifier',
         antecedent_patient_modifier, name='antecedent_patient_modifier'),
    path('consultation/antecedents/supprimer',
         antecedent_patient_supprimer, name='antecedent_patient_supprimer'),
    path('consultation/antecedents/restaurer',
         antecedent_patient_restaurer, name='antecedent_patient_restaurer'),
    # TÂCHE 148 — OPTIONS DU CHAMP « ANTÉCÉDENTS » : la liste des cases
    # proposées au médecin, gérée depuis la réception, le triage et la prise en
    # charge.
    path('antecedents/options', antecedent_options_page,
         name='antecedent_options'),
    path('antecedents/options/data', antecedent_options_liste,
         name='antecedent_options_data'),
    path('antecedents/options/detail/<int:option_id>',
         antecedent_option_detail, name='antecedent_option_detail'),
    path('antecedents/options/enregistrer', antecedent_option_enregistrer,
         name='antecedent_option_enregistrer'),
    path('antecedents/options/supprimer', antecedent_option_supprimer,
         name='antecedent_option_supprimer'),
    path('antecedents/options/basculer', antecedent_option_basculer,
         name='antecedent_option_basculer'),
    # Tâche 31 / lot 4 : épisodes ouverts, passages patient et clôture explicite.
    path('consultations/en-cours', consultations_en_cours, name='consultations_en_cours'),
    path('consultation/cloturer', cloturer_consultation, name='cloturer_consultation'),
    # Tâche 53 : transfert décidé DEPUIS une étape de consultation (passage
    # simple / clôture + nouvelle consultation / transfert externe).
    path('consultation/transferer', transferer_consultation,
         name='transferer_consultation'),
    # Tâche 40 : rouvrir une consultation clôturée (médecin en charge, motif
    # obligatoire, clôture annulée tracée).
    path('consultation/rouvrir', rouvrir_consultation, name='rouvrir_consultation'),
    path('consultations/ouvertes', consultations_ouvertes, name='consultations_ouvertes'),
    path('consultation/detail', consultation_detail, name='consultation_detail'),

    # ── RENDEZ-VOUS MÉDICAUX (tâche rendez-vous) ─────────────────────────
    # Un seul jeu d'URL pour les trois interfaces : le bouton du traitement de
    # consultation, la page Rendez-vous et l'onglet réception/triage.
    path('rendez-vous', rendez_vous_page, name='rendez_vous'),
    path('rendez-vous/data', rendez_vous_data, name='rendez_vous_data'),
    path('rendez-vous/creer', rendez_vous_creer, name='rendez_vous_creer'),
    path('rendez-vous/modifier', rendez_vous_modifier,
         name='rendez_vous_modifier'),
    path('rendez-vous/annuler', rendez_vous_annuler,
         name='rendez_vous_annuler'),
    path('rendez-vous/affecter', rendez_vous_affecter,
         name='rendez_vous_affecter'),
    # Tâche 117 — la fiche complémentaire de médecine du travail. Elle
    # s'ajoute à la consultation existante ; elle ne crée pas un second
    # circuit de consultation.
    # Hub « Médecine du travail » : consultations + fiches (tâche 120, §2).
    path('medecine-travail', medecine_travail, name='medecine_travail'),
    # Tâche 133 — statistiques du sous-onglet « Statistiques & Synthèse ».
    # JSON uniquement : l'écran ne recharge jamais la page pour filtrer.
    path('medecine-travail/statistiques', medecine_travail_statistiques,
         name='medecine_travail_statistiques'),
    path('medecine-travail/statistiques/liste', medecine_travail_statistiques_liste,
         name='medecine_travail_statistiques_liste'),
    # Tâche 138 — listes détaillées : DataTable et impression complète.
    path('medecine-travail/statistiques/liste/datatable',
         medecine_travail_liste_datatable,
         name='medecine_travail_liste_datatable'),
    path('medecine-travail/statistiques/liste/imprimer',
         medecine_travail_liste_imprimer,
         name='medecine_travail_liste_imprimer'),
    path('medecine-travail/statistiques/imprimer',
         medecine_travail_synthese_imprimer,
         name='medecine_travail_synthese_imprimer'),
    # Tâche 150 — exports d'identités et de recommandations, mêmes filtres.
    path('medecine-travail/statistiques/identites',
         aptitude_rapport_identites,
         name='aptitude_rapport_identites'),
    path('medecine-travail/statistiques/recommandations',
         aptitude_rapport_recommandations,
         name='aptitude_rapport_recommandations'),
    path('aptitude-physique', aptitude_physique, name='aptitude_physique'),
    path('aptitude-physique/enregistrer', aptitude_physique_enregistrer,
         name='aptitude_physique_enregistrer'),
    path('aptitude-physique/valider', aptitude_physique_valider,
         name='aptitude_physique_valider'),
    # Tâche 119 — le rapport imprimable en trois pages.
    path('aptitude-physique/imprimer', aptitude_physique_imprimer,
         name='aptitude_physique_imprimer'),
    # Tâche 121 — le certificat d'aptitude : prévisualisation, délivrance
    # (référence unique + instantané immuable), impression d'un certificat
    # déjà délivré depuis son instantané.
    path('aptitude-physique/certificat/previsualiser',
         certificat_aptitude_previsualiser,
         name='certificat_aptitude_previsualiser'),
    path('aptitude-physique/certificat/delivrer',
         certificat_aptitude_delivrer,
         name='certificat_aptitude_delivrer'),
    path('aptitude-physique/certificat/imprimer',
         certificat_aptitude_imprimer,
         name='certificat_aptitude_imprimer'),
    path('consultation/motifs', motifs_passage, name='motifs_passage'),
    # Tâche 140 — création et gestion des motifs de passage (Réception/Triage).
    path('motifs-passage', motifs_passage_creer,
         name='motifs_passage_creer'),
    path('motifs-passage/liste', motifs_passage_liste,
         name='motifs_passage_liste'),
    path('motifs-passage/enregistrer', motif_passage_enregistrer,
         name='motif_passage_enregistrer'),
    path('motifs-passage/<int:motif_id>', motif_passage_detail,
         name='motif_passage_detail'),
    # Examens paracliniques prescrits depuis la consultation
    path('examens/catalogue', examens_catalogue, name='examens_catalogue'),
    # Examen absent du catalogue : créé depuis la ligne, sans quitter la
    # consultation.
    path('examens/creer', examen_creer, name='examen_creer'),
    # Tâche 75 : créer une sous-catégorie depuis le formulaire de création
    # d'examen, sans quitter la page.
    path('examens/categorie/creer', categorie_examen_creer, name='categorie_examen_creer'),
    # Tâche 75 : Voir | Modifier sur le catalogue — la modification applique les
    # mêmes règles de poste que la création.
    path('examens/modifier', examen_modifier, name='examen_modifier'),
    # Tâche 76, §7 : créer un TYPE d'examen depuis le poste, dans SA famille.
    path('examens/type/creer', type_examen_creer, name='type_examen_creer'),
    # Tâche 108, §1 : créer une CATÉGORIE DE TYPE d'examen, dans SA famille —
    # même mécanisme que le type, dont elle est le classement.
    path('examens/type/categorie/creer', categorie_type_examen_creer,
         name='categorie_type_examen_creer'),
    # Tâche 111 : créer une CATÉGORIE DE DEMANDE (A, B, C…), le classement
    # global d'une prescription de laboratoire.
    path('examens/demande/categorie/creer', categorie_demande_creer,
         name='categorie_demande_creer'),
    path('examens/consultation', examens_consultation, name='examens_consultation'),
    path('examens/prescrire', examens_prescrire, name='examens_prescrire'),
    # Chemin DISTINCT de la modification du CATALOGUE (`examens/modifier`) :
    # deux routes au même chemin laissaient Django servir la première, et le
    # retrait d'une ligne aboutissait à « Examen introuvable ».
    path('examens/demande/modifier', examens_modifier,
         name='examens_modifier'),
    path('examens/annuler', examens_annuler_demande,
         name='examens_annuler_demande'),
    path('examens/groupe-sanguin/appliquer', appliquer_groupe_sanguin,
         name='appliquer_groupe_sanguin'),
    # LA ROUTE « Modifier une demande » A DISPARU AVEC LE MODAL PAR TYPE
    # (tâche 115, §1). Elle rouvrait le modal sur les examens cochés d'un bilan ;
    # le médecin sélectionnant désormais les examens un par un, la correction se
    # fait sur la ligne elle-même, avant l'enregistrement. Aucune route ne
    # subsiste sans écran pour l'appeler.
    path('consultation/decisions', decisions_therapeutiques, name='decisions_therapeutiques'),
    path('insert/data', InsertDate, name='insertdata'),
    path('pharmatie', Pharmacie, name="pharmatie"),
    # INVENTAIRE PHYSIQUE DE LA PHARMACIE — stock théorique, comptage réel,
    # validation par mouvements `INV`, historique et rapport imprimable.
    path('pharmacie/inventaire-physique', inventaire_physique_page,
         name='inventaire_physique'),
    path('pharmacie/inventaire-physique/creer', inventaire_physique_creer,
         name='inventaire_physique_creer'),
    path('pharmacie/inventaire-physique/<int:pk>', inventaire_physique_detail,
         name='inventaire_physique_detail'),
    path('pharmacie/inventaire-physique/enregistrer',
         inventaire_physique_enregistrer,
         name='inventaire_physique_enregistrer'),
    path('pharmacie/inventaire-physique/valider',
         inventaire_physique_valider,
         name='inventaire_physique_valider'),
    path('pharmacie/inventaire-physique/<int:pk>/pdf',
         inventaire_physique_pdf, name='inventaire_physique_pdf'),
    # Tâche 134 — VENTES EXTERNES : circuit indépendant des prescriptions.
    # TÂCHE 145, ÉTAPE 6 — interface autonome « Ordonnances validées ».
    path('pharmacie/ordonnances-validees', ordonnances_validees_page,
         name='ordonnances_validees_page'),
    path('pharmacie/ordonnances-validees/data', ordonnances_validees,
         name='ordonnances_validees'),
    path('pharmacie/ordonnances-validees/detail', ordonnance_validee_detail,
         name='ordonnance_validee_detail'),
    # TÂCHE 147 — liste des lots et panier de vente externe.
    path('pharmacie/lots', liste_lots_page, name='liste_lots'),
    path('pharmacie/lots/data', lots_data, name='lots_data'),
    # TÂCHE 146 — interface « Consommation des accessoires » de la Prise en charge.
    path('prise-en-charge/consommation-accessoires',
         consommation_accessoires_pec,
         name='consommation_accessoires_pec'),
    # TÂCHE 145, ÉTAPE 7 — interface autonome des consommations (pharmacie).
    path('pharmacie/consommations', consommations_accessoires_page,
         name='consommations_accessoires_page'),
    path('pharmacie/consommations/data', consommations_accessoires,
         name='consommations_accessoires'),
    path('pharmacie/consommations/enregistrer',
         consommation_accessoire_enregistrer,
         name='consommation_accessoire_enregistrer'),
    path('pharmacie/consommations/corriger',
         consommation_accessoire_corriger,
         name='consommation_accessoire_corriger'),
    path('pharmacie/consommations/valider',
         consommation_accessoire_valider,
         name='consommation_accessoire_valider'),
    path('pharmacie/consommations/valider-groupe',
         consommations_valider_groupe,
         name='consommations_valider_groupe'),
    path('pharmacie/consommations/refuser',
         consommation_accessoire_refuser,
         name='consommation_accessoire_refuser'),
    path('pharmacie/consommations/annuler',
         consommation_accessoire_annuler,
         name='consommation_accessoire_annuler'),
    path('pharmacie/consommations/stats',
         consommations_accessoires_stats,
         name='consommations_accessoires_stats'),
    # TÂCHE 157 — transferts de produits de la pharmacie vers les services.
    path('prise-en-charge/transferts', transferts_service_page,
         name='transferts_service_page'),
    path('prise-en-charge/transferts/data', transferts_service_data,
         name='transferts_service_data'),
    path('prise-en-charge/stock-produit', stock_produit_pharmacie,
         name='stock_produit_pharmacie'),
    path('prise-en-charge/transferts/demander', transfert_service_demander,
         name='transfert_service_demander'),
    path('prise-en-charge/transferts/consommer', transfert_service_consommer,
         name='transfert_service_consommer'),
    path('pharmacie/transferts', transferts_pharmacie_page,
         name='transferts_pharmacie_page'),
    path('pharmacie/transferts/data', transferts_pharmacie_data,
         name='transferts_pharmacie_data'),
    path('pharmacie/transferts/valider', transfert_pharmacie_valider,
         name='transfert_pharmacie_valider'),
    path('pharmacie/transferts/refuser', transfert_pharmacie_refuser,
         name='transfert_pharmacie_refuser'),
    # TÂCHE 158 — rapport imprimable des transferts et réquisitions.
    path('pharmacie/rapports/transferts', transferts_rapport_page,
         name='transferts_rapport_page'),
    path('pharmacie/rapports/transferts/pdf', transferts_rapport_pdf,
         name='transferts_rapport_pdf'),
    path('pharmacie/rapports/consommations', consommations_rapport_page,
         name='consommations_rapport_page'),
    path('pharmacie/rapports/consommations/pdf', consommations_rapport_pdf,
         name='consommations_rapport_pdf'),
    path('pharmacie/rapports/consommations/synthese', consommations_synthese_page,
         name='consommations_synthese_page'),
    path('pharmacie/rapports/consommations/synthese/pdf', consommations_synthese_pdf,
         name='consommations_synthese_pdf'),
    path('pharmacie/rapports/consommations/synthese/excel', consommations_synthese_excel,
         name='consommations_synthese_excel'),
    path('pharmacie/ventes-externes', ventes_externes,
         name='ventes_externes'),
    path('pharmacie/ventes-externes/patients', ventes_externes_patients,
         name='ventes_externes_patients'),
    path('pharmacie/ventes-externes/enregistrer', vente_externe_enregistrer,
         name='vente_externe_enregistrer'),
    path('pharmacie/ventes-externes/<int:vente_id>/annuler',
         vente_externe_annuler, name='vente_externe_annuler'),
    path('pharmacie/ventes-externes/<int:vente_id>/facture',
         vente_externe_facture, name='vente_externe_facture'),
    path('getpatient', getPatient, name="getPatient"),
    path('getfacture', getfacture, name="getfacture"),
    path('examens/creation/', create_examen, name='examen-create'),
    path('examens/prescription/', examenEffect, name='examenEff'),
    path('getexamen', GetExamen, name="getExamen"),
    path('getExamenLabo', get_examen_labo, name="getlabo"),
    # Tâche 74 : examens TERMINÉS d'un patient, pour l'onglet « Patients
    # examinés » du poste courant (laboratoire ou imagerie).
    path('labo/examens-patient', labo_examens_patient, name='labo_examens_patient'),
    path('labo/historique-validation', labo_historique_validation,
         name='labo_historique_validation'),
    path('labo', Labo, name="labo"),
    # TÂCHE 159 — tableau de bord statistique du laboratoire.
    path('labo/statistiques', labo_stats, name='labo_stats'),
    path('labo/statistiques/rapport', labo_rapport, name='labo_rapport'),
    # TÂCHE 159 — rapports de service (laboratoire et imagerie), filtres
    # période / origine / catégorie de patient.
    path('rapport/service/laboratoire', rapport_service_labo,
         name='rapport_service_labo'),
    path('rapport/service/laboratoire/pdf', rapport_service_labo_pdf,
         name='rapport_service_labo_pdf'),
    path('rapport/service/imagerie', rapport_service_imagerie,
         name='rapport_service_imagerie'),
    path('rapport/service/imagerie/pdf', rapport_service_imagerie_pdf,
         name='rapport_service_imagerie_pdf'),
    # TÂCHE 160 — rubrique Rapports des quatre services hospitaliers.
    path('rapports/imagerie', rapports_hub, {'service': 'imagerie'},
         name='rapports_imagerie'),
    path('rapports/laboratoire', rapports_hub, {'service': 'laboratoire'},
         name='rapports_laboratoire'),
    path('rapports/pec', rapports_hub, {'service': 'pec'},
         name='rapports_pec'),
    path('rapports/reception', rapports_hub, {'service': 'reception'},
         name='rapports_reception'),
    path('rapports/<slug:service>/<slug:code>', rapport_service_detail,
         name='rapport_service_detail'),
    path('rapports/<slug:service>/<slug:code>/pdf', rapport_service_pdf,
         name='rapport_service_pdf'),
    path('rapports/<slug:service>/<slug:code>/excel', rapport_service_excel,
         name='rapport_service_excel'),
    path('boncommande', boncommande, name="commande"),
    #path('boncommandes/article', boncommandes,name='boncommande'),
    path('stock', entrestockAvecBonCommande, name="entrestock"),
    # TÂCHE 126 — sous-onglet « Entrée de stock » de Produits.
    path('entree-stock-directe', entree_stock_directe,
         name="entree_stock_directe"),
    path('entree-stock-directe/produit', entree_stock_produit,
         name="entree_stock_produit"),
    # TÂCHE 145, ÉTAPE 4 — correction d'une entrée de stock directe.
    path('entree-stock-directe/modifier', modifier_entree_stock,
         name="modifier_entree_stock"),
    # TÂCHE 146 — historique complet des entrées directes (DataTable serveur).
    path('entree-stock-directe/data', entrees_directes_data,
         name="entrees_directes_data"),
    # Tâche 135 — tableau de stock sous l'écran « Entrée de stock ».
    path('entree-stock-directe/tableau', entree_stock_tableau,
         name="entree_stock_tableau"),
    path('validerlivreson', validerlivraison, name="validerlivraison"),
    path('rapport/liste_produit', RapportListeProduit, name="liste_produit"),
    path('post/update', SaveUpdate, name="saveUpdate"),
    path('rapport/liste_patient', RapportListePatient, name="rapportpatient"),
    path('create/transfert', create_transfert, name="transfert"),
    path('transfert', Transfert_, name="transfert_"),
    path('fac', fac, name="fac"),
    path('fac2', fac2, name="fac2"),
    path('resultat/examen', ResultExamen, name="resultat"),
    path('getresultExam', getResultExamen, name="getresultexamen"),
    path('getMedOrHop', GetMedecinOrHopital,name="GetMedecinOrHopital"),
    path('transfert/externe', Transfert_Externe, name="Transfert_Externe"),
    path('lettre/transfert', LettreTransfert, name="lettre_transfert"),
    path('bon/sortie', BonSortie, name="bon_sortie"),
    path('update/orientation', updateOrientation, name="updateOrientation"),
    path('rapport/statistique/<str:stat_type>/', generate_statistic_report, name='generate_statistic_report'),
    path('liste/medecins', liste_medecins, name='liste_medecins'),
    path('liste/patient', listePatient, name="listePatient"),
    path('reception/venue/creer', passage_reception_creer, name='passage_reception_creer'),
    # TÂCHE 143 — le Triage corrige le service, le motif et le médecin d'une
    # affectation tant que la consultation n'a rien enregistré.
    path('facturation', facturation_page, name='facturation'),
    path('facturation/rapports-financiers', rapports_financiers_hub,
         name='rapports_financiers_hub'),
    path('facturation/rapports-financiers/<slug:code>', rapport_financier,
         name='rapport_financier'),
    path('facturation/rapports-financiers/<slug:code>/pdf', rapport_financier_pdf,
         name='rapport_financier_pdf'),
    path('facturation/rapports-financiers/<slug:code>/excel', rapport_financier_excel,
         name='rapport_financier_excel'),
    path('facturation/action', facturation_action_api, name='facturation_action_api'),
    path('facturation/consultation/<int:consultation_id>/recap', facture_consultation_recap,
         name='facture_consultation_recap'),
    path('facturation/carte/<slug:code>/pdf', facturation_carte_pdf,
         name='facturation_carte_pdf'),
    path('facturation/paiement/<int:paiement_id>/recu', paiement_recu,
         name='paiement_recu'),
    path('facturation/<int:facture_id>/thermique', facture_thermique,
         name='facture_thermique'),
    path('facturation/<int:facture_id>/recu', facture_recu, name='facture_recu'),
    path('facturation/<int:facture_id>/recu/pdf', facture_recu_pdf, name='facture_recu_pdf'),
    path('facturation/<int:facture_id>/corriger', facture_corriger, name='facture_corriger'),
    path('triage/affectation/modifier', modifier_affectation_passage,
         name='modifier_affectation_passage'),
    path('triage/affectation/<int:passage_id>/detail', affectation_passage_detail,
         name='affectation_passage_detail'),
    path('ordonance', Ordonance, name="ordonance"),
    path('ordonance/details', get_ordonance_details, name="ordonance_details"),
    path('imprimer/examen/<str:code>/', imprimer_examen, name='imprimer_examen'),
    # Tâche 107, §3 : LE COMPTE RENDU DES RÉSULTATS BIOLOGIQUES — les résultats
    # groupés par type, avec la plage de référence, les observations et la
    # conclusion du rapport. `famille` en paramètre : une prescription peut
    # porter du laboratoire ET de l'imagerie, et chaque poste n'imprime que la
    # sienne.
    path('imprimer/rapport-labo/<str:code>/', rapport_labo_pdf,
         name='rapport_labo_pdf'),
    path('caisse', caisse_view, name="caisse"),
    
    # Feuille de surveillance des signes vitaux (tâche 66)
    path('signes-vitaux/feuille', feuille_surveillance, name='feuille_surveillance'),
    path('signes-vitaux/mesure/enregistrer', mesure_signes_vitaux_enregistrer,
         name='mesure_signes_vitaux_enregistrer'),
    # Détail d'une consultation pour le modal « Voir » (tâche 67, §4 et §5).
    path('signes-vitaux/consultation/detail', mesures_consultation_detail,
         name='mesures_consultation_detail'),
    path('signes-vitaux/feuille/imprimer/<int:patient_id>/',
         feuille_surveillance_imprimer, name='feuille_surveillance_imprimer'),

    # Rapports Dossier Patient
    path('rapport/dossier-patient/', dossier_patient_view, name='dossier_patient'),
    path('rapport/dossier-patient/preview/', patient_report_preview, name='patient_report_preview'),
    path('rapport/dossier-patient/print/<int:patient_id>/', generate_patient_report, name='print_patient_report'),
    path('rapport/dossier-patient/history/', patient_history_api, name='patient_history_api'),
    
    # Nouveaux Rapports avec interface moderne
    path('produits/propositions', propositions_produits,
         name='propositions_produits'),
    path('produits/propositions/pdf', propositions_produits_pdf,
         name='propositions_produits_pdf'),
    path('rapport/produits/', rapport_produits_view, name='rapport_produits'),
    path('rapport/produits/print/', rapport_produits_generate, name='rapport_produits_print'),
    
    # Examens séparés: Catalogue et Effectués
    path('rapport/catalogue-examens/', rapport_catalogue_examens_view, name='rapport_catalogue_examens'),
    path('rapport/catalogue-examens/print/', rapport_catalogue_examens_generate, name='rapport_catalogue_examens_print'),
    path('rapport/examens-effectues/', rapport_examens_effectues_view, name='rapport_examens_effectues'),
    path('rapport/examens-effectues/print/', rapport_examens_effectues_generate, name='rapport_examens_effectues_print'),
    
    # Malades avec filtre par décision
    path('rapport/malades/', rapport_malades_view, name='rapport_malades'),
    path('rapport/malades/print/', rapport_malades_generate, name='rapport_malades_print'),
    
    # Patients et Consultations séparés
    path('rapport/patients/', rapport_patients_view, name='rapport_patients'),
    path('rapport/patients/print/', rapport_patients_generate, name='rapport_patients_print'),
    path('rapport/consultations/', rapport_consultations_view, name='rapport_consultations'),
    path('rapport/consultations/print/', rapport_consultations_generate, name='rapport_consultations_print'),
    
    # Bon de transfert
    path('rapport/bon-transfert/<int:transfert_id>/', generate_bon_transfert, name='bon_transfert_pdf'),
    
    # API pour récupérer patient depuis transfert ou consultation
    path('api/patient-from-transfert/', get_patient_from_transfert, name='get_patient_from_transfert'),
    path('api/patient-from-consultation/', get_patient_from_consultation, name='get_patient_from_consultation'),
    
    # Rapport de caisse
    path('rapport/caisse/print/', generate_rapport_caisse, name='rapport_caisse_print'),
    
    # Rapports Stock et Comptabilite - Interfaces de filtrage
    path('rapport/liste-produits/', rapport_liste_produits_view, name='rapport_liste_produits'),
    path('rapport/inventaire-theorique/', rapport_inventaire_theorique_view, name='rapport_inventaire_theorique'),
    path('rapport/inventaire-valorise/', rapport_inventaire_valorise_view, name='rapport_inventaire_valorise'),
    path('rapport/audit-mouvements/', rapport_audit_mouvements_view, name='rapport_audit_mouvements'),
    path('rapport/ventes/', rapport_ventes_view, name='rapport_ventes'),
    path('rapport/achats/', rapport_achats_view, name='rapport_achats'),
    path('rapport/comptable/', rapport_comptable_view, name='rapport_comptable'),
    
    # Rapports Stock et Comptabilite - Generation PDF
    path('rapport/liste-produits/print/', generate_liste_produits_pdf, name='liste_produits_pdf'),
    path('rapport/inventaire-theorique/print/', generate_inventaire_theorique, name='inventaire_theorique_pdf'),
    path('rapport/inventaire-valorise/print/', generate_inventaire_theorique_valorise, name='inventaire_valorise_pdf'),
    path('rapport/audit-mouvements/print/', generate_audit_mouvements, name='audit_mouvements_pdf'),
    path('rapport/ventes/print/', generate_rapport_ventes, name='rapport_ventes_pdf'),
    path('rapport/achats/print/', generate_rapport_achats, name='rapport_achats_pdf'),
    path('rapport/comptable/print/', generate_rapport_comptable, name='rapport_comptable_pdf'),
]
