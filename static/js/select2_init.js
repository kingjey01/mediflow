/**
 * Initialiseur Select2 global — Centre Médical
 * =============================================
 *
 * Problème corrigé :
 *   - Select2 n'était appliqué qu'aux <select> présents au chargement :
 *     les sélecteurs ajoutés dynamiquement (modales, DataTables, lignes
 *     de formulaire) restaient en <select> natif.
 *   - La zone de recherche était masquée dès que la liste comptait
 *     moins de 10 options (comportement par défaut de Select2).
 *   - Les doubles initialisations ($('.select2').select2() répétés)
 *     provoquaient des erreurs « element already has an instance ».
 *
 * Solution :
 *   - window.initSelect2(scope) : idempotent, recherche toujours
 *     visible, largeur 100 %, dropdown ancré à la modale si besoin.
 *   - Un MutationObserver initialise automatiquement tout <select>
 *     ajouté au DOM après coup.
 *
 * Usage : charger ce fichier APRÈS select2.full.js, une seule fois
 * (dans main.html), puis remplacer les appels directs par :
 *   initSelect2();
 *   initSelect2('#monConteneur');  // après injection dynamique
 */
(function ($) {
    if (typeof $ === 'undefined' || !$.fn || typeof $.fn.select2 !== 'function') {
        // jQuery ou Select2 absents : on ne fait rien (évite les erreurs
        // sur les pages qui n'utilisent pas Select2).
        return;
    }

    // Options communes appliquées à chaque <select> transformé.
    function buildOptions($sel) {
        var opts = {
            // Recherche toujours visible.
            // NB : dans ce build Select2 (4.0.x), une valeur NÉGATIVE est
            // normalisée en Infinity (= recherche masquée). Seul `0` désactive
            // le décorateur MinimumResultsForSearch et garde la barre visible.
            minimumResultsForSearch: 0,
            // Largeur homogène avec les .form-control de Bootstrap.
            width: '100%',
            // Garde la valeur telle quelle (option vide = "---" affiché).
            allowClear: $sel.hasClass('allow-clear')
        };

        // Dans une modale, ancre la liste déroulante AU CONTENU de la modale
        // (.modal-content est position:relative). Sans cela, select2 rattache le
        // dropdown au <body> et il s'affiche en haut de page / derrière la modale.
        var $modalContent = $sel.closest('.modal-content');
        if ($modalContent.length) {
            opts.dropdownParent = $modalContent;
        } else {
            var $modal = $sel.closest('.modal');
            if ($modal.length) {
                opts.dropdownParent = $modal;
            }
        }

        // Placeholder optionnel : <select data-placeholder="...">
        if ($sel.attr('data-placeholder')) {
            opts.placeholder = $sel.attr('data-placeholder');
        }

        return opts;
    }

    // Sélecteurs à ne jamais transformer (pagination DataTables, etc.).
    function isExcluded($sel) {
        var name = $sel.attr('name') || '';
        // Pagination de DataTables (ex : example1_length, example2stock_length)
        if (/_length$/.test(name)) {
            return true;
        }
        // Ligne "fantôme" utilisée comme modèle de clonage : on ne l'initialise
        // PAS en select2, sinon son conteneur est figé dans le template et chaque
        // ligne clonée duplique les champs.
        if ($sel.closest('#fantome').length) {
            return true;
        }
        // Échappatoire explicite : <select data-select2="no">
        if ($sel.attr('data-select2') === 'no') {
            return true;
        }
        // Déjà transformé par Select2.
        if ($sel.data('select2') !== undefined) {
            return true;
        }
        return false;
    }

    function applySelect2($sel) {
        if (isExcluded($sel)) {
            return;
        }
        $sel.select2(buildOptions($sel));
    }

    /**
     * Initialise tous les <select> à transformer dans `scope`
     * (par défaut : tout le document). Idempotent : un élément déjà
     * initialisé est ignoré.
     */
    // Cible commune : ceux marqués .select2 explicitement + tous les selects de
    // formulaire Bootstrap (recherche disponible partout).
    var CIBLE = 'select.select2, select.form-control, select.form-select';

    window.initSelect2 = function (scope) {
        var $root = scope ? $(scope) : $(document);
        if (!$root.length) {
            return;
        }

        // LE SCOPE LUI-MÊME EST EXAMINÉ AVANT SES DESCENDANTS, et c'est une
        // CORRECTION, pas une précaution.
        //
        // `.find()` ne rend que les DESCENDANTS : appeler `initSelect2($unSelect)`
        // ne trouvait donc RIEN — un `<select>` n'a pas de `<select>` à
        // l'intérieur de lui-même. L'appel était un no-op silencieux.
        //
        // La conséquence était visible dans l'onglet Examens : le champ de
        // sélection d'examen était D'ABORD détruit (`select2('destroy')` pour
        // changer sa liste), puis « ré-initialisé » par un appel qui ne faisait
        // rien. Le champ retombait en sélecteur NATIF, et la recherche par nom
        // d'examen disparaissait — sur un catalogue long, le champ devenait
        // inutilisable.
        //
        // Le filtre est sans effet sur les autres appels (`$(document)`, `$tr`,
        // `$('#exam79Table')` ne sont pas des `<select>`) : aucun ne change de
        // comportement, et ceux qui passaient un select se mettent à fonctionner.
        $root.filter(CIBLE).each(function () {
            applySelect2($(this));
        });

        $root.find(CIBLE).each(function () {
            applySelect2($(this));
        });
    };

    // Initialisation au chargement + détection des selects injectés ensuite.
    $(function () {
        window.initSelect2();

        if (window.MutationObserver && document.body) {
            var observer = new MutationObserver(function (mutations) {
                mutations.forEach(function (m) {
                    if (!m.addedNodes || !m.addedNodes.length) {
                        return;
                    }
                    m.addedNodes.forEach(function (node) {
                        if (node.nodeType !== 1) {
                            return;
                        }
                        var $added = $(node);
                        if (
                            $added.is('select.select2, select.form-control, select.form-select') ||
                            $added.find('select.select2, select.form-control, select.form-select').length
                        ) {
                            window.initSelect2($added);
                        }
                    });
                });
            });
            observer.observe(document.body, { childList: true, subtree: true });
        }
    });
})(window.jQuery);
