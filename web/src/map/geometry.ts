import { feature, mesh } from 'topojson-client'
import type { Topology, GeometryObject } from 'topojson-specification'
function trace(path: number[], ring: number[][], closed = false) {
  let last = ring[0][0],
    lo = last,
    hi = last
  const points = ring.map(([lng, lat]) => {
    const x = lng + 360 * Math.round((last - lng) / 360)
    last = x
    lo = Math.min(lo, x)
    hi = Math.max(hi, x)
    return [x, lat]
  })
  if (closed && Math.abs(last - points[0][0]) > 180) points.push([last, -90], [points[0][0], -90])
  for (let shift = Math.ceil((-180 - hi) / 360); shift <= Math.floor((180 - lo) / 360); shift++) {
    path.push(points.length)
    for (const point of points) path.push(point[0] + shift * 360, point[1])
  }
}

// Flatten the topology in the worker; transfer coordinates, not nested JS objects.
export function unpackGeometry(atlas: Topology) {
  const shape: number[] = [],
    borders: number[] = []
  const geo = feature(atlas, atlas.objects.land)
  for (const f of geo.type === 'FeatureCollection' ? geo.features : [geo]) {
    const g = f.geometry
    const polys = g.type === 'MultiPolygon' ? g.coordinates : g.type === 'Polygon' ? [g.coordinates] : []
    for (const polygon of polys) for (const ring of polygon) trace(shape, ring, true)
  }
  for (const line of mesh(atlas, atlas.objects.countries as GeometryObject<{}>, (a, b) => a !== b)
    .coordinates)
    trace(borders, line)
  return { shape: Float64Array.from(shape), borders: Float64Array.from(borders) }
}
