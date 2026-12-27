/* Genres de lieux du GPS ETS2/ATS : pictogrammes, noms, couleurs (celles de ZST, minimap.js). Commun à gps.html et pc.html ;
   server.py (LIEUX) lit la liste des genres ici. */
/* pictogrammes dessinés pour ce GPS, 24×24 : explicites même petits */
var BED=[['f','M2 5h2.2v8H22v6h-2v-2.2H4.2V19H2z'],['f','M10 8.5h8.5A3.5 3.5 0 0 1 22 12v.2H10z'],['f','M7 10.7m-2.3 0a2.3 2.3 0 1 0 4.6 0a2.3 2.3 0 1 0-4.6 0']];
var ZPI={
 gas:[['f','M4 21V5a2 2 0 0 1 2-2h6a2 2 0 0 1 2 2v16zM6.5 5.5v4.5h5V5.5z'],['f','M2.5 19.5h13V22h-13z'],['s','M14 8.5h2.2l2.3 2.3v6.9a1.4 1.4 0 0 1-2.8 0V14H14']],
 parking:BED,hotel:BED,
 repair:[['f','M15.6 2.3a5.5 5.5 0 0 0-5.4 7.3L2.6 17.2a2.1 2.1 0 0 0 3 3l7.6-7.6a5.5 5.5 0 0 0 7.3-5.4l-3.3 3.3-3-.6-.6-3z']],
 toll:[['s','M12 12m-9.5 0a9.5 9.5 0 1 0 19 0a9.5 9.5 0 1 0-19 0'],['s','M15.6 8.2a4.6 4.6 0 1 0 0 7.6M7 10.7h6.5M7 13.3h6.5']],
 border:[['f','M3 4h2.5v17H3z'],['f','M5.5 8.5H22v4.5H5.5zM9 8.5v4.5h3.5V8.5zM16 8.5v4.5h3.5V8.5z']],
 weigh:[['s','M12 4v15M6.5 20h11M4.5 7.5h15'],['f','M1.8 14h6l-3-6zM16.2 14h6l-3-6z']],
 garage:[['f','M2.5 11 12 3.5l9.5 7.5V21H2.5zM6.5 12.5V21h11v-8.5z'],['s','M6.5 15.5h11M6.5 18.5h11']],
 dealer:[['f','M1.5 5.5h12v10h-12zM13.5 8.5h4.2l3.3 3.3v3.7h-7.5z'],['f','M6 18m-2.2 0a2.2 2.2 0 1 0 4.4 0a2.2 2.2 0 1 0-4.4 0M17 18m-2.2 0a2.2 2.2 0 1 0 4.4 0a2.2 2.2 0 1 0-4.4 0']],
 recruit:[['f','M12 7.5m-4 0a4 4 0 1 0 8 0a4 4 0 1 0-8 0'],['f','M4 21.5a8 8 0 0 1 16 0z']],
 radar:[['f','M3 5h12a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2H3zM9 10m-3 0a3 3 0 1 0 6 0a3 3 0 1 0-6 0'],['f','M8 15h2.4v7H8z'],['s','M20 5.5l2-1.5M20.5 10h2.5M20 14.5l2 1.5']],
 truckstop:[['s','M7 3v18M4.5 3v5a2.5 2.5 0 0 0 5 0V3M17 21V3c-2.6 1.2-3.6 4.5-3.6 8.5H17']],
 landmark:[['f','M12 2.2l2.9 6.4 7 .7-5.3 4.7 1.5 6.9L12 17.4l-6.1 3.5 1.5-6.9L2.1 9.3l7-.7z']],
 viewpoint:[['f','M2.5 7.5H7L9 4.5h6l2 3h4.5V20h-19zM12 13.5m-4 0a4 4 0 1 0 8 0a4 4 0 1 0-8 0']]};
var KINDS=[['bord','⟦Ordinateur de bord (pause, carburant, dégâts)⟧','#3a4856'],['road','⟦Numéros de route⟧','#c8102e'],['radar','⟦Radars⟧','#ee6a3a'],['gas','⟦Stations-service⟧','#379c61'],['repair','⟦Ateliers⟧','#379c61'],['parking','⟦Aires de repos (dormir)⟧','#697587'],['truckstop','⟦Relais routiers⟧','#697587'],['toll','⟦Péages⟧','#c9a227'],['border','⟦Frontières⟧','#3d5a99'],['weigh','⟦Pesées⟧','#8a6d3b'],
  ['garage','Garages','#537cbf'],['dealer','⟦Concessionnaires⟧','#537cbf'],['recruit','⟦Agences de recrutement⟧','#7a4fb0'],['hotel','⟦Hôtels⟧','#4c3873'],['landmark','⟦Sites remarquables⟧','#359aa3'],['viewpoint','⟦Points de vue⟧','#359aa3'],['village','⟦Villes⟧','#3a4856']];
var KNAME={};KINDS.forEach(function(k){KNAME[k[0]]=k[1]});
function picto(k){var ic=ZPI[k];if(!ic)return '•';return '<svg viewBox="0 0 24 24" width="80%" height="80%" aria-hidden="true">'+ic.map(function(q){return q[0]==='f'?'<path fill="#fff" fill-rule="evenodd" d="'+q[1]+'"/>':'<path fill="none" stroke="#fff" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" d="'+q[1]+'"/>'}).join('')+'</svg>'}
