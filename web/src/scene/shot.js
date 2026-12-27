// Where the camera stands. This part needs no three.js, so the page can put its labels in the right place
// over the still picture, before the yard itself has arrived.

export const ANGLE = 34 // how much the camera sees from top to bottom, in degrees
export const NARROW = 0.85 // below this shape the screen is upright
export const WIDE = 1.75 // below this shape the camera steps back, so that all stations fit in

// [position, point it looks at]. Wide screens see the yard from the side, phones along the track.
export const views = {
  wide: [[[-22, 12, 84], [4, 18.6, 0]], [[-40, 7, 24], [2, 4.4, -3]], [[-47, 8, 23], [-24, 6, -8]], [[-68, 7, 33], [-36, 2.6, 2]]],
  tall: [[[-104, 23, 8], [6, 14.5, 0]], [[-52, 17, 14], [6, 3, 0]], [[-52, 11, 23], [-22, 3, -7]], [[-80, 13, 28], [-42, 1, 2]]],
}
export const stepBack = (aspect) => (aspect >= NARROW && aspect < WIDE ? Math.min(1.7, WIDE / aspect) : 1)

const minus = (a, b) => a.map((v, i) => v - b[i])
const dot = (a, b) => a.reduce((sum, v, i) => sum + v * b[i], 0)
const cross = ([a, b, c], [d, e, f]) => [b * f - c * e, c * d - a * f, a * e - b * d]
const unit = (a) => a.map((v) => v / Math.hypot(...a))

// Where a point of the yard is on a screen of w by h pixels, in the first view.
export function firstView(point, w, h) {
  const [from, to] = views[w / h < NARROW ? 'tall' : 'wide'][0]
  const eye = minus(from, to).map((v, i) => v * stepBack(w / h) + to[i])
  const ahead = unit(minus(to, eye))
  const right = unit(cross(ahead, [0, 1, 0]))
  const up = cross(right, ahead)
  const way = minus(point, eye)
  const scale = h / 2 / Math.tan((ANGLE * Math.PI) / 360) / dot(way, ahead)
  return { x: w / 2 + dot(way, right) * scale, y: h / 2 - dot(way, up) * scale }
}

// The three line cards hang above the stations.
export const aboveStations = [38, 9.6, -14]
export const signPlace = ({ x, y }, signsWidth, w) => `${Math.round(Math.min(w - signsWidth - 24, x - signsWidth / 3))}px calc(${Math.round(y)}px - 100%)`
