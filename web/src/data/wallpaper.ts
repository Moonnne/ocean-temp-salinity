import { openDB } from 'idb'
async function storage() {
  return openDB('ots-appearance', 1, {
    upgrade(db) {
      db.createObjectStore('images')
    },
  })
}
export async function readImage(): Promise<Blob | undefined> {
  const db = await storage()
  try {
    const image = await db.get('images', 'panel')
    return image instanceof Blob && ['image/webp', 'image/png'].includes(image.type) ? image : undefined
  } finally {
    db.close()
  }
}
export async function saveImage(image: Blob | null) {
  const db = await storage()
  try {
    if (image) await db.put('images', image, 'panel')
    else await db.delete('images', 'panel')
  } finally {
    db.close()
  }
}
export async function importImage(file: File) {
  if (!['image/png', 'image/jpeg', 'image/webp'].includes(file.type) || file.size > 8 * 1024 ** 2)
    throw Error('请选择 8 MiB 内的 PNG、JPEG 或 WebP')
  const bitmap = await createImageBitmap(file)
  try {
    if (bitmap.width * bitmap.height > 24000000) throw Error('图片超过 2400 万像素')
    const scale = Math.min(1, 1280 / Math.max(bitmap.width, bitmap.height))
    const canvas = document.createElement('canvas')
    canvas.width = Math.max(1, Math.round(bitmap.width * scale))
    canvas.height = Math.max(1, Math.round(bitmap.height * scale))
    canvas.getContext('2d')!.drawImage(bitmap, 0, 0, canvas.width, canvas.height)
    return await new Promise<Blob>((resolve, reject) =>
      canvas.toBlob((b) => (b ? resolve(b) : reject(Error('图片处理失败'))), 'image/webp', 0.84),
    )
  } finally {
    bitmap.close()
  }
}
