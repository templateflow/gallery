// niivue wrapper for template profile pages: layers, label tables, view state.
import { fileUrl } from './util.js';

const ANAT = new Set(['T1w', 'T2w', 'T2star', 'T2starw', 'T1map', 'PD', 'PDw', 'T2map', 'T2starmap',
  'FLAIR', 'PDT2', 'T1rho', 'R1map', 'R2map', 'R2starmap', 'PDmap', 'MTsat', 'UNIT1', 'angio']);
const VIEWS = {
  mpr: 'MULTIPLANAR',
  ax: 'AXIAL',
  cor: 'CORONAL',
  sag: 'SAGITTAL',
  '3d': 'RENDER',
};
export const MESH_PREFERENCE = ['midthickness', 'inflated', 'veryinflated', 'pial', 'white', 'sphere', 'flat'];
export const COLORMAPS = ['gray', 'bone', 'hot', 'warm', 'cool', 'plasma', 'viridis', 'inferno',
  'red', 'green', 'blue', 'winter'];
/** The first is the default. */
export const SHADERS = ['harmonics', 'phong', 'flat', 'rim', 'crevice', 'matte', 'toon', 'outline'];

let nextUid = 1;

async function fetchJson(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`${response.status} ${response.statusText}`);
  return response.json();
}

function volumeStyle(file, isBase) {
  if (file.suffix === 'dseg') return { colormap: 'gray', opacity: 0.6 };
  if (file.suffix === 'probseg') return { colormap: 'warm', opacity: 0.75 };
  if (file.suffix === 'mask') return { colormap: 'green', opacity: 0.4 };
  if (file.suffix === 'statmap') return { colormap: 'warm', opacity: 0.75 };
  if (isBase) return { colormap: 'gray', opacity: 1 };
  return { colormap: ANAT.has(file.suffix) ? 'gray' : 'plasma', opacity: 0.5 };
}

/** Surface data and geometry belong together when hemi, den, cohort and space agree. */
/**
 * The surface a surface-data file is shown on: same hemi/den/cohort/space, preferring
 * anatomical shapes (MESH_PREFERENCE) and plain files over desc- variants.
 */
export function pickGeometry(files, file) {
  const key = meshKey(file);
  return files
    .filter((f) => f.kind === 'mesh' && !f.missing && meshKey(f) === key && MESH_PREFERENCE.includes(f.suffix))
    .sort((a, b) => MESH_PREFERENCE.indexOf(a.suffix) - MESH_PREFERENCE.indexOf(b.suffix)
      || Boolean(a.entities?.desc) - Boolean(b.entities?.desc))[0] || null;
}

export function meshKey(file) {
  const e = file.entities || {};
  return [e.hemi, e.den, e.cohort, e.space].join('|');
}

/**
 * How far (mm) to move each hemisphere outwards so that they only touch, given their
 * ``{ min, max }`` boxes. Anatomical surfaces interlock slightly at the midline (up to 4%
 * of their width) and must keep their coordinates; inflated ones may share the same space.
 */
function hemisphereShift(left, right) {
  const overlap = [0, 1, 2].map((i) => Math.min(left.max[i], right.max[i]) - Math.max(left.min[i], right.min[i]));
  const width = Math.min(left.max[0] - left.min[0], right.max[0] - right.min[0]);
  if (overlap[0] <= 0.1 * width || overlap[1] <= 0 || overlap[2] <= 0) return 0;
  return (left.max[0] - right.min[0]) / 2;
}

/** 2nd to 98th percentile, or null when flat. Zeros (often the medial wall) are left out. */
function robustRange(values) {
  const sorted = values.filter((v) => v !== 0 && Number.isFinite(v)).sort();
  const [min, max] = [0.02, 0.98].map((q) => sorted[Math.round(q * (sorted.length - 1))]);
  return min < max ? [min, max] : null;
}

export class Viewer {
  /** ``mod`` is the niivue ES module. */
  constructor(mod, canvas, data, dataUrl) {
    this.mod = mod;
    this.data = data;
    this.dataUrl = dataUrl;
    this.canvas = canvas;
    this.layers = [];
    this.view = 'mpr';
    this.viewChosen = false;
    this.shader = SHADERS[0];
    this.location = null;
    this.listeners = new Set();
    // Scene changes run one at a time (niivue's lists are not safe under overlapping
    // loads/removals); ``pending`` holds the paths still loading.
    this.queue = Promise.resolve();
    this.pending = new Set();
    this.nv = new mod.default({
      backgroundColor: [0, 0, 0, 1],
      crosshairColor: [1, 0.3, 0.3, 1],
      // niivue's own drop handler replaces the whole scene: the page adds local files instead
      isDragDropEnabled: false,
      isOrientCubeVisible: false,
      multiplanarType: mod.MULTIPLANAR_TYPE.GRID, // 2x2, fills a wide canvas
      showRender: mod.SHOW_RENDER.ALWAYS, // 3D render in the fourth panel
      placeholderText: '', // the page shows its own messages over the canvas
      // niivue lists every label of an atlas beside the scene (hundreds, overlapping)
      isLegendVisible: false,
      isColorbarVisible: true, // not for label tables, nor layers that opt out
    });
  }

  async init() {
    await this.nv.attachToCanvas(this.canvas);
    this.nv.addEventListener('locationChange', ({ detail }) => {
      // Surfaces alone have no voxels
      this.location = this.nv.volumes.length ? detail : { ...detail, vox: null };
      this.emit('location', this.location);
    });
  }

  /** Run a scene change after the previous ones; returns its result. */
  run(task) {
    const result = this.queue.then(task);
    this.queue = result.catch(() => {});
    return result;
  }

  on(listener) {
    this.listeners.add(listener);
  }

  emit(type, payload) {
    for (const listener of this.listeners) listener(type, payload);
  }

  /** niivue keeps the crosshair's place in the scene box, which layers resize: keep its mm. */
  layersChanged() {
    if (this.layers.length) {
      if (this.location) this.setCrosshair(this.location.mm);
    } else {
      this.location = null;
      this.emit('location', null);
    }
    this.emit('layers');
  }

  url(file) {
    return fileUrl(this.data.base, file.path);
  }

  /** Whether a template file is shown or being loaded. */
  has(path) {
    return this.pending.has(path) || this.layers.some((l) => l.file && l.file.path === path);
  }

  add(file, options = {}) {
    if (this.has(file.path)) return Promise.resolve(null);
    this.pending.add(file.path);
    return this.run(async () => {
      try {
        if (file.kind === 'volume') return await this.addVolume(file, options);
        if (file.kind === 'mesh') return await this.addMesh(file, options);
        if (file.kind === 'meshdata') return await this.addMeshData(file, options);
        throw new Error(`${file.name} cannot be shown in the viewer`);
      } finally {
        this.pending.delete(file.path);
      }
    });
  }

  /** Add files from the user's computer on top of the scene. */
  addLocal(files) {
    return this.run(async () => {
      try {
        for (const file of files) {
          const ext = file.name.replace(/\.gz$/i, '').split('.').pop().toUpperCase();
          const isMesh = this.nv.meshExtensions.includes(ext);
          const opacity = !isMesh && this.nv.volumes.length ? 0.5 : 1;
          const obj = isMesh
            ? await this.nv.addMesh({ url: file, name: file.name, shaderType: this.shader })
            : await this.nv.addVolume({
              url: file, name: file.name, opacity, isColorbarVisible: this.nv.volumes.length > 0,
            });
          this.layers.push({
            uid: nextUid++, file: null, local: true, kind: isMesh ? 'mesh' : 'volume', obj,
            name: file.name, opacity,
            colormap: isMesh ? null : (obj.colormapLabel ? 'labels' : obj.colormap.toLowerCase()),
            nFrames: obj.nFrame4D || 1, nTotal: obj.nTotalFrame4D, frame: 0,
          });
        }
      } finally { // some files may have loaded before one failed
        if (this.layers.length) this.defaultView();
        this.layersChanged();
      }
    });
  }

  async addVolume(file, options = {}) {
    const isBase = !this.layers.some((l) => l.kind === 'volume');
    const style = { ...volumeStyle(file, isBase), ...options };
    let labels = null;
    if (file.lut) {
      try {
        const cmap = await fetchJson(new URL(file.lut, this.dataUrl));
        labels = new Map(cmap.I.map((index, k) => [index, cmap.labels[k]]));
        style.colormap = this.nv.addColormap(file.lut, cmap);
      } catch (error) {
        console.warn(`Lookup table of ${file.name}:`, error);
      }
    }
    // Without a table, a distinct colour per label
    if (file.suffix === 'dseg' && !labels) style.colormap = 'Random';
    const vol = await this.nv.prepareVolume({
      url: this.url(file), name: file.name, colormap: style.colormap, opacity: style.opacity,
      isColorbarVisible: file.suffix !== 'mask' && !ANAT.has(file.suffix), // arbitrary units
    });
    const layer = {
      uid: nextUid++, file, kind: 'volume', obj: vol, name: file.name,
      opacity: style.opacity, colormap: vol.colormapLabel ? 'labels' : style.colormap, labels, frames: null,
      nFrames: vol.nFrame4D || 1, nTotal: vol.nTotalFrame4D, frame: 0,
    };
    if (file.frames) {
      try {
        layer.frames = (await fetchJson(new URL(file.frames, this.dataUrl))).frames;
      } catch (error) {
        console.warn(`Frame names of ${file.name}:`, error);
      }
    }
    if (file.suffix === 'probseg' || file.suffix === 'mask') {
      const max = vol.globalMax;
      vol.calMin = file.suffix === 'mask' ? 0.5 : 0.05 * max;
      vol.calMax = file.suffix === 'mask' ? Math.max(1, max) : max;
    }
    // Statistical maps without negative values (e.g. confidence): the zeros stay transparent
    if (file.suffix === 'statmap' && vol.globalMin >= 0) {
      const max = vol.globalMax;
      vol.calMin = 0.05 * max;
      vol.calMax = max;
    }
    try {
      layer.obj = await this.nv.addVolume(vol); // niivue adds a copy
    } catch (error) {
      // Left there, it would be uploaded again (and fail again) with every other layer
      const index = this.nv.volumes.findIndex((v) => !this.layers.some((l) => l.obj === v));
      if (index >= 0) await this.nv.removeVolume(index).catch(console.warn);
      throw error;
    }
    this.layers.push(layer);
    if (options.index !== undefined) await this.moveTo(layer, options.index);
    this.layersChanged();
    return layer;
  }

  async addMesh(file, options = {}) {
    const opacity = options.opacity ?? 1;
    const obj = await this.nv.addMesh({
      url: this.url(file), name: file.name, color: [0.84, 0.84, 0.84, 1], opacity, shaderType: this.shader,
    });
    if (obj.shaderType !== this.shader) { // changed during the load
      await this.nv.setMesh(this.nv.meshes.indexOf(obj), { shaderType: this.shader });
    }
    const layer = {
      uid: nextUid++, file, kind: 'mesh', obj, name: file.name, opacity, colormap: null,
      box: { min: [...obj.extentsMin], max: [...obj.extentsMax] }, shift: 0,
    };
    this.layers.push(layer);
    this.separateHemispheres();
    this.defaultView();
    this.layersChanged();
    return layer;
  }

  /** Surface data go on a mesh with the same hemi/den/cohort (loaded first if needed). */
  async addMeshData(file, options = {}) {
    const key = meshKey(file);
    let parent = this.layers.find((l) => l.kind === 'mesh' && l.file && meshKey(l.file) === key);
    if (!parent) {
      const geometry = pickGeometry(this.data.files, file);
      if (!geometry) throw new Error(`No surface in this template matches ${file.name}`);
      parent = await this.addMesh(geometry);
    }
    const isLabel = file.ext === '.label.gii';
    const colormap = file.suffix === 'sulc' ? 'gray' : 'viridis';
    const opacity = options.opacity ?? 0.9;
    const obj = await this.nv.addMeshLayer(this.nv.meshes.indexOf(parent.obj), {
      url: this.url(file), name: file.name, opacity,
      ...(isLabel ? {} : { colormap, colormapType: this.mod.COLORMAP_TYPE.MIN_TO_MAX,
        isTransparentBelowCalMin: false }),
    });
    const layer = {
      uid: nextUid++, file, kind: 'meshdata', obj, parent, name: file.name, opacity,
      colormap: isLabel ? 'labels' : colormap, range: isLabel ? null : robustRange(obj.values),
    };
    this.layers.push(layer);
    await this.shareRanges();
    this.layersChanged();
    return layer;
  }

  remove(layer) {
    return this.run(() => this.removeNow(layer));
  }

  async removeNow(layer) {
    if (!this.layers.includes(layer)) return;
    if (layer.kind === 'volume') {
      await this.nv.removeVolume(this.nv.volumes.indexOf(layer.obj));
    } else if (layer.kind === 'mesh') {
      await this.nv.removeMesh(this.nv.meshes.indexOf(layer.obj));
      this.layers = this.layers.filter((l) => l.parent !== layer);
    } else if (layer.kind === 'meshdata') {
      const mesh = layer.parent.obj;
      await this.nv.removeMeshLayer(this.nv.meshes.indexOf(mesh), mesh.layers.indexOf(layer.obj));
    }
    this.layers = this.layers.filter((l) => l !== layer);
    if (layer.kind === 'mesh') this.separateHemispheres();
    await this.shareRanges();
    this.layersChanged();
  }

  /** The same surface, or surface data, of the other hemisphere. */
  otherHemisphere({ file: { name } }) {
    const other = name.replace(/hemi-[LR]/, (hemi) => (hemi === 'hemi-L' ? 'hemi-R' : 'hemi-L'));
    return other === name ? undefined : this.layers.find((l) => l.file?.name === other);
  }

  /** Both hemispheres of surface data get the same colour range, and one colorbar. */
  async shareRanges() {
    for (const layer of this.layers.filter((l) => l.range)) {
      const other = this.otherHemisphere(layer);
      const range = other?.range || layer.range;
      const calMin = Math.min(layer.range[0], range[0]);
      const calMax = Math.max(layer.range[1], range[1]);
      const isColorbarVisible = range === layer.range || layer.file.entities.hemi === 'L'
        || !other.opacity || !other.parent.opacity; // hidden: so is its colorbar
      const { obj, parent: { obj: mesh } } = layer;
      if (obj.calMin === calMin && obj.calMax === calMax
        && obj.isColorbarVisible === isColorbarVisible) continue;
      await this.nv.setMeshLayerProperty(this.nv.meshes.indexOf(mesh), mesh.layers.indexOf(obj),
        { calMin, calMax, isColorbarVisible });
    }
  }

  /** Move colliding hemispheres of a surface apart, and back once one is removed. */
  separateHemispheres() {
    for (const layer of this.layers.filter((l) => l.kind === 'mesh' && l.file)) {
      const pair = this.otherHemisphere(layer);
      const isLeft = layer.file.name.includes('hemi-L');
      const [left, right] = isLeft ? [layer, pair] : [pair, layer];
      const shift = pair ? hemisphereShift(left.box, right.box) * (isLeft ? -1 : 1) : 0;
      if (shift === layer.shift) continue;
      const { obj, box } = layer;
      const { positions } = obj;
      const delta = shift - layer.shift;
      for (let i = 0; i < positions.length; i += 3) positions[i] += delta;
      obj.extentsMin = [box.min[0] + shift, box.min[1], box.min[2]];
      obj.extentsMax = [box.max[0] + shift, box.max[1], box.max[2]];
      layer.shift = shift;
      this.nv.updateMeshPositions(this.nv.meshes.indexOf(obj));
    }
    this.nv.model._setupPivot3D(); // updateMeshPositions leaves the scene box as it was
  }

  setOpacity(layer, value) {
    layer.opacity = value;
    if (layer.kind === 'volume') {
      this.nv.setVolume(this.nv.volumes.indexOf(layer.obj), { opacity: value });
    } else if (layer.kind === 'mesh') {
      this.nv.setMesh(this.nv.meshes.indexOf(layer.obj), { opacity: value });
    } else if (layer.kind === 'meshdata') {
      const mesh = layer.parent.obj;
      this.nv.setMeshLayerProperty(this.nv.meshes.indexOf(mesh), mesh.layers.indexOf(layer.obj), { opacity: value });
    }
    if (layer.kind !== 'volume') this.run(() => this.shareRanges());
    this.emit('state');
  }

  setColormap(layer, name) {
    if (layer.kind !== 'volume' || layer.colormap === 'labels') return;
    layer.colormap = name;
    this.nv.setVolume(this.nv.volumes.indexOf(layer.obj), { colormap: name });
    this.emit('state');
  }

  setRange(layer, min, max) {
    if (layer.kind !== 'volume') return;
    this.nv.setVolume(this.nv.volumes.indexOf(layer.obj), {
      ...(Number.isFinite(min) && { calMin: min }),
      ...(Number.isFinite(max) && { calMax: max }),
    });
    this.emit('state');
  }

  setFrame(layer, frame) {
    layer.frame = frame;
    this.nv.setFrame4D(layer.obj.id, frame);
    this.emit('state');
  }

  /** Move a volume within the stack (0 is the background). */
  async moveTo(layer, index) {
    if (layer.kind !== 'volume') return;
    const volumes = this.layers.filter((l) => l.kind === 'volume');
    const target = Math.max(0, Math.min(index, volumes.length - 1));
    const { nv } = this;
    while (nv.volumes.indexOf(layer.obj) > target) await nv.moveVolumeDown(nv.volumes.indexOf(layer.obj));
    while (nv.volumes.indexOf(layer.obj) < target) await nv.moveVolumeUp(nv.volumes.indexOf(layer.obj));
    const ordered = volumes.filter((l) => l !== layer);
    ordered.splice(target, 0, layer);
    const others = this.layers.filter((l) => l.kind !== 'volume');
    this.layers = [...ordered, ...others];
    this.layersChanged();
  }

  move(layer, step) {
    return this.run(() => {
      const volumes = this.layers.filter((l) => l.kind === 'volume');
      return volumes.includes(layer) && this.moveTo(layer, volumes.indexOf(layer) + step);
    });
  }

  /** Swap a volume for another file (e.g. another resolution), in the same position. */
  replace(layer, file) {
    if (this.has(file.path)) return Promise.resolve(null);
    this.pending.add(file.path);
    return this.run(async () => {
      try {
        if (!this.layers.includes(layer)) return null;
        const index = this.layers.filter((l) => l.kind === 'volume').indexOf(layer);
        const { opacity, colormap } = layer;
        await this.removeNow(layer);
        return await this.addVolume(file, {
          opacity, ...(colormap === 'labels' ? {} : { colormap }), index,
        });
      } finally {
        this.pending.delete(file.path);
      }
    });
  }

  setView(view) {
    if (!Object.hasOwn(VIEWS, view)) return;
    this.view = view;
    this.viewChosen = true;
    this.nv.sliceType = this.mod.SLICE_TYPE[VIEWS[view]];
    this.emit('state');
  }

  /** Surfaces alone open in 3D, unless a view was chosen. */
  defaultView() {
    if (!this.viewChosen && !this.layers.some((l) => l.kind === 'volume')) this.setView('3d');
  }

  /** Shade every surface, also those added later. */
  setShader(name) {
    if (!SHADERS.includes(name)) return;
    this.shader = name;
    this.nv.meshes.forEach((_, index) => this.nv.setMesh(index, { shaderType: name }));
    this.emit('state');
  }

  /** Place the crosshair at world coordinates (mm). */
  setCrosshair(mm) {
    if (this.layers.length) this.nv.setCrosshairPos(mm);
  }

  /** World coordinates and layer values under the pointer, or null outside a 2D slice. */
  probe(event) {
    const { nv } = this;
    const pos = nv.clientToCanvas(event.clientX, event.clientY);
    const mm = pos && nv.canvasToMM(...pos);
    if (!mm) return null;
    const values = [];
    for (const [index, vol] of nv.volumes.entries()) {
      const vox = nv.mm2vox(mm, index).map(Math.round);
      if (vox.some((v, i) => v < 0 || v >= vol.dimsRAS[i + 1])) continue;
      values.push({ id: vol.id, value: this.mod.getVoxelValue(vol, ...vox, vol.frame4D), vox });
    }
    return { mm, vox: values[0]?.vox, values, pointer: true };
  }

  /** Values under the crosshair, with label names for segmentations. */
  values(location) {
    const out = [];
    for (const item of location?.values || []) {
      const layer = this.layers.find((l) => l.kind === 'volume' && l.obj.id === item.id);
      if (!layer) continue;
      let label = null;
      if (layer.labels) {
        label = layer.labels.get(Math.round(item.value)) ?? null;
      } else if (layer.frames && layer.nFrames > 1) {
        label = layer.frames[layer.frame] ?? null;
      }
      out.push({ layer, value: item.value, label });
    }
    return out;
  }
}
