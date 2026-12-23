"""
scripts/data/arena_capture/wowexport_patch.py

Patches a private copy of wow.export so ``capture.js`` can drive its map viewer (``docs/arena-backgrounds/README.md``).
Every capture behaviour lives in ``capture.js``; the edits here only load it, call into it
(``globalThis.__cap.<hook>``) and give the shaders the uniforms it sets. Three things are fixed in the viewer itself:
buildings drawn once per map tile they span, ground chunks with more than eight textures, and texture-set liquids.

Each edit replaces a piece of wow.export's code that must be there an exact number of times, so an upgrade that moved
one fails with the piece named instead of capturing wrongly. The first run keeps every file it edits as ``<file>.orig``
and each run starts from those, so patching again is safe. Written against wow.export ``VERSION``.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

VERSION = "0.2.21"


class PatchError(Exception):
    """A piece of wow.export's code an edit replaces is not there, or not the expected number of times."""


@dataclass(frozen=True)
class Edit:
    """Replace ``old`` with ``new``; ``old`` must occur exactly ``count`` times (a regular expression with ``regex``)."""

    old: str
    new: str
    count: int = 1
    regex: bool = False


def apply_edits(name: str, text: str, edits: Iterable[Edit]) -> str:
    """
    ``text`` with every edit applied in order.

    Raises:
        PatchError: An edit's ``old`` occurs another number of times than it expects.
    """
    for edit in edits:
        pattern = edit.old if edit.regex else re.escape(edit.old)
        found = len(re.findall(pattern, text))
        if found != edit.count:
            raise PatchError(f"{name}: expected {edit.count} of {edit.old[:80]!r}, found {found}")
        text = re.sub(pattern, edit.new, text) if edit.regex else text.replace(edit.old, edit.new)
    return text


# ---------------------------------------------------------------------------
# The app's code
# ---------------------------------------------------------------------------

APP_EDITS: tuple[Edit, ...] = (
    # load capture.js at startup, and again whenever it changes (the job loop calls __cap_load before each job)
    Edit(
        """  log.write("INSTALL_PATH %s DATA_PATH %s", constants.INSTALL_PATH, constants.DATA_PATH);
""",
        """  log.write("INSTALL_PATH %s DATA_PATH %s", constants.INSTALL_PATH, constants.DATA_PATH);
  globalThis.__cap_load = () => {
    try {
      const fs = require("fs");
      const file = path.join(constants.INSTALL_PATH, "src", "capture.js");
      const mtime = fs.statSync(file).mtimeMs;
      if (mtime === globalThis.__cap_mtime)
        return;
      globalThis.__cap = new Function("ctx", "require", fs.readFileSync(file, "utf8"))({ core, constants, log, path, require_listfile, require_modules }, require);
      globalThis.__cap_mtime = mtime;
      log.write("capture: loaded %s", file);
    } catch (e) {
      log.write("capture: load failed: %s", e.stack);
    }
  };
  globalThis.__cap_load();
  globalThis.__cap?.start?.();
""",
    ),
    # portraits: load one creature display with its skin, geosets and gear, and reach what the tab loaded
    Edit(
        """  module2.exports = {
    register() {
      this.registerNavButton("Creatures",""",
        """  globalThis.__cap_creatures = {
    preview: (creature) => preview_creature(core, creature),
    renderer: () => active_renderer,
    display: (id) => DBCreatures.getDisplayInfo(id),
    model_file: (id) => DBCreatures.getFileDataIDByDisplayID(id),
    active_file: () => active_file_data_id,
    is_character: () => is_character_model,
    equipment: () => equipment_model_renderers,
    collections: () => collection_model_renderers
  };
  module2.exports = {
    register() {
      this.registerNavButton("Creatures",""",
    ),
    # portraits: the tab's own pick of skin, loaded in the background, must not land over the display's
    Edit(
        """"creatureViewerSkinsSelection", async (selection) => {
        if (!active_renderer""",
        """"creatureViewerSkinsSelection", async (selection) => {
        if (globalThis.__capture_portraits || !active_renderer""",
    ),
    # portraits: no thumbnail of every texture for the side panel, which took most of a creature's time
    Edit(
        "const ribbonSlot = this.useRibbon ? textureRibbon.addSlot() : null;",
        "const ribbonSlot = this.useRibbon && !globalThis.__capture_portraits ? textureRibbon.addSlot() : null;",
        count=5,
    ),
    # portraits: their own light on the creature preview's shader
    Edit(
        """      shader.set_uniform_3f("u_light_dir", light_view_x, light_view_y, light_view_z);
      shader.set_uniform_1i("u_wireframe", wireframe ? 1 : 0);
      shader.set_uniform_4f("u_wireframe_color", 1, 1, 1, 1);
      shader.set_uniform_1f("u_alpha_test", 0.501960814);""",
        """      shader.set_uniform_3f("u_light_dir", light_view_x, light_view_y, light_view_z);
      globalThis.__cap?.portrait_light?.(shader);
      shader.set_uniform_1i("u_wireframe", wireframe ? 1 : 0);
      shader.set_uniform_4f("u_wireframe_color", 1, 1, 1, 1);
      shader.set_uniform_1f("u_alpha_test", 0.501960814);""",
        count=4,  # every creature renderer: M2, M3 and their variants
    ),
    # source select: open the recent local install when a job is waiting
    Edit(
        "      local_selector.onchange = () => this.open_local_install(local_selector.value);",
        """      local_selector.onchange = () => this.open_local_install(local_selector.value);
      globalThis.__cap?.source_select?.(this);""",
    ),
    # map viewer mounted: start the job loop
    Edit(
        "      this._controls.on_click = (cx, cy) => this._on_canvas_click(cx, cy);",
        """      this._controls.on_click = (cx, cy) => this._on_canvas_click(cx, cy);
      globalThis.__cap?.viewer_ready?.(this);""",
    ),
    # render loop: camera held while capturing; per-frame hooks (frame count, timing, pixel grab)
    Edit(
        """          this._controls.update(dt);
          this._gl_ctx.clear(true, true);""",
        """          if (!this._capture_lock)
            this._controls.update(dt);
          this._gl_ctx.clear(true, true);
          globalThis.__cap?.frame_start?.(this);""",
    ),
    Edit(
        """              this._minimap.draw();
            }
          }
          requestAnimationFrame(frame);""",
        """              this._minimap.draw();
            }
          }
          globalThis.__cap?.frame_end?.(this);
          requestAnimationFrame(frame);""",
    ),
    # portal culling off while capturing (a camera above the room sees every group)
    Edit(
        "inst.visible_groups = cam_local ? compute_visible_groups(cam_local, entry.portal_data) : null;",
        "inst.visible_groups = cam_local && !globalThis.__capture_active ? compute_visible_groups(cam_local, entry.portal_data) : null;",
    ),
    # one copy of each placement: a building spanning N map tiles is listed by all of them, and the viewer draws it
    # (and its doodads) N times over, which burns out blended effects and multiplies the frame time
    Edit(
        """        if (entry.portal_data) {
          for (const inst of culled) {""",
        """        globalThis.__cap?.unique?.(culled, (inst) => inst.matrix);
        if (entry.portal_data) {
          for (const inst of culled) {""",
    ),
    Edit(
        """        entry.instance_count = matrices.length;
        if (matrices.length === 0)""",
        """        globalThis.__cap?.unique?.(matrices, (m) => m);
        entry.instance_count = matrices.length;
        if (matrices.length === 0)""",
    ),
    # WMOs left out at tile load
    Edit(
        """          if (!file_data_id || file_data_id <= 0)
            continue;
          const matrix = compute_wmo_model_matrix(modf.position, modf.rotation, modf.scale);""",
        """          if (!file_data_id || file_data_id <= 0)
            continue;
          if (globalThis.__cap?.skip_wmo?.(file_data_id))
            continue;
          const matrix = compute_wmo_model_matrix(modf.position, modf.rotation, modf.scale);""",
    ),
    # M2 models: per-model skip, tint and lift while drawing
    Edit(
        """      for (const entry of this._model_cache.values()) {
        if (!entry.vao || entry.instance_count === 0)
          continue;
        entry.vao.bind();""",
        """      for (const [entry_fid, entry] of this._model_cache) {
        if (!entry.vao || entry.instance_count === 0)
          continue;
        if (globalThis.__cap?.m2_entry?.(shader, entry_fid, view) === false)
          continue;
        entry.vao.bind();""",
    ),
    Edit(
        r'\n(\s*)shader\.set_uniform_1i\("u_lighting_enabled", (this\.lighting_enabled|params\?\.lighting_enabled)',
        r'\n\1globalThis.__cap?.scene_uniforms?.(shader);\n\1shader.set_uniform_1i("u_lighting_enabled", \2',
        count=4,
        regex=True,
    ),
    # zone light: looked up at a job-chosen point, and graded
    Edit(
        """    update(viewer_cam) {
      if (!this._loaded)
        return;""",
        """    update(viewer_cam) {
      if (!this._loaded)
        return;
      viewer_cam = globalThis.__cap?.light_pos?.(viewer_cam) ?? viewer_cam;""",
    ),
    Edit(
        """    get light_uniforms() {
      return this._light_uniforms;""",
        """    get light_uniforms() {
      return globalThis.__cap?.light_uniforms?.(this._light_uniforms) ?? this._light_uniforms;""",
    ),
    # liquids: keep each instance's type so it can be resolved again once the LiquidType tables load
    Edit(
        """          instances.push({
            vao,
            index_count: geo.index_count,
            info,""",
        """          instances.push({
            vao,
            index_count: geo.index_count,
            info,
            liquid_type: inst.liquidType,
            liquid_object: inst.liquidObject,""",
    ),
    Edit(
        """          const inst = tile.instances[i];
          if (inst.info !== last_info) {""",
        """          const inst = tile.instances[i];
          globalThis.__cap?.liquid_refresh?.(this, inst);
          if (inst.info !== last_info) {""",
    ),
    # shader reload, for jobs that follow a shader edit
    Edit(
        """  function reload_all() {
    log.write("Reloading all shaders...");""",
        """  globalThis.__cap_reload_shaders = () => reload_all();
  function reload_all() {
    log.write("Reloading all shaders...");""",
    ),
    # load more files at once: capture runs wait on these queues
    Edit(
        "  var MAX_M2_CONCURRENT = 2;",
        "  var MAX_M2_CONCURRENT = 16;",
    ),
    Edit(
        "  var MAX_WMO_CONCURRENT = 1;",
        "  var MAX_WMO_CONCURRENT = 4;",
    ),
    Edit(
        "  var MAX_TEXTURE_LOADS = 2;",
        "  var MAX_TEXTURE_LOADS = 8;",
    ),
    # full-detail ground: a chunk can use more than eight textures, which overwrote the blend map in unit 8. Fourteen
    # texture units, blend map in 14; 15 stays the local lights.
    Edit(
        """      for (let i = 0;i < 8; i++)
        shader.set_uniform_1i("u_tex" + i, i);
      shader.set_uniform_1i("u_alpha_maps", 8);""",
        """      for (let i = 0;i < 14; i++)
        shader.set_uniform_1i("u_tex" + i, i);
      shader.set_uniform_1i("u_alpha_maps", 14);""",
    ),
    Edit(
        "this.ctx.bind_texture(8, tile.full.alpha_tex, gl.TEXTURE_2D_ARRAY);",
        "this.ctx.bind_texture(14, tile.full.alpha_tex, gl.TEXTURE_2D_ARRAY);",
    ),
    Edit(
        "for (let s = 0;s < meta.slot_ids.length; s++) {",
        "for (let s = 0;s < Math.min(meta.slot_ids.length, 14); s++) {",
    ),
    # a chunk can use sixteen: every layer's colour gets a unit first, then height maps while any are left. A layer
    # without its height map blends as if it were at half height.
    Edit(
        """          for (let li = 0;li < layer_count; li++) {
            const layer = tex_chunk.layers[li];
            const did = diffuse_ids[layer.textureId];""",
        """          for (let li = 0;li < layer_count; li++) {
            const did = diffuse_ids[tex_chunk.layers[li].textureId];
            if (did > 0 && !slot_map.has(did)) {
              slot_map.set(did, slot_ids.length);
              slot_ids.push(did);
            }
          }
          for (let li = 0;li < layer_count; li++) {
            const layer = tex_chunk.layers[li];
            const did = diffuse_ids[layer.textureId];""",
    ),
    Edit(
        "if (has_height && effective_hid > 0 && !slot_map.has(effective_hid)) {",
        "if (has_height && effective_hid > 0 && !slot_map.has(effective_hid) && slot_ids.length < 14) {",
    ),
    Edit(
        "height_slots[li] = has_height && effective_hid > 0 ? slot_map.get(effective_hid) : diffuse_slots[li];",
        "height_slots[li] = has_height && slot_map.has(effective_hid) ? slot_map.get(effective_hid) : diffuse_slots[li];",
    ),
    Edit(
        """                height_scale_arr[li] = params.height;
                height_offset_arr[li] = params.offset;""",
        """                const mapped = slot_map.has(effective_hid);
                height_scale_arr[li] = mapped ? params.height : 0;
                height_offset_arr[li] = mapped ? params.offset : params.offset + params.height / 2;""",
    ),
    # never self-update: an update replaces app.js and drops these edits; upgrades go through this script
    Edit(
        "  if (BUILD_RELEASE && !DISABLE_AUTO_UPDATE) {",
        "  if (false) {",
    ),
)


# ---------------------------------------------------------------------------
# Shaders
# ---------------------------------------------------------------------------

# the terrain shaders and the name each gives its texture colour
TERRAIN_ALBEDO = {
    "mpv_terrain.fragment.shader": "u_terrain_color",
    "mpv_terrain_minimap.fragment.shader": "tex_color",
}
FULL_TERRAIN = ("mpv_terrain_full.fragment.shader", "mpv_terrain_full_legacy.fragment.shader")


def _terrain(albedo: str) -> tuple[Edit, ...]:
    """Natural ground takes the local lights on its own texture colour, and only part of the room fog (``wisps.w``)."""
    return (
        Edit(
            f"	vec3 color = calc_exterior_light({albedo}, n);",
            f"""	vec3 color = calc_exterior_light({albedo}, n);
	if (u_capture_light_count > 0) {{
		vec3 core;
		color += {albedo} * capture_local_light(v_position, n, core);
		color += core;
	}}""",
        ),
        Edit(
            "	color = apply_fog(color, v_position, u_camera_pos);",
            "	color = mix(color, apply_fog(color, v_position, u_camera_pos), u_capture_wisps.w);",
        ),
    )


# full-detail ground reads fourteen textures, not eight (see the texture units in APP_EDITS)
MORE_TEXTURES = (
    Edit("uniform sampler2D u_tex7;", "\n".join(f"uniform sampler2D u_tex{i};" for i in range(7, 14))),
    Edit(
        "		case 7: return texture(u_tex7, uv);",
        "\n".join(f"		case {i}: return texture(u_tex{i}, uv);" for i in range(7, 14)),
    ),
)

SHADER_EDITS: dict[str, tuple[Edit, ...]] = {
    # the room fog: a depth fade applied before, and regardless of, the game's own fog
    "mpv_fog.inc.glsl": (
        Edit(
            """vec3 apply_fog(vec3 color, vec3 world_pos, vec3 camera_pos) {
	if (u_fog_enabled < 0.5)""",
            """uniform vec4 u_capture_depth;        // (top height, range, strength, enabled)
uniform vec4 u_capture_depth_color;
uniform vec4 u_capture_wisps;        // (size in yards, contrast, light pickup)

float capture_hash(vec2 p) {
	p = fract(p * vec2(123.34, 456.21));
	p += dot(p, p + 45.32);
	return fract(p.x * p.y);
}
float capture_noise(vec2 p) {
	vec2 i = floor(p), f = fract(p);
	f = f * f * (3.0 - 2.0 * f);
	return mix(mix(capture_hash(i), capture_hash(i + vec2(1.0, 0.0)), f.x),
		mix(capture_hash(i + vec2(0.0, 1.0)), capture_hash(i + vec2(1.0, 1.0)), f.x), f.y);
}
// how much room fog lies over a surface: none at the top height, thickening with depth, broken into wisps
float capture_fog_amount(vec3 world_pos) {
	if (u_capture_depth.w < 0.5)
		return 0.0;
	float d = clamp((u_capture_depth.x - world_pos.y) / u_capture_depth.y, 0.0, 1.0);
	float amount = sqrt(d) * u_capture_depth.z;
	if (u_capture_wisps.x > 0.0) {
		vec2 q = world_pos.xz / u_capture_wisps.x;
		q += 1.5 * vec2(capture_noise(q * 0.7 + 3.1), capture_noise(q * 0.7 + 11.7));   // bend, so it streams
		float n = 0.0, a = 0.5;
		for (int i = 0; i < 5; i++) {
			n += a * capture_noise(q);
			q = q * 2.03 + 17.0;
			a *= 0.5;
		}
		amount *= mix(1.0, smoothstep(0.25, 0.75, n) * 1.6, u_capture_wisps.y);
	}
	return clamp(amount, 0.0, 1.0);
}
vec3 apply_fog(vec3 color, vec3 world_pos, vec3 camera_pos) {
	color = mix(color, u_capture_depth_color.rgb, capture_fog_amount(world_pos));
	if (u_fog_enabled < 0.5)""",
        ),
    ),
    # local lights: capture.js uploads the client's own light records; walls, models and ground add them per pixel
    "mpv_light.inc.glsl": (
        Edit(
            "uniform int u_lighting_enabled;",
            """uniform int u_lighting_enabled;

// one row per light: (position, kind: 0 point, 1 spot, 2 flame), (colour, start), (direction, end), (cos inner, cos outer)
uniform highp sampler2D u_capture_lights;
uniform int u_capture_light_count;
uniform vec4 u_capture_light_core;   // (flame core strength, core radius, normal wrap)

// light arriving at a surface; `core` gets the glow of flames right beside it
vec3 capture_local_light(vec3 pos, vec3 normal, out vec3 core) {
	vec3 sum = vec3(0.0);
	core = vec3(0.0);
	for (int i = 0; i < u_capture_light_count; i++) {
		vec4 a = texelFetch(u_capture_lights, ivec2(0, i), 0);
		vec4 c = texelFetch(u_capture_lights, ivec2(2, i), 0);
		vec3 to = a.xyz - pos;
		float d = length(to);
		if (d >= c.w)
			continue;
		vec4 b = texelFetch(u_capture_lights, ivec2(1, i), 0);
		vec3 l = to / max(d, 0.001);
		float fade = 1.0 - clamp((d - b.w) / max(c.w - b.w, 0.001), 0.0, 1.0);
		fade *= fade;
		if (a.w == 1.0) {
			vec4 e = texelFetch(u_capture_lights, ivec2(3, i), 0);
			fade *= smoothstep(e.y, max(e.x, e.y + 0.001), dot(-l, c.xyz));
		}
		float w = u_capture_light_core.z;
		sum += b.rgb * fade * max((dot(normal, l) + w) / (1.0 + w), 0.0);
		if (a.w == 2.0) {
			float k = d / u_capture_light_core.y;
			core += b.rgb * exp(-k * k) * u_capture_light_core.x;
		}
	}
	// many lights on one surface pile up: past the limit, extra light counts less and less
	float top = max(sum.r, max(sum.g, sum.b)), limit = u_capture_light_core.w;
	if (limit > 0.0 && top > limit)
		sum *= limit * (1.0 + log(top / limit)) / top;
	return sum;
}""",
        ),
    ),
    "mpv_wmo.fragment.shader": (
        Edit(
            """	lit += emissive;
""",
            """	if (u_apply_lighting != 0 && u_capture_light_count > 0) {
		vec3 core;
		vec3 near_light = capture_local_light(v_position, normalize(v_normal), core);
		lit += mat_diffuse * near_light;
		lit += core + near_light * capture_fog_amount(v_position) * u_capture_wisps.z;
	}
	lit += emissive;
""",
        ),
    ),
    "mpv_m2.fragment.shader": (
        Edit(
            """	vec3 lit_color = calc_lighting(mat_diffuse) + specular;
""",
            """	vec3 lit_color = calc_lighting(mat_diffuse) + specular;
	if (u_apply_lighting != 0 && u_capture_light_count > 0) {
		vec3 core;
		lit_color += mat_diffuse * capture_local_light(v_position, normalize(v_normal), core);
		lit_color += core;
	}
""",
        ),
    ),
    # material 13 (texture-set liquids such as venom) drawn from its own texture, and a clip outside which none is drawn
    "mpv_liquid.fragment.shader": (
        Edit(
            """	float alpha = mix(shallow_alpha, deep_alpha, v_depth);
	frag_color = vec4(diffuse, alpha);""",
            """	float alpha = mix(shallow_alpha, deep_alpha, v_depth);
	if (u_material_id == 13) {
		if (u_capture_liq_a.x > 0.0) {
			// job-tuned: two texture layers at different scales and angles, a colour tint, and a glow where shallow
			vec2 uv1 = v_texcoord * u_capture_liq_a.x;
			vec2 uv2 = rotate_z(v_texcoord * u_capture_liq_a.y, 0.9) + vec2(0.37, 0.61);
			vec3 t1 = texture(u_texture, uv1).rgb;
			vec3 t2 = texture(u_texture, uv2).rgb;
			vec3 tex13 = mix(t1, t2, 0.5) * (0.75 + 0.5 * t2.g);
			diffuse = tex13 * u_capture_liq_a.z * u_capture_liq_tint.rgb;
			float shore = 1.0 - smoothstep(0.0, max(u_capture_liq_shore.a, 0.001), v_depth);
			diffuse = mix(diffuse, u_capture_liq_shore.rgb, shore * u_capture_liq_tint.a);
			if (u_capture_liq_debug > 0.5) {
				frag_color = vec4(1.0, 0.0, 1.0, 1.0);
				return;
			}
			alpha = u_capture_liq_a.w;
		} else {
			vec3 tex13 = texture(u_texture, v_texcoord * CAPTURE_UV_SCALE).rgb;
			diffuse = tex13 * CAPTURE_LIQUID_GAIN;
			alpha = CAPTURE_LIQUID_ALPHA;
		}
	}
	frag_color = vec4(diffuse, alpha);""",
        ),
        Edit(
            "const float PI = 3.14159265359;",
            """const float PI = 3.14159265359;
const float CAPTURE_UV_SCALE = 0.5;
const float CAPTURE_LIQUID_GAIN = 1.0;
const float CAPTURE_LIQUID_ALPHA = 0.92;
uniform vec4 u_capture_liq_a;
uniform vec4 u_capture_liq_tint;
uniform vec4 u_capture_liq_shore;
uniform float u_capture_liq_debug;""",
        ),
        Edit(
            "void main() {",
            """uniform vec4 u_capture_liq_clip;     // centre, radius; or centre, half width, half depth of a turned box
uniform float u_capture_liq_turn;
void main() {
	vec2 from = v_position.xz - u_capture_liq_clip.xy;
	if (u_capture_liq_clip.w > 0.0) {
		float s = sin(u_capture_liq_turn), c = cos(u_capture_liq_turn);
		vec2 side = abs(vec2(from.x * c + from.y * s, from.y * c - from.x * s));
		if (side.x > u_capture_liq_clip.z || side.y > u_capture_liq_clip.w)
			discard;
	} else if (u_capture_liq_clip.z > 0.0 && length(from) > u_capture_liq_clip.z)
		discard;""",
        ),
    ),
    "m2.fragment.shader": (
        Edit(
            "uniform int u_apply_lighting;",
            """uniform int u_apply_lighting;
uniform vec4 u_capture_rim;    // portraits: rim colour, strength in w
uniform float u_capture_spec;  // portraits: how much of the model's own shine to add""",
        ),
        Edit(
            "	return ambient + diffuse;",
            """	float rim = pow(1.0 - clamp(abs(normalize(n).z), 0.0, 1.0), 3.0) * clamp(0.5 + 0.5 * n.y, 0.0, 1.0);
	return ambient + diffuse + u_capture_rim.rgb * u_capture_rim.w * rim * (0.25 + color);""",
        ),
        Edit("	// lit_color += specular;", "	lit_color += specular * u_capture_spec;"),
    ),
    **{name: _terrain(albedo) for name, albedo in TERRAIN_ALBEDO.items()},
    **{name: _terrain("terrain_color") + MORE_TEXTURES for name in FULL_TERRAIN},
}


# ---------------------------------------------------------------------------
# Patching a copy
# ---------------------------------------------------------------------------


def _original(path: Path) -> str:
    """The file as wow.export ships it, kept beside it as ``<file>.orig`` from the first patch on."""
    keep = path.with_name(path.name + ".orig")
    if not keep.exists():
        keep.write_bytes(path.read_bytes())
    return keep.read_text(encoding="utf-8")


def _manifest(text: str, profile: Path) -> str:
    """``package.json`` with the discrete GPU asked for and a profile of the copy's own."""
    manifest = json.loads(text)
    manifest["chromium-args"] += f" --force_high_performance_gpu --user-data-dir={profile}"
    return json.dumps(manifest, indent="\t")


def version(viewer: Path) -> str:
    """The version of the wow.export in ``viewer``."""
    return str(json.loads((viewer / "package.json").read_text(encoding="utf-8"))["version"])


def seed_profile(viewer: Path, user_config: Path) -> None:
    """
    Give the copy its own settings once, from the installed app's: they name the game install to open. Uploading the
    game's cache files to third parties is turned off in the copy.
    """
    seed = viewer / "profile" / "Default" / "config.json"
    if seed.exists():
        return
    config = json.loads(user_config.read_text(encoding="utf-8"))
    config["allowCacheCollection"] = False
    seed.parent.mkdir(parents=True, exist_ok=True)
    seed.write_text(json.dumps(config, indent="\t"), encoding="utf-8")


def patch(viewer: Path) -> None:
    """
    Patch the wow.export copy in ``viewer``. Every file is checked before any is written.

    Raises:
        PatchError: The copy's code is not what the edits expect (another version, usually).
    """
    app = viewer / "src" / "app.js"
    manifest = viewer / "package.json"
    patched = {app: apply_edits(app.name, _original(app), APP_EDITS)}
    for name, edits in SHADER_EDITS.items():
        path = viewer / "src" / "shaders" / name
        patched[path] = apply_edits(name, _original(path), edits)
    patched[manifest] = _manifest(_original(manifest), viewer / "profile")
    for path, text in patched.items():
        path.write_text(text, encoding="utf-8", newline="\n")


__all__ = ["VERSION", "Edit", "PatchError", "apply_edits", "patch", "seed_profile", "version"]
