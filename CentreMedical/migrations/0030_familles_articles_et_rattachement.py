"""Corriger les familles d'articles et relier les traitements au référentiel.

Deux opérations, dans cet ordre :

1. RECLASSER les 15 articles du référentiel pharmacie dans la bonne famille.
   Le classement actuel est incohérent (« Paracétamol 500mg » en Produits
   Laboratoire, « Seringue 5ml » en Médicaments), ce qui rend impossible le
   filtrage du sélecteur de produits sur la famille « Médicaments ».

2. RELIER chaque ligne de prescription à son produit, par RESSEMBLANCE du
   libellé. Le champ texte `medicament` n'est JAMAIS modifié : il reste la copie
   figée de l'ordonnance, affichée et imprimée telle qu'elle a été saisie. Seule
   la référence `produit` est ajoutée.

Rapport de migration : la commande `migrate` imprime le nombre de lignes
examinées, rattachées, et la liste des libellés laissés sans produit avec leur
raison — conformément à l'exigence « ne jamais supprimer silencieusement une
ancienne valeur qui ne correspond pas ».

Marche arrière : `produit` repasse à NULL. Le reclassement des familles n'est
pas annulé (il corrige une incohérence de données, pas une décision métier).
"""
import re
import unicodedata

from django.db import migrations


def _normaliser(txt):
    """Minuscules, sans accents, ponctuation réduite à des espaces."""
    txt = unicodedata.normalize('NFKD', txt or '')
    txt = ''.join(c for c in txt if not unicodedata.combining(c))
    txt = re.sub(r'[^a-z0-9]+', ' ', txt.lower())
    return txt.strip()


def _racine(txt):
    """Nom du produit sans son dosage : la partie avant le premier chiffre.

    « Paracétamol 1g » et « Paracétamol 500mg » partagent la racine
    « paracetamol » — c'est ce qui permet de rattacher une prescription
    existante à un article du référentiel dont le dosage diffère de la saisie.
    """
    return re.split(r'\s*\d', _normaliser(txt))[0].strip()


# Reclassement : libellé d'article -> code de famille visé.
# Motif : MED = « Médicaments », CON = « Consommables ».
RECLASSEMENT = {
    'MED': [
        'Paracétamol 500mg', 'Aspirine 100mg', 'Ciprofloxacine 500mg',
        'Cotrimoxazole 480mg', 'Ibuprofène 400mg', 'Vitamine C 1000mg',
        'Oméprazole 20mg', 'Bétadine 125ml',
    ],
    'CON': [
        'Seringue 5ml', 'Alcool 70%', 'Gants latex (boîte)', 'Compresses stériles',
    ],
}


def reclasser(apps, schema_editor):
    Farticle = apps.get_model('gestionstock', 'Farticle')
    Ffamilles = apps.get_model('gestionstock', 'Ffamilles')

    print('\n--- Reclassement des familles d\'articles ---')
    for code, libelles in RECLASSEMENT.items():
        famille = Ffamilles.objects.filter(famille=code).first()
        if famille is None:
            print(f'  !! famille {code} absente : {len(libelles)} article(s) non reclassé(s)')
            continue
        for libelle in libelles:
            n = Farticle.objects.filter(designation__iexact=libelle).update(famille=famille)
            if not n:
                print(f'  !! article introuvable, ignoré : {libelle!r}')
            else:
                print(f'  {code} <- {libelle}  ({n} ligne(s))')


def rattacher(apps, schema_editor):
    PrescriptionLigne = apps.get_model('CentreMedical', 'PrescriptionLigne')
    Farticle = apps.get_model('gestionstock', 'Farticle')

    # Index racine -> liste d'articles, construit une fois.
    par_racine = {}
    for art in Farticle.objects.all():
        par_racine.setdefault(_racine(art.designation), []).append(art)

    print('\n--- Rattachement des lignes de prescription au référentiel ---')
    lignes = [l for l in PrescriptionLigne.objects.all()]
    if not lignes:
        print('  aucune ligne de prescription : rien à faire')
        a_faire = []
    else:
        a_faire = [l for l in lignes if (l.medicament or '').strip() and l.produit_id is None]
    print(f'  lignes examinées : {len(lignes)} | à rattacher : {len(a_faire)}')

    rattachees, sans_correspondance, ambigues = 0, [], []
    for ligne in a_faire:
        candidats = par_racine.get(_racine(ligne.medicament), [])
        if len(candidats) == 1:
            ligne.produit = candidats[0]
            ligne.save(update_fields=['produit'])
            rattachees += 1
            print(f'  « {ligne.medicament} » -> {candidats[0].designation}')
        elif not candidats:
            sans_correspondance.append(ligne.medicament)
            print(f'  « {ligne.medicament} » -> AUCUN produit correspondant (texte conservé)')
        else:
            noms = ', '.join(a.designation for a in candidats)
            ambigues.append((ligne.medicament, noms))
            print(f'  « {ligne.medicament} » -> AMBIGU ({noms}) : laissé sans produit')

    print('\n  BILAN')
    print(f'    rattachées            : {rattachees}')
    print(f'    sans correspondance   : {len(sans_correspondance)}')
    for v in sans_correspondance:
        print(f'        - {v!r}')
    print(f'    ambiguës              : {len(ambigues)}')
    for v, noms in ambigues:
        print(f'        - {v!r} (candidats : {noms})')
    print('    Aucun libellé n\'a été modifié ni supprimé.\n')


def detacher(apps, schema_editor):
    PrescriptionLigne = apps.get_model('CentreMedical', 'PrescriptionLigne')
    PrescriptionLigne.objects.update(produit=None)


class Migration(migrations.Migration):

    dependencies = [
        ('CentreMedical', '0029_prescriptionligne_produit'),
    ]

    operations = [
        migrations.RunPython(reclasser, migrations.RunPython.noop),
        migrations.RunPython(rattacher, detacher),
    ]
