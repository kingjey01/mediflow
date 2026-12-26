from django import forms
from django.db.models import Q
from .models import (Examens, ExamEffectuez, generer_code_examen,
                     normaliser_code_examen)


class ExamenForm(forms.ModelForm):
    class Meta:
        model = Examens
        fields = ['code', 'examen', 'type', 'categorie', 'statut', 'prix',
                  'devise', 'comment', 'val_normal']

    def __init__(self, *args, **kwargs):
        # `user` sert au PÉRIMÈTRE du champ « type d'examen » : la liste des
        # catégories est cloisonnée par société, comme les examens eux-mêmes.
        # Il est optionnel pour ne pas casser un appel existant — sans lui, la
        # liste n'est pas filtrée plutôt que d'être vide.
        user = kwargs.pop('user', None)
        # `famille` (tâche 73) : c'est le POSTE ACTIF qui la donne. Un examen
        # ouvert au laboratoire se classe dans une catégorie de laboratoire, et
        # réciproquement — la liste ne propose donc QUE celles-là. Optionnel,
        # comme `user` : un appelant qui ne le passe pas garde le comportement
        # d'avant, et la contrainte reste appliquée côté serveur par la vue.
        famille = kwargs.pop('famille', None)
        super(ExamenForm, self).__init__(*args, **kwargs)
        for field_name, field in self.fields.items():
            field.widget.attrs.update({'class': 'form-control', 'placeholder': f'Entrez {field.label.lower()}'})
            # TROIS CHAMPS SONT FACULTATIFS, et cette liste est la SEULE
            # définition de « ce qui est obligatoire » dans ce formulaire :
            #
            #   * `categorie` — (tâche 75, §6) la classification est PROGRESSIVE ;
            #     les examens déjà enregistrés n'en ont pas et restent valides ;
            #   * `comment` et `val_normal` — (tâche 101, §2) le laboratoire et
            #     l'imagerie créent souvent un examen avant de connaître sa
            #     fourchette de référence, ou sans commentaire à y mettre. Les
            #     exiger obligeait à saisir un texte de remplissage, qui se
            #     retrouvait ensuite affiché partout comme une vraie valeur.
            #
            # Les deux champs sont DÉJÀ `blank=True, null=True` sur le modèle :
            # seule cette ligne les rendait obligatoires.
            FACULTATIFS = ('code', 'categorie', 'comment', 'val_normal', 'devise')
            field.required = field_name not in FACULTATIFS
            # `code` est certes obligatoire, mais un envoi VIDE est complété
            # automatiquement par `clean_code` : le rendre obligatoire ici
            # ferait échouer le formulaire avant cette génération. L'attribut
            # HTML reste posé pour l'écran.
            if field_name == 'code':
                field.widget.attrs['required'] = 'required'
            # TÂCHE 148, §1 — TYPE ET CATÉGORIE EN SELECT2 (recherche).
            # Le sélecteur global (`select2_init.js`) transforme déjà tout
            # `select.form-control`, mais la classe explicite documente
            # l'intention et garantit le comportement si l'initialiseur change.
            if field_name in ('type', 'categorie'):
                field.widget.attrs['class'] = 'form-control select2'
            if field_name == 'type':
                field.widget.attrs['select'] = True

        # TÂCHE 148, §2 — UN CODE EST PROPOSÉ DÈS L'OUVERTURE du formulaire de
        # création. Il reste MODIFIABLE : `initial` n'est qu'une valeur
        # d'affichage, jamais une contrainte.
        if not self.is_bound and not self.instance.pk and not self.initial.get('code'):
            self.initial['code'] = generer_code_examen()

        if user is not None:
            # On importe ici pour éviter un import circulaire au chargement des
            # formulaires : `parametrage.models` charge l'application avant
            # `CentreMedical`.
            from parametrage.models import filtrer_par_societe
            # LA CATÉGORIE EST CLOISONNÉE COMME LE TYPE : référentiel de la
            # société, sinon la liste d'une société proposerait celle d'une autre.
            for nom in ('type', 'categorie'):
                if nom in self.fields:
                    self.fields[nom].queryset = filtrer_par_societe(
                        self.fields[nom].queryset, user)

        if famille and 'type' in self.fields:
            self.fields['type'].queryset = self.fields['type'].queryset.filter(
                famille=famille)

        # Les sous-catégories suivent la famille du poste, par leur TYPE : le
        # laboratoire ne doit pas se voir proposer une sous-catégorie d'imagerie.
        # Celles SANS type restent visibles partout — on ne saurait pas où les
        # ranger, et les cacher les rendrait introuvables.
        if famille and 'categorie' in self.fields:
            self.fields['categorie'].queryset = self.fields['categorie'].queryset.filter(
                Q(type__famille=famille) | Q(type__isnull=True))

    def clean_code(self):
        """UNICITÉ DU CODE VÉRIFIÉE CÔTÉ BACKEND (tâche 148, §3).

        Normalisation AVANT comparaison (casse et espaces), exclusion de
        l'examen lui-même en modification, message explicite en français. La
        contrainte `unique=True` du modèle reste la seconde barrière, celle qui
        protège deux créations simultanées.
        """
        code = normaliser_code_examen(self.cleaned_data.get('code'))[:20]
        if not code:
            code = generer_code_examen()
        doublons = Examens.objects.filter(code=code)
        if self.instance and self.instance.pk:
            doublons = doublons.exclude(pk=self.instance.pk)
        if doublons.exists():
            raise forms.ValidationError(
                "Ce code d'examen existe déjà. Veuillez saisir un autre code.")
        return code


class ExamenEffect(forms.ModelForm):
    class Meta:
        model = ExamEffectuez
        fields = ['code', 'patient', 'examen', 'comment']
    def __init__(self, *args, **kwargs):
        super(ExamenEffect, self).__init__(*args, **kwargs)
        for field_name, field in self.fields.items():
            field.widget.attrs.update({'class': 'form-control', 'placeholder': f'Entrez {field.label.lower()}'})
            
            if field_name == 'code':
                field.widget.attrs['readonly'] = True  # Rend le champ 'code' en lecture seule
            if field_name == 'comment':
                field.required = False
                field.widget.attrs['required'] = False
            else:
                field.required = True  
            if field_name == 'statut':
                field.widget.attrs['select'] = True
               
 