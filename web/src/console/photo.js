export const SIDE = 400

export async function openPhoto(file) {
  try {
    return await createImageBitmap(file)
  } catch {
    throw new Error('This file cannot be opened as a photo. Try a JPEG or PNG file.')
  }
}

// view: { x, y, zoom, turns }. x and y move the picture, in parts of the frame. At zoom 1 it just fills the frame.
export function fit(picture, view) {
  const flat = view.turns % 2
  const [w, h] = flat ? [picture.height, picture.width] : [picture.width, picture.height]
  const scale = view.zoom / Math.min(w, h)
  const [roomX, roomY] = [(w * scale - 1) / 2, (h * scale - 1) / 2]
  const hold = (v, room) => Math.min(room, Math.max(-room, v))
  return { ...view, x: hold(view.x, roomX), y: hold(view.y, roomY), scale } // the frame is never empty
}

export function drawPhoto(canvas, picture, view) {
  const side = canvas.width
  const { x, y, scale, turns } = fit(picture, view)
  const pen = canvas.getContext('2d')
  pen.setTransform(1, 0, 0, 1, 0, 0)
  pen.fillStyle = '#fff' // JPEG has no transparent parts
  pen.fillRect(0, 0, side, side)
  pen.imageSmoothingQuality = 'high'
  pen.translate(side * (0.5 + x), side * (0.5 + y))
  pen.rotate((turns * Math.PI) / 2)
  pen.scale(side * scale, side * scale)
  pen.drawImage(picture, -picture.width / 2, -picture.height / 2)
}

// Small, so that it is quick to send on a slow connection. Drawing it again also drops the place and the
// time that phones save inside photos.
export function packPhoto(picture, view) {
  const canvas = document.createElement('canvas')
  canvas.width = canvas.height = SIDE
  drawPhoto(canvas, picture, view)
  return canvas.toDataURL('image/jpeg', 0.86).split(',')[1]
}
