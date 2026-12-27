const SIDE = 400

// Cuts the middle out of a picture and makes it small, so that it is quick to send on a slow connection.
// Drawing it again also drops the place and the time that phones save inside photos.
export async function squarePhoto(file) {
  let picture
  try {
    picture = await createImageBitmap(file)
  } catch {
    throw new Error('This file cannot be opened as a photo. Try a JPEG or PNG file.')
  }
  const size = Math.min(picture.width, picture.height)
  const canvas = document.createElement('canvas')
  canvas.width = canvas.height = SIDE
  const pen = canvas.getContext('2d')
  pen.fillStyle = '#fff' // JPEG has no transparent parts
  pen.fillRect(0, 0, SIDE, SIDE)
  pen.imageSmoothingQuality = 'high'
  pen.drawImage(picture, (picture.width - size) / 2, (picture.height - size) / 2, size, size, 0, 0, SIDE, SIDE)
  picture.close()
  return canvas.toDataURL('image/jpeg', 0.86).split(',')[1]
}
