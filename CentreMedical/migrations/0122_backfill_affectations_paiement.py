from django.db import migrations
from django.db.models import Sum


def backfill(apps, schema_editor):
    Paiement = apps.get_model('CentreMedical', 'Paiement')
    Affectation = apps.get_model('CentreMedical', 'AffectationPaiement')
    Prestation = apps.get_model('CentreMedical', 'PrestationFacturable')
    for paiement in Paiement.objects.filter(statut='CONFIRME').order_by('date_paiement', 'id'):
        facture = paiement.facture
        if Affectation.objects.filter(paiement=paiement).exists():
            continue
        lignes = list(facture.lignes.all().order_by('id'))
        if not lignes:
            continue
        # Lignes déjà marquées payées par les prestations historiques, puis les autres.
        marquees = set(Prestation.objects.filter(
            facture=facture, statut='PAYEE', ligne_facture__isnull=False
        ).values_list('ligne_facture_id', flat=True))
        ordre = ([l for l in lignes if l.id in marquees]
                 + [l for l in lignes if l.id not in marquees])
        if facture.statut == 'PAYEE':
            ordre = lignes
        rests = {'usd': float(paiement.montant_usd or 0), 'cdf': float(paiement.montant_cdf or 0)}
        for ligne in ordre:
            if rests['usd'] <= 0.001 and rests['cdf'] <= 0.001:
                break
            deja = Affectation.objects.filter(
                paiement__statut='CONFIRME', ligne=ligne
            ).aggregate(usd=Sum('montant_usd'), cdf=Sum('montant_cdf'))
            m_usd = float(ligne.montant_usd or 0)
            m_cdf = float(ligne.montant_cdf or 0)
            du_usd = max(0.0, m_usd - float(deja['usd'] or 0)) if m_usd > 0.001 else 0.0
            du_cdf = max(0.0, m_cdf - float(deja['cdf'] or 0)) if m_cdf > 0.001 else 0.0
            a_usd = min(rests['usd'], du_usd)
            a_cdf = min(rests['cdf'], du_cdf)
            if a_usd > 0.001 or a_cdf > 0.001:
                Affectation.objects.create(
                    paiement=paiement, facture=facture, ligne=ligne,
                    montant_usd=round(a_usd, 2), montant_cdf=round(a_cdf, 2))
                rests['usd'] -= a_usd
                rests['cdf'] -= a_cdf


class Migration(migrations.Migration):
    dependencies = [('CentreMedical', '0121_tache206_affectation_paiement_lignes')]
    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
