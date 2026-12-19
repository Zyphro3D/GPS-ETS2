/* minimap commune (overlay RP, page Téléphone) : routes à 400 m autour de la voiture, avant en haut ; repère du jeu : avant = (-sin cap, cos cap), écran x = -x, y = -z */
/* fond : carte de l'Eifel rendue par le jeu, lue chez le joueur (/rp/gps/tile, BCn brut) et décodée par la carte graphique ; sans le jeu ou sans WebGL : fond noir + réseau GPS */
var ZT={lv:null,LV:{},L:{},C:{},n:0,gl:undefined,mph:false,base:window.ZC_GPS||'/rp/gps'};
fetch(ZT.base+'/tiles').then(function(r){return r.json()}).then(function(d){var k=Object.keys(d).map(Number).sort(function(a,b){return a-b});if(!k.length)return;k.forEach(function(l){var o=ZT.LV[l]={};d[l].forEach(function(t){o[t[0]+','+t[1]]=t[2]})});ZT.lv=k[0];ZT.L=ZT.LV[ZT.lv]}).catch(function(){});
function zcGL(){if(ZT.gl!==undefined)return ZT.gl;ZT.gl=null;var c=document.createElement('canvas'),g=c.getContext('webgl',{preserveDrawingBuffer:true,alpha:true,premultipliedAlpha:false});if(!g)return null;
 var s3=g.getExtension('WEBGL_compressed_texture_s3tc'),bp=g.getExtension('EXT_texture_compression_bptc'),F={};if(s3){F[13]=s3.COMPRESSED_RGBA_S3TC_DXT1_EXT;F[17]=s3.COMPRESSED_RGBA_S3TC_DXT5_EXT}if(bp)F[34]=bp.COMPRESSED_RGBA_BPTC_UNORM_EXT;
 var p=g.createProgram();[[g.VERTEX_SHADER,'attribute vec2 a;varying vec2 v;void main(){v=vec2(a.x+1.,1.-a.y)/2.;gl_Position=vec4(a,0.,1.);}'],[g.FRAGMENT_SHADER,'precision mediump float;varying vec2 v;uniform sampler2D t;void main(){gl_FragColor=texture2D(t,v);}']].forEach(function(x){var h=g.createShader(x[0]);g.shaderSource(h,x[1]);g.compileShader(h);g.attachShader(p,h)});g.linkProgram(p);g.useProgram(p);
 g.bindBuffer(g.ARRAY_BUFFER,g.createBuffer());g.bufferData(g.ARRAY_BUFFER,new Float32Array([-1,-1,1,-1,-1,1,1,1]),g.STATIC_DRAW);var l=g.getAttribLocation(p,'a');g.enableVertexAttribArray(l);g.vertexAttribPointer(l,2,g.FLOAT,false,0,0);
 g.bindTexture(g.TEXTURE_2D,g.createTexture());[g.TEXTURE_MIN_FILTER,g.TEXTURE_MAG_FILTER].forEach(function(k){g.texParameteri(g.TEXTURE_2D,k,g.LINEAR)});[g.TEXTURE_WRAP_S,g.TEXTURE_WRAP_T].forEach(function(k){g.texParameteri(g.TEXTURE_2D,k,g.CLAMP_TO_EDGE)});
 return ZT.gl={c:c,g:g,F:F}}
/* tuile du jeu -> canvas : blocs remis en lignes (le jeu les range par sous-tuiles tw x th), envoi à la carte graphique, recadrage w x h */
function zcDecode(buf,H){var o=zcGL();if(!o||!o.F[H[2]])return null;var w=H[0],h=H[1],tw=H[3],th=H[4],bb=H[5],nx=Math.ceil(w/tw),ny=Math.ceil(h/th),FW=nx*tw,FH=ny*th,row=tw/4*bb,src=new Uint8Array(buf),all=new Uint8Array(FW/4*FH/4*bb);
 for(var j=0;j<ny;j++)for(var i=0;i<nx;i++){var t=(j*nx+i)*row*(th/4);for(var y=0;y<th/4;y++)all.set(src.subarray(t+y*row,t+y*row+row),((j*th/4+y)*FW/4+i*tw/4)*bb)}
 var g=o.g;o.c.width=FW;o.c.height=FH;g.viewport(0,0,FW,FH);g.clearColor(0,0,0,0);g.clear(g.COLOR_BUFFER_BIT);g.compressedTexImage2D(g.TEXTURE_2D,0,o.F[H[2]],FW,FH,0,all);g.drawArrays(g.TRIANGLE_STRIP,0,4);
 var k=document.createElement('canvas');k.width=w;k.height=h;k.getContext('2d').drawImage(o.c,0,0,w,h,0,0,w,h);return k}
function zcPart(c,x,y,l){return fetch(ZT.base+'/tile?c='+c+'&l='+l+'&x='+x+'&y='+y).then(function(r){if(!r.ok)return null;var H=(r.headers.get('X-Tile')||'').split(',').map(Number);return r.arrayBuffer().then(function(b){return H.length===6?zcDecode(b,H):null})}).catch(function(){return null})}
/* tuile (x, y) du niveau l (défaut : le plus détaillé) ; null tant qu'elle se charge ; cache de 60 tuiles décodées */
function zcTile(x,y,l){if(l==null)l=ZT.lv;var L=ZT.LV[l]||{},id=l+':'+x+','+y,m=L[x+','+y];if(!m)return null;if(id in ZT.C)return ZT.C[id];ZT.C[id]=null;ZT.n++;
 if(ZT.n>60){ZT.C={};ZT.C[id]=null;ZT.n=1}
 Promise.all([m&1?zcPart('background',x,y,l):null,m&2?zcPart('roads',x,y,l):null]).then(function(a){if(!a[0]&&!a[1])return;var b=a[0]||a[1],k=document.createElement('canvas');k.width=b.width;k.height=b.height;var c=k.getContext('2d');c.fillStyle='#183829';c.fillRect(0,0,k.width,k.height);a.forEach(function(t){if(t)c.drawImage(t,0,0,k.width,k.height)});ZT.C[id]=k;ZT.ok=1});return null}
/* distance au format des unités choisies (km / miles) */
function zcDist(v){if(v==null)return '';if(ZT.mph){var mi=v/1609.344;return mi>=0.1?mi.toFixed(1)+' mi':Math.round(v*3.28084/50)*50+' ft'}return v>=1000?(v/1000).toFixed(1).replace('.',ZT.dec||'.')+' km':Math.round(v)+' m'}
function zcMiniFlat(cv,M,NET,POI,LEG){var W=cv.clientWidth,H=cv.clientHeight,dp=window.devicePixelRatio||1;if(!W)return;if(cv.width!==W*dp){cv.width=W*dp;cv.height=H*dp}
 var c=cv.getContext('2d');c.setTransform(dp,0,0,dp,0,0);c.fillStyle='#000';c.fillRect(0,0,W,H);if(!M||!M.car)return;
 var R0=ZT.ok?250:400,k=Math.min(W,H)/2/R0,x0=M.car[0],z0=M.car[1],h=M.heading,bg=0;
 c.save();c.translate(W/2,H*0.62);var rot=h!=null?-Math.PI/2-Math.atan2(-Math.cos(h),Math.sin(h)):0;c.rotate(rot);
 function X(x){return -(x-x0)*k}function Y(z){return -(z-z0)*k}
 if(ZT.lv!=null){var T=512*Math.pow(2,ZT.lv),rr=R0*1.9;for(var ix=Math.floor((x0-rr)/T);ix<=Math.floor((x0+rr)/T);ix++)for(var iz=Math.floor((z0-rr)/T);iz<=Math.floor((z0+rr)/T);iz++){var im=zcTile(ix,iz);if(!im)continue;bg++;
  c.save();c.translate(X(ix*T),Y(iz*T));c.scale(-k*T/im.width,-k*T/im.height);c.drawImage(im,0,0);c.restore()}}
 if(NET&&!bg){var n=NET.nodes,e=NET.edges,r2=(R0*1.8)*(R0*1.8);c.lineCap='round';[0,1].forEach(function(big){c.beginPath();c.strokeStyle=big?'#8a8f96':'#4a4e55';c.lineWidth=big?4:3;
  for(var j=0;j<e.length;j+=3){if(e[j+2]!==big)continue;var a=2*e[j],b=2*e[j+1],dx=n[a]-x0,dz=n[a+1]-z0;if(dx*dx+dz*dz>r2){dx=n[b]-x0;dz=n[b+1]-z0;if(dx*dx+dz*dz>r2)continue}
   c.moveTo(X(n[a]),Y(n[a+1]));c.lineTo(X(n[b]),Y(n[b+1]))}c.stroke()})}
 if(M.route){c.beginPath();c.strokeStyle='#fabc3c';c.lineWidth=6;c.lineJoin='round';M.route.forEach(function(p,i){i?c.lineTo(X(p[0]),Y(p[1])):c.moveTo(X(p[0]),Y(p[1]))});c.stroke()}
 /* points d'intérêt : marqueur de la carte du jeu (carré coloré, glyphe blanc, pointe), nom des villages ; texte toujours droit */
 var seen={};
 if(POI){var rr=R0*1.3;
  c.textAlign='center';c.textBaseline='middle';POI.forEach(function(p){var dx=p[2]-x0,dz=p[3]-z0;if(dx*dx+dz*dz>rr*rr)return;c.save();c.translate(X(p[2]),Y(p[3]));c.rotate(-rot);
   if(p[0]==='village'){c.font='600 15px Rajdhani,system-ui,sans-serif';c.lineWidth=3;c.strokeStyle='#000';c.strokeText(p[1],0,0);c.fillStyle='#eceff3';c.fillText(p[1],0,0)}
   else{seen[{gas:'station',restaurant:'food',hotel:'food'}[p[0]]||p[0]]=p[0];zcPin(c,0,0,p[0],9)}c.restore()})}
 if(M.goal){c.fillStyle='#bd0000';c.beginPath();c.arc(X(M.goal[0]),Y(M.goal[1]),8,0,7);c.fill()}
 c.restore();c.fillStyle='#44ea78';c.beginPath();c.moveTo(W/2,H*0.62-11);c.lineTo(W/2+8,H*0.62+9);c.lineTo(W/2,H*0.62+4);c.lineTo(W/2-8,H*0.62+9);c.closePath();c.fill();
 /* limitation du tronçon (OSM) : panneau rond en haut à gauche ; en mph si ZT.mph (unités impériales) ; -1 = sans limite (panneau de fin) */
 if(M.limit){var r=Math.max(16,Math.min(26,W/12)),px=r+6,py=r+6;c.beginPath();c.arc(px,py,r,0,7);c.fillStyle='#fff';c.fill();
  if(M.limit<0){c.lineWidth=2;c.strokeStyle='#333';c.stroke();c.beginPath();c.moveTo(px-r*.7,py+r*.7);c.lineTo(px+r*.7,py-r*.7);c.lineWidth=r*.18;c.stroke()}
  else{c.lineWidth=r*.22;c.strokeStyle='#d0021b';c.beginPath();c.arc(px,py,r-r*.11,0,7);c.stroke();var v=ZT.mph?Math.round(M.limit/1.609344/5)*5:M.limit;
   c.fillStyle='#000';c.textAlign='center';c.textBaseline='middle';c.font='700 '+Math.round(r*(v>=100?.8:.95))+'px Rajdhani,system-ui,sans-serif';c.fillText(v,px,py+1)}}
 /* légende : seulement les icônes visibles, en bas à gauche */
 if(LEG){var y=H-8;c.textAlign='left';c.textBaseline='middle';c.font='600 12px Rajdhani,system-ui,sans-serif';
  Object.keys(LEG).forEach(function(k){var s=seen[k];if(!s)return;c.fillStyle='rgba(0,0,0,.7)';c.fillRect(2,y-9,c.measureText(LEG[k]).width+28,18);
   zcPin(c,12,y,s,7,true);
   c.textAlign='left';c.font='600 12px Rajdhani,system-ui,sans-serif';c.fillStyle='#eceff3';c.fillText(LEG[k],23,y);y-=19})}}
/* grande carte (page RP) : même présentation que la carte d'EvoPanel, nord en haut (écran x = x, y = z), carte du jeu par tuiles,
   niveau choisi selon le zoom (le niveau plus grossier sert d'attente) ; V = {cx, cz, k px/m} ; R = {car, heading, route:{points, goal}} */
/* marqueurs des lieux : ceux de la carte d'AC EVO : carré de la couleur de la catégorie (uicomponents.css du jeu, data-poi),
   bord sombre, glyphe blanc de la police d'icônes du jeu, petite pointe blanche sur le lieu. [couleur, lettre de secours, glyphe acevoicons] */
var ZST={gas:['#379c61','E','c'],station:['#379c61','E','c'],repair:['#379c61','R','c'],toll:['#c9a227','€'],radar:['#ee6a3a','R','d'],garage:['#537cbf','G','f'],dealer:['#537cbf','C','f'],
 restaurant:['#973b4f','R','j'],hotel:['#4c3873','H','i'],meet:['#697587','P','a'],parking:['#697587','P','a'],landmark:['#359aa3','★','e'],statue:['#a3874b','S','k'],timeattack:['#d04027','T','b'],border:['#3d5a99','⚑'],recruit:['#7a4fb0','A'],viewpoint:['#359aa3','◉'],truckstop:['#697587','P'],weigh:['#8a6d3b','t'],sprint:['#16689c','S','g']};
/* icônes des lieux : la police d'icônes du jeu du joueur (mêmes pictogrammes que la carte d'AC EVO) ; sans elle, une lettre */
var ZFI=false;try{var _zf=new FontFace('zcEvoIco','url('+ZT.base+'/font)');_zf.load().then(function(f){document.fonts.add(f);ZFI=true}).catch(function(){})}catch(e){}
/* (x, y) = le lieu : la pointe le touche, le carré est au-dessus ; leg : sans pointe, centré (légende) */
function zcPin(c,x,y,kind,r,leg){var s=ZST[kind]||['#697587','•'],g=ZFI&&s[2],t=leg?0:Math.max(3,r*.45),cy=leg?y:y-t-r,b=Math.max(1.5,r/6);
 c.save();c.shadowColor='rgba(0,0,0,.6)';c.shadowBlur=3;
 if(t){c.fillStyle='#fff';c.beginPath();c.moveTo(x-t*.8,cy+r);c.lineTo(x+t*.8,cy+r);c.lineTo(x,y);c.closePath();c.fill()}
 c.fillStyle='rgba(27,27,27,.8)';c.fillRect(x-r-b,cy-r-b,2*(r+b),2*(r+b));c.shadowBlur=0;c.fillStyle=s[0];c.fillRect(x-r,cy-r,2*r,2*r);
 if(typeof ZPI!=='undefined'&&ZPI[kind]){zcGlyph(c,ZPI[kind],x,cy,r*.82);c.restore();return}
 c.fillStyle='#fff';c.textAlign='center';c.textBaseline='middle';c.font=g?Math.round(r*1.3)+'px zcEvoIco':'700 '+Math.round(r*1.2)+'px system-ui,sans-serif';c.fillText(g||s[1],x,cy+(g?0:1));c.restore()}
/* pictogramme vectoriel (page qui définit ZPI : GPS ETS2/ATS) : [['f'|'s', chemin SVG 24×24], …] ; f = rempli (pair-impair), s = trait */
var _zp={};function zcGlyph(c,ic,x,y,h){c.save();c.translate(x-h,y-h);c.scale(h/12,h/12);c.fillStyle=c.strokeStyle='#fff';c.lineWidth=2.2;c.lineCap=c.lineJoin='round';
 ic.forEach(function(q){var P=_zp[q[1]]||(_zp[q[1]]=new Path2D(q[1]));if(q[0]==='f')c.fill(P,'evenodd');else c.stroke(P)});c.restore()}
/* cartouche de numéro de route (étiquettes de la carte du jeu : fr_a31, fr_e21, de_a3…) ; couleurs usuelles du pays */
var ZRC={e:['#0b7a3b','#fff'],fr_a:['#c8102e','#fff'],fr_n:['#c8102e','#fff'],fr_d:['#f2c200','#111'],de_a:['#1f4fa3','#fff'],de_b:['#f2c200','#111'],uk_m:['#1f4fa3','#fff'],uk_a:['#0b6e3a','#f2c200'],
 it_a:['#0b7a3b','#fff'],ch_a:['#c8102e','#fff'],at_a:['#1f4fa3','#fff'],nl_a:['#c8102e','#fff'],be_a:['#1f4fa3','#fff'],pl_a:['#c8102e','#fff'],pl_s:['#c8102e','#fff'],cz_d:['#c8102e','#fff'],es_a:['#1f4fa3','#fff'],pt_a:['#1f4fa3','#fff'],us_i:['#1f4fa3','#fff']};
function zcRoadLabel(n){var m=/^([a-z]+)_([a-z]+)(\w*)$/.exec(n||'');return m?{t:(m[2]+m[3]).toUpperCase(),col:m[2]==='e'?ZRC.e:(ZRC[m[1]+'_'+m[2]]||['#3d5a99','#fff'])}:null}
function zcShield(c,x,y,name,sz){var L=zcRoadLabel(name);if(!L)return;c.save();c.font='700 '+sz+'px Rajdhani,system-ui,sans-serif';c.textAlign='center';c.textBaseline='middle';
 var w=c.measureText(L.t).width+sz*.7,h=sz*1.25;c.shadowColor='rgba(0,0,0,.55)';c.shadowBlur=3;c.fillStyle='#fff';c.beginPath();c.roundRect?c.roundRect(x-w/2-1.5,y-h/2-1.5,w+3,h+3,sz*.3):c.rect(x-w/2-1.5,y-h/2-1.5,w+3,h+3);c.fill();
 c.shadowBlur=0;c.fillStyle=L.col[0];c.beginPath();c.roundRect?c.roundRect(x-w/2,y-h/2,w,h,sz*.25):c.rect(x-w/2,y-h/2,w,h);c.fill();c.fillStyle=L.col[1];c.fillText(L.t,x,y+sz*.06);c.restore()}
/* ---- grande carte : palettes façon Waze (chaussée claire bordée d'un liseré, grandes routes ambrées, tracé bleu) ----
   ZT.pal est posé par la page ; les largeurs suivent le zoom pour que les routes restent des routes et non des cheveux. */
var ZPAL={sombre:{bg:'#1b2430',cas:'#121922',sm:'#6d7c91',big:'#c9913f',rt:'#33b5ff',rtc:'#0b3d6b',lab:'#eceff3',halo:'rgba(8,10,12,.85)'},
 clair:{bg:'#ecefe9',cas:'#b9c1cb',sm:'#ffffff',big:'#f3c468',rt:'#1b86d8',rtc:'#ffffff',lab:'#2b333d',halo:'rgba(255,255,255,.92)'}};
function zcPal(){return ZPAL[ZT.pal]||ZPAL.sombre}
function zcBig(cv,V,R,NET,POI){var P=zcPal();var W=cv.clientWidth,H=cv.clientHeight,dp=window.devicePixelRatio||1;if(!W)return;if(cv.width!==Math.round(W*dp)||cv.height!==Math.round(H*dp)){cv.width=Math.round(W*dp);cv.height=Math.round(H*dp)}
 var c=cv.getContext('2d');c.setTransform(dp,0,0,dp,0,0);c.fillStyle=P.bg;c.fillRect(0,0,W,H);var k=V.k;
 function X(x){return (x-V.cx)*k+W/2}function Y(z){return (z-V.cz)*k+H/2}
 var lv=Object.keys(ZT.LV).map(Number).sort(function(a,b){return a-b}),drawn=0;
 if(lv.length){var want=Math.max(lv[0],Math.min(lv[lv.length-1],Math.round(Math.log2(2/k)))),x0=V.cx-W/2/k,x1=V.cx+W/2/k,z0=V.cz-H/2/k,z1=V.cz+H/2/k;
  c.imageSmoothingQuality='high';
  [Math.min(lv[lv.length-1],want+2),want].forEach(function(l,pass){if(pass&&l===want&&want+2===l)return;var T=512*Math.pow(2,l);
   for(var ix=Math.floor(x0/T);ix<=Math.floor(x1/T);ix++)for(var iz=Math.floor(z0/T);iz<=Math.floor(z1/T);iz++){var im=zcTile(ix,iz,l);if(!im)continue;drawn++;c.drawImage(im,X(ix*T),Y(iz*T),T*k+.5,T*k+.5)}})}
 if(!drawn&&NET){var n=NET.nodes,e=NET.edges,ws=Math.max(1,Math.min(5,k*13)),wb=Math.max(1.6,Math.min(9,k*24));c.lineJoin=c.lineCap='round';
  /* liseré d'abord sur tout le réseau, chaussée ensuite : les croisements restent nets */
  [[0,P.cas,Math.min(ws+2.6,ws*1.9)],[1,P.cas,Math.min(wb+3,wb*1.9)],[0,P.sm,ws],[1,P.big,wb]].forEach(function(L){c.beginPath();c.strokeStyle=L[1];c.lineWidth=L[2];
   for(var j=0;j<e.length;j+=3){if(e[j+2]!==L[0])continue;var a=2*e[j],b=2*e[j+1];c.moveTo(X(n[a]),Y(n[a+1]));c.lineTo(X(n[b]),Y(n[b+1]))}c.stroke()})}
 c.lineJoin=c.lineCap='round';
 if(R&&R.route&&R.route.points){var q=R.route.points;[[P.rtc,Math.max(7,Math.min(14,k*16))],[P.rt,Math.max(4,Math.min(10,k*11))]].forEach(function(s){c.beginPath();c.strokeStyle=s[0];c.lineWidth=s[1];q.forEach(function(p,i){i?c.lineTo(X(p[0]),Y(p[1])):c.moveTo(X(p[0]),Y(p[1]))});c.stroke()})}
 var lab=function(t,x,y,size,col){c.font='700 '+size+'px Rajdhani,system-ui,sans-serif';c.lineWidth=4;c.strokeStyle=P.halo;c.strokeText(t,x,y);c.fillStyle=col;c.fillText(t,x,y)};
 c.textAlign='center';c.textBaseline='middle';
 (POI||[]).forEach(function(p){var x=X(p[2]),y=Y(p[3]);if(x<-60||x>W+60||y<-20||y>H+20)return;
  if(p[0]==='village'){if(k>0.02)lab(p[1].toUpperCase(),x,y,k>0.3?16:13,P.lab);return}
  if(p[0]==='road'){if(k>0.03)zcShield(c,x,y,p[1],k>0.3?14:12);return}
  if(k<0.08)return;zcPin(c,x,y,p[0],k>0.5?14:12);if(k>0.5){c.textAlign='left';lab(p[1],x+16,y-15,13,P.lab);c.textAlign='center'}});
 if(R&&R.route&&R.route.goal){var g=R.route.goal,gx=X(g[0]),gy=Y(g[1]);c.fillStyle='#bd0000';c.strokeStyle='#fff';c.lineWidth=2;c.beginPath();c.moveTo(gx,gy);c.arc(gx,gy-18,9,Math.PI*.8,Math.PI*2.2);c.closePath();c.fill();c.stroke();c.fillStyle='#fff';c.beginPath();c.arc(gx,gy-18,3.5,0,7);c.fill()}
 if(R&&R.car){var cx=X(R.car[0]),cy=Y(R.car[1]),h=R.heading;c.save();c.translate(cx,cy);if(h!=null)c.rotate(Math.atan2(Math.cos(h),-Math.sin(h))+Math.PI/2);
  c.fillStyle='rgba(68,234,120,.22)';c.beginPath();c.arc(0,0,18,0,7);c.fill();c.fillStyle='#44ea78';c.strokeStyle='#0b0f17';c.lineWidth=2;c.beginPath();c.moveTo(0,-12);c.lineTo(9,10);c.lineTo(0,5);c.lineTo(-9,10);c.closePath();c.fill();c.stroke();c.restore()}
 return drawn}

/* ---- vue de guidage façon Waze / Google Maps ----
   carte cap en haut, inclinée en 3D (perspective CSS sur le canvas), voiture en bas, tracé bleu épais ;
   par-dessus (non inclinés) : bandeau de la manœuvre, puis la suivante, vitesse et limitation. */
var ZNI={straight:'M20 36V8M20 8l-9 9M20 8l9 9',slight_left:'M24 36V22L14 10M14 10v10M14 10h10',slight_right:'M16 36V22L26 10M26 10v10M26 10H16',
 left:'M26 36V20H8M8 20l8-8M8 20l8 8',right:'M14 36V20h18M32 20l-8-8M32 20l-8 8',sharp_left:'M28 36V12L10 30M10 30V18M10 30h12',sharp_right:'M12 36V12l18 18M30 30V18M30 30H18',
 uturn:'M28 36V16a8 8 0 0 0-16 0v12M12 28l-6-6M12 28l6-6',roundabout:'M20 36v-8M20 28a8 8 0 1 1 8-8M28 20l-6 0M28 20v-7',arrive:'M12 36V6l18 7-18 7',"continue":'M20 36V8M20 8l-9 9M20 8l9 9'};
function zcIcon(k,sz){return '<svg viewBox="0 0 40 40" width="'+sz+'" height="'+sz+'" aria-hidden="true"><path d="'+(ZNI[k]||ZNI.straight)+'" fill="none" stroke="#fff" stroke-width="4.5" stroke-linecap="round" stroke-linejoin="round"/></svg>'}
var ZNCSS='.zn-h{position:absolute;inset:0;pointer-events:none;font-family:Rajdhani,system-ui,sans-serif;color:#fff;container-type:size}'+
 '.zn-b{position:absolute;left:4%;right:4%;top:3%;display:flex;align-items:center;gap:3cqmin;padding:2.4cqmin 3.5cqmin;border-radius:2.5cqmin;background:#0f7b4a;box-shadow:0 1cqmin 4cqmin rgba(0,0,0,.5)}'+
 '.zn-b.w{background:#c62828}.zn-b svg{flex:none;width:13cqmin;height:13cqmin}.zn-d{font:700 9cqmin/1 Rajdhani,system-ui,sans-serif}.zn-s{font:600 5cqmin/1.15 Rajdhani,system-ui,sans-serif;opacity:.92;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}'+
 '.zn-t{position:absolute;left:4%;top:calc(3% + 20cqmin);display:flex;align-items:center;gap:1.5cqmin;padding:1cqmin 2.5cqmin;border-radius:0 0 2cqmin 2cqmin;background:#0a5a35;font:600 4.6cqmin/1 Rajdhani,system-ui,sans-serif}.zn-t svg{width:6cqmin;height:6cqmin}'+
 '.zn-v{position:absolute;right:4%;bottom:3%;display:flex;align-items:center;gap:1.5cqmin}.zn-sp{width:14cqmin;height:14cqmin;border-radius:50%;background:rgba(18,22,28,.92);display:flex;flex-direction:column;align-items:center;justify-content:center;font:700 6cqmin/1 Rajdhani,system-ui,sans-serif}.zn-sp small{font-size:3cqmin;color:#9aa6b2}.zn-sp.o{background:#c62828}'+
 '.zn-l{width:12cqmin;height:12cqmin;border-radius:50%;background:#fff;border:1.6cqmin solid #d0021b;color:#111;display:flex;align-items:center;justify-content:center;font:700 5.2cqmin/1 Rajdhani,system-ui,sans-serif;box-sizing:border-box}';
/* lieux posés à plat sur un calque non incliné (page qui règle ZT.poiOver : GPS ETS2/ATS) : position projetée par la vraie matrice 3D du canvas,
   icônes droites, taille presque fixe (un peu plus petites au loin), cachées sous le bandeau ; L = [[lieu, u, v]] en pixels CSS du canvas incliné */
function zcPoiOver(cv,Z,L){var P=cv.parentNode,o=Z.po;if(!o){o=Z.po=document.createElement('canvas');o.style.cssText='position:absolute;inset:0;width:100%;height:100%;pointer-events:none';P.insertBefore(o,Z.car)}
 var PW=P.clientWidth,PH=P.clientHeight,dp=Math.min(2,window.devicePixelRatio||1);if(o.width!==Math.round(PW*dp)||o.height!==Math.round(PH*dp)){o.width=Math.round(PW*dp);o.height=Math.round(PH*dp)}
 var c=o.getContext('2d');c.setTransform(dp,0,0,dp,0,0);c.clearRect(0,0,PW,PH);var tf=cv.style.transform;if(Z.tf!==tf){Z.tf=tf;Z.m=new DOMMatrix(getComputedStyle(cv).transform)}
 var w=cv.offsetWidth,h=cv.offsetHeight,ox=cv.offsetLeft+w/2,oy=cv.offsetTop+h,top=PH*.2,S=[];
 L.forEach(function(q){var t=Z.m.transformPoint(new DOMPoint(q[1]-w/2,q[2]-h,0,1));if(t.w<=0)return;var x=ox+t.x/t.w,y=oy+t.y/t.w;if(x<-40||x>PW+40||y<top||y>PH+40)return;S.push([q[0],x,y,1/t.w])});
 S.sort(function(a,b){return a[2]-b[2]});c.textAlign='center';c.textBaseline='middle';
 S.forEach(function(s){var p=s[0],k=Math.max(.85,Math.min(1.2,s[3])),R=ZT.poiR||17;c.save();c.globalAlpha=Math.min(1,(s[2]-top)/(PH*.1));c.translate(s[1],s[2]);
  if(p[0]==='village'){c.font='700 '+Math.round(20*k)+'px Rajdhani,system-ui,sans-serif';c.lineWidth=5;c.strokeStyle='#0d141c';c.strokeText(p[1].toUpperCase(),0,0);c.fillStyle='#e8eef5';c.fillText(p[1].toUpperCase(),0,0)}
  else if(p[0]==='road')zcShield(c,0,0,p[1],Math.round(18*k));else zcPin(c,0,0,p[0],R*k);c.restore()})}
function zcNavBox(cv){if(cv._zn)return cv._zn;var P=cv.parentNode;if(getComputedStyle(P).position==='static')P.style.position='relative';P.style.overflow='hidden';
 if(!document.getElementById('zncss')){var st=document.createElement('style');st.id='zncss';st.textContent=ZNCSS;document.head.appendChild(st)}
 /* plan incliné de 45° vu à 1,4 hauteur : le canvas fait 2,3 x 2,4 la case pour couvrir jusqu'au bandeau ; voiture à 85 % du canvas = 22 % au-dessus du bas */
 cv.style.position='absolute';cv.style.left='-65%';cv.style.width='230%';cv.style.top='-140%';cv.style.height='240%';cv.style.transformOrigin='50% 100%';
 var f=document.createElement('div');f.style.cssText='position:absolute;inset:0 0 auto 0;height:40%;background:linear-gradient(#16202b 35%,rgba(22,32,43,0));pointer-events:none';P.appendChild(f);
 /* bas de la vue : la zone sous la voiture, toute proche, est très agrandie par la perspective (rayures sur téléphone) : fondue */
 var fb=document.createElement('div');fb.style.cssText='position:absolute;inset:auto 0 0 0;height:16%;background:linear-gradient(rgba(22,32,43,0),#16202b 70%);pointer-events:none';P.appendChild(fb);
 var car=document.createElement('div');car.innerHTML='<svg viewBox="0 0 60 60" width="100%" height="100%" aria-hidden="true"><ellipse cx="30" cy="34" rx="26" ry="14" fill="rgba(51,181,255,.28)"/><path d="M30 6 47 50 30 40 13 50Z" fill="#fff" stroke="#0b3d6b" stroke-width="4" stroke-linejoin="round"/><path d="M30 16 41 44 30 37 19 44Z" fill="#33b5ff"/></svg>';
 car.style.cssText='position:absolute;left:50%;bottom:22%;width:14%;aspect-ratio:1;transform:translate(-50%,50%);pointer-events:none;display:none';P.appendChild(car);
 var h=document.createElement('div');h.className='zn-h';P.appendChild(h);P.style.background='#16202b';return cv._zn={h:h,k:'',P:P,car:car}}
function zcMini(cv,M,NET,POI,LEG){var Z=zcNavBox(cv),W=cv.clientWidth,H=cv.clientHeight,HB=Z.P.clientHeight,dp=Math.min(1.5,window.devicePixelRatio||1);if(!W)return;
 var pt='perspective('+Math.round(HB*1.4)+'px) rotateX(45deg)';if(cv.style.transform!==pt)cv.style.transform=pt;
 if(cv.width!==Math.round(W*dp)||cv.height!==Math.round(H*dp)){cv.width=Math.round(W*dp);cv.height=Math.round(H*dp)}var c=cv.getContext('2d');c.setTransform(1,0,0,1,0,0);c.clearRect(0,0,cv.width,cv.height);c.setTransform(dp,0,0,dp,0,0);c.fillStyle='#16202b';c.fillRect(0,0,W,H);
 zcHud(Z,M);Z.car.style.display=M&&M.car?'':'none';if(!M||!M.car)return;
 var cy=H*0.846,k=HB*0.8/280,x0=M.car[0],z0=M.car[1],h=M.heading,R0=Math.hypot(W,H)/k;
 c.save();c.translate(W/2,cy);var rot=h!=null?-Math.PI/2-Math.atan2(-Math.cos(h),Math.sin(h)):0;c.rotate(rot);
 function X(x){return -(x-x0)*k}function Y(z){return -(z-z0)*k}
 /* fond : carte du jeu atténuée (bâtiments, forêts) sous les routes vectorielles */
 if(ZT.lv!=null){var T=512*Math.pow(2,ZT.lv),rr=R0*0.75;c.globalAlpha=0.55;for(var ix=Math.floor((x0-rr)/T);ix<=Math.floor((x0+rr)/T);ix++)for(var iz=Math.floor((z0-rr)/T);iz<=Math.floor((z0+rr)/T);iz++){var im=zcTile(ix,iz);if(!im)continue;
  c.save();c.translate(X(ix*T),Y(iz*T));c.scale(-k*T/im.width,-k*T/im.height);c.drawImage(im,0,0);c.restore()}c.globalAlpha=1}
 if(NET){var n=NET.nodes,e=NET.edges,r2=R0*R0*0.6;c.lineCap=c.lineJoin='round';
  [[0,'#0d141c',8],[1,'#0d141c',12],[0,'#55657a',6],[1,'#8193a8',9]].forEach(function(L){c.beginPath();c.strokeStyle=L[1];c.lineWidth=L[2];
   for(var j=0;j<e.length;j+=3){if(e[j+2]!==L[0])continue;var a=2*e[j],b=2*e[j+1],dx=n[a]-x0,dz=n[a+1]-z0;if(dx*dx+dz*dz>r2){dx=n[b]-x0;dz=n[b+1]-z0;if(dx*dx+dz*dz>r2)continue}c.moveTo(X(n[a]),Y(n[a+1]));c.lineTo(X(n[b]),Y(n[b+1]))}c.stroke()})}
 if(M.route){[['#0b3d6b',17],['#33b5ff',12]].forEach(function(L){c.beginPath();c.strokeStyle=L[0];c.lineWidth=L[1];M.route.forEach(function(p,i){i?c.lineTo(X(p[0]),Y(p[1])):c.moveTo(X(p[0]),Y(p[1]))});c.stroke()})}
 if(POI&&ZT.poiOver){var Lp=[],cr=Math.cos(rot),sr=Math.sin(rot);POI.forEach(function(p){var dx=p[2]-x0,dz=p[3]-z0;if(dx*dx+dz*dz>R0*R0*0.5)return;var a=X(p[2]),b=Y(p[3]);Lp.push([p,W/2+cr*a-sr*b,cy+sr*a+cr*b])});zcPoiOver(cv,Z,Lp)}
 else if(POI){c.textAlign='center';c.textBaseline='middle';POI.forEach(function(p){var dx=p[2]-x0,dz=p[3]-z0;if(dx*dx+dz*dz>R0*R0*0.5)return;c.save();c.translate(X(p[2]),Y(p[3]));c.rotate(-rot);
  if(p[0]==='village'){c.font='700 '+Math.round(22)+'px Rajdhani,system-ui,sans-serif';c.lineWidth=5;c.strokeStyle='#0d141c';c.strokeText(p[1].toUpperCase(),0,0);c.fillStyle='#e8eef5';c.fillText(p[1].toUpperCase(),0,0)}
  else if(p[0]==='road')zcShield(c,0,0,p[1],20);else zcPin(c,0,0,p[0],ZT.poiR||17);c.restore()})}
 if(M.goal){c.save();c.translate(X(M.goal[0]),Y(M.goal[1]));c.rotate(-rot);c.fillStyle='#e53935';c.strokeStyle='#fff';c.lineWidth=3;c.beginPath();c.moveTo(0,0);c.arc(0,-26,13,Math.PI*.8,Math.PI*2.2);c.closePath();c.fill();c.stroke();c.fillStyle='#fff';c.beginPath();c.arc(0,-26,5,0,7);c.fill();c.restore()}
 c.restore();
}
function zcHud(Z,M){var N=M&&M.next,g=M&&M.route&&M.state&&M.state!=='idle',w=M&&M.state==='wrong_way',key=JSON.stringify(M?[N,M.after,M.dist_next,M.state,M.speed,M.limit,ZT.mph]:0);if(key===Z.k)return;Z.k=key;var h='';
 if(M&&(g||w)&&N){var nm=N.kind==='roundabout'?(window.ZNT&&ZNT.rb||'Sortie {}').replace('{}',N.exit):N.name||(ZT.toArrive&&N.kind!=='arrive'?'':(M.to||''));
  h+='<div class="zn-b'+(w?' w':'')+'">'+zcIcon(N.kind,40)+'<div style="min-width:0"><div class="zn-d">'+(w||N.now?(window.ZNT&&ZNT.ut||'Demi-tour'):zcDist(M.dist_next))+'</div><div class="zn-s">'+zcEsc(w?(window.ZNT&&ZNT.wr||'Tu roules à contresens de l’itinéraire'):nm)+'</div></div></div>';
  var A=M.after;if(A&&!w&&A.at-N.at<300&&A.kind!=='arrive')h+='<div class="zn-t">'+(window.ZNT&&ZNT.then||'Puis')+' '+zcIcon(A.kind,20)+'</div>';}
 if(M&&M.car){var sp=M.speed||0,lim=M.limit,mph=ZT.mph,over=lim>0&&sp>lim+3;h+='<div class="zn-v">'+(lim?'<div class="zn-l">'+(lim<0?'∞':mph?Math.round(lim/1.609344/5)*5:lim)+'</div>':'')+'<div class="zn-sp'+(over?' o':'')+'">'+(mph?Math.round(sp/1.609344):sp)+'<small>'+(mph?'mph':'km/h')+'</small></div></div>'}
 Z.h.innerHTML=h}
function zcEsc(s){return String(s==null?'':s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]})}
