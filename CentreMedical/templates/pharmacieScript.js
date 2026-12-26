
  $(document).ready(function() {
             initSelect2();
             $('#besoins').on('click',function (e) {
                   affiche()
                });
             //$('#besoins').on('click')
               $('#besoins').change(function (e) {
                   affiche()
                });


                $('#example1').DataTable();

              $('#fprm2').submit(function (e) {
                         e.preventDefault();
                          var postData = $(this).serializeArray();
                          // $('.idcode').each(function(i, obj) {
                          //        postData.push({name:'idcode',value:$(this).text() });
                          //    });
						  //
                          // $('.qte').each(function(i, obj) {
                          //        postData.push({name:'qte',value:$(this).val() });
                          //    });

                        
                         swal({
                          title: "Confirmation ?",
                                    text: "Voulez-vous vraiment Valider ?",
                                    type: "warning",
                                    showCancelButton: true,
                                    confirmButtonColor: "#DD6B55",
                                    confirmButtonText: "Valider",
                                   cancelButtonText: "Annuler",
                                    closeOnConfirm: false
                                
                         }, function(isConfirm){
                          if(isConfirm==true){
                            //alert('hello')
                            /*
                            $('#qteliv').each(function() {
                              console.log($(this).val())
                              postData.push({name:'qtlivr',value:$(this).val() });
                          });*/
                            console.log(postData)
                            $.ajax({
                              url: '{% url 'centremedical:pharmatie' %}',
                              type: 'POST',
                               data:postData,
                              async: false,
                              success: function (data) {
                                   $('#msx').show();
                                   
                            if(data.id=="0"){


                            }else{


                            $('#tabbody').empty();
                            $('#code').val(data.code);
                            swal.close(); // Fermer la boîte de dialogue SweetAlert
                            $.toast({
                              heading: 'Centre Medical',
                              text:"L'opération effectuée avec success",
                              position: 'top-right',
                              loaderBg: '#ff6849',
                              icon: 'success',
                              hideAfter: 3500,
                              stack: 6
                          });
                            impresson($('#besoins').val())
                            
                            //location.reload();

                            }


                                 /*
                                 
                                  if(data.id=="0"){
      
                                       $.toast({
                                          heading: 'Centre Medical',
                                          text: data.msg,
                                          position: 'top-right',
                                          loaderBg: '#ff6849',
                                          icon: 'error',
                                          hideAfter: 3500
      
                                      });
                                  }else{
      
      
                                        $.toast({
                                              heading: 'Centre Medical',
                                              text:data.msg,
                                              position: 'top-right',
                                              loaderBg: '#ff6849',
                                              icon: 'success',
                                              hideAfter: 3500,
                                              stack: 6
                                          });
                                        impresson($('#besoins').val())
                                        //location.reload();
      
      
      
      
                                  }
                                 */

      
                              },error:function (data) {
      
                                  }
                              })
                          }
                         
              })

								;





                        });

            /*
              $(document).on("change", ".qte", function () {

                    var idcode=$(this).closest('tr').find('.idcode').text()
                    var qte=$(this).closest('tr').find('.qte').val()
				    $.ajax({
                        url: '{% url 'gestionstock:etatbesoin2' %}',
                        type: 'POST',
                         data:{
                        'csrfmiddlewaretoken': '{{ csrf_token }}',
                        'idcode': idcode,
                        'qte': qte
                    },
                        async: false,
                        success: function (data) {


                        },error:function (data) {

                            }
                        });

				});
            */
    });



            function affiche()
    {

    try{
    var oTABLE=$('#dataTable').DataTable({
    "bProcessing":true,
    "sAjaxSource":"{% url 'centremedical:getfacture' %}?besoins="+$('#besoins').val(),
	"drawCallback": function(settings) {
		   //do whatever
		},
		"initComplete": function(settings, json) {
        // Add an event listener for the inputs once the table is initialized
        $('#dataTable').on('input', '.qte', function() {
            var $input = $(this);
            var qteLivree = parseFloat($input.val());
            var stock = parseFloat($input.closest('tr').find('td').eq(4).text()); // Colonne de stock (index 4)
            var qcm = parseFloat($input.closest('tr').find('td').eq(5).text())
            var initialValue = $input.attr('data-initial-value'); // Valeur initiale

            // Récupérer la ligne contenant l'input
            var $row = $input.closest('tr');

            if (!isNaN(qteLivree) && !isNaN(stock) && qteLivree > stock ) {
                $input.val(initialValue); 
                $row.addClass('table-danger'); // Ajouter la classe Bootstrap danger à la ligne
                setTimeout(() => $row.removeClass('table-danger'), 5000); // Retirer la couleur après 3 secondes
                swal("Info", "La quantité insérée est supérieure à la quantité en stock. veuillez modifier la quantité ou laisser la quantité commandée par défaut", "info");
               // alert(""); // Message d'erreur
            }  else {
              $row.removeClass('table-danger'); // Supprimer la couleur si la valeur est valide
          }
         
            if (!isNaN(qteLivree) && !isNaN(qcm) && qteLivree > qcm ) {
              $input.val(initialValue); 
              $row.addClass('table-danger'); // Ajouter la classe Bootstrap danger à la ligne
              setTimeout(() => $row.removeClass('table-danger'), 5000); // Retirer la couleur après 3 secondes
              swal("Info", "La quantité insérée est supérieure à la quantité commandée. veuillez la modifiée ou laisser la quantité commandée par défaut", "info");
              
          } else {
            $row.removeClass('table-danger'); // Supprimer la couleur si la valeur est valide
        }
        });
    },
    "columns":[

    {"data":'id','render':function (data) {

                    return '<span class="idcode">'+data+'</span>'
                }},
    {"data":'article_id'},
    {"data":'article__designation'},
    {"data":'emb1'},
    {"data":'stock'},
    {"data":'qte'},
    {"data":'qteliv','render':function (data) {

                    return '<input class="form-control qte" style="background-color: white;color: red" type="text" name="qteliv" id="qteliv" value="'+data+'" data-initial-value="' + data + '" required>'
                }},
    {"data":'dateop'},
    {"data":'location__designation'},
    {"data":'locationfour__designation'}

    ],

    "bDestroy":true
    });
    
    



    
    }catch(e){}
    }

     function impresson(bon){

		   $('#besoins').find('[value="' + bon + '"]').remove();
		   $('#besoins').val("").change();

                            $('#btnv').attr('class','spinner-border spinner-border-sm mr-2');
                            var cmp=0;

    $.ajax({
    url: '{% url 'centremedical:fac' %}',
    type: 'POST',
     data:{
         'csrfmiddlewaretoken': '{{ csrf_token }}',
         'bon': bon
     },
    success: function(d){

       if(d=="true"){
        $('#btnv').attr('class','');
         //window.open('{{ MEDIA_URL }}fac.pdf');
          {#//pdf#}
                                    var iframe = document.createElement('iframe');
                                    // iframe.id = 'pdfIframe'
                                    iframe.className='pdfIframe'
                                    document.body.appendChild(iframe);
                                    iframe.style.display = 'none';
                                    iframe.onload = function () {
                                        setTimeout(function () {
                                            iframe.focus();
                                            iframe.contentWindow.print(0);
                                            // document.body.removeChild(iframe)
                                        }, 1);
                                    };
                                    //add --kiosk --kiosk-printing icone chrome
                                    //add --kiosk-printing icone chrome
                                    iframe.src = "{{ MEDIA_URL }}facture.pdf";

                                                    }                  //pdf
         }
         //location.reload();

    },
    error: function(request, status, err) {
        $('#btnv').attr('class','');
        alert((status == "timeout") ? "Timeout" : "error: " + request + status + err);
    }
     });
    
  }
