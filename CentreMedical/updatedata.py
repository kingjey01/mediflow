from django.http import HttpResponse
from models import Medecin


def  update_data(request):
    data = Medecin.objects.all(specialite__icontains="hopital")

    for item in data:
        item.adresse = "MOLE N 64"
        item.telephone = "0897545678"
        item.email = "JEY@gmail.com"         
        #item.Nom = item.Nom
        item.grade = "PEDEIATRIE"
        #item.fonction = item.fonction
        #item.statue = item.statue
        item.save()

