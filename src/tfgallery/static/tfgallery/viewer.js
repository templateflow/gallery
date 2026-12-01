// niivue wrapper for template profile pages: layers, label tables, view state.
import { fileUrl } from './util.js';

const ANAT = new Set(['T1w', 'T2w', 'T2star', 'T1map', 'PD', 'T2map', 'FLAIR', 'PDT2', 'T1rho']);
const VIEWS = {
  mpr: 'sliceTypeMultiplanar',
  ax: 'sliceTypeAxial',
  cor: 'sliceTypeCoronal',
  sag: 'sliceTypeSagittal',
  '3d': 'sliceTypeRender',
};
const MESH_PREFERENCE = ['midthickness', 'inflated', 'veryinflated', 'pial', 'white', 'sphere'];
export const COLORMAPS = ['gray', 'bone', 'hot', 'warm', 'cool', 'plasma', 'viridis', 'inferno',
  'red', 'green', 'blue', 'winter'];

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
  if (isBase) return { colormap: 'gray', opacity: 1 };
  return { colormap: ANAT.has(file.suffix) ? 'gray' : 'plasma', opacity: 0.5 };
}

/** Surface data and geometry belong together when hemi, den, cohort and space agree. */
function meshKey(file) {
  const e = file.entities || {};
  return [e.hemi, e.den, e.cohort, e.space].join('|');
}

/** A distinct colour per integer label, for segmentations without a lookup table. */
function paletteColormap(max) {
  const n = Math.max(1, Math.min(Math.round(max), 5000));
  const cmap = { R: [0], G: [0], B: [0], A: [0], I: [0], labels: ['0'] };
  for (let i = 1; i <= n; i++) {
    const h = (i * 0.618033988749895) % 1;
    const [r, g, b] = hsv(h, 0.65, 0.95);
    cmap.R.push(r); cmap.G.push(g); cmap.B.push(b); cmap.A.push(255); cmap.I.push(i);
    cmap.labels.push(String(i));
  }
  return cmap;
}

/**
 * Route a label image through niivue's integer atlas shader.
 *
 * niivue's generic shader rounds any value above cal_min up to 2/256 of the colour table
 * (its "issue1139"), so with label tables longer than ~128 entries the background (0)
 * and the first labels are drawn with the colour of label 2 or 3. The atlas shader,
 * used for uint8/int16/uint16 images with the NIfTI label intent, indexes the table
 * exactly and keeps 0 transparent. Integral images of other types are converted.
 */
function useAtlasShader(vol) {
  const hdr = vol.hdr;
  if (hdr.scl_slope && hdr.scl_slope !== 1) return;
  if (hdr.scl_inter) return;
  if (![2, 4, 512].includes(hdr.datatypeCode)) {
    let min = Infinity;
    let max = -Infinity;
    for (const value of vol.img) {
      if (!Number.isInteger(value)) return;
      if (value < min) min = value;
      if (value > max) max = value;
    }
    if (min >= 0 && max <= 65535) {
      vol.img = Uint16Array.from(vol.img);
      hdr.datatypeCode = 512;
    } else if (min >= -32768 && max <= 32767) {
      vol.img = Int16Array.from(vol.img);
      hdr.datatypeCode = 4;
    } else {
      return;
    }
    hdr.numBitsPerVoxel = 16;
  }
  hdr.intent_code = 1002; // NIFTI_INTENT_LABEL
}

function hsv(h, s, v) {
  const i = Math.floor(h * 6);
  const f = h * 6 - i;
  const p = v * (1 - s), q = v * (1 - f * s), t = v * (1 - (1 - f) * s);
  const [r, g, b] = [[v, t, p], [q, v, p], [p, v, t], [p, q, v], [t, p, v], [v, p, q]][i % 6];
  return [Math.round(r * 255), Math.round(g * 255), Math.round(b * 255)];
}

export class Viewer {
  constructor(Niivue, canvas, data, dataUrl) {
    this.data = data;
    this.dataUrl = dataUrl;
    this.canvas = canvas;
    this.layers = [];
    this.view = 'mpr';
    this.location = null;
    this.busy = 0;
    this.listeners = new Set();
    this.nv = new Niivue({
      backColor: [0, 0, 0, 1],
      crosshairColor: [1, 0.3, 0.3, 1],
      show3Dcrosshair: true,
      dragAndDropEnabled: true,
      isResizeCanvas: true,
      multiplanarLayout: 2, // MULTIPLANAR_TYPE.GRID: 2x2, fills a wide canvas
      multiplanarShowRender: 1, // SHOW_RENDER.ALWAYS: 3D render in the fourth panel
      loadingText: '', // the page shows its own messages over the canvas
    });
  }

  async init() {
    await this.nv.attachToCanvas(this.canvas);
    this.nv.onLocationChange = (location) => {
      this.location = location;
      this.emit('location', location);
    };
    // Files dropped from the user's computer are loaded by niivue itself
    this.nv.onImageLoaded = () => this.busy || this.adoptUntracked();
    this.nv.onMeshLoaded = () => this.busy || this.adoptUntracked();
  }

  on(listener) {
    this.listeners.add(listener);
  }

  emit(type, payload) {
    for (const listener of this.listeners) listener(type, payload);
  }

  url(file) {
    return fileUrl(this.data.base, file.path);
  }

  has(path) {
    return this.layers.some((l) => l.file && l.file.path === path);
  }

  /** Track objects niivue loaded on its own (local files dropped onto the canvas). */
  adoptUntracked() {
    const tracked = new Set(this.layers.map((l) => l.obj));
    let changed = false;
    for (const obj of [...this.nv.volumes, ...this.nv.meshes]) {
      if (tracked.has(obj)) continue;
      const kind = this.nv.volumes.includes(obj) ? 'volume' : 'mesh';
      this.layers.push({
        uid: nextUid++, file: null, kind, obj, name: obj.name || 'Local file',
        opacity: obj.opacity ?? 1, colormap: obj.colormap || 'gray', children: [],
      });
      changed = true;
    }
    if (changed) this.emit('layers');
  }

  async add(file, options = {}) {
    if (file.kind === 'volume') return this.addVolume(file, options);
    if (file.kind === 'mesh') return this.addMesh(file, options);
    if (file.kind === 'meshdata') return this.addMeshData(file, options);
    throw new Error(`${file.name} cannot be shown in the viewer`);
  }

  async addVolume(file, options = {}) {
    const isBase = !this.layers.some((l) => l.kind === 'volume');
    const style = { ...volumeStyle(file, isBase), ...options };
    this.busy++;
    let vol;
    try {
      vol = await this.nv.addVolumeFromUrl({
        url: this.url(file), name: file.name, colormap: style.colormap, opacity: style.opacity,
      });
    } finally {
      this.busy--;
    }
    const layer = {
      uid: nextUid++, file, kind: 'volume', obj: vol, name: file.name,
      opacity: style.opacity, colormap: style.colormap, labels: null, frames: null,
      nFrames: vol.nFrame4D || 1, frame: 0,
    };
    if (file.lut) {
      try {
        const cmap = await fetchJson(new URL(file.lut, this.dataUrl));
        vol.setColormapLabel(cmap);
        layer.labels = new Map(cmap.I.map((index, k) => [index, cmap.labels[k]]));
        layer.colormap = 'labels';
      } catch (error) {
        console.warn(`Lookup table of ${file.name}:`, error);
      }
    }
    if (file.suffix === 'dseg' && !layer.labels) {
      vol.setColormapLabel(paletteColormap(vol.global_max ?? vol.cal_max ?? 1));
      layer.colormap = 'labels';
    }
    if (layer.colormap === 'labels') useAtlasShader(vol);
    if (file.frames) {
      try {
        layer.frames = (await fetchJson(new URL(file.frames, this.dataUrl))).frames;
      } catch (error) {
        console.warn(`Frame names of ${file.name}:`, error);
      }
    }
    if (file.suffix === 'probseg' || file.suffix === 'mask') {
      const max = vol.global_max ?? vol.cal_max ?? 1;
      vol.cal_min = file.suffix === 'mask' ? 0.5 : 0.05 * max;
      vol.cal_max = file.suffix === 'mask' ? Math.max(1, max) : max;
    }
    if (options.cal_min !== undefined) vol.cal_min = options.cal_min;
    if (options.cal_max !== undefined) vol.cal_max = options.cal_max;
    this.nv.updateGLVolume();
    this.layers.push(layer);
    if (options.index !== undefined) this.moveTo(layer, options.index);
    this.adoptUntracked();
    this.emit('layers');
    return layer;
  }

  async addMesh(file, options = {}) {
    const record = {
      uid: nextUid++, file, kind: 'mesh', obj: null, name: file.name,
      opacity: options.opacity ?? 1, colormap: null, children: [],
    };
    await this.loadMesh(record);
    this.layers.push(record);
    if (!this.layers.some((l) => l.kind === 'volume')) this.setView('3d');
    this.emit('layers');
    return record;
  }

  async loadMesh(record) {
    const layers = record.children.map((child) => ({
      url: this.url(child.file),
      opacity: child.opacity,
      ...(child.file.ext === '.label.gii' ? {} : { colormap: child.colormap }),
    }));
    this.busy++;
    try {
      if (record.obj) this.nv.removeMesh(record.obj);
      record.obj = await this.nv.addMeshFromUrl({
        url: this.url(record.file), name: record.name, rgba255: [215, 215, 215, 255],
        opacity: record.opacity, layers,
      });
    } finally {
      this.busy--;
    }
  }

  /** Surface data go on a mesh with the same hemi/den/cohort (loaded first if needed). */
  async addMeshData(file, options = {}) {
    const key = meshKey(file);
    let parent = this.layers.find((l) => l.kind === 'mesh' && l.file && meshKey(l.file) === key);
    if (!parent) {
      const geometry = this.data.files
        .filter((f) => f.kind === 'mesh' && meshKey(f) === key)
        .sort((a, b) => MESH_PREFERENCE.indexOf(a.suffix) - MESH_PREFERENCE.indexOf(b.suffix))
        .filter((f) => MESH_PREFERENCE.includes(f.suffix))[0];
      if (!geometry) throw new Error(`No surface in this template matches ${file.name}`);
      parent = await this.addMesh(geometry);
    }
    const child = {
      uid: nextUid++, file, kind: 'meshdata', obj: null, parent, name: file.name,
      opacity: options.opacity ?? 0.9,
      colormap: file.ext === '.label.gii' ? 'labels' : (file.suffix === 'sulc' ? 'gray' : 'warm'),
    };
    parent.children.push(child);
    await this.loadMesh(parent);
    this.layers.push(child);
    this.emit('layers');
    return child;
  }

  async remove(layer) {
    if (layer.kind === 'volume') this.nv.removeVolume(layer.obj);
    else if (layer.kind === 'mesh') {
      this.nv.removeMesh(layer.obj);
      this.layers = this.layers.filter((l) => l.parent !== layer);
    } else if (layer.kind === 'meshdata') {
      const parent = layer.parent;
      parent.children = parent.children.filter((c) => c !== layer);
      await this.loadMesh(parent);
    }
    this.layers = this.layers.filter((l) => l !== layer);
    this.emit('layers');
  }

  setOpacity(layer, value) {
    layer.opacity = value;
    if (layer.kind === 'volume') {
      this.nv.setOpacity(this.nv.getVolumeIndexByID(layer.obj.id), value);
    } else if (layer.kind === 'mesh') {
      this.nv.setMeshProperty(layer.obj.id, 'opacity', value);
    } else if (layer.kind === 'meshdata') {
      const index = layer.parent.children.indexOf(layer);
      this.nv.setMeshLayerProperty(layer.parent.obj.id, index, 'opacity', value);
    }
    this.emit('state');
  }

  setColormap(layer, name) {
    if (layer.kind !== 'volume' || layer.colormap === 'labels') return;
    layer.colormap = name;
    layer.obj.colormap = name;
    this.nv.updateGLVolume();
    this.emit('state');
  }

  setRange(layer, min, max) {
    if (layer.kind !== 'volume') return;
    if (Number.isFinite(min)) layer.obj.cal_min = min;
    if (Number.isFinite(max)) layer.obj.cal_max = max;
    this.nv.updateGLVolume();
    this.emit('state');
  }

  setFrame(layer, frame) {
    layer.frame = frame;
    this.nv.setFrame4D(layer.obj.id, frame);
    this.emit('state');
  }

  /** Move a volume within the stack (0 is the background). */
  moveTo(layer, index) {
    if (layer.kind !== 'volume') return;
    const volumes = this.layers.filter((l) => l.kind === 'volume');
    const target = Math.max(0, Math.min(index, volumes.length - 1));
    this.nv.setVolume(layer.obj, target);
    const ordered = volumes.filter((l) => l !== layer);
    ordered.splice(target, 0, layer);
    const others = this.layers.filter((l) => l.kind !== 'volume');
    this.layers = [...ordered, ...others];
    this.emit('layers');
  }

  move(layer, step) {
    const volumes = this.layers.filter((l) => l.kind === 'volume');
    this.moveTo(layer, volumes.indexOf(layer) + step);
  }

  async replace(layer, file) {
    const index = this.layers.filter((l) => l.kind === 'volume').indexOf(layer);
    const { opacity, colormap } = layer;
    await this.remove(layer);
    return this.addVolume(file, {
      opacity, ...(colormap === 'labels' ? {} : { colormap }), index,
    });
  }

  setView(view) {
    if (!VIEWS[view]) return;
    this.view = view;
    this.nv.setSliceType(this.nv[VIEWS[view]]);
    this.emit('state');
  }

  /** Place the crosshair at world coordinates (mm). */
  setCrosshair(mm) {
    if (!this.nv.volumes.length) return;
    this.nv.scene.crosshairPos = this.nv.mm2frac(mm);
    this.nv.drawScene();
    this.nv.createOnLocationChange?.();
  }

  /**
   * World coordinates and layer values under the pointer, or null outside a 2D slice.
   * Mirrors niivue's own pointer handling (canvas position x device pixel ratio).
   */
  probe(event) {
    const nv = this.nv;
    if (!nv.volumes.length || this.view === '3d') return null;
    const pos = nv.getNoPaddingNoBorderCanvasRelativeMousePosition?.(event, this.canvas)
      || { x: event.offsetX, y: event.offsetY };
    const dpr = nv.uiData?.dpr || window.devicePixelRatio || 1;
    const frac = nv.canvasPos2frac([pos.x * dpr, pos.y * dpr]);
    if (!frac || frac[0] < 0 || frac[1] < 0 || frac[2] < 0) return null;
    const mm = nv.frac2mm(frac);
    const values = [];
    for (const vol of nv.volumes) {
      const vox = Array.from(vol.mm2vox([mm[0], mm[1], mm[2]])).map(Math.round);
      const dims = vol.hdr.dims;
      if (vox.some((v, i) => v < 0 || v >= dims[i + 1])) continue;
      const layer = this.layers.find((l) => l.obj === vol);
      values.push({ id: vol.id, value: vol.getValue(vox[0], vox[1], vox[2], layer?.frame || 0), vox });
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
