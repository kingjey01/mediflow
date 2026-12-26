/**
 * Contenu texte long dans les cellules de DataTables — comportement GLOBAL.
 *
 * Principe
 * --------
 * 1. Chaque cellule est enrobée d'un <div class="dt-clip"> borné à la largeur
 *    que la cellule occupe DÉJÀ (mesurée après le calcul de mise en page de
 *    DataTables). La colonne ne change donc pas de largeur, la ligne reste sur
 *    une seule ligne, et le texte qui déborde est remplacé par « ... ».
 * 2. Le contenu complet n'est présenté que si le texte est RÉELLEMENT tronqué
 *    (scrollWidth > clientWidth) : en aperçu au survol, et de façon figée au
 *    DOUBLE-CLIC.
 *
 * Le CLIC SIMPLE n'est jamais touché : il est déjà utilisé ailleurs (chargement
 * des données d'un patient pour modification, sélection de ligne dans les
 * écrans de stock). Aucun preventDefault() ni stopPropagation() n'est appelé :
 * les gestionnaires click/dblclick existants continuent de s'exécuter.
 *
 * Les tableaux qui gèrent DÉJÀ le double-clic (bons de commande : un
 * double-clic y supprime la ligne) sont automatiquement écartés du
 * double-clic — ils conservent l'aperçu au survol. La détection est faite au
 * moment de l'événement, donc indépendante de l'ordre d'initialisation.
 * Un tableau peut aussi se mettre à l'écart avec l'attribut
 * `data-dt-sans-dblclick`.
 *
 * Ce fichier ne touche ni au backend, ni aux modèles, ni aux données, et ne
 * modifie pas la structure des tableaux.
 */
(function ($) {
    'use strict';

    var SELECTEUR_TABLE = 'table.dataTable';
    var SELECTEUR_CELLULE = SELECTEUR_TABLE + ' tbody td[data-dt-tronque]';
    var CLASSE_CLIP = 'dt-clip';
    var ATTRIBUT_TRONQUE = 'data-dt-tronque';
    var ID_BULLE = 'dt-texte-complet';
    var DELAI_APERCU = 140;   // ms : évite le clignotement au passage de la souris
    var MARGE = 8;            // px : garde-fou avec les bords de la fenêtre

    var minuteur = null;
    var celluleApercu = null;
    var celluleEpinglee = null;

    /* ------------------------------------------------------------------
     * Cellules concernées
     * ------------------------------------------------------------------ */

    // Éléments dont la présence interdit de toucher à la cellule (exigence 6).
    var INTERACTIFS = 'button, a[href], input:not([type="hidden"]), select, textarea, ' +
                      'label, .btn, [data-toggle], [data-bs-toggle], [role="button"]';

    function estInteractive(td) {
        return td.querySelector(INTERACTIFS) !== null;
    }

    function estVide(td) {
        return td.textContent.trim() === '';
    }

    function clipDe(td) {
        var premier = td.firstElementChild;
        if (premier && premier.parentNode === td && premier.classList.contains(CLASSE_CLIP)) {
            return premier;
        }
        return null;
    }

    /* ------------------------------------------------------------------
     * Troncature
     * ------------------------------------------------------------------ */

    function restaurer(td) {
        var clip = clipDe(td);
        if (!clip) {
            return;
        }
        while (clip.firstChild) {
            td.insertBefore(clip.firstChild, clip);
        }
        td.removeChild(clip);
        td.removeAttribute(ATTRIBUT_TRONQUE);
    }

    function restaurerTout() {
        $(SELECTEUR_TABLE).find('tbody td').each(function () {
            restaurer(this);
        });
    }

    function traiterCellule(td) {
        if (estInteractive(td) || estVide(td)) {
            return;
        }

        // On repart du contenu brut : sans cela, une nouvelle mesure se ferait
        // sur le texte déjà borné et les colonnes rétréciraient à chaque passage.
        restaurer(td);

        var largeur = td.clientWidth;
        if (largeur <= 0) {
            return;   // tableau masqué (modale fermée, onglet inactif) : on repassera
        }

        var clip = document.createElement('div');
        clip.className = CLASSE_CLIP;
        clip.style.maxWidth = largeur + 'px';
        while (td.firstChild) {
            clip.appendChild(td.firstChild);
        }
        td.appendChild(clip);

        if (clip.scrollWidth > clip.clientWidth + 1) {
            td.setAttribute(ATTRIBUT_TRONQUE, '1');
        }
    }

    function traiterTable(table) {
        var corps = table.tBodies;
        for (var i = 0; i < corps.length; i++) {
            var lignes = corps[i].rows;
            for (var j = 0; j < lignes.length; j++) {
                var cellules = lignes[j].cells;
                for (var k = 0; k < cellules.length; k++) {
                    traiterCellule(cellules[k]);
                }
            }
        }
    }

    function rafraichir() {
        $(SELECTEUR_TABLE).each(function () {
            traiterTable(this);
        });
    }

    /* ------------------------------------------------------------------
     * Contenu complet : bulle unique, légère (jamais de modale)
     * ------------------------------------------------------------------ */

    function bulle() {
        var el = document.getElementById(ID_BULLE);
        if (!el) {
            el = document.createElement('div');
            el.id = ID_BULLE;
            document.body.appendChild(el);
        }
        return el;
    }

    function texteComplet(td) {
        var brut = (clipDe(td) || td).textContent;
        // On conserve les retours à la ligne voulus, on supprime l'indentation
        // laissée par le gabarit HTML.
        return brut.replace(/[ \t\r]+/g, ' ').replace(/\n{3,}/g, '\n\n').trim();
    }

    function remplir(el, texte, epingle) {
        el.textContent = '';                      // textContent : aucune injection HTML
        var corps = document.createElement('div');
        corps.className = 'dt-texte-corps';
        corps.textContent = texte;
        el.appendChild(corps);

        if (epingle) {
            var fermer = document.createElement('button');
            fermer.type = 'button';
            fermer.className = 'dt-fermer';
            fermer.setAttribute('aria-label', 'Fermer');
            fermer.textContent = '×';
            el.appendChild(fermer);
        }
    }

    function positionner(el, td) {
        var cadre = td.getBoundingClientRect();
        var vueL = document.documentElement.clientWidth;
        var vueH = document.documentElement.clientHeight;

        el.style.display = 'block';
        var largeur = el.offsetWidth;
        var hauteur = el.offsetHeight;

        var gauche = cadre.left + window.pageXOffset;
        if (gauche + largeur > vueL - MARGE) {
            gauche = vueL - MARGE - largeur;
        }
        if (gauche < MARGE) {
            gauche = MARGE;
        }

        var haut = cadre.bottom + window.pageYOffset + 6;
        if (haut + hauteur > window.pageYOffset + vueH - MARGE && cadre.top - hauteur - 6 > 0) {
            haut = cadre.top + window.pageYOffset - hauteur - 6;
        }

        el.style.left = gauche + 'px';
        el.style.top = Math.max(haut, window.pageYOffset + MARGE) + 'px';
    }

    function afficherApercu(td) {
        if (celluleEpinglee) {
            return;   // une bulle figée a la priorité
        }
        var el = bulle();
        el.classList.remove('dt-epingle');
        remplir(el, texteComplet(td), false);
        positionner(el, td);
        celluleApercu = td;
    }

    function masquerApercu() {
        if (minuteur) {
            clearTimeout(minuteur);
            minuteur = null;
        }
        celluleApercu = null;
        if (celluleEpinglee) {
            return;
        }
        var el = document.getElementById(ID_BULLE);
        if (el) {
            el.style.display = 'none';
        }
    }

    function planifierApercu(td) {
        if (minuteur) {
            clearTimeout(minuteur);
        }
        minuteur = setTimeout(function () {
            minuteur = null;
            afficherApercu(td);
        }, DELAI_APERCU);
    }

    function epingler(td) {
        if (celluleEpinglee === td) {
            detacher();
            return;
        }
        var el = bulle();
        el.classList.add('dt-epingle');
        remplir(el, texteComplet(td), true);
        positionner(el, td);
        celluleEpinglee = td;
    }

    function detacher() {
        celluleEpinglee = null;
        var el = document.getElementById(ID_BULLE);
        if (el) {
            el.classList.remove('dt-epingle');
            el.style.display = 'none';
            el.textContent = '';
        }
    }

    /* ------------------------------------------------------------------
     * Double-clic déjà pris ailleurs (bons de commande)
     * ------------------------------------------------------------------ */

    function aUnGestionnaire(el, type) {
        try {
            var evenements = $._data(el, 'events');
            return !!(evenements && evenements[type] && evenements[type].length);
        } catch (err) {
            return false;
        }
    }

    function dblclickDejaPris(td) {
        var noeud = td;
        while (noeud && noeud.nodeType === 1) {
            if (noeud.hasAttribute && noeud.hasAttribute('data-dt-sans-dblclick')) {
                return true;
            }
            if (aUnGestionnaire(noeud, 'dblclick')) {
                return true;   // un dblclick est déjà branché ici : on s'abstient
            }
            if (noeud.tagName === 'TABLE') {
                break;
            }
            noeud = noeud.parentNode;
        }
        return false;
    }

    /* ------------------------------------------------------------------
     * Branchements (aucun listener sur click)
     * ------------------------------------------------------------------ */

    $(document)
        .on('init.dt draw.dt column-visibility.dt', SELECTEUR_TABLE, function () {
            detacher();
            traiterTable(this);
        })

        // Un seul survol global : il faut aussi savoir masquer l'aperçu quand la
        // souris quitte une cellule tronquée pour une cellule quelconque (ou pour
        // une zone sans cellule), sinon l'aperçu précédent reste affiché.
        .on('mouseover', function (e) {
            if (celluleEpinglee) {
                return;   // une bulle figée a la priorité
            }

            var cible = e.target;
            var td = (cible && cible.closest) ? cible.closest('td[' + ATTRIBUT_TRONQUE + ']') : null;

            if (!td || !$(td).closest(SELECTEUR_TABLE).length) {
                if (celluleApercu || minuteur) {
                    masquerApercu();
                }
                return;
            }

            if (e.relatedTarget && td.contains(e.relatedTarget)) {
                return;   // simple déplacement à l'intérieur de la cellule
            }
            planifierApercu(td);
        })

        .on('mouseout', function (e) {
            // Sortie de la fenêtre : aucun mouseover ne suivra pour masquer.
            if (!e.relatedTarget && !celluleEpinglee) {
                masquerApercu();
            }
        })

        .on('dblclick', SELECTEUR_CELLULE, function () {
            if (dblclickDejaPris(this)) {
                return;   // le double-clic de ce tableau garde son rôle
            }
            epingler(this);
        })

        .on('click', '#' + ID_BULLE + ' .dt-fermer', function () {
            detacher();
        })

        .on('keydown', function (e) {
            if (e.key === 'Escape' || e.keyCode === 27) {
                detacher();
                masquerApercu();
            }
        })

        .on('click', function (e) {
            if (!celluleEpinglee) {
                return;
            }
            if ($(e.target).closest('#' + ID_BULLE).length) {
                return;   // clic dans la bulle
            }
            if ($(e.target).closest('td')[0] === celluleEpinglee) {
                return;   // re-clic sur la cellule : laisse le dblclick faire son office
            }
            detacher();
        });

    $(window).on('scroll', function () {
        detacher();
        masquerApercu();
    });

    var minuteurRedim = null;
    $(window).on('resize', function () {
        detacher();
        if (minuteurRedim) {
            clearTimeout(minuteurRedim);
        }
        minuteurRedim = setTimeout(function () {
            minuteurRedim = null;
            // On restaure le contenu brut avant que DataTables ne recalcule ses
            // largeurs : sinon il mesurerait les cellules déjà bornées et les
            // colonnes rétréciraient un peu plus à chaque redimensionnement.
            restaurerTout();
            $(SELECTEUR_TABLE).each(function () {
                if ($.fn.DataTable && $.fn.DataTable.isDataTable(this)) {
                    try {
                        $(this).DataTable().columns.adjust();
                    } catch (err) {
                        /* tableau détruit entre-temps : sans conséquence */
                    }
                }
            });
            rafraichir();
        }, 300);
    });

    // Contenus révélés après coup (onglets, modales, panneaux dépliés).
    $(document).on('shown.bs.modal shown.bs.tab shown.bs.collapse', function () {
        rafraichir();
    });

    // Une modale s'ouvre : on retire tout de suite la bulle et l'aperçu. Sans
    // cela une bulle épinglée, positionnée par-dessus la modale, intercepterait
    // les clics destinés à celle-ci (ses boutons ne répondraient plus).
    $(document).on('show.bs.modal', function () {
        detacher();
        masquerApercu();
    });

    // Filet de sécurité : un tableau construit dans un conteneur masqué a des
    // cellules de largeur nulle ; on retente quelques fois après l'affichage.
    function rattraperMasquees(essais) {
        var restantes = $(SELECTEUR_TABLE).find('tbody td').filter(function () {
            return this.clientWidth > 0 && !clipDe(this) && !estInteractive(this) && !estVide(this);
        });
        if (restantes.length) {
            restantes.each(function () {
                traiterCellule(this);
            });
        }
        if (essais > 0) {
            setTimeout(function () {
                rattraperMasquees(essais - 1);
            }, 400);
        }
    }

    $(function () {
        rafraichir();
        rattraperMasquees(3);
    });

    // Point d'entrée manuel (diagnostic ou tableau créé hors DataTables).
    window.DtTexteLong = {
        rafraichir: rafraichir,
        detacher: detacher
    };

})(jQuery);
