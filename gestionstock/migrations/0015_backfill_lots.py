# TÂCHE 147 — reprise prudente des entrées historiques en LOTS.
#
# Chaque entrée `Fmvts` (`qte_entree > 0`) devient un lot distinct, avec sa
# quantité initiale, sa date d'opération, sa péremption et son numéro de lot
# lorsqu'ils existent. On n'invente ni numéro ni date : les colonnes restent
# NULL quand la donnée manque.
#
# Les SORTIES historiques ne connaissaient pas leur lot. Pour ne pas laisser
# une somme de lots supérieure au stock réel, elles sont réparties sur les lots
# du même produit/conditionnement en FEFO (péremption la plus proche d'abord,
# lots sans péremption en dernier). C'est une reconstitution de cohérence, pas
# une réécriture des mouvements : les sorties d'origine restent intactes.
from django.db import migrations
from django.db.models import F
from django.utils.dateparse import parse_date


def _date_operation(mouvement):
    if mouvement.date_reception:
        return mouvement.date_reception
    if mouvement.datemvt:
        return parse_date(str(mouvement.datemvt)[:10])
    return None


def reprendre(apps, schema_editor):
    Fmvts = apps.get_model('gestionstock', 'Fmvts')
    Lot = apps.get_model('gestionstock', 'Lot')

    a_creer = []
    for mouvement in (Fmvts.objects.filter(qte_entree__gt=0)
                      .order_by('mvt').iterator(chunk_size=1000)):
        a_creer.append(Lot(
            article_id=mouvement.article_id,
            emballage_id=mouvement.emballage_id,
            numero_lot=mouvement.numero_lot,
            quantite_initiale=float(mouvement.qte_entree),
            quantite_disponible=float(mouvement.qte_entree),
            date_enregistrement=(mouvement.created_at.date()
                                 if mouvement.created_at else None),
            date_operation=_date_operation(mouvement),
            date_expiration=mouvement.date_expiration,
            mouvement_entree_id=mouvement.mvt,
            sirccussal_id=mouvement.sirccussal_id,
            user_id=mouvement.user_id or mouvement.codeuser_id,
        ))
        if len(a_creer) >= 500:
            Lot.objects.bulk_create(a_creer, batch_size=500)
            a_creer = []
    if a_creer:
        Lot.objects.bulk_create(a_creer, batch_size=500)

    # Rendre chaque mouvement d'entrée lisible depuis son lot.
    for lot in (Lot.objects.exclude(mouvement_entree_id__isnull=True)
                .iterator(chunk_size=1000)):
        Fmvts.objects.filter(mvt=lot.mouvement_entree_id).update(lot_id=lot.id)

    # Répartir les sorties historiques en FEFO sur les lots du produit.
    lots_par_produit = {}
    for lot in (Lot.objects
                .order_by(F('date_expiration').asc(nulls_last=True),
                          'created_at', 'id')
                .iterator(chunk_size=1000)):
        lots_par_produit.setdefault(
            (lot.article_id, lot.emballage_id), []).append(lot)

    sorties = {}
    for mouvement in (Fmvts.objects.filter(qte_sortie__gt=0)
                      .values('article_id', 'emballage_id', 'qte_sortie')
                      .iterator(chunk_size=1000)):
        cle = (mouvement['article_id'], mouvement['emballage_id'])
        sorties[cle] = sorties.get(cle, 0) + float(
            mouvement['qte_sortie'] or 0)

    modifiees = []
    for cle, quantite in sorties.items():
        restant = quantite
        for lot in lots_par_produit.get(cle, []):
            if restant <= 0:
                break
            disponible = float(lot.quantite_disponible or 0)
            pris = min(disponible, restant)
            if pris <= 0:
                continue
            lot.quantite_disponible = disponible - pris
            restant -= pris
            modifiees.append(lot)
    if modifiees:
        Lot.objects.bulk_update(modifiees, ['quantite_disponible'],
                                batch_size=500)


def oter_lots(apps, schema_editor):
    Fmvts = apps.get_model('gestionstock', 'Fmvts')
    Lot = apps.get_model('gestionstock', 'Lot')
    Fmvts.objects.update(lot=None)
    Lot.objects.all().delete()


class Migration(migrations.Migration):

    dependencies = [
        ('gestionstock', '0014_lot_fmvts_lot_lot_lots_article_28fb0b_idx_and_more'),
    ]

    operations = [
        migrations.RunPython(reprendre, oter_lots),
    ]
