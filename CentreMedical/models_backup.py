from django.db import models
from gestionstock.models import Femballage,Ffamilles
# Create your models here.
from parametrage.models import CustomUser,Flocation,CategorieArticle,TimespantedModel,Sirccussal
from django.utils import timezone
cat_medical=(
    ('L', 'Local'),
    ('E', 'Externe'),
)

devise = (
     ('USD', 'USD'),
    ('FC', 'FC'),
)

sexe = (
     ('M', 'MASCULIN'),
    ('F', 'FEMININ'),
)
etat = (
     ('C', 'CELIBATAIRE'),
    ('M', 'MARIEE'),
)


class TimespantedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    user = models.ForeignKey(CustomUser, on_delete=models.SET_NULL,null=True,blank=True)
    class Meta:
        abstract=True

class Patient(TimespantedModel):
    date = models.DateField(blank=True, null=True,default=timezone.now)
    nom = models.CharField(db_column='NOM', max_length=50,blank=True, null=True)
    sexe = models.CharField(db_column='SEXE', max_length=50,blank=True, null=True)
    statut = models.CharField(db_column='STATUT', max_length=50, blank=True, null=True)
    date_nais = models.CharField( max_length=50,blank=True, null=True)
    etat_civil = models.CharField(db_column='ETATCIVIL', max_length=50,blank=True, null=True)
    adresse = models.CharField(db_column='ADRESSE', max_length=50,blank=True, null=True)
    telephone = models.CharField(db_column='TELEPHONE',max_length=50,blank=True, null=True)
    taille = models.CharField(max_length=50,blank=True, null=True)
    etat = models.CharField(max_length=50,blank=True, null=True)
    email =  models.CharField(max_length=50,blank=True, null=True)

    class Meta:
        verbose_name = ("Patient")
        verbose_name_plural = ("Patients")

    def __str__(self):
        return self.nom
    
class Medecin(TimespantedModel):
      Nom = models.CharField(max_length=100,blank=True, null=True)
      Specialite = models.CharField(max_length=100,blank=True, null=True)
      grade = models.CharField(max_length=100,blank=True, null=True)
      fonction = models.CharField(max_length=100,blank=True, null=True)
      statue = models.BooleanField(default=True)
      
      def __str__(self):
            return self.Nom

class Consultation(TimespantedModel):
    numeFiche = models.CharField(max_length=50,blank=True, null=True)
    patient = models.ForeignKey(Patient, on_delete=models.SET_NULL,null=True,blank=True)
    medecin = models.ForeignKey(Medecin, on_delete=models.SET_NULL, null=True)
    temperature = models.CharField(max_length=50,blank=True, null=True)
    tention = models.CharField(max_length=50,blank=True, null=True)
    poids = models.CharField(max_length=50,blank=True, null=True)
    

    def __str__(self):
            return self.patient
    
class Transfert(TimespantedModel):
      consult = models.ForeignKey(Consultation, on_delete=models.SET_NULL, null=True)
      comment = models.CharField(max_length=500,blank=True, null=True)
      motif = models.CharField(max_length=250,blank=True, null=True)
      medecin = models.ForeignKey(Medecin, on_delete=models.SET_NULL, null=True)
      
      def __str__(self):
            return self.consult
      
class Diagnostique(TimespantedModel):
    patient = models.ForeignKey(Patient, on_delete=models.SET_NULL,null=True,blank=True)
    diagnostique = models.CharField(max_length=1000,blank=True, null=True)
    #Consultation = models.ForeignKey(Patient, on_delete=models.SET_NULL,null=True,blank=True)
    
    def __str__(self):
            return self.patient
    
statuts = (
        ('ordinaire', 'Ordinaire'),
        ('special', 'Spécial'),
     )
class TypeExamen(TimespantedModel):
    designation = models.CharField(max_length=50,blank=True, null=True)
   
    def __str__(self):
            return self.designation 
    class Meta:
        db_table = 'TypeExamen' 
         
class Examens(TimespantedModel):
        
  
    code = models.CharField(max_length=20,null=True,blank=True)
     #nom = models.CharField(max_length=50,blank=True, null=True)
    examen = models.CharField(max_length=50,blank=True, null=True)
    type = models.ForeignKey(TypeExamen, on_delete=models.SET_NULL,null=True,blank=True)
    statut = models.CharField(max_length=10,blank=True, null=True, choices=statuts, default="ordinaire")
    prix = models.FloatField(db_column='PRIX', blank=True, null=True)
    comment = models.CharField(max_length=100,blank=True, null=True)
    val_normal = models.CharField(max_length=50,blank=True, null=True)

    def __str__(self):
            return self.examen

class ExamEffectuez(TimespantedModel):
    code = models.CharField(max_length=50,null=True,blank=True)
    patient = models.ForeignKey(Patient, on_delete=models.SET_NULL,null=True,blank=True)
    examen = models.ForeignKey(Examens, on_delete=models.SET_NULL,null=True,blank=True)
    comment = models.CharField(max_length=100,blank=True, null=True)

    def __str__(self):
            return self.patient

class ResultatPatient(TimespantedModel):
     code = models.CharField(max_length=50,null=True,blank=True)
     examEffect =  models.ForeignKey(ExamEffectuez, on_delete=models.SET_NULL,null=True,blank=True)
     patient = models.ForeignKey(Patient, on_delete=models.SET_NULL,null=True,blank=True)
     resultat = models.CharField(max_length=100,blank=True, null=True)



class Droit(models.Model):
    class Meta:
        permissions = (
             ('labo', 'permission de teste'),
             ('examiner', 'permission examiner'),

        )