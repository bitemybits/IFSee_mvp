// IFSee · Orthographic Revit preview. Metres, Z up, with optional local mesh placements.
// Each model shares a pair of indexed buffers. Orbiting never reparses geometry.
const clamp = (x, lo, hi) => Math.min(hi, Math.max(lo, x));
const add = (a,b,k=1) => a.map((v,i) => v + b[i]*k);
const dot = (a,b) => a[0]*b[0]+a[1]*b[1]+a[2]*b[2];
const bounds = () => ({min:[Infinity,Infinity,Infinity],max:[-Infinity,-Infinity,-Infinity]});
const middle = box => add(box.min, box.max).map(x => x/2);
function grow(box,x,y,z) {
  const {min,max}=box;
  min[0]=Math.min(min[0],x); min[1]=Math.min(min[1],y); min[2]=Math.min(min[2],z);
  max[0]=Math.max(max[0],x); max[1]=Math.max(max[1],y); max[2]=Math.max(max[2],z);
}
function axes(a,e) {
  const s=Math.sin(a), c=Math.cos(a), v=Math.sin(e), u=Math.cos(e);
  return [[-s,c,0],[-c*v,-s*v,u],[c*u,s*u,v]];
}
const palette = {
  IfcWall:'#e6e4dc',IfcSlab:'#cdd4d8',IfcRoof:'#92a6b3',IfcDoor:'#c7a27b',
  IfcWindow:'#76a9bc',IfcCurtainWall:'#7bb5be',IfcColumn:'#ccc8be',
  IfcBeam:'#a1b1bf',IfcStair:'#d2d0c8',IfcRailing:'#617987',IfcFurniture:'#d9b286',
  IfcPipeSegment:'#519fa3',IfcDuctSegment:'#708999',IfcPlate:'#82b4ba',
};

// The service validates stored mesh checksums before transmission. Consume the
// framed body incrementally, so even a large model never needs a full JSON tree
// or one contiguous arrayBuffer for the response.
export function loadBinaryPreview(response) {
  return readPreview(response);
}

async function readPreview(response) {
  const error = () => Error('Anteprima binaria incompleta o non valida');
  if (!response.ok || !response.body) throw error();
  const reader=response.body.getReader(), text=new TextDecoder('utf-8',{fatal:true});
  const little = new Uint8Array(new Uint16Array([1]).buffer)[0]===1;
  let chunk=new Uint8Array(), at=0;
  async function read(length) {
    const out=new Uint8Array(length);
    for(let filled=0; filled<length;){
      if(at===chunk.length) {
        const next=await reader.read();
        if(next.done) throw error();
        chunk=next.value; at=0;
      }
      const n=Math.min(length-filled,chunk.length-at);
      out.set(chunk.subarray(at,at+n),filled);
      at+=n; filled+=n;
    }
    return out;
  }
  async function numbers(Typed, n) {
    const bytes=await read(Typed.BYTES_PER_ELEMENT*n);
    if(!little) {
      const size=Typed.BYTES_PER_ELEMENT;
      for(let i=0;i<bytes.length;i+=size) bytes.subarray(i,i+size).reverse();
    }
    return new Typed(bytes.buffer);
  }
  const elements=[], meshes=new Map(), keys=new Set();
  try {
    if(text.decode(await read(4))!=='IFP1') throw error();
    while(true) {
      const head=new DataView((await read(8)).buffer);
      const metaBytes=head.getUint32(0,true), meshBytes=head.getUint32(4,true);
      if(!metaBytes){
        if(meshBytes!==elements.length || at!==chunk.length || !(await reader.read()).done) throw error();
        return {elements};
      }
      if(metaBytes>16*1024*1024) throw error();
      const item=JSON.parse(text.decode(await read(metaBytes)));
      if(!item?.key || keys.has(item.key) || !item.shape || !Array.isArray(item.origin) ||
         item.origin.length!==3 || !item.origin.every(Number.isFinite)) throw error();
      keys.add(item.key);
      let mesh=meshes.get(item.shape);
      if(meshBytes) {
        if(mesh || meshBytes<16) throw error();
        const header=await read(16), view=new DataView(header.buffer);
        const points=view.getUint32(4,true), faces=view.getUint32(8,true);
        if(text.decode(header.subarray(0,4))!=='IFM1' || points<3 || !faces ||
           16+24*points+12*faces!==meshBytes) throw error();
        mesh={vertices:await numbers(Float64Array,points*3),indices:await numbers(Uint32Array,faces*3)};
        meshes.set(item.shape,mesh);
      }
      if(!mesh) throw error();
      elements.push({...item,...mesh});
    }
  } catch(e) {
    try { await reader.cancel(); } catch { /* aborted by a revision change */ }
    throw e;
  } finally {
    reader.releaseLock();
  }
}

function prepare(elements, instanced, external) {
  const box=bounds(), objects=[], map=new Map(), meshes=new Map();
  const zero=[0,0,0];
  for (const elem of elements) {
    const {vertices:v,indices:t,origin:offset=zero,...info}=elem;
    if (!v?.length || !t?.length) continue;
    if (v.length%3 || t.length%3 || map.has(info.key)) throw Error("Geometria di anteprima incompleta");
    // Binary records that share a mesh point at the same typed arrays. A
    // different orientation, join or cut produces its own mesh on capture.
    const key=instanced ? v : elem;
    let mesh=meshes.get(key);
    if(!mesh) {
      const b=bounds();
      for(let j=0; j<v.length; j+=3) grow(b,v[j],v[j+1],v[j+2]);
      mesh={v,t,b,placements:[]};
      meshes.set(key,mesh);
    }
    const b={min:add(mesh.b.min,offset),max:add(mesh.b.max,offset)};
    grow(box,...b.min); grow(box,...b.max);
    let color=/^#[0-9a-f]{6}$/i.test(elem.color) ? elem.color : palette[elem.ifcClass] || '#b7c4cd';
    const n=parseInt(color.slice(1),16);
    const obj={box:b,info,rgb:[n>>16,(n>>8)&255,n&255],size:t.length,id:objects.length+1};
    objects.push(obj); map.set(elem.key,obj);
    mesh.placements.push({obj,offset});
  }
  if (!objects.length) throw Error("Nessuna geometria da visualizzare");
  if (objects.length>=0xffffff) throw Error("Troppi oggetti per l’anteprima locale");
  const origin=middle(box), radius=Math.max(.01,Math.hypot(...add(box.max,origin,-1)));
  if (!isFinite(radius)) throw Error("Coordinate non valide");
  for (const b of [box,...objects.map(o=>o.box)]) {
    b.min=add(b.min,origin,-1); b.max=add(b.max,origin,-1);
  }
  if (external) return {meshes,objects,map,box,radius,origin};
  // Singletons use one combined draw. Repeated shapes use one range and a
  // compact (translation, picking ID) record for each independent occurrence.
  const singles=[], repeats=[], groups=[];
  let points=0, count=0, instances=0, singleCount=0;
  for(const mesh of meshes.values()){
    points+=mesh.v.length/3; count+=mesh.t.length;
    if(mesh.placements.length===1){ singles.push(mesh); singleCount+=mesh.t.length; }
    else { repeats.push(mesh); instances+=mesh.placements.length; }
  }
  if(!instanced && count>900000) throw Error("Attiva WebGL 2 per visualizzare questo modello.");
  const vertices=new Float32Array(points*4), indices=new Uint32Array(count);
  const placements=new Float32Array(instances*4);
  let at=0, first=0, next=0;
  for(const {v,t,placements:copies} of singles.concat(repeats)){
    const shared=copies.length>1, base=at/4;
    const delta=shared ? zero : add(copies[0].offset,origin,-1);
    const id=shared ? 0 : copies[0].obj.id;
    if(shared) groups.push({first,size:t.length,start:next,count:copies.length});
    for(const {obj,offset} of copies){
      obj.first=first;
      if(shared) {
        obj.instance=next;
        placements.set([...add(offset,origin,-1),obj.id],4*next++);
      }
    }
    for (let j=0; j<v.length; j+=3) {
      vertices[at++]=v[j]+delta[0]; vertices[at++]=v[j+1]+delta[1];
      vertices[at++]=v[j+2]+delta[2]; vertices[at++]=id;
    }
    for (let j=0; j<t.length; ++j) {
      if (!Number.isInteger(t[j]) || t[j]<0 || t[j]>=v.length/3) throw Error("Indice di triangolo non valido");
      indices[first+j]=base+t[j];
    }
    first+=t.length;
  }
  return {vertices,indices,objects,map,box,radius,origin,placements,groups,singleCount};
}

// A light-space depth texture provides a grounded shadow. A second attachment
// holds exact element IDs for picking, including behind the moving cut plane.
const vertexSource = `#version 300 es
layout(location=0) in vec4 pos;
layout(location=1) in vec4 placement;
uniform mat3 frame;
uniform vec3 center,scale;
uniform int solo;
out vec3 world;
flat out int idx;
void main(){
  world=pos.w==0. ? pos.xyz+placement.xyz : pos.xyz;
  idx=int(pos.w==0. ? placement.w : pos.w);
  vec3 loc=frame*world-center;
  gl_Position=vec4(loc*scale,1.);
  if(solo!=0 && idx!=solo) gl_Position=vec4(2.,2.,2.,1.);
}`;
const clipSource = `#version 300 es
precision highp float;
precision highp int;
in vec3 world;
flat in int idx;
uniform vec4 plane;
float dist(){return dot(world,plane.xyz)+plane.w;}
`;
const shadowSource = clipSource+`
void main(){if(dist()>0.) discard;}`;
const light = `
uniform mat3 sun;
uniform float radius;
uniform highp sampler2D shadow;
float lightAt(vec3 p){
  vec3 q=sun*p*vec3(.485,.485,-.485)/radius+.5;
  if(min(q.x,q.y)<0. || max(q.x,q.y)>1. || q.z<0. || q.z>1.) return 1.;
  float amount=0.;
  for(int j=-1;j<=1;j++) for(int i=-1;i<=1;i++){
    vec2 uv=q.xy+vec2(i,j)/1536.;
    amount+=step(q.z-.0016,texture(shadow,uv).r);
  }
  return amount/9.;
}`;
const surfaceSource = clipSource+light+`
uniform mat3 frame;
uniform sampler2D palette;
uniform int selected;
layout(location=0) out vec4 paint;
layout(location=1) out vec4 ids;
void main(){
  vec3 N=normalize(cross(dFdx(world),dFdy(world)));
  float d=dist();
  float band=fwidth(d);
  if (d>0.) discard;
  vec3 base=texelFetch(palette,ivec2(idx%1024,idx/1024),0).rgb;
  vec3 sunDir=transpose(sun)[2];
  vec3 sky=vec3(.91,.96,1.)*(.73+.16*N.z);
  float cosine=max(0.,dot(N,sunDir));
  vec3 col=base*(sky+vec3(.20,.17,.135)*cosine)*mix(.895,1.,lightAt(world));
  col+=vec3(.015,.02,.024);
  if(selected==idx) col=vec3(.03,.73,.63)*(.80+.26*N.z+.13*cosine);
  if(band>0. && d> -1.5*band) col=vec3(.055,.46,.44);
  paint=vec4(col,1.);
  ids=vec4(vec3(idx&255,(idx>>8)&255,(idx>>16)&255)/255.,dot(N,vec3(.2,.3,.4))+.5);
}`;
const planeSource = `#version 300 es
void main(){
  vec2 v=vec2((gl_VertexID<<1)&2,gl_VertexID&2);
  gl_Position=vec4(v*2.-1.,0.,1.);
}`;
const finishSource = `#version 300 es
precision highp float;
precision highp int;
uniform highp sampler2D paint, ids;
uniform mat3 frame;
uniform vec3 center, scale;
uniform float floorZ, grid;
uniform bool edges, dark;
out vec4 outColor;
`+light+`
void main(){
  vec2 uv=gl_FragCoord.xy/vec2(textureSize(paint,0));
  vec4 px=texture(paint,uv);
  vec3 col=px.rgb;
  if(px.a<.5){
    mat3 f=transpose(frame);
    vec3 p=f*(vec3((uv*2.-1.)/scale.xy,0.)+center);
    vec3 eye=f[2];
    vec3 g=p+eye*((floorZ-p.z)/max(.005,eye.z));
    vec2 q=g.xy/grid;
    vec2 lines=abs(fract(q-.5)-.5)/max(vec2(.00001),fwidth(q));
    float fade=(1.-smoothstep(0.2,1.7,length(g.xy)/radius))*smoothstep(.05,.30,eye.z);
    float line=(1.-min(min(lines.x,lines.y),1.))*fade;
    if(dark) {
      col=mix(vec3(.13,.18,.22),vec3(.075,.104,.13),uv.y);
      col+=.075*line-.08*(1.-lightAt(g))*smoothstep(.05,.27,eye.z);
    } else {
      col=mix(vec3(.890,.916,.929),vec3(.971,.982,.987),uv.y);
      col-=.094*line+.106*(1.-lightAt(g))*smoothstep(.05,.27,eye.z);
    }
  } else if (edges) {
    vec4 face=texture(ids,uv);
    float a=0.;
    for(int i=0;i<4;i++){
      vec4 other=texture(ids,uv+vec2(i==1?1:i==3?-1:0,i==0?1:i==2?-1:0)/vec2(textureSize(ids,0)));
      a=max(a,any(notEqual(other.rgb,face.rgb)) ? 1. : smoothstep(.045,.12,abs(other.a-face.a))*.72);
    }
    col=mix(col,vec3(.12,.20,.24),a*.35);
  }
  outColor=vec4(col,1.);
}`;

function graphics(gl,scene) {
  const {vertices,indices,objects,radius,box}=scene;
  const {groups,singleCount}=scene;
  const limit=gl.getParameter(gl.MAX_TEXTURE_SIZE);
  const clean=[];
  const own=(obj,del)=>{clean.push(()=>del.call(gl,obj));return obj};
  function program(v,f) {
    const p=own(gl.createProgram(),gl.deleteProgram);
    for (const [type,src] of [[gl.VERTEX_SHADER,v],[gl.FRAGMENT_SHADER,f]]) {
      const s=gl.createShader(type);
      gl.shaderSource(s,src); gl.compileShader(s);
      if(!gl.getShaderParameter(s,gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(s));
      gl.attachShader(p,s); gl.deleteShader(s);
    }
    gl.linkProgram(p);
    if(!gl.getProgramParameter(p,gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(p));
    return p;
  }
  const fb=()=>own(gl.createFramebuffer(),gl.deleteFramebuffer);
  const depthFbo=fb(), mainFbo=fb();
  const cast=program(vertexSource,shadowSource), draw=program(vertexSource,surfaceSource), finish=program(planeSource,finishSource);
  const vao=own(gl.createVertexArray(),gl.deleteVertexArray);
  gl.bindVertexArray(vao);
  for (const [target,data] of [[gl.ARRAY_BUFFER,vertices],[gl.ELEMENT_ARRAY_BUFFER,indices]]) {
    gl.bindBuffer(target,own(gl.createBuffer(),gl.deleteBuffer));
    gl.bufferData(target,data,gl.STATIC_DRAW);
  }
  gl.enableVertexAttribArray(0);
  gl.vertexAttribPointer(0,4,gl.FLOAT,false,0,0);
  const instanceBuffer=groups.length ? own(gl.createBuffer(),gl.deleteBuffer) : null;
  if(instanceBuffer){
    gl.bindBuffer(gl.ARRAY_BUFFER,instanceBuffer);
    gl.bufferData(gl.ARRAY_BUFFER,scene.placements,gl.STATIC_DRAW);
    gl.vertexAttribDivisor(1,1);
    gl.bindBuffer(gl.ARRAY_BUFFER,null);
  }
  // bufferData reports allocation failures through the GL error flag.
  if(gl.getError()!==gl.NO_ERROR) throw Error("Caricamento della geometria nella memoria video non riuscito");
  scene.vertices=scene.indices=scene.placements=null;
  const textures=Array.from({length:5},()=>own(gl.createTexture(),gl.deleteTexture));
  function setTexture(n,w,h,depth=false,data=null){
    gl.activeTexture(gl.TEXTURE0+n); gl.bindTexture(gl.TEXTURE_2D,textures[n]);
    for (const p of [gl.TEXTURE_MIN_FILTER,gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D,p,gl.NEAREST);
    for (const p of [gl.TEXTURE_WRAP_S,gl.TEXTURE_WRAP_T]) gl.texParameteri(gl.TEXTURE_2D,p,gl.CLAMP_TO_EDGE);
    gl.texImage2D(gl.TEXTURE_2D,0,depth?gl.DEPTH_COMPONENT24:gl.RGBA8,w,h,0,
      depth?gl.DEPTH_COMPONENT:gl.RGBA,depth?gl.UNSIGNED_INT:gl.UNSIGNED_BYTE,data);
  }
  function attach(n,type){
    gl.framebufferTexture2D(gl.FRAMEBUFFER,type,gl.TEXTURE_2D,textures[n],0);
  }
  const ready=()=>{if(gl.checkFramebufferStatus(gl.FRAMEBUFFER)!==gl.FRAMEBUFFER_COMPLETE) throw Error("Memoria video insufficiente")};
  setTexture(0,1536,1536,true);
  gl.bindFramebuffer(gl.FRAMEBUFFER,depthFbo); attach(0,gl.DEPTH_ATTACHMENT);
  gl.drawBuffers([gl.NONE]); gl.readBuffer(gl.NONE); ready();
  const palette=new Uint8Array(Math.ceil((objects.length+1)/1024)*4096);
  const sun=axes(-2.25,1.02);
  const matrix=b=>[0,1,2].flatMap(i=>b.map(r=>r[i]));
  let width=0,height=0,lastShadow='',lastHighlights;
  function render(cam) {
    const {w,h,basis,center,zoom,section,solo,selected,highlights}=cam;
    if (width!==w || height!==h) {
      if (Math.max(w,h)>limit) throw Error("Dimensioni di anteprima eccessive");
      width=w; height=h;
      gl.bindFramebuffer(gl.FRAMEBUFFER,mainFbo);
      setTexture(1,w,h); attach(1,gl.COLOR_ATTACHMENT0);
      setTexture(2,w,h); attach(2,gl.COLOR_ATTACHMENT1);
      setTexture(3,w,h,true); attach(3,gl.DEPTH_ATTACHMENT);
      gl.drawBuffers([gl.COLOR_ATTACHMENT0,gl.COLOR_ATTACHMENT1]); ready();
    }
    if (lastHighlights!==highlights){
      for(const o of objects) palette.set(highlights.has(o.info.key)?[251,148,63]:o.rgb,o.id*4);
      setTexture(4,1024,palette.length/4096,false,palette);
      lastHighlights=highlights;
    }
    function use(p,b,c,scale){
      gl.useProgram(p);
      const u=key=>gl.getUniformLocation(p,key);
      gl.uniformMatrix3fv(u('frame'),false,matrix(b));
      gl.uniformMatrix3fv(u('sun'),false,matrix(sun));
      gl.uniform3fv(u('center'),c); gl.uniform3fv(u('scale'),scale);
      gl.uniform4fv(u('plane'),section);
      gl.uniform1i(u('solo'),solo); gl.uniform1i(u('selected'),selected);
      gl.uniform1i(u('shadow'),0); gl.uniform1i(u('paint'),1); gl.uniform1i(u('ids'),2);
      gl.uniform1i(u('palette'),4); gl.uniform1i(u('edges'),+cam.edges);
      gl.uniform1i(u('dark'),+cam.dark);
      gl.uniform1f(u('radius'),radius); gl.uniform1f(u('floorZ'),box.min[2]-.001*radius);
      gl.uniform1f(u('grid'),cam.grid);
    }
    const scale=[2*zoom/w,2*zoom/h,-.97/radius];
    const renderMesh=()=>{
      const obj=objects[solo-1];
      gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
      if(obj?.instance===undefined && (obj || singleCount)){
        gl.drawElements(gl.TRIANGLES,obj?.size ?? singleCount,gl.UNSIGNED_INT,(obj?.first||0)*4);
      }
      if(!instanceBuffer || (obj && obj.instance===undefined)) return;
      gl.bindBuffer(gl.ARRAY_BUFFER,instanceBuffer);
      gl.enableVertexAttribArray(1);
      const drawCopies=(first,size,start,count)=>{
        gl.vertexAttribPointer(1,4,gl.FLOAT,false,16,16*start);
        gl.drawElementsInstanced(gl.TRIANGLES,size,gl.UNSIGNED_INT,first*4,count);
      };
      if(obj) drawCopies(obj.first,obj.size,obj.instance,1);
      else for(const g of groups) drawCopies(g.first,g.size,g.start,g.count);
      gl.disableVertexAttribArray(1);
      gl.bindBuffer(gl.ARRAY_BUFFER,null);
    };
    gl.bindVertexArray(vao); gl.enable(gl.DEPTH_TEST);
    const shadowKey=solo+':'+section.join(',');
    if (lastShadow!==shadowKey){
      gl.bindFramebuffer(gl.FRAMEBUFFER,depthFbo);
      gl.viewport(0,0,1536,1536);
      use(cast,sun,[0,0,0],[.97/radius,.97/radius,-.97/radius]); renderMesh();
      lastShadow=shadowKey;
    }
    gl.bindFramebuffer(gl.FRAMEBUFFER,mainFbo);
    gl.viewport(0,0,w,h);
    use(draw,basis,center,scale); renderMesh();
    gl.bindFramebuffer(gl.FRAMEBUFFER,null); gl.disable(gl.DEPTH_TEST);
    gl.bindVertexArray(null);
    use(finish,basis,center,scale); gl.drawArrays(gl.TRIANGLES,0,3);
  }
  function pick(x,y){
    const pixel=new Uint8Array(4);
    gl.bindFramebuffer(gl.READ_FRAMEBUFFER,mainFbo);
    gl.readBuffer(gl.COLOR_ATTACHMENT1);
    gl.readPixels(x,height-1-y,1,1,gl.RGBA,gl.UNSIGNED_BYTE,pixel);
    gl.bindFramebuffer(gl.READ_FRAMEBUFFER,null);
    return pixel[0]+256*pixel[1]+65536*pixel[2];
  }
  return {render,pick,destroy:()=>{
    clean.reverse().forEach(fn=>fn());
    gl.getExtension('WEBGL_lose_context')?.loseContext();
  }};
}

const glyphs = {
  filter:'M3 5h18l-7 8v6l-4 2v-8Z',
  reset:'M8 4H4v4m12-4h4v4M4 16v4h4m12-4v4h-4M8 12h8m-4-4v8',
  top:'M4 4h16v16H4zM4 13h4m3 0h3V4m3 9h3',
  edges:'m12 2 9 5v10l-9 5-9-5V7zM3 7l9 5 9-5m-9 5v10',
  cut:'M5 9V4h14v5M5 15v5h14v-5M2 12h20M5 5l5 4m3-5 5 5',
  expand:'M4 9V4h5m6 0h5v5M4 15v5h5m6 0h5v-5',
  invert:'M4 8h16m-4-4 4 4-4 4M20 16H4m4 4-4-4 4-4',
  close:'m6 6 12 12M6 18 18 6',
  help:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0ZM9 9a3 3 0 1 1 4 2.8q-1 .5-1 2M12 17h.01',
};
const btn=(name,label,on)=>`<button type="button" data-act="${name}" aria-label="${label}" title="${label}" ${on===undefined?'':'aria-pressed="'+on+'"'}>
<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${glyphs[name]}"/></svg></button>`;
const fmt=new Intl.NumberFormat('it-IT',{maximumFractionDigits:3});
const distance=(a,b)=>Math.max(1,Math.hypot(a[0]-b[0],a[1]-b[1]));
function interval(target){
  const base=10**Math.floor(Math.log10(target));
  return [5,2,1].find(n=>n*base<=target)*base || base;
}
function notice(container,text) {
  const msg=document.createElement('div');
  msg.className='ifv-message'; msg.textContent=text;
  container.replaceChildren(msg);
}
export function createViewer(container,data,external=null) {
  const root=document.createElement('div');
  root.className='ifv';
  root.dataset.engine=external?'thatopen':'ifsee';
  container.replaceChildren(root);
  const listeners=new AbortController();
  const on=(el,event,handler,opts={})=>el.addEventListener(event,handler,{...opts,signal:listeners.signal});
  const $=sel=>root.querySelector(sel);
  const control=name=>$('[data-act="'+name+'"]');
  let gfx,observer,frame=0,failed=false;
  function destroy(){
    listeners.abort(); observer?.disconnect(); cancelAnimationFrame(frame);
    gfx?.destroy(); gfx=null; root.remove();
  }
  function fail(message){
    failed=true; listeners.abort(); observer?.disconnect(); cancelAnimationFrame(frame);
    gfx?.destroy(); gfx=null; notice(root,message);
  }
  const api={destroy,focus:()=>false,highlight:()=>{}};
  let scene;
  root.innerHTML=`<canvas tabindex="0" aria-label="Anteprima del modello. Frecce per ruotare, più o meno per lo zoom, Home per centrare."></canvas>
    <div class="ifv-tools" role="group" aria-label="Vista">
      ${btn('reset','Ripristina vista e sezione')}${btn('top','Pianta dall’alto',false)}${btn('edges',external?'Reticolo triangolare':'Mostra spigoli',!external)}
      ${btn('cut','Piano di sezione',false)}${external?btn('filter','Filtra per livello e proprietà',false):''}${btn('expand','Schermo intero')}
    </div>
    <svg class="ifv-axes" viewBox="-33 -33 66 66" aria-hidden="true">
      ${['#b85a57','#329578','#547db3'].map((c,i)=>`<g fill="${c}"><line stroke="${c}" stroke-width="1.6"/><text>${'XYZ'[i]}</text></g>`).join('')}
      <circle r="3" fill="#637986"/>
    </svg>
    <div class="ifv-scale"></div>
    <div class="ifv-section" hidden>
      ${['X','Y','Z'].map((a,i)=>`<button type="button" data-axis="${i}" title="Sezione ${a}" aria-pressed="${i===2}">${a}</button>`).join('')}
      <input type="range" step="any" aria-label="Posizione piano di sezione">
      <output></output>
      ${btn('invert','Inverti lato',false)}${btn('close','Rimuovi sezione')}
    </div>
    <div class="ifv-help" hidden>Premi la rotella per spostare la vista. Maiusc + rotella premuta per orbitare. Doppio clic con la rotella per centrare il modello. Scorri per lo zoom. Seleziona un elemento per vederne i dati. Premi Home per tornare alla vista iniziale.</div>
    <div class="ifv-question">${btn('help','Comandi del visualizzatore',false)}</div>
    <aside class="ifv-info" hidden>
      <button type="button" class="ifv-cancel" aria-label="Chiudi dettagli">×</button>
      <strong></strong><p></p><dl></dl>
      <div><button type="button" class="ifv-props" aria-expanded="false">Proprietà</button><button type="button" class="ifv-solo">Isola elemento</button></div>
    </aside>`;
  const canvas=$('canvas'), info=$('.ifv-info'), range=$('input[type=range]'), axis=$('.ifv-axes'), help=$('.ifv-help');
  const gl=canvas.getContext('webgl2',{antialias:false,alpha:false,preserveDrawingBuffer:false});
  if (external && !gl) { destroy(); throw Error('WebGL 2 richiesto'); }
  try { scene=prepare(data?.elements||[],!!gl,external); }
  catch(e){ fail(e.message); return api; }
  if(gl) {
    try{gfx=external ? external(canvas,gl,scene,invalidate) : graphics(gl,scene)}
    catch(e){
      if (external) { destroy(); throw e; }
      console.warn(e);
      gl.getExtension('WEBGL_lose_context')?.loseContext();
      fail('Errore grafico. Verifica WebGL 2 e la memoria video disponibile.');
      return api;
    }
    on(canvas,'webglcontextlost',()=>{if(!failed)fail('La scheda grafica non risponde. Riapri il modello per ricaricare la vista.')});
  } else {
    gfx=software(canvas,scene);
    if(!gfx){fail('Attiva WebGL 2 per visualizzare questo modello.');return api}
  }

  const {origin,box}=scene;
  const cam={w:1,h:1,zoom:1,selected:0,solo:0,edges:!external,highlights:new Set(),section:[0,0,0,-1]};
  const initialAngle=-1.01, initialElevation=.48;
  let angle=initialAngle, elevation=initialElevation, zoom=1, offset=[0,0,0], cut=false, dim=2, sign=1, pivot=[0,0,0];
  let W=0,H=0,fit=0;
  function invalidate(){
    if(!frame&&!failed) frame=requestAnimationFrame(redraw);
  }
  on(window,'ifsee-theme',invalidate);
  // Camera moves use model units, so zooming remains anchored under a pointer.
  function redraw(){
    frame=0;
    if(!gfx || !W || !H) return;
    cam.dark=document.documentElement.dataset.theme==='dark';
    cam.basis=axes(angle,elevation);
    const [right,up]=cam.basis;
    const target=scene.objects[fit-1]?.box ?? box;
    const half=add(target.max,target.min,-1).map(x=>x*.5);
    const projected=v=>dot(v.map(Math.abs),half)*2;
    const reservedX=fit && !info.hidden && W>590 ? 230 : 0;
    const reservedY=fit && !info.hidden && W<=590 ? 90 : 0;
    const pxPerM=Math.min(.83*(W-reservedX)/Math.max(.001,projected(right)), .77*(H-reservedY)/Math.max(.001,projected(up)));
    cam.zoom=zoom*pxPerM*cam.w/W;
    cam.grid=interval(68/pxPerM/zoom);
    cam.frameShift=[reservedX/2, (cut?0:7)-reservedY/2];
    cam.center=[dot(pivot,right)+offset[0]+cam.frameShift[0]/(pxPerM*zoom),
      dot(pivot,up)+offset[1]+cam.frameShift[1]/(pxPerM*zoom),0];
    const scale=$('.ifv-scale');
    scale.textContent=fmt.format(cam.grid)+' m';
    scale.style.width=Math.round(cam.grid*pxPerM*zoom)+'px';
    axis.querySelectorAll('g').forEach((g,i)=>{
      const x=right[i], y=-up[i], line=g.firstElementChild, label=g.lastElementChild;
      line.setAttribute('x2',x*18);line.setAttribute('y2',y*18);
      label.setAttribute('x',x*25);label.setAttribute('y',y*25);
      g.style.visibility=Math.hypot(x,y)<.18?'hidden':'visible';
    });
    control('top').setAttribute('aria-pressed',elevation===Math.PI/2);
    try{gfx.render(cam)}
    catch(e){console.warn(e);fail('Anteprima non disponibile. Prova a ridurre la dimensione del modello.')}
  }
  observer=new ResizeObserver(()=>{
    W=root.clientWidth; H=root.clientHeight;
    if(!W||!H) return;
    const ratio=gl ? Math.min(2,Math.sqrt(2600000/(W*H))) : Math.min(1.2,Math.sqrt(800000/(W*H)));
    cam.w=Math.max(1,Math.round(W*ratio));cam.h=Math.max(1,Math.round(H*ratio));
    if (!external) { canvas.width=cam.w; canvas.height=cam.h; }
    invalidate();
  });
  observer.observe(root);
  function view(id=0){
    fit=id; zoom=1; offset=[0,0,0];
    pivot=middle(scene.objects[id-1]?.box??box);
    invalidate();
  }
  function viewHelp(show){
    help.hidden=!show; control('help').setAttribute('aria-pressed',show);
  }
  function select(id){
    const obj=scene.objects[id-1];
    if(cam.solo && !obj){cam.solo=0; view()}
    cam.selected=obj?.id||0;
    info.hidden=!obj;
    if(obj){
      viewHelp(false);
      const e=obj.info;
      info.querySelector('strong').textContent=e.name||e.ifcClass||e.uid;
      info.querySelector('p').textContent=[e.ifcClass,e.level].filter(Boolean).join(' · ');
      const dl=info.querySelector('dl');
      info.classList.remove('is-open');
      $('.ifv-props').setAttribute('aria-expanded',false);
      $('.ifv-props').textContent='Proprietà';
      dl.replaceChildren();
      for(const [label,val] of [['Tipo',e.type],['Id istanza',e.uid],['Origine',e.source||'Modello principale'],['GlobalId',e.guid],...Object.entries(e.properties||{})]){
        if(val===undefined || val===null || val==='')continue;
        const term=document.createElement('dt'), value=document.createElement('dd');
        term.textContent=label; value.textContent=String(val); dl.append(term,value);
      }
      $('.ifv-solo').textContent=cam.solo?'Mostra tutto':'Isola elemento';
    }
    invalidate();
  }
  // Filtering is available in the batched That Open scene, including shared instances.
  let clearFilter=()=>{};
  if (external) {
    const panel=document.createElement('div');
    panel.className='ifv-filter'; panel.hidden=true;
    panel.innerHTML=`<label>Livello<select><option value="">Tutti i livelli</option></select></label>
      <label>Proprietà<select></select></label>
      <label>Valore<input type="search" placeholder="Contiene…" list="ifv-values" autocomplete="off"></label>
      <datalist id="ifv-values"></datalist>
      <div><span role="status"></span><button type="button">Azzera</button></div>`;
    root.append(panel);
    const [level,field]=panel.querySelectorAll('select'), search=panel.querySelector('input');
    const properties=new Set(), levels=new Set();
    for(const {info} of scene.objects) {
      if(info.level) levels.add(info.level);
      for(const name of Object.keys(info.properties||{}))properties.add(name);
    }
    const sorted=set=>[...set].sort((a,b)=>a.localeCompare(b,'it',{numeric:true}));
    for(const name of sorted(levels))level.add(new Option(name,name));
    const options=[['Categoria','pCategory'],['Famiglia','pFamily'],['Tipo','type'],
      ['Istanza','instance'],['Classe IFC','ifcClass'],['GlobalId','guid']];
    properties.delete('Category');properties.delete('Family');
    for(const name of sorted(properties))options.push([name,'p'+name]);
    for(const [label,id] of options)field.add(new Option(label,id));
    const value=e=>field.value==='instance' ? [e.name,e.uid].join(' ') :
      String((field.value.startsWith('p') ? e.properties?.[field.value.slice(1)] : e[field.value]) ?? '');
    function apply(suggest=false){
      const text=search.value.trim().toLowerCase(), values=new Set(), keys=new Set();
      for(const {info} of scene.objects){
        if(level.value && level.value!==info.level)continue;
        const val=value(info);
        if (suggest && val && values.size<200)values.add(val);
        if(!text || val.toLowerCase().includes(text))keys.add(info.key);
      }
      if(suggest)panel.querySelector('datalist').replaceChildren(...sorted(values).map(v=>new Option(v,v)));
      cam.visible=level.value||text ? keys : null;
      control('filter').setAttribute('aria-pressed',!!cam.visible);
      panel.querySelector('span').textContent=fmt.format(keys.size)+' / '+fmt.format(scene.objects.length);
      select(0);
    }
    clearFilter=()=>{
      panel.hidden=true; control('filter').setAttribute('aria-expanded',false);
      if(cam.visible){level.value=''; search.value=''; apply(true);}
    };
    on(control('filter'),'click',()=>{
      panel.hidden=!panel.hidden;
      control('filter').setAttribute('aria-expanded',!panel.hidden);
      if(!panel.hidden){viewHelp(false);apply(true)}
    });
    on(field,'change',()=>{ search.value=''; apply(true); });
    on(level,'change',()=>apply(true));
    on(search,'input',()=>apply());
    on(panel.querySelector('button'),'click',()=>{level.value='';search.value='';apply(true)});
    on(canvas,'pointerdown',()=>{ panel.hidden=true; control('filter').setAttribute('aria-expanded',false); });
    on(panel,'keydown',event=>{
      if(event.key==='Escape'||event.key==='Enter'){
        panel.hidden=true;control('filter').setAttribute('aria-expanded',false);
        control('filter').focus(); event.stopPropagation();
      }
    });
  }
  function section(value=Number(range.value)){
    const plane=[0,0,0,-1];
    if(cut){
      plane[dim]=sign; plane[3]=-sign*value;
      $('output').textContent=fmt.format(origin[dim]+value)+' m';
      range.setAttribute('aria-valuetext',$('output').textContent);
    }
    cam.section=plane;invalidate();
  }
  function setAxis(i){
    dim=i;
    root.querySelectorAll('[data-axis]').forEach(b=>b.setAttribute('aria-pressed',+b.dataset.axis===dim));
    range.min=box.min[i]; range.max=box.max[i]; range.value=0;
    section(0);
  }
  function toggleCut(enabled){
    cut=enabled;
    $('.ifv-section').hidden=!cut; root.classList.toggle('ifv-cut',cut);
    control('cut').setAttribute('aria-pressed',cut);
    viewHelp(false); section();
  }
  function home(){
    angle=initialAngle; elevation=initialElevation; sign=1;
    control('invert').setAttribute('aria-pressed',false);
    clearFilter();toggleCut(false);setAxis(2);select(0);view();
  }
  api.focus=key=>{
    const el=scene.map.get(key);
    if(!el || failed)return false;
    clearFilter(); cam.solo=el.id; toggleCut(false); select(el.id); view(el.id);
    return true;
  };
  api.highlight=keys=>{cam.highlights=new Set(keys||[]);invalidate()};
  setAxis(2);
  const act=(name,handler)=>on(control(name),'click',handler);
  act('reset',home);
  act('top',()=>{
    if(elevation===Math.PI/2){angle=initialAngle;elevation=initialElevation}
    else {angle=-Math.PI/2; elevation=Math.PI/2}
    view(fit);
  });
  act('cut',()=>toggleCut(!cut));
  act('close',()=>toggleCut(false));
  act('invert',()=>{sign*=-1; control('invert').setAttribute('aria-pressed',sign<0);section()});
  act('edges',()=>{cam.edges=!cam.edges;control('edges').setAttribute('aria-pressed',cam.edges); invalidate()});
  act('help',()=>{if(help.hidden)select(0);viewHelp(help.hidden)});
  on(range,'input',()=>section());
  on($('.ifv-cancel'),'click',()=>select(0));
  on($('.ifv-props'),'click',()=>{
    const expanded=info.classList.toggle('is-open');
    $('.ifv-props').setAttribute('aria-expanded',expanded);
    $('.ifv-props').textContent=expanded?'Riduci':'Proprietà';
  });
  on($('.ifv-solo'),'click',()=>{
    cam.solo=cam.solo?0:cam.selected;
    toggleCut(false);view(cam.solo);select(cam.selected);
  });
  root.querySelectorAll('[data-axis]').forEach(btn=>on(btn,'click',()=>setAxis(+btn.dataset.axis)));
  function fill(){
    root.classList.toggle('ifv-wide');
    control('expand').setAttribute('aria-label',root.classList.contains('ifv-wide')?'Riduci':'Schermo intero');
  }
  act('expand',()=>{
    if(document.fullscreenElement===root) document.exitFullscreen();
    else if (document.fullscreenEnabled && !root.classList.contains('ifv-wide')) root.requestFullscreen().catch(fill);
    else fill();
  });
  on(root,'fullscreenchange',()=>control('expand').setAttribute('aria-label',document.fullscreenElement===root?'Riduci':'Schermo intero'));
  const points=new Map();
  let moved=false,pan=false,start,middleClick;
  const scale=()=>W*cam.zoom/cam.w;
  const shift=(dx,dy)=>{offset[0]-=dx/scale();offset[1]+=dy/scale();invalidate()};
  function magnify(mult,x=W/2,y=H/2){
    const next=clamp(zoom*mult,.03,600);
    const m=(1-zoom/next)/scale();
    offset[0]+=(x-W/2+(cam.frameShift?.[0]||0))*m;
    offset[1]-=(y-H/2-(cam.frameShift?.[1]||0))*m;
    zoom=next;invalidate();
  }
  function rotate(dx,dy){
    angle-=dx*.008; elevation=clamp(elevation+dy*.008,-1.56,Math.PI/2);
    invalidate();
  }
  const coords=e=>{const r=canvas.getBoundingClientRect();return [e.clientX-r.left,e.clientY-r.top]};
  on(canvas,'contextmenu',e=>e.preventDefault());
  on(canvas,'pointerdown',e=>{
    if(!points.size){
      moved=false;pan=e.button===1 ? !e.shiftKey : e.shiftKey||e.button===2; start=coords(e);
      if(e.button===1) e.preventDefault();
      canvas.focus({preventScroll:true}); viewHelp(false);
    } else moved=true;
    canvas.setPointerCapture(e.pointerId); points.set(e.pointerId,coords(e));
  });
  on(canvas,'pointermove',e=>{
    const prev=points.get(e.pointerId); if(!prev)return;
    const curr=coords(e); points.set(e.pointerId,curr);
    const dx=curr[0]-prev[0],dy=curr[1]-prev[1];
    if(points.size>1){
      const other=Array.from(points.values()).find(p=>p!==curr);
      magnify(distance(curr,other)/distance(prev,other),(curr[0]+other[0])/2,(curr[1]+other[1])/2);
      shift(dx/2,dy/2); return;
    }
    moved=moved||distance(start,curr)>3;
    if(moved) (pan?shift:rotate)(dx,dy);
  });
  on(canvas,'lostpointercapture',e=>points.delete(e.pointerId));
  on(canvas,'pointerup',e=>{
    if(!points.delete(e.pointerId)||moved||!gfx)return;
    if(e.button===1 && !e.shiftKey) {
      if(middleClick && e.timeStamp-middleClick.time<400 && distance(start,middleClick.start)<6) {
        view(cam.solo); middleClick=null;
      } else middleClick={time:e.timeStamp,start};
    }
    if(pan || e.button!==0)return;
    const [x,y]=coords(e);
    if(x>=0&&x<W&&y>=0&&y<H) select(gfx.pick(Math.floor(x*cam.w/W),Math.floor(y*cam.h/H)));
  });
  on(canvas,'wheel',e=>{
    e.preventDefault(); magnify(Math.exp(-clamp(e.deltaY*(e.deltaMode?16:1),-200,200)*.00165),...coords(e));
  },{passive:false});
  on(root,'keydown',e=>{
    if(e.key==='Escape'){
      if(root.classList.contains('ifv-wide'))fill();
      else if(!info.hidden)select(0);
      else if(!help.hidden)viewHelp(false);
      else toggleCut(false);
    }
    if(e.target!==canvas)return;
    const keys={Home:home,ArrowLeft:()=>rotate(-12,0),ArrowRight:()=>rotate(12,0),ArrowUp:()=>rotate(0,12),ArrowDown:()=>rotate(0,-12),
      '+':()=>magnify(1.2),'=':()=>magnify(1.2),'-':()=>magnify(.83)};
    if(Object.hasOwn(keys,e.key)){e.preventDefault(); keys[e.key]()}
  });
  return api;
}

// Remote desktops and corporate browsers may disable WebGL. Keep selection and
// clipping functional there with a small indexed depth-buffer rasterizer. Cap
// this path to avoid blocking the dashboard with a very large CPU-only scene.
function software(canvas,scene) {
  const {vertices:v,indices:t,objects}=scene;
  const context=canvas.getContext('2d');
  if(!context || t.length>900000)return null;
  const xyz=new Float32Array(v.length);
  let size=0, hit, depth, pixels;
  const light=axes(-2.25,1.02)[2];
  function render(cam){
    const {w,h,zoom,section:plane,solo,basis:[right,up,eye]}=cam;
    if(size!==w*h || pixels.width!==w){
      size=w*h;hit=new Uint32Array(size);depth=new Float32Array(size);
      pixels=context.createImageData(w,h);
    }
    const rgba=pixels.data;
    depth.fill(-Infinity);hit.fill(0);
    for(let i=0;i<v.length;i+=4){
      const x=v[i],y=v[i+1],z=v[i+2];
      xyz[i]=w/2+zoom*(x*right[0]+y*right[1]+z*right[2]-cam.center[0]);
      xyz[i+1]=h/2-zoom*(x*up[0]+y*up[1]+z*up[2]-cam.center[1]);
      xyz[i+2]=x*eye[0]+y*eye[1]+z*eye[2];
      xyz[i+3]=x*plane[0]+y*plane[1]+z*plane[2]+plane[3];
    }
    for(const obj of objects){
      if(solo && solo!==obj.id)continue;
      const color=cam.selected===obj.id?[7,179,156]:cam.highlights.has(obj.info.key)?[251,148,63]:obj.rgb;
      for(let j=obj.first;j<obj.first+obj.size;j+=3){
        const a=t[j]*4,b=t[j+1]*4,c=t[j+2]*4;
        if(xyz[a+3]>0 && xyz[b+3]>0 && xyz[c+3]>0)continue;
        const x=xyz[a],y=xyz[a+1],bx=xyz[b],by=xyz[b+1],cx=xyz[c],cy=xyz[c+1];
        const area=(bx-x)*(cy-y)-(cx-x)*(by-y);
        if(Math.abs(area)<.00001) continue;
        const minX=Math.max(0,Math.ceil(Math.min(x,bx,cx))),maxX=Math.min(w-1,Math.floor(Math.max(x,bx,cx)));
        const minY=Math.max(0,Math.ceil(Math.min(y,by,cy))),maxY=Math.min(h-1,Math.floor(Math.max(y,by,cy)));
        const ux=v[b]-v[a],uy=v[b+1]-v[a+1],uz=v[b+2]-v[a+2];
        const vx=v[c]-v[a],vy=v[c+1]-v[a+1],vz=v[c+2]-v[a+2];
        const nx=uy*vz-uz*vy,ny=uz*vx-ux*vz,nz=ux*vy-uy*vx;
        const inv=Math.sign(-area)/Math.max(1e-15,Math.hypot(nx,ny,nz));
        const shade=.68+.17*nz*inv+.19*Math.max(0,(nx*light[0]+ny*light[1]+nz*light[2])*inv);
        for(let py=minY;py<=maxY;py++){
          for(let px=minX;px<=maxX;px++){
            const u=((px-x)*(cy-y)-(py-y)*(cx-x))/area;
            const d=((py-y)*(bx-x)-(px-x)*(by-y))/area;
            const r=1-u-d;
            if(u<-.00001 || d<-.00001 || r<-.00001) continue;
            const k=py*w+px;
            const z=xyz[a+2]*r+xyz[b+2]*u+xyz[c+2]*d;
            if(z<=depth[k] || xyz[a+3]*r+xyz[b+3]*u+xyz[c+3]*d>0)continue;
            depth[k]=z;hit[k]=obj.id;
            rgba[k*4]=color[0]*shade;rgba[k*4+1]=color[1]*shade;rgba[k*4+2]=color[2]*shade;
          }
        }
      }
    }
    for(let k=0;k<size;k++){
      const a=k*4;
      rgba[a+3]=255;
      if(!hit[k]){
        const l=cam.dark ? 19+14*k/size : 247-18*k/size;
        rgba[a]=l;rgba[a+1]=l+(cam.dark?9:5);rgba[a+2]=l+(cam.dark?18:9);
      } else if(cam.edges && (hit[k-1]!==hit[k] || hit[k-w]!==hit[k])){
        rgba[a]*=.7;rgba[a+1]*=.7;rgba[a+2]*=.7;
      }
    }
    context.putImageData(pixels,0,0);
  }
  return {render,pick:(x,y)=>hit?.[y*canvas.width+x]||0,destroy:()=>{pixels=depth=hit=null}};
}
