/** Pictures of all placeable blocks, drawn once with the same meshes and light as the build itself. */

import { Box3, Mesh, OrthographicCamera, Scene, Vector3, WebGLRenderTarget } from 'three'
import type { Doc } from '../doc.ts'
import type { Editor } from '../editor.ts'
import { BIAS, type Mesh as Shape, meshRegion } from '../mesher.ts'
import { UNITS } from '../palette.ts'
import { disposeGeometry, toGeometry } from '../regions.ts'
import { formatState, parseState } from '../states.ts'
import { sectionsOf } from '../tools/edits.ts'
import { type Placed, placeBlock, type Surroundings } from '../tools/placement.ts'
import { BACKGROUND } from '../viewport.ts'
import { gather, packKey, PADDED } from '../world.ts'

/** Pixels per icon in the sheet; shown at half that. */
const SIZE = 64
const COLUMNS = 32
/** Blocks' width of paper for each. */
const SPACING = 1.68
/** How much of that a picture takes up, and the most a small thing is enlarged for it. */
const FILLED = 1.58
const LARGEST = 1.8
/** Time to spend on it per frame, so that the page stays smooth meanwhile. */
const WORK_MS = 5

const FROM = new Vector3(1, 0.82, 1).normalize()
const RIGHT = new Vector3(0, 1, 0).cross(FROM).normalize()
const UP = FROM.clone().cross(RIGHT)

const cells = new Uint16Array(PADDED ** 3)

export class BlockIcons {
  readonly #places = new Map<string, number>()
  #rows = 0

  /** An element with the block's picture, or an empty frame while there is none. */
  element(id: string): HTMLElement {
    const element = document.createElement('span')
    element.className = 'block-icon'
    const place = this.#places.get(id)
    if (place !== undefined) {
      const [column, row] = [place % COLUMNS, Math.floor(place / COLUMNS)]
      element.style.backgroundPosition = `${(-column * SIZE) / 2}px ${(-row * SIZE) / 2}px`
      element.style.backgroundSize = `${(COLUMNS * SIZE) / 2}px ${(this.#rows * SIZE) / 2}px`
      element.classList.add('drawn')
    }
    return element
  }

  async draw(editor: Editor): Promise<void> {
    const blocks = editor.placeable.value
    const { doc } = editor
    const { viewport } = editor.view
    const { renderer } = viewport
    const pieces = blocks.map(({ state }) => asPlaced(state))
    await doc.prepare(pieces.flatMap((piece) => piece.map(({ state }) => state)))

    this.#rows = Math.ceil(blocks.length / COLUMNS)
    const look = viewport.makeLook()
    const sheet = new Scene()
    let start = performance.now()
    for (const [i, piece] of pieces.entries()) {
      if (performance.now() - start > WORK_MS) {
        await new Promise(requestAnimationFrame)
        start = performance.now()
      }
      const shape = shapeOf(piece, doc)
      const mesh = new Mesh(toGeometry(shape), look.whole)
      mesh.frustumCulled = false
      setOut(mesh, extentOf(shape), i % COLUMNS, Math.floor(i / COLUMNS))
      sheet.add(mesh)
    }

    const [width, height] = [COLUMNS * SIZE, this.#rows * SIZE]
    const target = new WebGLRenderTarget(width, height, { samples: 4 })
    renderer.setRenderTarget(target)
    renderer.setClearColor(0, 0)
    renderer.render(sheet, sheetCamera(this.#rows))
    renderer.setRenderTarget(null)
    renderer.setClearColor(BACKGROUND, 1)
    for (const mesh of sheet.children) disposeGeometry((mesh as Mesh).geometry)
    const pixels = new Uint8Array(width * height * 4)
    await renderer.readRenderTargetPixelsAsync(target, 0, 0, width, height, pixels)
    target.dispose()

    const address = URL.createObjectURL(await toPicture(pixels, width, height))
    const image = new Image()
    image.src = address
    await image.decode()
    document.documentElement.style.setProperty('--blocks', `url("${address}")`)
    blocks.forEach(({ id }, i) => this.#places.set(id, i))
  }
}

function shapeOf(piece: Placed[], doc: Doc): Shape {
  const sections = sectionsOf(piece.map(({ cell, state }) => ({ cell, id: doc.idOf(state) })))
  gather(sections, packKey(0, 0, 0), cells)
  return meshRegion(cells, doc.palette)
}

const NOWHERE: Surroundings = { at: () => 'minecraft:air', firm: () => true, isFullBlock: () => false }

/** The block with its other half, and with arms if it is a fence, wall or pane. Its lowest cell at 1 1 1. */
function asPlaced(state: string): Placed[] {
  const { id, props } = parseState(state)
  if ('east' in props && 'west' in props && /_(fence|pane|bars|wall)$/.test(id)) {
    props['east'] = props['west'] = props['east'] === 'none' ? 'low' : 'true'
  }
  const paired = props['half'] === 'lower' || props['part'] === 'foot'
  if (!paired) return [{ cell: [1, 1, 1], state: formatState(id, props) }]
  const outcome = placeBlock(state, { cell: [1, 0, 1], face: 1, point: [1.5, 1, 1.5], yaw: Math.PI, pitch: 0 }, NOWHERE)
  return 'placed' in outcome ? outcome.placed : []
}

/** The room a shape takes up. */
function extentOf({ data }: Shape): Box3 {
  const box = new Box3()
  const point = new Vector3()
  const at = (n: number) => (n - BIAS) / UNITS
  for (let i = 0; i < data.length; i += 4) {
    box.expandByPoint(point.set(at(data[i] & 0xffff), at(data[i] >>> 16), at(data[i + 1] & 0xffff)))
  }
  return box
}

/**
 * One look at all of them: seen from the camera's side they stand in rows, like on a sheet of paper. A button
 * is drawn larger than a door, or one couldn't see what it is.
 */
function setOut(mesh: Mesh, extent: Box3, column: number, row: number): void {
  if (extent.isEmpty()) return
  const size = extent.getSize(new Vector3())
  const seen = (axis: Vector3) => Math.abs(axis.x) * size.x + Math.abs(axis.y) * size.y + Math.abs(axis.z) * size.z
  mesh.scale.setScalar(Math.min(FILLED / Math.max(seen(RIGHT), seen(UP)), LARGEST))
  extent
    .getCenter(mesh.position)
    .multiplyScalar(-mesh.scale.x)
    .addScaledVector(RIGHT, (column + 0.5) * SPACING)
    .addScaledVector(UP, (-row - 0.5) * SPACING)
}

function sheetCamera(rows: number): OrthographicCamera {
  const camera = new OrthographicCamera(0, COLUMNS * SPACING, 0, -rows * SPACING, 0.1, 50)
  camera.position.copy(FROM).multiplyScalar(20)
  camera.lookAt(0, 0, 0)
  return camera
}

/** WebGL gives rows from the bottom up; pictures want them from the top down. */
async function toPicture(pixels: Uint8Array, width: number, height: number): Promise<Blob> {
  const image = new ImageData(width, height)
  const row = width * 4
  for (let y = 0; y < height; y++) image.data.set(pixels.subarray(y * row, (y + 1) * row), (height - 1 - y) * row)
  const sheet = new OffscreenCanvas(width, height)
  sheet.getContext('2d')!.putImageData(image, 0, 0)
  return sheet.convertToBlob()
}
