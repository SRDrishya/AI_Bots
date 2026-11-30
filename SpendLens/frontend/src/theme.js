import { useEffect, useState } from 'react'

// SVG attributes can't read CSS variables reliably, so chart colours are picked in JS per theme.
// Five muted hues, checked for colour-blind separation including the pie's wrap-around neighbours.
// `orders` picks which hues to use for 1-5 slices so that look-alike hues (blue/plum) never touch.
const ORDERS = {
  1: [0], 2: [0, 1], 3: [0, 1, 3], 4: [0, 1, 2, 3], 5: [0, 1, 2, 3, 4],
}
const LIGHT = {
  hues: ['#2f63a0', '#cb6a3f', '#8b5cb0', '#2f9a7c', '#d19a2a'],   // blue, terracotta, plum, teal, ochre
  othersSlice: '#bdb9b0',
  surface: '#ffffff',
  accent: '#1f5f5b',
  meter: '#1f5f5b',
  muted: '#bdb9b0',
}
const DARK = {
  hues: ['#4b82c4', '#c86e45', '#a07cc8', '#2f9e80', '#b38422'],
  othersSlice: '#55585a',
  surface: '#1a1c1b',
  accent: '#6fb8ae',
  meter: '#6fb8ae',
  muted: '#55585a',
}

export const MAX_COLOURED_SLICES = 5

export function sliceColours(theme, count) {
  const order = ORDERS[Math.min(count, MAX_COLOURED_SLICES)] || []
  return order.map((index) => theme.hues[index])
}

export function useChartColors() {
  const query = '(prefers-color-scheme: dark)'
  const [dark, setDark] = useState(() => window.matchMedia(query).matches)
  useEffect(() => {
    const media = window.matchMedia(query)
    const update = () => setDark(media.matches)
    media.addEventListener('change', update)
    return () => media.removeEventListener('change', update)
  }, [])
  return dark ? DARK : LIGHT
}
