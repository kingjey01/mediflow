# -*- coding: utf-8 -*-
"""ACCORDS GRAMMATICAUX DU CERTIFICAT D'APTITUDE MÉDICALE (tâche 122).

UN SEUL ENDROIT décide des formes masculines, féminines et épicènes. Le
certificat ne contient aucun test de sexe : il compose ses phrases avec un
objet `AccordsCertificat`, qui porte DEUX identités grammaticales INDÉPENDANTES :

  * le PATIENT — « l'intéressé(e) », « déclaré(e) », « l'agent(e) désigné(e) » ;
  * le MÉDECIN SIGNATAIRE — « Je soussigné(e) ».

SOURCES, toutes déjà en base — aucun champ n'est ajouté :
  * `Patient.sexe`      → « M » / « F » (libellés `MASCULIN` / `FEMININ`) ;
  * `Medecin.user.sexe` → même codification sur le compte `CustomUser`
    rattaché au praticien.

SEXE ABSENT OU INCONNU : on n'invente jamais un sexe. La forme épicène du
document de référence (« soussigné(e) », « désigné(e) ») est employée.
"""

MASCULIN = 'M'
FEMININ = 'F'
INCONNU = ''


def genre(valeur):
    """« M », « F » ou `INCONNU` — jamais un sexe supposé.

    Accepte le CODE (`M` / `F`) comme le LIBELLÉ stocké (`MASCULIN`,
    `FEMININ`, `MASC.`…). Toute autre valeur — vide, nulle, texte libre —
    reste inconnue et laisse la phrase à sa forme épicène.
    """
    if valeur is None:
        return INCONNU
    texte = str(valeur).strip().upper()
    if texte.startswith('F'):
        return FEMININ
    if texte.startswith('M'):
        return MASCULIN
    return INCONNU


def sexe_du_medecin(medecin):
    """Le sexe du praticien, lu sur son COMPTE (`CustomUser.sexe`).

    La fiche `Medecin` ne porte pas cette information, et la tâche interdit
    d'ajouter un champ : le compte rattaché la porte déjà. Un praticien sans
    compte, ou dont le compte n'a pas de sexe, reste INCONNU — le certificat
    écrit alors « soussigné(e) », sans supposer un sexe.
    """
    if medecin is None:
        return None
    compte = getattr(medecin, 'user', None)
    return getattr(compte, 'sexe', None) if compte is not None else None


class AccordsCertificat:
    """Les accords du certificat, calculés à partir des dossiers réels."""

    def __init__(self, sexe_patient=None, sexe_medecin=None):
        self.genre_patient = genre(sexe_patient)
        self.genre_medecin = genre(sexe_medecin)

    @classmethod
    def depuis(cls, patient, medecin):
        """Les accords lus dans le patient et le médecin — rien n'est deviné."""
        return cls(getattr(patient, 'sexe', None) if patient else None,
                   sexe_du_medecin(medecin))

    @staticmethod
    def _forme(genre_personne, masculin, feminin, inconnu=None):
        """La forme qui correspond au genre ; à défaut, l'épicène « (e) »."""
        if genre_personne == FEMININ:
            return feminin
        if genre_personne == MASCULIN:
            return masculin
        if inconnu is not None:
            return inconnu
        return masculin + '(e)'

    @property
    def soussigne(self):
        """Le participe du SIGNATAIRE : « soussigné » / « soussignée ».

        C'est le MÉDECIN qui parle, jamais le patient.
        """
        return self._forme(self.genre_medecin, 'soussigné', 'soussignée')

    @property
    def interessee(self):
        """Le patient désigné par « l'intéressé » — accordé à SON sexe."""
        return self._forme(self.genre_patient, "l'intéressé", "l'intéressée")

    @property
    def agent_designee(self):
        """Le patient : « l'agent désigné » / « l'agente désignée ».

        Le NOM et l'ADJECTIF s'accordent tous deux. En cas de sexe inconnu, le
        nom reste « agent » et l'adjectif prend la forme épicène du document de
        référence : « l'agent désigné(e) ». On n'écrit pas « agent(e) », qui
        n'existe pas.
        """
        nom = self._forme(self.genre_patient, "l'agent", "l'agente", "l'agent")
        adjectif = self._forme(self.genre_patient, 'désigné', 'désignée')
        return '%s %s' % (nom, adjectif)

    @property
    def declare(self):
        """Le participe de la décision : « déclaré » / « déclarée »."""
        return self._forme(self.genre_patient, 'déclaré', 'déclarée')

    def phrase_decision(self, decision):
        """« l'intéressé est déclaré <b>DÉCISION</b> », accordé au patient.

        La décision elle-même reste en GRAS et n'est pas modifiée : seul le
        sujet et le participe suivent le sexe du patient.
        """
        return '%s est %s <b>%s</b>' % (self.interessee, self.declare, decision)
