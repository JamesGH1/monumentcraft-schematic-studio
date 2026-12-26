/** The one shader pair every block is drawn with. See `mesher.ts` for the vertex format. */

import { BIAS } from './mesher.ts'
import { UNITS, UV_UNITS } from './palette.ts'

export const BLOCK_VERTEX = /* glsl */ `
precision highp float;
precision highp int;

uniform mat4 modelMatrix;
uniform mat4 viewMatrix;
uniform mat4 projectionMatrix;
/** Quads grow outwards by this much (x, plus y per block of distance), so no gaps show between big and small ones. */
uniform vec2 grow;

in uvec4 data;
#ifdef CAPS
in ivec2 region;
#endif

centroid out vec2 tile;
flat out uint layer;
out vec4 colour;
out vec3 world;
/** Height for the cut, never measured outside the face. */
centroid out float altitude;

void main() {
  vec3 local = vec3(data.x & 0xffffu, data.x >> 16, data.y & 0xffffu) / ${UNITS}.0 - ${BIAS / UNITS}.0;
  #ifdef CAPS
  local.xz += vec2(region);
  #endif
  uint face = data.y >> 29;
  layer = (data.y >> 16) & 0x1fffu;
  tile = vec2(data.z & 0x7fffu, (data.z >> 16) & 0x7fffu) / ${16 * UV_UNITS}.0;
  colour = vec4(data.w & 0xffu, (data.w >> 8) & 0xffu, (data.w >> 16) & 0xffu, data.w >> 24) / 255.0;

  vec4 place = modelMatrix * vec4(local, 1.0);
  altitude = place.y;
  vec4 view = viewMatrix * place;
  if (face < 6u) {
    vec2 outwards = vec2((data.z >> 15) & 1u, data.z >> 31) * 2.0 - 1.0;
    vec3 way = face < 2u ? vec3(outwards.x, 0.0, outwards.y)
             : face < 4u ? vec3(outwards, 0.0)
             : vec3(0.0, outwards.y, outwards.x);
    // A side that ends at the cut from below stays whole, one that starts there from above is gone altogether.
    altitude -= face < 2u ? 0.0 : outwards.y * 0.002;
    place.xyz += mat3(modelMatrix) * way * (grow.x - grow.y * view.z);
    view = viewMatrix * place;
  }
  world = place.xyz;
  gl_Position = projectionMatrix * view;
}
`

export const BLOCK_FRAGMENT = /* glsl */ `
precision highp float;
precision highp int;
precision highp sampler2DArray;

uniform sampler2DArray textures;
/** What the block's own colour is mixed towards, and how much (a). */
uniform vec4 wash;
/** x: take that colour away first and keep its brightness. y: stripes, for what must stand out from the rest. */
uniform vec2 manner;
uniform float opacity;
#ifdef CUT
/** World heights: only what lies between them is drawn. */
uniform vec2 cut;
#endif

centroid in vec2 tile;
flat in uint layer;
in vec4 colour;
in vec3 world;
centroid in float altitude;

out vec4 result;

/** Crisp pixels with smooth edges up close, mipmaps far away. */
vec4 sampleTile(vec2 dx, vec2 dy) {
  vec2 texel = tile * 16.0;
  vec2 width = clamp((abs(dx) + abs(dy)) * 16.0, 1e-5, 1.0);
  vec2 seam = floor(texel + 0.5);
  vec2 from = texel - seam;
  vec2 smoothed = clamp(from / width, -0.5, 0.5);
  // At the edge of a tile the neighbouring texel is on its far side: never mix those.
  vec2 atEdge = step(abs(mod(seam, 16.0)), vec2(0.5)) * step(width, vec2(0.999));
  vec2 offset = mix(smoothed, sign(from) * 0.5, atEdge);
  return textureGrad(textures, vec3((seam + offset) / 16.0, float(layer)), dx, dy);
}

void main() {
  #ifdef CUT
  // Judge a face by the side it belongs to, so that one lying exactly on the cut goes with its own block.
  vec3 normal = cross(dFdx(world), dFdy(world));
  float height = altitude - 0.01 * normal.y / max(length(normal), 1e-20);
  if (height < cut.x || height > cut.y) discard;
  #endif

  vec2 dx = dFdx(tile);
  vec2 dy = dFdy(tile);
  vec4 texel = sampleTile(dx, dy);
  #ifdef CUTOUT
  // Averaging thins leaves and flowers out with distance; give the lost coverage back.
  float level = max(0.0, 0.5 * log2(256.0 * max(dot(dx, dx), dot(dy, dy))));
  if (texel.a * (1.0 + 0.25 * level) < 0.5) discard;
  #endif

  vec3 own = texel.rgb * colour.rgb;
  own = mix(own, vec3(dot(own, vec3(0.3, 0.59, 0.11))), manner.x);
  vec3 shown = mix(own, wash.rgb, wash.a) * colour.a;
  if (manner.y > 0.0) {
    float across = world.x + world.y + world.z;
    float wave = abs(fract(across) - 0.5) * 4.0 - 1.0;
    float edge = 4.0 * max(fwidth(across), 1e-4);
    // Too fine to see as stripes, they become an even shade.
    shown *= mix(1.0, 0.45, mix(smoothstep(-edge, edge, wave), 0.5, smoothstep(0.5, 1.5, edge)));
  }
  #ifdef TRANSLUCENT
  result = vec4(shown, texel.a * opacity);
  #else
  result = vec4(shown, opacity);
  #endif
}
`

export const GRID_VERTEX = /* glsl */ `
precision highp float;
uniform mat4 modelMatrix;
uniform mat4 viewMatrix;
uniform mat4 projectionMatrix;
in vec3 position;
out vec3 world;
void main() {
  vec4 place = modelMatrix * vec4(position, 1.0);
  world = place.xyz;
  gl_Position = projectionMatrix * viewMatrix * place;
}
`

export const GRID_FRAGMENT = /* glsl */ `
precision highp float;
uniform vec3 centre;
uniform float radius;
uniform vec3 ink;
in vec3 world;
out vec4 result;

float lines(vec2 at, float spacing) {
  vec2 cell = at / spacing;
  vec2 width = fwidth(cell);
  vec2 line = 1.0 - min(abs(fract(cell - 0.5) - 0.5) / width, 1.0);
  // Fades out as the lines come closer together than a few pixels.
  vec2 strength = 1.0 - smoothstep(0.08, 0.35, width);
  return max(line.x * strength.x, line.y * strength.y);
}

void main() {
  float shade = max(lines(world.xz, 1.0) * 0.25, max(lines(world.xz, 16.0) * 0.6, lines(world.xz, 128.0)));
  float fade = 1.0 - smoothstep(0.35, 1.0, distance(world.xz, centre.xz) / radius);
  result = vec4(ink, shade * fade * 0.35);
}
`
