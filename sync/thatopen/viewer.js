// That Open Components owns the world. IFSee supplies the Z-up camera and the
// same compact catalog meshes used by the fast preview, even before IFC is ready.
import { BaseCamera, Components, SimpleRenderer, SimpleScene, Worlds } from '@thatopen/components';
import {
  BatchedMesh, BufferAttribute, BufferGeometry, Color, DoubleSide, GridHelper, Matrix4,
  MeshLambertMaterial, OrthographicCamera, Plane, Raycaster, SRGBColorSpace, Vector3
} from 'three';

function fillBatch(batch, {meshes, origin}) {
  const byInstance = [];
  const matrix = new Matrix4();
  for (const {v,t,b,placements} of meshes.values()) {
    // Center in double precision before converting to GPU floats.
    const base = b.min.map((x,i)=>(x+b.max[i])/2);
    const positions = new Float32Array(v.length);
    for (let i=0; i<v.length; ++i) positions[i]=v[i]-base[i%3];
    for (const i of t) {
      if (!Number.isInteger(i) || i<0 || i>=v.length/3) throw Error('Indice di triangolo non valido');
    }
    const shape = new BufferGeometry();
    shape.setAttribute('position', new BufferAttribute(positions,3));
    shape.setIndex(new BufferAttribute(t instanceof Uint32Array ? t : new Uint32Array(t), 1));
    const id = batch.addGeometry(shape);
    for (const {obj,offset} of placements) {
      const instance = batch.addInstance(id);
      matrix.makeTranslation(...base.map((value,i)=>value+offset[i]-origin[i]));
      batch.setMatrixAt(instance,matrix);
      byInstance[instance] = obj;
    }
  }
  meshes.clear();
  return byInstance;
}

export function createGraphics(canvas, gl, model, invalidate) {
  const components = new Components();
  const world = components.get(Worlds).create();
  world.scene = new SimpleScene(components);
  world.camera = new BaseCamera(components);
  const camera = world.camera.three = new OrthographicCamera();
  const scene = world.scene.three;
  const parent = canvas.parentElement;
  let batch, grid;
  function destroy() {
    if (batch) {
      scene.remove(batch);
      batch.material.dispose();
      batch.dispose();
    }
    if (grid) {
      scene.remove(grid);
      grid.dispose();
    }
    components.dispose();
  }
  try {
    // Redraw on input or resize only. No second animation loop on an idle model.
    world.renderer = new SimpleRenderer(components,parent,{canvas,context:gl,alpha:false});
    world.renderer.showLogo = false;
    world.renderer.onResize.add(invalidate);
    parent.prepend(canvas);
    const renderer = world.renderer.three;
    renderer.setPixelRatio(1);
    world.scene.setup({
      ambientLight:{color:new Color(0xffffff),intensity:1.9},
      directionalLight:{color:new Color(0xfffaf1),intensity:1.6,position:new Vector3(-4,-6,10)}
    });
    let vertices=0, indices=0;
    for (const {v,t} of model.meshes.values()) {
      vertices+=v.length/3;
      indices+=t.length;
    }
    const material = new MeshLambertMaterial({flatShading:true,side:DoubleSide});
    batch = new BatchedMesh(model.objects.length,vertices,indices,material);
    batch.sortObjects = false;
    batch.frustumCulled = false;
    const objects = fillBatch(batch,model);
    grid = new GridHelper(20,20,0x70909f,0x94a9b4);
    grid.rotation.x = Math.PI/2;
    grid.position.z = model.box.min[2]-model.radius*.001;
    grid.material.transparent = true;
    grid.material.opacity = .28;
    scene.add(batch,grid);
    const plane = new Plane(), ray = new Raycaster(), color = new Color();
    const right = new Vector3(), up = new Vector3(), eye = new Vector3();
    let selected, solo, highlights, visible, width, height;

    function render(cam) {
      const {w,h,zoom,basis,center,section} = cam;
      if (width!==w || height!==h || canvas.width!==w || canvas.height!==h) {
        width=w; height=h;
        renderer.setSize(w,h,false);
      }
      right.fromArray(basis[0]); up.fromArray(basis[1]); eye.fromArray(basis[2]);
      camera.quaternion.setFromRotationMatrix(new Matrix4().makeBasis(right,up,eye));
      camera.position.copy(eye).multiplyScalar(2*model.radius)
        .addScaledVector(right,center[0]).addScaledVector(up,center[1]);
      camera.left = -(camera.right=w/(2*zoom));
      camera.bottom = -(camera.top=h/(2*zoom));
      camera.near=0; camera.far=4*model.radius;
      camera.updateProjectionMatrix();
      scene.background.setHex(cam.dark ? 0x13212e : 0xeef3f6);
      grid.scale.setScalar(cam.grid);
      grid.visible = !cam.solo && !section[0] && !section[1] && !section[2];
      plane.setComponents(-section[0],-section[1],-section[2],-section[3]);
      renderer.clippingPlanes = plane.normal.lengthSq() ? [plane] : [];
      material.wireframe = cam.edges;
      if (selected!==cam.selected || solo!==cam.solo || highlights!==cam.highlights || visible!==cam.visible) {
        selected=cam.selected; solo=cam.solo; highlights=cam.highlights; visible=cam.visible;
        objects.forEach(({id,rgb,info},i)=>{
          batch.setVisibleAt(i,solo ? solo===id : !visible || visible.has(info.key));
          if (selected===id) color.setHex(0x08b59d);
          else if (highlights.has(info.key)) color.setHex(0xfb943f);
          else color.setRGB(rgb[0]/255,rgb[1]/255,rgb[2]/255,SRGBColorSpace);
          batch.setColorAt(i,color);
        });
      }
      world.update(0);
    }
    function pick(x,y) {
      if (!width || !height) return 0;
      ray.setFromCamera({x:x*2/width-1,y:1-y*2/height},camera);
      const hit = ray.intersectObject(batch,false).find(h=>plane.distanceToPoint(h.point)>=0);
      return hit ? objects[hit.batchId].id : 0;
    }
    return {render,pick,destroy};
  } catch (error) {
    destroy();
    throw error;
  }
}
