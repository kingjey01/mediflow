# -*- coding: utf-8 -*-
"""Structure S-O-A-P-T des étapes de suivi clinique (tâche 53, partie 1).

Une étape de suivi se lit S-O-A-P-T : Subjectif, Objectif, Analyse, Plan,
Traitement. Jusqu'ici le médecin écrivait tout cela dans `resultat`, un texte
libre unique — impossible de relire seulement l'Objectif d'un suivi à l'autre,
ni de comparer deux venues.

POURQUOI UNE COLONNE, ET PAS UNE RÈGLE SUR LE LIBELLÉ
    `soapt` est un booléen du RÉFÉRENTIEL, comme `recurrente` ou
    `exige_prescription`. Une règle qui reconnaîtrait l'étape à son nom
    (« Suivi ») casserait au premier renommage, et `recurrente` seul ne suffit
    pas : une étape « Antécédents » se répète à chaque venue sans pour autant se
    lire en S/O/A/P/T. Les deux propriétés se combinent donc librement.

POURQUOI CINQ LIGNES `EtapeChamp`, ET NON CINQ COLONNES
    Le stockage existant est déjà le bon et n'est pas touché : `EtapeChamp`
    décrit le champ (code STABLE, libellé renommable), et `ConsultationEtapeValeur`
    porte la valeur en étant rattachée à l'EXÉCUTION (`ConsultationEtape`), jamais
    à l'étape. Chaque venue a donc SES cinq valeurs, et le suivi précédent n'est
    jamais écrasé — c'est exactement ce que la tâche demande (§1, §3, §4), et
    cela ne coûte aucune colonne nouvelle.

CE QUI EST MARQUÉ, ET CE QUI NE L'EST PAS
    Seules les étapes RÉCURRENTES qui ne portent PAS ENCORE de champs propres
    reçoivent la structure — en clair, aujourd'hui, « TRAITEMENT FINAL ». Une
    étape récurrente qui déclare déjà ses champs (« Antécédents » et sa liste à
    cocher) documente autre chose qu'un récit clinique : lui ajouter cinq zones
    de texte vides serait une régression pour le médecin. Le drapeau reste
    réglable dans l'admin, cas par cas, sans redéploiement.

    Les cinq champs sont créés dans la SOCIÉTÉ de leur étape : un champ sans
    société serait invisible au médecin, `filtrer_par_societe` l'écartant.
"""
from django.db import migrations, models

# (code, libellé, ordre). Les CODES sont l'identifiant STABLE du champ : c'est
# eux qui relient une valeur enregistrée à sa définition. Le libellé, lui, est
# purement affiché — le renommer ne casse rien.
# « T » est rendu par « Traitement », le vocabulaire du projet.
CHAMPS_SOAPT = [
    ('SUBJECTIF', 'Subjectif', 10),
    ('OBJECTIF', 'Objectif', 20),
    ('ANALYSE', 'Analyse', 30),
    ('PLAN', 'Plan', 40),
    ('TRAITEMENT', 'Traitement', 50),
]

AIDE_SOAPT = {
    'SUBJECTIF': "Ce que le patient rapporte.",
    'OBJECTIF': "Ce que l'examen trouve.",
    'ANALYSE': "L'interprétation.",
    'PLAN': "La conduite prévue.",
    'TRAITEMENT': "Le traitement retenu pour ce suivi.",
}


def creer_la_structure(apps, schema_editor):
    EtapeConsultation = apps.get_model('CentreMedical', 'EtapeConsultation')
    EtapeChamp = apps.get_model('CentreMedical', 'EtapeChamp')

    # `get_or_create` partout : la migration est REJOUABLE, et une étape déjà
    # pourvue n'est jamais doublée.
    for etape in EtapeConsultation.objects.filter(recurrente=True):
        if EtapeChamp.objects.filter(etape_id=etape.pk).exists():
            # Étape déjà structurée par ses propres champs : on n'y touche pas.
            continue

        if not etape.soapt:
            etape.soapt = True
            etape.save(update_fields=['soapt'])

        for code, libelle, ordre in CHAMPS_SOAPT:
            EtapeChamp.objects.get_or_create(
                etape_id=etape.pk, code=code,
                defaults={
                    'libelle': libelle,
                    'type': 'TEXTE_LONG',
                    'aide': AIDE_SOAPT.get(code),
                    'ordre': ordre,
                    'obligatoire': False,
                    'actif': True,
                    # Même périmètre que l'étape : sans société, le champ serait
                    # écarté par `filtrer_par_societe` et resterait invisible.
                    'sirccussal_id': etape.sirccussal_id,
                })


def retirer_la_structure(apps, schema_editor):
    """Retour arrière : ne retire QUE ce que cette migration a posé.

    On ne supprime les cinq champs que sur les étapes marquées `soapt`, et on
    s'arrête là : une étape dont le drapeau a été mis à la main depuis l'admin
    est retirée elle aussi, ce qui est le comportement attendu d'un retour
    arrière. Les autres champs de l'étape (« Antécédents ») ne sont jamais
    touchés — ils ne portent pas ces codes.
    """
    EtapeConsultation = apps.get_model('CentreMedical', 'EtapeConsultation')
    EtapeChamp = apps.get_model('CentreMedical', 'EtapeChamp')

    etapes_soapt = EtapeConsultation.objects.filter(soapt=True)
    # CASCADE : les `ConsultationEtapeValeur` qui porteraient ces champs
    # partent avec eux. C'est le prix d'un retour arrière, et il est explicite.
    EtapeChamp.objects.filter(
        code__in=[c for c, _, _ in CHAMPS_SOAPT],
        etape_id__in=etapes_soapt.values_list('pk', flat=True),
    ).delete()
    etapes_soapt.update(soapt=False)


class Migration(migrations.Migration):

    dependencies = [
        ('CentreMedical', '0054_types_traitement_referentiel'),
    ]

    operations = [
        migrations.AddField(
            model_name='etapeconsultation',
            name='soapt',
            field=models.BooleanField(
                default=False,
                verbose_name='Structure S-O-A-P-T (suivi clinique)',
                help_text="Donne à cette étape les cinq champs Subjectif, "
                          "Objectif, Analyse, Plan et Traitement, affichés "
                          "séparément."),
        ),
        migrations.RunPython(creer_la_structure, retirer_la_structure),
    ]
