// scripts/data/arena_capture/capture.js
//
// The capture itself: runs inside the patched copy of wow.export (wowexport_patch.py), driven by the jobs capture.py
// writes to <copy>/capture/job.json. capture.py keeps the copy's src/capture.js the same as this file.
//
// The patched app.js only calls into this file through globalThis.__cap hooks and reloads it when it changes, so
// edits here take effect at the next job without restarting the viewer. Evaluated with
// new Function("ctx", "require", source): ctx carries the bundle's core, constants, log, path and require_listfile.
//
// Hooks the patch calls (all optional, all no-ops unless a capture is active):
//   start()                          once at startup: opens the map viewer when a job is waiting
//   source_select(vm)                source-select screen mounted: opens the recent local install
//   viewer_ready(vm)                 map viewer mounted: starts polling for jobs
//   frame_start(vm) / frame_end(vm)  around each rendered frame
//   unique(list, matrix_of)          drops repeated placements from a draw list, in place
//   skip_wmo(file_data_id)           true leaves that WMO out at tile load
//   m2_entry(shader, fid, view)      before each M2 model draws; false skips it
//   scene_uniforms(shader)           sets this file's shader uniforms (depth fade, venom)
//   light_pos(viewer_cam)            point the light lookup uses instead of the camera
//   light_uniforms(lu)               graded zone light colours
//   liquid_refresh(renderer, inst)   re-resolves a liquid's type once the LiquidType tables have loaded

const { core, constants, log, require_listfile } = ctx;
const fs = require("fs");
const path = require("path");

const DIR = path.join(constants.INSTALL_PATH, "capture");
const JOB = path.join(DIR, "job.json");
const job = () => globalThis.__capture_active ? globalThis.__capture_job : null;
const name_of = (fid) => require_listfile().getByID(fid) || "";

// ---------------------------------------------------------------------------
// Getting to the map viewer
// ---------------------------------------------------------------------------

function start() {
	setInterval(() => globalThis.__cap?.open_tick?.(), 2000);
}

function open_tick() {
	try {
		if (!core.view.casc || core.view.isBusy || globalThis.__capture_mounted || !fs.existsSync(JOB))
			return;
		if (core.view.mapViewerActive) {
			// open but not mounted (another screen took over while loading): close, then reopen next tick
			core.view.mapViewerActive = false;
			return;
		}
		const j = JSON.parse(fs.readFileSync(JOB, "utf8"));
		if (!j.open)
			return;
		if (j.config)
			Object.assign(core.view.config, j.config);
		globalThis.__capture_job = j;
		core.view.mapViewerSelection.splice(0);
		core.view.mapViewerGlobalWMO = null;
		core.view.mapViewerMapDir = j.open.map_dir;
		core.view.mapViewerMapName = j.open.map_name || j.open.map_dir;
		core.view.mapViewerMapId = j.open.map_id;
		core.view.mapViewerActive = true;
		log.write("capture: opened map viewer on %s", j.open.map_dir);
	} catch (e) {
		log.write("capture opener: %s", e.message);
	}
}

function source_select(vm) {
	const opener = setInterval(() => {
		const recent = vm.$core.view.config.recentLocal?.[0];
		if (vm.$core.view.casc) {
			clearInterval(opener);
			return;
		}
		if (!recent || vm.$core.view.isBusy || !fs.existsSync(JOB))
			return;
		// open.product picks the client build: "wow" (live, the default) or "wowxptr" (PTR) from the same install
		const product = JSON.parse(fs.readFileSync(JOB, "utf8")).open?.product ?? "wow";
		vm.open_local_install(recent.path, product);
	}, 3000);
}

// ---------------------------------------------------------------------------
// Job loop
// ---------------------------------------------------------------------------

function viewer_ready(vm) {
	globalThis.__capture_mounted = true;
	const tick = async () => {
		if (!vm._rendering)
			return;
		if (vm._terrain && fs.existsSync(JOB)) {
			let j = null;
			try {
				j = JSON.parse(fs.readFileSync(JOB, "utf8"));
				fs.renameSync(JOB, JOB + ".taken");
			} catch (e) {
				j = null;
			}
			if (j) {
				// pick up edits to this file before running the job; the fresh copy runs it
				globalThis.__cap_load?.();
				let result;
				try {
					globalThis.__capture_job = j;
					result = { ok: true, id: j.id, tiles: await globalThis.__cap.run(vm, j) };
				} catch (e) {
					result = { ok: false, id: j.id, error: String(e && e.stack || e) };
				}
				globalThis.__capture_active = false;
				vm._capture_lock = false;
				fs.writeFileSync(path.join(DIR, "done-" + j.id + ".json"), JSON.stringify(result, null, 1));
			}
		}
		setTimeout(tick, 1000);
	};
	setTimeout(tick, 1000);
}

// ---------------------------------------------------------------------------
// Frames
// ---------------------------------------------------------------------------

function frame_start(vm) {
	vm._capture_t0 = performance.now();
}

function frame_end(vm) {
	vm._capture_frames = (vm._capture_frames || 0) + 1;
	if (globalThis.__capture_active) {
		const now = performance.now();
		(globalThis.__cap_ft ??= []).push([now - vm._capture_t0, now - (globalThis.__cap_last ?? now)]);
		globalThis.__cap_last = now;
	}
	if (vm._capture_grab) {
		const grab = vm._capture_grab;
		vm._capture_grab = null;
		grab();
	}
}

function wait_frames(vm, n) {
	const start = vm._capture_frames || 0;
	return new Promise((resolve) => {
		const check = () => (vm._capture_frames || 0) - start >= n ? resolve() : setTimeout(check, 16);
		check();
	});
}

function busy(vm) {
	const lr = vm._liquid_renderer, tr = vm._terrain;
	return (tr ? tr.loading_count + tr._full_load_queue.length + tr._full_loading.size + tr._full_upload_queue.length : 0) + (vm._wmo_renderer?.loading_count || 0) + (vm._m2_renderer?.loading_count || 0)
		+ (lr ? lr._texture_load_queue.length + lr._texture_loading.size : 0);
}

// ---------------------------------------------------------------------------
// One capture: tiles, settle, grab
// ---------------------------------------------------------------------------

// Camera for one tile. Orthographic by default; with eye_z, one eye above the bounds' centre and each tile an
// off-centre slice of its frustum: the near plane sits at cam_z (the cut) and the world maps exactly onto the image
// at plane_z. Viewer axes: [0] = world Y, [1] = height, [2] = world X.
function place_camera(cam, j, X, Y, h) {
	cam.up[0] = 0;
	cam.up[1] = 0;
	cam.up[2] = 1;
	const m = cam.projection_matrix;
	m.fill(0);
	if (j.eye_z) {
		const Yc = (j.min_y + j.max_y) / 2, Xc = (j.min_x + j.max_x) / 2;
		cam.position[0] = Yc;
		cam.position[1] = j.eye_z;
		cam.position[2] = Xc;
		cam.lookAt(Yc, j.eye_z - 10, Xc);
		const n = j.eye_z - j.cam_z, f = j.eye_z - (j.floor_z ?? -1000), D = j.eye_z - j.plane_z;
		const xo = Yc - Y, yo = X - Xc;
		const l = (xo - h) * n / D, r = (xo + h) * n / D, b = (yo - h) * n / D, t = (yo + h) * n / D;
		m[0] = 2 * n / (r - l);
		m[5] = 2 * n / (t - b);
		m[8] = (r + l) / (r - l);
		m[9] = (t + b) / (t - b);
		m[10] = -(f + n) / (f - n);
		m[11] = -1;
		m[14] = -2 * f * n / (f - n);
	} else {
		cam.position[0] = Y;
		cam.position[1] = j.cam_z;
		cam.position[2] = X;
		cam.lookAt(Y, j.cam_z - 10, X);
		const n = j.near ?? 0.1, f = j.far ?? 3000;
		m[0] = 1 / h;
		m[5] = 1 / h;
		m[10] = -2 / (f - n);
		m[14] = -(f + n) / (f - n);
		m[15] = 1;
	}
}

// Wait until nothing is loading for calm_frames frames (after min_ms; the first tile waits first_min_ms).
async function settle(vm, j, first) {
	await wait_frames(vm, j.min_frames ?? 30);
	let calm = 0, last = -1, frames = 0, retries = 0, reason = "max_frames";
	const need = j.calm_frames ?? 60;
	const t0 = performance.now();
	const min_ms = first ? j.first_min_ms ?? 20000 : j.min_ms ?? 0;
	for (let i = 0; i < (j.max_frames ?? 1e9); i++) {
		await wait_frames(vm, 1);
		frames++;
		const b = busy(vm);
		calm = b === last ? calm + 1 : 0;
		last = b;
		// the viewer picks tiles for full textures only when the camera moves: ask again for any that loaded since
		if (b === 0 && calm === 1 && retries++ < 6)
			vm._terrain?.set_full_lod_distance(16);
		if (performance.now() - t0 < min_ms)
			continue;
		if (b === 0 && calm >= need) {
			reason = "idle";
			break;
		}
		if (performance.now() - t0 > (j.max_ms ?? 1200000)) {
			reason = "timeout";
			break;
		}
	}
	const ft = globalThis.__cap_ft || [];
	globalThis.__cap_ft = [];
	const avg = (k) => ft.length ? Math.round(ft.reduce((a, f) => a + f[k], 0) / ft.length) : null;
	return {
		frames, ms: Math.round(performance.now() - t0), reason, cpu_ms: avg(0), interval_ms: avg(1), hidden: document.hidden,
		wmo_models: vm._wmo_renderer?.model_count, m2_models: vm._m2_renderer?.model_count,
	};
}

function grab(vm, gl, T) {
	return new Promise((resolve) => {
		vm._capture_grab = () => {
			const buf = new Uint8Array(T * T * 4);
			gl.readPixels(0, 0, T, T, gl.RGBA, gl.UNSIGNED_BYTE, buf);
			resolve(buf);
		};
	});
}

async function run(vm, j) {
	const out_dir = j.out_dir;
	fs.mkdirSync(out_dir, { recursive: true });
	if (j.config)
		Object.assign(core.view.config, j.config);
	if (j.time_of_day != null)
		vm.time_of_day = j.time_of_day;
	vm._apply_initial_settings();
	vm.texture_mode = "Full";
	vm._terrain?.set_texture_mode("Full");
	if (vm._wmo_renderer && j.wmo_render_distance)
		vm._wmo_renderer.set_render_distance(j.wmo_render_distance);
	if (vm._m2_renderer && j.m2_render_distance)
		vm._m2_renderer.set_render_distance(j.m2_render_distance);
	globalThis.__capture_active = true;
	globalThis.__capture_tint_cache = null;
	globalThis.__capture_lights = null;
	globalThis.__capture_skip_cache = null;
	if (j.reload_shaders)
		globalThis.__cap_reload_shaders?.();
	vm._capture_lock = true;
	const canvas = vm.$refs.canvas;
	const T = j.tile_px;
	canvas.width = T;
	canvas.height = T;
	vm._gl_ctx.set_viewport(T, T);
	const gl = vm._gl_ctx.gl;
	const tile_yd = T / j.ppy;
	const cols = Math.ceil((j.max_y - j.min_y) / tile_yd - 1e-6);
	const rows = Math.ceil((j.max_x - j.min_x) / tile_yd - 1e-6);
	const tiles = [];
	for (let r = 0; r < rows; r++) {
		for (let c = 0; c < cols; c++) {
			const X = j.max_x - (r + 0.5) * tile_yd;
			const Y = j.max_y - (c + 0.5) * tile_yd;
			place_camera(vm._camera, j, X, Y, tile_yd / 2);
			const st = await settle(vm, j, r === 0 && c === 0);
			if (r === 0 && c === 0) {
				// everything is loaded by now: add the liquids buildings hold, then the lights of every model
				if (await add_wmo_liquids(vm))
					await settle(vm, { ...j, first_min_ms: 500 }, true);
				globalThis.__capture_lights = j.local_lights ? await build_lights(vm, gl, j) : null;
				await wait_frames(vm, 3);
			}
			const pixels = await grab(vm, gl, T);
			const name = "tile_" + r + "_" + c + ".rgba";
			fs.writeFileSync(path.join(out_dir, name), Buffer.from(pixels.buffer));
			tiles.push({ r, c, name, X, Y, busy: busy(vm), settle: st });
		}
	}
	const ground = [...(vm._terrain?._tiles.values() || [])];
	const chunks = ground.flatMap((t) => t.full?.chunk_meta || []).filter(Boolean);
	log.write("capture: ground %d/%d tiles in full, most textures on a chunk %d, over eight on %d of %d", ground.filter((t) => t.full).length,
		ground.length, Math.max(0, ...chunks.map((c) => c.slot_ids.length)), chunks.filter((c) => c.slot_ids.length > 8).length, chunks.length);
	dump(vm, j, out_dir);
	if (j.dump_files)
		await dump_files(vm, j.dump_files);
	if (j.dump_terrain)
		await dump_terrain(vm, j.dump_terrain);
	fs.writeFileSync(path.join(out_dir, "tiles.json"), JSON.stringify({ job: j, rows, cols, tile_px: T, tiles }, null, 1));
	return tiles.length;
}

// ---------------------------------------------------------------------------
// Local lights, from the client files
// ---------------------------------------------------------------------------

const LIGHT_UNIT = 15; // texture unit nothing else in the viewer binds

// Model-space (x, y, z) to viewer axes, through a placement matrix. w = 0 for directions.
function place(m, [x, y, z], w) {
	const v = [x, z, -y];
	return [0, 1, 2].map((i) => m[i] * v[0] + m[4 + i] * v[1] + m[8 + i] * v[2] + m[12 + i] * w);
}

// WMO root chunk MNLD: 184-byte records. type 0 point, 1 spot; colour BGRA at 16; position 20; rotation 32 (radians,
// zero points down); attenuation start / end 44 / 48; intensity 52; spot inner / outer full angles 128 / 132.
function wmo_lights(b) {
	const out = [];
	for (let o = 0; o + 8 <= b.length;) {
		const size = b.readUInt32LE(o + 4);
		if (b.toString("latin1", o, o + 4) === "DLNM") {
			for (let q = o + 8; q + 184 <= o + 8 + size; q += 184) {
				const f = (k) => b.readFloatLE(q + k);
				const [rx, ry, rz] = [f(32), f(36), f(40)];
				// Rz * Ry * Rx applied to (0, 0, -1)
				const y1 = Math.sin(rx), z1 = -Math.cos(rx);
				const x2 = Math.sin(ry) * z1, z2 = Math.cos(ry) * z1;
				out.push({
					spot: b.readInt32LE(q) === 1, source: false,
					color: [b[q + 18] / 255, b[q + 17] / 255, b[q + 16] / 255],
					pos: [f(20), f(24), f(28)], start: f(44), end: f(48), intensity: f(52),
					dir: [x2 * Math.cos(rz) - y1 * Math.sin(rz), x2 * Math.sin(rz) + y1 * Math.cos(rz), z2],
					inner: f(128), outer: f(132),
				});
			}
		}
		o += 8 + size;
	}
	return out;
}

// M2 header lights: 156-byte records. type u16, bone i16, position, then tracks: ambient colour / intensity, diffuse
// colour / intensity, attenuation start / end, visibility. The first key of each track stands for the animation.
function m2_lights(b) {
	const base = b.indexOf("MD20", 0, "latin1");
	if (base < 0)
		return [];
	const out = [];
	const n = b.readUInt32LE(base + 0x108), at = base + b.readUInt32LE(base + 0x10c);
	for (let i = 0; i < n; i++) {
		const q = at + i * 156;
		const track = (t, count, fallback) => {
			const h = q + 16 + t * 20;
			if (!b.readUInt32LE(h + 12))
				return fallback;
			const v = base + b.readUInt32LE(h + 16);
			if (!b.readUInt32LE(v))
				return fallback;
			const d = base + b.readUInt32LE(v + 4);
			return Array.from({ length: count }, (_, k) => b.readFloatLE(d + k * 4));
		};
		out.push({
			spot: false, source: true, color: track(2, 3, [1, 1, 1]), intensity: track(3, 1, [1])[0],
			start: track(4, 1, [1])[0], end: track(5, 1, [3])[0],
			pos: [b.readFloatLE(q + 4), b.readFloatLE(q + 8), b.readFloatLE(q + 12)], dir: [0, 0, -1], inner: 0, outer: 0,
		});
	}
	return out;
}

// local_lights {gain, source_gain, range, max_reach, core, core_radius, glow}: lights every WMO and M2 light reaching the
// bounds. max_reach leaves out lights that reach further than that many yards: they shine through walls from other rooms.
// glow [{match, color, end, start, intensity, height}]: M2s that look lit but carry no light cast this one.
async function build_lights(vm, gl, j) {
	const cache = (globalThis.__capture_light_files ??= new Map());
	const q = j.local_lights, rows = [], used = [];
	const range = q.range ?? 1;
	for (const [parse, r] of [[wmo_lights, vm._wmo_renderer], [m2_lights, vm._m2_renderer]]) {
		for (const [fid, entry] of r?._model_cache || []) {
			if (!cache.has(fid)) {
				let found = [];
				try {
					const data = await core.view.casc.getFile(fid);
					data.seek(0);
					found = parse(Buffer.from(data.readUInt8(data.byteLength)));
				} catch (e) {
					log.write("capture: lights of %d: %s", fid, e.message);
				}
				cache.set(fid, found);
			}
			const glow = r === vm._m2_renderer && !cache.get(fid).length &&
				(q.glow || []).find((g) => new RegExp(g.match, "i").test(name_of(fid)));
			const own = glow ? [{ spot: false, source: true, color: glow.color, intensity: glow.intensity ?? 1, start: glow.start ?? 1,
				end: glow.end, pos: [0, 0, glow.height ?? 2], dir: [0, 0, -1], inner: 0, outer: 0 }] : cache.get(fid);
			if (!own.length)
				continue;
			if (r === vm._m2_renderer && j.skip_models && new RegExp(j.skip_models, "i").test(name_of(fid)))
				continue;
			const mats = [...(entry.tile_placements ?? entry.tile_instances).values()].flat().map((i) => i.matrix);
			unique(mats, (m) => m);
			for (const m of mats) {
				const scale = Math.hypot(m[0], m[1], m[2]);
				for (const l of own) {
					const p = place(m, l.pos, 1), end = l.end * scale * range, start = Math.min(l.start * scale * range, end * 0.95);
					if (q.max_reach && end > q.max_reach)
						continue;
					if (p[0] + end < j.min_y || p[0] - end > j.max_y || p[2] + end < j.min_x || p[2] - end > j.max_x)
						continue;
					const d = place(m, l.dir, 0), dl = Math.hypot(...d) || 1;
					const g = l.intensity * (l.source ? q.source_gain ?? 1 : q.gain ?? 1);
					rows.push(...p, l.source ? 2 : l.spot ? 1 : 0, ...l.color.map((c) => c * g), start,
						...d.map((v) => v / dl), end, Math.cos(l.inner / 2), Math.cos(l.outer / 2), 0, 0);
					used.push({ fid, pos: p.map((v) => Math.round(v * 10) / 10), color: l.color, start, end, intensity: l.intensity, spot: l.spot, source: l.source });
				}
			}
		}
	}
	const count = rows.length / 16;
	fs.writeFileSync(path.join(j.out_dir, "..", "lights.json"), JSON.stringify(used));
	log.write("capture: %d local lights", count);
	if (!count)
		return null;
	const tex = (globalThis.__capture_light_tex ??= gl.createTexture());
	gl.activeTexture(gl.TEXTURE0 + LIGHT_UNIT);
	gl.bindTexture(gl.TEXTURE_2D, tex);
	gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
	gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA32F, 4, count, 0, gl.RGBA, gl.FLOAT, new Float32Array(rows));
	for (const k of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER])
		gl.texParameteri(gl.TEXTURE_2D, k, gl.NEAREST);
	gl.activeTexture(gl.TEXTURE0);
	return { count };
}

// ---------------------------------------------------------------------------
// Liquids stored in buildings (WMO group chunk MLIQ), which the viewer reads but never draws
// ---------------------------------------------------------------------------

// Group file -> {type, verts, tiles, corner, heights, flags}, or null when the group holds no liquid.
function group_liquid(b) {
	let at = 0, type = 0;
	for (let o = 0; o + 8 <= b.length;) {
		const id = b.toString("latin1", o, o + 4), size = b.readUInt32LE(o + 4);
		if (id === "PGOM") {
			// the group chunk wraps the rest: a 68-byte header, then sub-chunks
			type = b.readUInt32LE(o + 8 + 52);
			o += 8 + 68;
			continue;
		}
		if (id === "QILM") {
			at = o + 8;
			break;
		}
		o += 8 + size;
	}
	if (!at)
		return null;
	const [vx, vy, tx, ty] = [0, 4, 8, 12].map((k) => b.readInt32LE(at + k));
	const corner = [16, 20, 24].map((k) => b.readFloatLE(at + k));
	const heights = Array.from({ length: vx * vy }, (_, i) => b.readFloatLE(at + 30 + i * 8 + 4));
	return { type, vx, vy, tx, ty, corner, heights, tiles: b.subarray(at + 30 + vx * vy * 8, at + 30 + vx * vy * 8 + tx * ty) };
}

// Same vertex layout as the viewer's terrain liquids: position, uv (0.06 per yard), depth.
function liquid_geometry(l, matrix) {
	const STEP = 4.1666625;
	const vertices = new Float32Array(l.vx * l.vy * 6), index = [];
	const used = new Set();
	for (let y = 0; y < l.ty; y++)
		for (let x = 0; x < l.tx; x++) {
			if ((l.tiles[y * l.tx + x] & 15) === 15)
				continue;
			const a = y * l.vx + x, b = a + 1, c = a + l.vx, d = c + 1;
			index.push(a, b, c, b, d, c);
			[a, b, c, d].forEach((i) => used.add(i));
		}
	if (!index.length)
		return null;
	const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
	for (const i of used) {
		const x = i % l.vx, y = Math.floor(i / l.vx);
		const p = place(matrix, [l.corner[0] + x * STEP, l.corner[1] + y * STEP, l.heights[i] || l.corner[2]], 1);
		vertices.set([...p, p[0] * 0.06, p[2] * 0.06, 1], i * 6);
		p.forEach((v, k) => { lo[k] = Math.min(lo[k], v); hi[k] = Math.max(hi[k], v); });
	}
	return { vertex_data: vertices.buffer, index_data: new Uint16Array(index), index_count: index.length, lo, hi };
}

// Adds them once per loaded map; true when any were added.
async function add_wmo_liquids(vm) {
	const lr = vm._liquid_renderer, key = "capture_wmo";
	if (!lr || lr._tile_data.has(key))
		return false;
	const instances = [], boxes = [];
	for (const [fid, entry] of vm._wmo_renderer?._model_cache || []) {
		const read = async (id) => {
			const data = await core.view.casc.getFile(id);
			data.seek(0);
			return Buffer.from(data.readUInt8(data.byteLength));
		};
		const root = await read(fid);
		const head = root.indexOf("DHOM", 0, "latin1") + 8, ids = root.indexOf("DIFG", 0, "latin1") + 8;
		if (head < 8 || ids < 8)
			continue;
		const mats = [...entry.tile_placements.values()].flat().map((i) => i.matrix);
		unique(mats, (m) => m);
		for (let g = 0; g < root.readUInt32LE(head + 4); g++) {
			const l = group_liquid(await read(root.readUInt32LE(ids + g * 4)));
			for (const m of l ? mats : []) {
				const geo = liquid_geometry(l, m);
				if (!geo)
					continue;
				instances.push({ vao: lr._upload_liquid_vao(geo), index_count: geo.index_count, pool: g, full_count: geo.index_count, info: null, liquid_type: l.type, liquid_object: 0 });
				boxes.push(...geo.lo, ...geo.hi);
			}
		}
	}
	if (!instances.length)
		return false;
	const side = (k, f) => f(...boxes.filter((_, i) => i % 6 === k));
	lr._tile_data.set(key, {
		instances, bounds: new Float32Array(boxes),
		bounds_min: [0, 1, 2].map((k) => side(k, Math.min)), bounds_max: [3, 4, 5].map((k) => side(k, Math.max)),
	});
	for (const inst of instances)
		liquid_refresh(lr, inst);
	log.write("capture: %d building liquids", instances.length);
	return true;
}

// dump_terrain <dir>: saves the loaded terrain tiles' root ADTs, for measuring how level a natural floor is.
async function dump_terrain(vm, dir) {
	fs.mkdirSync(dir, { recursive: true });
	const tr = Object.values(vm).find((v) => v?._tile_info instanceof Map && v._tiles instanceof Map);
	for (const key of tr?._tiles.keys() || []) {
		const data = await core.view.casc.getFile(tr._tile_info.get(key).root_id);
		data.seek(0);
		fs.writeFileSync(path.join(dir, key + ".adt"), Buffer.from(data.readUInt8(data.byteLength)));
	}
}

// dump_files <dir>: saves the loaded WMO roots and M2s as they are in the client, for offline inspection.
async function dump_files(vm, dir) {
	fs.mkdirSync(dir, { recursive: true });
	const names = {}, placements = {};
	for (const [kind, r] of [["wmo", vm._wmo_renderer], ["m2", vm._m2_renderer]]) {
		for (const [fid, entry] of r?._model_cache || []) {
			names[fid] = { kind, name: name_of(fid) };
			const list = [...(entry.tile_placements ?? entry.tile_instances).values()].flat().map((i) => i.matrix);
			unique(list, (m) => m);
			placements[fid] = list.map((m) => Array.from(m));
			try {
				const data = await core.view.casc.getFile(fid);
				data.seek(0);
				const root = Buffer.from(data.readUInt8(data.byteLength));
				fs.writeFileSync(path.join(dir, fid + "." + kind), root);
				if (kind === "wmo")
					await dump_liquid_groups(dir, fid, root);
			} catch (e) {
				names[fid].error = String(e);
			}
		}
	}
	fs.writeFileSync(path.join(dir, "index.json"), JSON.stringify({ names, placements }));
}

// WMO groups that hold liquid (MLIQ), or every group with dump_groups, saved as <root>_<group>.group.
async function dump_liquid_groups(dir, fid, root) {
	const at = root.indexOf("DIFG", 0, "latin1"), n = root.readUInt32LE(root.indexOf("DHOM", 0, "latin1") + 12);
	if (at < 0)
		return;
	for (let i = 0; i < n; i++) {
		const data = await core.view.casc.getFile(root.readUInt32LE(at + 8 + i * 4));
		data.seek(0);
		const b = Buffer.from(data.readUInt8(data.byteLength));
		if (job()?.dump_groups || b.indexOf("QILM", 0, "latin1") >= 0)
			fs.writeFileSync(path.join(dir, fid + "_" + i + ".group"), b);
	}
}

// Diagnostics beside the tiles: liquids, M2 models in the bounds, and the zone light colours.
function dump(vm, j, out_dir) {
	const arr = (v) => v && v.length !== undefined ? Array.from(v) : v;
	try {
		const lr = vm._liquid_renderer;
		const out = { textures: [...(lr?._texture_cache?.keys() || [])], tiles: {} };
		for (const [key, data] of (lr?._tile_data || new Map()))
			out.tiles[key] = data.instances.map((i) => ({ n: i.index_count, info: Object.fromEntries(Object.entries(i.info).map(([k, v]) => [k, arr(v)])) }));
		fs.writeFileSync(path.join(out_dir, "liquid.json"), JSON.stringify(out, null, 1));
	} catch (e) {
		fs.writeFileSync(path.join(out_dir, "liquid.json"), String(e.stack));
	}
	try {
		const m2 = [];
		const inside = (w) => Math.abs(w[0] - (j.min_y + j.max_y) / 2) < (j.max_y - j.min_y) / 2 && Math.abs(w[2] - (j.min_x + j.max_x) / 2) < (j.max_x - j.min_x) / 2;
		for (const [fid, entry] of (vm._m2_renderer?._model_cache || new Map())) {
			const near = [];
			for (const insts of entry.tile_instances.values())
				for (const inst of insts)
					if (inside(inst.world_pos))
						near.push([...inst.world_pos, Math.hypot(inst.matrix[0], inst.matrix[1], inst.matrix[2])].map((v) => Math.round(v * 10) / 10));
			if (near.length)
				m2.push({ fid, name: name_of(fid), n: near.length, near: near.slice(0, 6) });
		}
		fs.writeFileSync(path.join(out_dir, "m2.json"), JSON.stringify(m2, null, 1));
	} catch (e) {
		fs.writeFileSync(path.join(out_dir, "m2.json"), String(e.stack));
	}
	try {
		const lu = vm._fog_provider?.light_uniforms || {};
		fs.writeFileSync(path.join(out_dir, "light.json"), JSON.stringify(Object.fromEntries(Object.entries(lu).map(([k, v]) => [k, arr(v)])), null, 1));
	} catch (e) {
		fs.writeFileSync(path.join(out_dir, "light.json"), String(e.stack));
	}
}

// ---------------------------------------------------------------------------
// Drawing hooks
// ---------------------------------------------------------------------------

// Drop placements whose matrix repeats an earlier one, in place. Always on: exact copies are never wanted.
function unique(list, matrix_of) {
	const seen = new Set();
	let n = 0;
	for (const item of list) {
		const key = Array.prototype.map.call(matrix_of(item), (v) => v.toFixed(3)).join();
		if (seen.has(key))
			continue;
		seen.add(key);
		list[n++] = item;
	}
	list.length = n;
}

// skip_wmos acts at tile load, so a change to it needs the map reloaded (the runner restarts the viewer).
function skip_wmo(fid) {
	return !!globalThis.__capture_job?.skip_wmos?.includes(fid);
}

// Per M2 model: skip_models (listfile-name regex), tint_models / tint_names (colour scale), lift_models (lowered
// below the cut). Decided while drawing, so changes apply at the next job.
function m2_entry(shader, fid, view) {
	const j = job();
	if (!j)
		return;
	if (j.skip_models) {
		const sc = (globalThis.__capture_skip_cache ??= new Map());
		if (!sc.has(fid))
			sc.set(fid, new RegExp(j.skip_models, "i").test(name_of(fid)));
		if (sc.get(fid))
			return false;
	}
	let tint = j.tint_models?.[fid];
	if (!tint && j.tint_names) {
		const cache = (globalThis.__capture_tint_cache ??= new Map());
		if (!cache.has(fid)) {
			const name = name_of(fid);
			cache.set(fid, j.tint_names.find((t) => new RegExp(t.match, "i").test(name))?.rgba ?? null);
		}
		tint = cache.get(fid);
	}
	shader.set_uniform_4f("u_mesh_color", tint?.[0] ?? 1, tint?.[1] ?? 1, tint?.[2] ?? 1, tint?.[3] ?? 1);
	const lift = j.lift_models?.[fid];
	if (lift) {
		const lowered = new Float32Array(view);
		lowered[14] -= lift;
		shader.set_uniform_mat4("u_view", false, lowered);
	} else {
		shader.set_uniform_mat4("u_view", false, view);
	}
}

// depth_fade {top, range, strength, color} and venom {uv1, uv2, gain, alpha, tint, shore_color, shore_strength,
// shore_depth, debug}; the shaders read them as u_capture_*.
function scene_uniforms(shader) {
	const j = job();
	const d = j?.depth_fade;
	shader.set_uniform_4f("u_capture_depth", d ? d.top : 0, d ? d.range : 1, d ? d.strength ?? 1 : 0, d ? 1 : 0);
	const c = d?.color ?? [0, 0, 0];
	shader.set_uniform_4f("u_capture_depth_color", c[0], c[1], c[2], 1);
	const w = d?.wisps;
	shader.set_uniform_4f("u_capture_wisps", w?.size ?? 0, w?.contrast ?? 0, w?.light ?? 0, d?.outside ?? 1);
	const lc = j?.liquid_clip;   // [world X, Y, radius] or [world X, Y, half width, half depth, turn in degrees]
	shader.set_uniform_1f("u_capture_liq_turn", (lc?.[4] ?? 0) * Math.PI / 180);
	shader.set_uniform_4f("u_capture_liq_clip", lc?.[1] ?? 0, lc?.[0] ?? 0, lc?.[2] ?? 0, lc?.[3] ?? 0);
	const ll = j?.local_lights;
	shader.set_uniform_1i("u_capture_lights", LIGHT_UNIT);
	shader.set_uniform_1i("u_capture_light_count", ll ? globalThis.__capture_lights?.count ?? 0 : 0);
	shader.set_uniform_4f("u_capture_light_core", ll?.core ?? 1.5, ll?.core_radius ?? 0.6, ll?.wrap ?? 0.25, ll?.limit ?? 0);
	const q = j?.venom;
	shader.set_uniform_4f("u_capture_liq_a", q ? q.uv1 : 0, q ? q.uv2 : 0, q ? q.gain : 1, q ? q.alpha : 1);
	const tn = q?.tint ?? [1, 1, 1];
	shader.set_uniform_4f("u_capture_liq_tint", tn[0], tn[1], tn[2], q?.shore_strength ?? 0);
	const sc = q?.shore_color ?? [0, 0, 0];
	shader.set_uniform_4f("u_capture_liq_shore", sc[0], sc[1], sc[2], q?.shore_depth ?? 0.3);
	shader.set_uniform_1f("u_capture_liq_debug", q?.debug ? 1 : 0);
}

// light_pos [world X, Y, Z]: where the zone light is looked up, instead of the camera hanging above the room.
function light_pos(viewer_cam) {
	const lp = job()?.light_pos;
	return lp ? [lp[1], lp[2], lp[0]] : undefined;
}

// ambient {mul: [r, g, b], add: [r, g, b], direct: 0..1}: scales and lifts the zone's ambient colours, and scales its
// sun, which the viewer shines on indoor floors too.
function light_uniforms(lu) {
	const amb = job()?.ambient;
	if (!amb || !lu)
		return lu;
	const m = amb.mul ?? [1, 1, 1], a = amb.add ?? [0, 0, 0], sun = amb.direct ?? 1;
	const g = (c) => c && Float32Array.from([0, 1, 2].map((i) => c[i] * m[i] + a[i]));
	return { ...lu, ambient_color: g(lu.ambient_color), horizon_ambient_color: g(lu.horizon_ambient_color), ground_ambient_color: g(lu.ground_ambient_color),
		direct_color: lu.direct_color && Float32Array.from(lu.direct_color, (c) => c * sun) };
}

// Liquid tiles that load before the LiquidType tables keep a generic definition; resolve it again at draw time and
// queue the texture the real one names.
function liquid_refresh(lr, inst) {
	// skip_pools [WMO group index]: building pools of neighbouring rooms
	if (inst.pool !== undefined)
		inst.index_count = job()?.skip_pools?.includes(inst.pool) ? 0 : inst.full_count;
	if (inst.liquid_type === undefined)
		return;
	const fresh = lr._get_liquid_info(inst.liquid_type, inst.liquid_object);
	if (fresh === inst.info)
		return;
	inst.info = fresh;
	const key = fresh.texture_id || fresh.texture_path;
	if (key && !lr._texture_cache.has(key) && !lr._texture_loading.has(key) && !lr._texture_load_queue.some((q) => q.key === key))
		lr._texture_load_queue.push({ key, id: fresh.texture_id, path: fresh.texture_path });
}

return {
	start, open_tick, source_select, viewer_ready, run, frame_start, frame_end,
	unique, skip_wmo, m2_entry, scene_uniforms, light_pos, light_uniforms, liquid_refresh,
};
