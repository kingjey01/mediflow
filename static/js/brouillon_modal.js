/**
 * BROUILLON DES FORMULAIRES EN MODAL — Centre Médical
 * ===================================================
 *
 * PROBLÈME. Un formulaire ouvert dans une fenêtre modale et fermé avant
 * enregistrement perd toute la saisie : le médecin qui vient de composer une
 * ordonnance de six lignes, qui ferme la fenêtre pour revoir un résultat, et qui
 * la rouvre, repart d'une page blanche. Rien n'existe aujourd'hui pour cela —
 * `localStorage` ne sert dans ce projet qu'à des piles d'identifiants, jamais à
 * des valeurs de formulaire.
 *
 * SOLUTION. Un moteur UNIQUE, déclaré en HTML sur les modals concernés, qui
 * conserve la saisie à chaque frappe et la restitue à la réouverture.
 *
 * CE QUE CE FICHIER NE FAIT JAMAIS, et pourquoi c'est important :
 *
 *   * IL N'ÉCRIT RIEN EN BASE. C'est un brouillon de NAVIGATEUR. Aucune requête
 *     n'est émise, aucun enregistrement n'est créé, aucun doublon n'est possible.
 *   * IL NE CRÉE AUCUN CHAMP et ne pose AUCUN ATTRIBUT `name` sur un contrôle
 *     existant. Le projet a un sérialiseur qui envoie `$('form').serializeArray()`
 *     sur TOUS les formulaires de la page (`consultation.html`) : ajouter un seul
 *     champ nommé l'aurait envoyé au serveur. Le seul élément ajouté au DOM est
 *     un BOUTON, sans attribut `name`.
 *   * IL N'INTERCEPTE JAMAIS `submit`. Il ne se substitue à aucun enregistrement.
 *   * IL NE RÉSOUT JAMAIS UN MODAL PAR SON IDENTIFIANT. Deux pages de ce projet
 *     portent DEUX FOIS `id="myModal"` ; un sélecteur par identifiant viserait la
 *     table d'historique au lieu du formulaire de constantes. Tout passe par
 *     `.closest(...)` depuis l'élément qui a déclenché l'événement — le test
 *     vérifie que ce fichier ne contient aucun sélecteur de ce genre.
 *   * IL NE RESTAURE JAMAIS CE QUI IDENTIFIE. Les champs cachés, `readonly` et
 *     ceux listés dans `data-draft-contexte` sont exclus : ce sont eux qui disent
 *     à QUOI le formulaire s'applique. Les restaurer ferait pointer le formulaire
 *     sur un autre enregistrement.
 *
 * OÙ VIT LE BROUILLON. Dans `sessionStorage` : il survit aux navigations et aux
 * rechargements — donc à tout le parcours réel — et disparaît à la fermeture de
 * l'onglet. Sur un poste d'accueil partagé, la saisie d'un patient ne reste pas
 * lisible par la personne suivante. Les valeurs sont scopées par utilisateur, par
 * société et par contexte. Elles sont en clair : c'est un choix assumé, à
 * documenter côté client.
 *
 * Usage : charger ce fichier UNE FOIS dans main.html, après jQuery. Puis
 * déclarer chaque modal dans son gabarit :
 *
 *   <div class="modal" id="modalPrescription"
 *        data-draft="prescription"
 *        data-draft-contexte="#prescConsultation #prescId"
 *        data-draft-url="/centre/prescription/enregistrer/">
 *
 * Un modal sans `data-draft` n'est jamais touché.
 */
(function ($, window, document) {
    'use strict';

    if (typeof $ === 'undefined' || !$.fn) {
        // jQuery absent : on ne fait rien plutôt que de lever sur les pages
        // qui ne l'utilisent pas.
        return;
    }

    // ------------------------------------------------------------------
    // RÉGLAGES
    // ------------------------------------------------------------------

    var VERSION = 1;
    var PREFIXE = 'brouillon:v' + VERSION + '|';

    // Anti-rebond de la frappe. Une case, une liste ou un bouton radio sont des
    // actes DISCRETS : ils sont écrits sans attendre (voir `change`).
    var ANTI_REBOND = 600;

    // SÉCURITÉ, PAS FONCTIONNEL : `sessionStorage` meurt avec l'onglet, mais les
    // navigateurs savent le restaurer après un redémarrage (« reprendre la
    // session »). Un brouillon clinique n'a aucune raison de survivre à une
    // journée de travail.
    var DUREE_VIE = 12 * 60 * 60 * 1000;

    var BROUILLONS_MAX = 40;          // au-delà, les plus anciens sont évincés
    var TAILLE_MAX = 96 * 1024;       // par brouillon, en caractères

    // CE QUI N'EST JAMAIS NI LU NI RESTAURÉ.
    //   [readonly]        : rempli par la machine (patient, date, médecin)
    //   input[type=hidden]: porte l'identité de la cible (consultation, id)
    //   [data-draft-ignorer] : échappatoire ponctuelle, dans un gabarit
    //   [data-draft-banniere] : la bannière que ce fichier ajoute lui-même
    // Les sélecteurs de `data-draft-contexte` s'y ajoutent (voir `exclusions`).
    var EXCLUS_DEFAUT = '[readonly], input[type=hidden], [data-draft-ignorer], ' +
                        '[data-draft-banniere]';

    // Adaptateurs déclarés par écran, pour les formulaires dont une partie du
    // contenu n'est ni un `id` ni un attribut `name` (lignes construites en JS).
    var adaptateurs = {};

    // ------------------------------------------------------------------
    // OUTILS
    // ------------------------------------------------------------------

    function stockage() {
        try {
            return window.sessionStorage;
        } catch (e) {
            // Navigation privée, stockage refusé : le brouillon est un confort,
            // jamais un préalable. On continue sans lui.
            return null;
        }
    }

    function ecrire(st, cle, valeur) {
        try {
            st.setItem(cle, valeur);
            return true;
        } catch (e) {
            // Quota dépassé : on tente un balayage, puis on renonce en silence.
            nettoyer();
            try {
                st.setItem(cle, valeur);
                return true;
            } catch (e2) {
                return false;
            }
        }
    }

    function oter(st, cle) {
        try {
            st.removeItem(cle);
            return true;
        } catch (e) {
            return false;
        }
    }

    function cles(st) {
        var out = [];
        try {
            for (var i = 0; i < st.length; i++) {
                var k = st.key(i);
                if (k && k.indexOf(PREFIXE) === 0) { out.push(k); }
            }
        } catch (e) { /* stockage indisponible */ }
        return out;
    }

    function lireEnveloppe(st, cle) {
        var brut = st.getItem(cle);
        if (!brut) { return null; }
        try {
            var env = JSON.parse(brut);
            return (env && env.v === VERSION) ? env : null;
        } catch (e) {
            // Enveloppe illisible ou d'une version inconnue : on la traite comme
            // absente. La réinjecter dans un formulaire qui ne comprend plus sa
            // forme serait pire que de l'ignorer.
            return null;
        }
    }

    // ------------------------------------------------------------------
    // QUI EST L'UTILISATEUR ? QUELLE SOCIÉTÉ ?
    //
    // Posé par main.html (`window.__draftContexteGlobal`). Sans utilisateur
    // identifiable, ON N'ÉCRIT PAS : un brouillon non attribuable est un
    // brouillon qui peut fuir d'un compte à l'autre sur un poste partagé.
    // ------------------------------------------------------------------

    function identite() {
        var brut = window.__draftContexteGlobal || '';
        var out = { u: '', s: '' };
        var morceaux = String(brut).split(';');
        for (var i = 0; i < morceaux.length; i++) {
            var m = morceaux[i].indexOf('=');
            if (m < 0) { continue; }
            var k = $.trim(morceaux[i].slice(0, m));
            var v = $.trim(morceaux[i].slice(m + 1));
            if (k === 'u' || k === 's') { out[k] = v; }
        }
        return out;
    }

    // ------------------------------------------------------------------
    // DÉCLARATION D'UN MODAL
    // ------------------------------------------------------------------

    function declaration($modal) {
        if (!$modal || !$modal.length) { return null; }
        if ($modal.attr('data-draft-desactive') === '1') { return null; }
        var nom = $.trim($modal.attr('data-draft') || '');
        if (!nom) { return null; }
        return {
            nom: nom,
            contexte: $.trim($modal.attr('data-draft-contexte') || ''),
            url: $.trim($modal.attr('data-draft-url') || ''),
            $modal: $modal
        };
    }

    function exclusions($modal) {
        var sel = EXCLUS_DEFAUT;
        var ctx = $.trim($modal.attr('data-draft-contexte') || '');
        if (ctx) { sel += ', ' + ctx; }
        var extra = $.trim($modal.attr('data-draft-exclure') || '');
        if (extra) { sel += ', ' + extra; }
        return sel;
    }

    // ------------------------------------------------------------------
    // LE BROUILLON N'A PAS TOUJOURS LIEU D'ÊTRE — `data-draft-si-vide`
    //
    // Un formulaire qui sert À LA FOIS à créer et à MODIFIER ne doit conserver
    // un brouillon que dans le premier cas. En modification, l'enregistrement
    // existant EST la source de vérité : un état local posé par-dessus ne peut
    // que s'y substituer — et, plus grave, y substituer les valeurs d'un autre
    // contexte ou d'une autre époque.
    //
    // Le modal DÉCLARE donc le champ qui distingue les deux modes : son nom, et
    // rien d'autre. Ici `#prescId` — vide en création, rempli en modification.
    // Tant qu'il porte une valeur, le moteur s'abstient : il n'écrit rien, ne
    // relit rien, ne restaure rien. Un seul point de passage, donc aucune
    // fonction à surveiller séparément.
    //
    // Sans cet attribut, le brouillon vaut dans les deux modes (comportement
    // d'origine, conservé pour les formulaires qui ne connaissent que la
    // création).
    // ------------------------------------------------------------------
    function enCreation($modal) {
        var sel = $.trim($modal.attr('data-draft-si-vide') || '');
        if (!sel) { return true; }
        var $e = $modal.find(sel).first();
        if (!$e.length) { $e = $(sel).first(); }
        // Champ introuvable : on ne bloque pas sur une déclaration incomplète —
        // un brouillon de trop se voit, un brouillon perdu ne se voit pas.
        if (!$e.length) { return true; }
        var v = $e.val();
        return $.trim(String(v == null ? '' : v)) === '';
    }

    function controles($modal) {
        return $modal.find(':input').not(exclusions($modal));
    }

    // ------------------------------------------------------------------
    // CONTEXTE — « de quoi ce formulaire parle-t-il ? »
    //
    // La règle est FAIL-CLOSED : si un sélecteur déclaré ne résout rien, on
    // s'abstient. Perdre un brouillon est acceptable ; afficher le brouillon d'un
    // autre patient ne l'est pas.
    // ------------------------------------------------------------------

    function contexte($modal) {
        var d = declaration($modal);
        if (!d) { return { complet: false, cle: '' }; }
        if (!d.contexte) { return { complet: true, cle: '' }; }

        // SÉPARÉS PAR DES VIRGULES, et non par des espaces : la même chaîne sert
        // aussi de sélecteur d'exclusion, où une espace veut dire « descendant ».
        // « #a #b » ne désignerait rien du tout.
        var sels = d.contexte.split(',');
        var paires = [];
        for (var i = 0; i < sels.length; i++) {
            var sel = $.trim(sels[i]);
            if (!sel) { continue; }
            var $e = $modal.find(sel).first();
            if (!$e.length) { $e = $(sel).first(); }   // repli : hors du modal
            if (!$e.length) { return { complet: false, cle: '' }; }
            var v = $e.val();
            paires.push(sel + '=' + encodeURIComponent($.trim(String(v == null ? '' : v))));
        }
        return { complet: true, cle: paires.join('&') };
    }

    function cleDe($modal) {
        var d = declaration($modal);
        if (!d) { return null; }
        // EN MODIFICATION, PAS DE BROUILLON (voir `enCreation`) : sans clé, ni
        // écriture, ni lecture, ni bannière — c'est le seul verrou, et il suffit.
        if (!enCreation($modal)) { return null; }
        var id = identite();
        if (!id.u) { return null; }
        var ctx = contexte($modal);
        if (!ctx.complet) { return null; }
        return PREFIXE + 'u=' + id.u + '|s=' + id.s + '|f=' + d.nom + '|c=' + ctx.cle;
    }

    // ------------------------------------------------------------------
    // LECTURE DU FORMULAIRE
    //
    // Adressage d'un contrôle, du plus stable au moins stable :
    //   id:<identifiant>            — le cas dominant de ce projet
    //   champ:<data-draft-champ>    — pour un contrôle qui n'a ni id ni name
    //   nom:<name>:<type>           — formulaires classiques
    //   pos:<tag>:<index>:<type>    — dernier recours, index dans le groupe parent
    //
    // Les boutons radio d'un même groupe partagent UNE adresse : c'est la valeur
    // choisie qui est conservée, pas la position de chaque bouton.
    // ------------------------------------------------------------------

    function typeDe($el) {
        return ($el.attr('type') || $el.prop('tagName') || '').toLowerCase();
    }

    function adresse($el) {
        var id = $el.attr('id');
        if (id) { return 'id:' + id; }
        var champ = $el.attr('data-draft-champ');
        if (champ) { return 'champ:' + champ; }
        var nom = $el.attr('name');
        if (nom) { return 'nom:' + nom + ':' + typeDe($el); }
        var $groupe = $el.closest('.form-group');
        if (!$groupe.length) { $groupe = $el.closest('.modal-body'); }
        if (!$groupe.length) { $groupe = $el.parent(); }
        var index = $groupe.find(':input').index($el);
        return 'pos:' + ($el.prop('tagName') || '').toLowerCase() + ':' +
               (index < 0 ? 0 : index) + ':' + typeDe($el);
    }

    function adresseRadio($el) {
        var nom = $el.attr('name');
        if (nom) { return 'radio:' + nom; }
        var $groupe = $el.closest('.form-group');
        if (!$groupe.length) { $groupe = $el.closest('.modal-body'); }
        if (!$groupe.length) { $groupe = $el.parent(); }
        // Index du CONTENEUR du bouton, et non du bouton : tous les boutons d'un
        // même groupe partagent ainsi la même adresse.
        return 'radio-groupe:' + $groupe.find('input[type=radio]').parent().index($el.parent());
    }

    function adresseDe($el) {
        return typeDe($el) === 'radio' ? adresseRadio($el) : adresse($el);
    }

    function lireChamps($modal) {
        var champs = {};
        controles($modal).each(function () {
            var $el = $(this);
            var type = typeDe($el);
            var adr = adresseDe($el);
            var tag = ($el.prop('tagName') || '').toLowerCase();
            if (type === 'radio') {
                // Le groupe est écrit à chaque bouton : le dernier coché gagne,
                // et un groupe dont aucun bouton n'est coché vaut ''.
                if (champs[adr] === undefined || champs[adr].t !== 'radio') {
                    champs[adr] = { t: 'radio', v: '' };
                }
                if ($el.is(':checked')) { champs[adr].v = String($el.val() == null ? '' : $el.val()); }
            } else if (type === 'checkbox') {
                champs[adr] = { t: 'check', coche: $el.is(':checked') };
            } else if (tag === 'select') {
                champs[adr] = { t: 'select', v: String($el.val() == null ? '' : $el.val()) };
            } else {
                champs[adr] = { t: 'text', v: String($el.val() == null ? '' : $el.val()) };
            }
        });
        return champs;
    }

    // ------------------------------------------------------------------
    // ÉCRITURE DANS LE FORMULAIRE
    // ------------------------------------------------------------------

    /** Pose une valeur sur un `<select>`, en réveillant Select2.
     *
     * `.val()` SEUL NE SUFFIT PAS : Select2 entretient son propre affichage et ne
     * le rafraîchit que sur l'événement `change`. C'est la cause du défaut
     * « le type de traitement affiche le premier choix ».
     *
     * Répond `false` quand l'option n'existe pas ENCORE — un select dont les
     * options arrivent en AJAX. On ne force JAMAIS une valeur absente : mieux
     * vaut un champ vide qu'un mauvais identifiant.
     */
    function poserSelect($el, valeur) {
        var v = String(valeur == null ? '' : valeur);
        var existe = false;
        try {
            existe = $el.find('option').filter(function () {
                return String($(this).val()) === v;
            }).length > 0;
        } catch (e) {
            existe = true;
        }
        if (!existe && v !== '') { return false; }
        $el.val(v);
        $el.trigger('change');
        return true;
    }

    function poserSelectAvecEssais($el, valeur, essais) {
        if (poserSelect($el, valeur)) { return; }
        if (essais <= 0) { return; }
        window.setTimeout(function () {
            poserSelectAvecEssais($el, valeur, essais - 1);
        }, 400);
    }

    /** Répond le NOMBRE de champs réellement modifiés.
     *
     * Ce compte sert à ne pas annoncer « brouillon restauré » quand il n'a rien
     * changé : afficher cette bannière au-dessus de données venues du serveur
     * ferait croire à une saisie locale qui n'existe pas.
     */
    function ecrireChamps($modal, champs) {
        var selects = [], modifies = 0;
        controles($modal).each(function () {
            var $el = $(this);
            var val = champs[adresseDe($el)];
            if (!val) { return; }
            if (val.t === 'radio') {
                var voulu = String($el.val() == null ? '' : $el.val()) === String(val.v);
                if ($el.is(':checked') !== voulu) { modifies++; }
                $el.prop('checked', voulu);
            } else if (val.t === 'check') {
                if ($el.is(':checked') !== !!val.coche) { modifies++; }
                $el.prop('checked', !!val.coche);
            } else if (val.t === 'select') {
                if (String($el.val()) !== String(val.v)) { modifies++; }
                selects.push([$el, val.v]);
            } else {
                if (String($el.val()) !== String(val.v)) { modifies++; }
                $el.val(val.v);
            }
        });
        // LES LISTES EN DERNIER : leur affichage est reconstruit par Select2, et
        // certaines attendent leurs options d'une requête. On retente un peu.
        for (var i = 0; i < selects.length; i++) {
            poserSelectAvecEssais(selects[i][0], selects[i][1], 5);
        }
        return modifies;
    }

    // ------------------------------------------------------------------
    // CONTENU COMPLET D'UN BROUILLON : champs plats + adaptateur éventuel
    // ------------------------------------------------------------------

    function adaptateur($modal) {
        var d = declaration($modal);
        return d ? (adaptateurs[d.nom] || null) : null;
    }

    function sauver($modal, immediat) {
        var d = declaration($modal);
        if (!d) { return false; }
        var cle = cleDe($modal);
        if (!cle) { return false; }   // contexte incomplet : on s'abstient

        var env = {
            v: VERSION,
            t: new Date().getTime(),
            f: d.nom,
            c: contexte($modal).cle,
            url: d.url,
            champs: lireChamps($modal),
            adaptateur: null
        };
        var ad = adaptateur($modal);
        if (ad && typeof ad.lire === 'function') {
            try {
                env.adaptateur = { v: ad.versionDonnees || 1, d: ad.lire($modal) };
            } catch (e) {
                env.adaptateur = null;
            }
        }
        var texte = JSON.stringify(env);
        if (texte.length > TAILLE_MAX) { return false; }

        var st = stockage();
        if (!st) { return false; }
        if (!ecrire(st, cle, texte)) { return false; }
        borner(st);
        if (immediat !== true) { /* rien de plus : l'écriture est déjà faite */ }
        return true;
    }

    function restaurer($modal) {
        var d = declaration($modal);
        if (!d) { return false; }
        var cle = cleDe($modal);
        if (!cle) { return false; }
        var st = stockage();
        if (!st) { return false; }
        var env = lireEnveloppe(st, cle);
        if (!env) { return false; }

        var ad = adaptateur($modal);
        var applique = 0;
        // 1. LES LIGNES D'ABORD : elles reconstruisent le DOM que les champs
        //    plats vont ensuite compléter. L'ordre inverse les perdrait.
        if (ad && typeof ad.ecrire === 'function' && env.adaptateur) {
            try {
                if (ad.ecrire($modal, env.adaptateur.d)) { applique++; }
            } catch (e) { /* un adaptateur fautif ne doit pas bloquer le reste */ }
        }
        // 2. LES CHAMPS PLATS.
        applique += ecrireChamps($modal, env.champs || {});
        // 3. L'INTERFACE DÉRIVÉE (exigence d'emplacement, avis infirmier…).
        if (ad && typeof ad.apres === 'function') {
            try { ad.apres($modal); } catch (e) { /* idem */ }
        }
        // LA BANNIÈRE NE S'ANNONCE QUE SI QUELQUE CHOSE A ÉTÉ RESTAURÉ. Un
        // brouillon vide — la fenêtre a été fermée avant la fin du chargement —
        // ne doit pas coiffer des données du serveur d'un « Brouillon restauré »
        // qui ferait croire à une saisie locale.
        if (applique > 0) { poserBanniere($modal, env); }
        return applique > 0;
    }

    function oublier($modal) {
        var cle = cleDe($modal);
        if (!cle) { return false; }
        var st = stockage();
        if (!st) { return false; }
        var existait = !!st.getItem(cle);
        oter(st, cle);
        retirerBanniere($modal);
        return existait;
    }

    function existe($modal) {
        var cle = cleDe($modal);
        if (!cle) { return false; }
        var st = stockage();
        if (!st) { return false; }
        return !!lireEnveloppe(st, cle);
    }

    // ------------------------------------------------------------------
    // BANNIÈRE D'ABANDON
    //
    // ZÉRO EMPREINTE tant qu'il n'y a rien à dire : elle n'est posée que si un
    // brouillon a réellement été restauré. Aucun modal n'est défiguré par un
    // moteur qui n'a rien à signaler.
    // ------------------------------------------------------------------

    function banniereHTML(env) {
        var quand = '';
        if (env && env.t) {
            var minutes = Math.max(0, Math.round((new Date().getTime() - env.t) / 60000));
            quand = minutes < 1 ? 'à l\'instant'
                  : (minutes < 60 ? 'il y a ' + minutes + ' min'
                                  : 'il y a ' + Math.round(minutes / 60) + ' h');
        }
        return '<div class="alert alert-warning py-2 px-3 mb-2 d-flex align-items-center"' +
               ' data-draft-banniere>' +
               '<i class="fa fa-history mr-2"></i>' +
               '<span>Brouillon restauré' +
               (quand ? ' <span class="text-muted">(' + quand + ')</span>' : '') +
               '</span>' +
               '<button type="button" class="btn btn-sm btn-outline-danger ml-auto"' +
               ' data-draft-abandonner>Abandonner le brouillon</button>' +
               '</div>';
    }

    function poserBanniere($modal, env) {
        var $corps = $modal.find('.modal-body').first();
        if (!$corps.length) { $corps = $modal.find('.modal-content').first(); }
        if (!$corps.length) { return; }
        // Une seule bannière, même si l'on restaure plusieurs fois.
        $corps.find('[data-draft-banniere]').remove();
        $corps.prepend(banniereHTML(env));
    }

    function retirerBanniere($modal) {
        $modal.find('[data-draft-banniere]').remove();
    }

    function confirmer(surConfirmation) {
        var message = 'Les valeurs saisies mais non enregistrées seront perdues. ' +
                      'Le formulaire reviendra à son état enregistré.';
        if (typeof window.swal === 'function') {
            window.swal({
                title: 'Abandonner le brouillon ?',
                text: message,
                type: 'warning',
                showCancelButton: true,
                confirmButtonText: 'Abandonner',
                cancelButtonText: 'Annuler'
            }, function (ok) { if (ok) { surConfirmation(); } });
        } else if (window.confirm(message)) {
            surConfirmation();
        }
    }

    // ------------------------------------------------------------------
    // PURGE APRÈS ENREGISTREMENT
    // ------------------------------------------------------------------

    function chemin(url) {
        var u = String(url || '');
        var i = u.indexOf('://');
        if (i >= 0) { u = u.slice(i + 3); u = u.slice(u.indexOf('/') < 0 ? u.length : u.indexOf('/')); }
        var j = u.indexOf('?');
        if (j >= 0) { u = u.slice(0, j); }
        var k = u.indexOf('#');
        if (k >= 0) { u = u.slice(0, k); }
        return u;
    }

    /** Le modal de cette famille actuellement dans la page, s'il y en a un. */
    function modalDeLaFamille(nom) {
        var trouve = $();
        $('[data-draft]').each(function () {
            if ($.trim($(this).attr('data-draft') || '') === nom) { trouve = $(this); }
        });
        return trouve;
    }

    function purgerParUrl(url) {
        var cible = chemin(url);
        if (!cible) { return 0; }
        var st = stockage();
        if (!st) { return 0; }
        var supprimes = 0;
        var liste = cles(st);
        for (var i = 0; i < liste.length; i++) {
            var env = lireEnveloppe(st, liste[i]);
            if (!env || chemin(env.url) !== cible) { continue; }
            // LE MÊME CONTEXTE SEULEMENT. Enregistrer la prescription du patient B
            // ne doit pas emporter le brouillon du patient A resté ouvert à côté.
            var $m = modalDeLaFamille(env.f);
            if ($m.length) {
                var ctx = contexte($m);
                if (ctx.complet && ctx.cle !== env.c) { continue; }
            }
            oter(st, liste[i]);
            supprimes++;
        }
        return supprimes;
    }

    // ------------------------------------------------------------------
    // ENTRETIEN DU STOCKAGE
    // ------------------------------------------------------------------

    function borner(st) {
        var liste = cles(st);
        if (liste.length <= BROUILLONS_MAX) { return 0; }
        var envelopes = [];
        for (var i = 0; i < liste.length; i++) {
            var env = lireEnveloppe(st, liste[i]);
            envelopes.push({ cle: liste[i], t: env ? env.t : 0 });
        }
        envelopes.sort(function (a, b) { return a.t - b.t; });
        var aOter = envelopes.length - BROUILLONS_MAX, n = 0;
        for (var j = 0; j < aOter; j++) { oter(st, envelopes[j].cle); n++; }
        return n;
    }

    function nettoyer() {
        var st = stockage();
        if (!st) { return 0; }
        var maintenant = new Date().getTime(), n = 0;
        var liste = cles(st);
        for (var i = 0; i < liste.length; i++) {
            var env = lireEnveloppe(st, liste[i]);
            if (!env || (maintenant - (env.t || 0)) > DUREE_VIE) {
                oter(st, liste[i]);
                n++;
            }
        }
        borner(st);
        return n;
    }

    // ------------------------------------------------------------------
    // ANTI-REBOND DES FRAPPES
    // ------------------------------------------------------------------

    var minuteur = null;
    var enAttente = [];

    function frapper($modal) {
        if (enAttente.indexOf($modal[0]) < 0) { enAttente.push($modal[0]); }
        if (minuteur) { window.clearTimeout(minuteur); }
        minuteur = window.setTimeout(viderAttente, ANTI_REBOND);
    }

    function viderAttente() {
        if (minuteur) { window.clearTimeout(minuteur); minuteur = null; }
        var liste = enAttente;
        enAttente = [];
        for (var i = 0; i < liste.length; i++) {
            sauver($(liste[i]));
        }
    }

    // ------------------------------------------------------------------
    // API PUBLIQUE
    // ------------------------------------------------------------------

    window.Brouillon = {
        VERSION: VERSION,

        /** Déclare un adaptateur pour un modal dont une partie du contenu n'est
         *  ni un `id` ni un attribut `name` (lignes construites en JS).
         *
         *  `lire($modal)`     -> données sérialisables
         *  `ecrire($modal, d)`-> réinjecte ces données
         *  `apres($modal)`    -> recalcule l'interface dérivée
         *  `apresAbandon($modal)` -> remet l'écran à neuf
         */
        declarer: function (selecteur, options) {
            var $m = $(selecteur).first();
            if (!$m.length) { return null; }
            var nom = $.trim($m.attr('data-draft') || '');
            if (!nom) { return null; }
            adaptateurs[nom] = options || {};
            return this;
        },

        sauver: function ($modal, immediat) {
            return sauver($modal && $modal.jquery ? $modal : $($modal), immediat);
        },
        restaurer: function ($modal) {
            return restaurer($modal && $modal.jquery ? $modal : $($modal));
        },
        oublier: function ($modal) {
            return oublier($modal && $modal.jquery ? $modal : $($modal));
        },
        existe: function ($modal) {
            return existe($modal && $modal.jquery ? $modal : $($modal));
        },
        cle: function ($modal) {
            return cleDe($modal && $modal.jquery ? $modal : $($modal));
        },
        nettoyer: nettoyer,
        purgerParUrl: purgerParUrl,
        desactiver: function (selecteur) {
            $(selecteur).attr('data-draft-desactive', '1');
        }
    };

    // ------------------------------------------------------------------
    // CROCHETS — TOUS EN DÉLÉGATION SUR `document`
    //
    // Jamais de résolution par identifiant : deux pages de ce projet portent deux
    // fois `id="myModal"`.
    // ------------------------------------------------------------------

    function modalDe(evt) {
        return $(evt.target).closest('[data-draft]');
    }

    $(document).on('input', '[data-draft] :input', function (evt) {
        var $m = modalDe(evt);
        if ($m.length) { frapper($m); }
    });

    $(document).on('change', '[data-draft] :input', function (evt) {
        var $m = modalDe(evt);
        // ACTE DISCRET : écrit sans attendre. On ne perd jamais un choix.
        if ($m.length) { sauver($m); }
    });

    $(document).on('show.bs.modal', '[data-draft]', function () {
        // Le contexte vient souvent d'être posé par le code qui ouvre la fenêtre.
        // On arme ici, et on restaure aussi à `shown` : beaucoup de modals
        // s'ouvrent par `data-toggle`, sans fonction Javascript où se brancher.
        var $m = $(this);
        if (existe($m)) { retirerBanniere($m); }
    });

    $(document).on('shown.bs.modal', '[data-draft]', function () {
        restaurer($(this));
    });

    // VIDAGE SUR `hide`, JAMAIS SUR `hidden`. Deux écrans du projet branchent un
    // effacement DIRECTEMENT sur l'élément en `hidden.bs.modal` : il s'exécute
    // avant tout gestionnaire délégué, et sauvegarder à ce moment-là
    // enregistrerait l'état DÉJÀ VIDÉ — une perte silencieuse, sans erreur.
    $(document).on('hide.bs.modal', '[data-draft]', function () {
        var $m = $(this);
        sauver($m, true);
        retirerBanniere($m);
    });

    $(document).on('click', '[data-draft-abandonner]', function (evt) {
        evt.preventDefault();
        var $m = $(evt.target).closest('[data-draft]');
        if (!$m.length) { return; }
        confirmer(function () {
            oublier($m);
            var ad = adaptateur($m);
            if (ad && typeof ad.apresAbandon === 'function') {
                try { ad.apresAbandon($m); } catch (e) { /* rien */ }
            }
        });
    });

    // PURGE APRÈS ENREGISTREMENT RÉUSSI — même patron que `$(document).ajaxError`
    // déjà présent dans main.html.
    $(document).ajaxSuccess(function (evt, xhr, reglages) {
        var methode = String((reglages && reglages.type) || 'GET').toUpperCase();
        if (methode !== 'POST' && methode !== 'PUT' && methode !== 'PATCH') { return; }
        // REFUS MÉTIER : les vues de ce projet renvoient `{'error': …}` en HTTP
        // 200. La requête a « réussi » sans que rien ne soit enregistré : on
        // GARDE le brouillon.
        if (xhr && xhr.responseJSON && xhr.responseJSON.error) { return; }
        purgerParUrl(reglages && reglages.url);
    });

    $(function () { nettoyer(); });

})(window.jQuery, window, document);
