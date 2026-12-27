// Boxes that open and close with a visible, smooth movement. The page is arranged once. After that everything
// below the box only slides, which the graphics chip does alone, and only the empty background of the card grows.
const TIMING = { duration: 320, easing: 'cubic-bezier(0.3, 0, 0.15, 1)', fill: 'both' }
const running = new WeakMap()

// Everything that comes after the box, on every level of the page.
function* below(box) {
  for (let el = box; el && el !== document.body; el = el.parentElement) {
    for (let next = el.nextElementSibling; next; next = next.nextElementSibling) yield next
  }
}
// in whole pixels of the screen, so that nothing twitches when the movement ends
const snap = (value) => Math.round(value * devicePixelRatio) / devicePixelRatio
const top = (el) => snap(el.getBoundingClientRect().top)

function move(box) {
  running.get(box)?.()
  const opening = !box.open
  const card = box.closest('.grows, .room') // the card that gets taller
  const others = [...below(box)]

  const scrolled = window.scrollY
  box.open = false
  const closed = others.map(top)
  const closedHeight = card?.offsetHeight
  const atEnd = window.scrollY !== scrolled // the page becomes too short for this place, so everything moves at once
  if (atEnd && !opening) return
  box.open = true
  const shifts = others.map((el, i) => top(el) - closed[i])
  const grown = card ? card.offsetHeight - closedHeight : 0

  const play = (el, small, large, more) => el.animate(opening ? [small, large] : [large, small], { ...TIMING, ...more })
  const screen = window.innerHeight
  const animations = [...box.children].filter((el) => el.tagName !== 'SUMMARY').map((el) =>
    play(el, { clipPath: 'inset(0 0 100% 0)', opacity: 0 }, { clipPath: 'inset(0 0 0% 0)', opacity: 1 }))
  others.forEach((el, i) => {
    if (shifts[i] && closed[i] < screen) animations.push(play(el, { transform: `translateY(${-shifts[i]}px)` }, { transform: 'none' }))
  })
  if (grown) animations.push(play(card, { bottom: `${grown}px` }, { bottom: '0px' }, { pseudoElement: '::before' }))
  box.classList.toggle('closing', !opening)

  const end = () => {
    if (running.get(box) !== end) return
    running.delete(box)
    box.open = opening
    box.classList.remove('closing')
    for (const animation of animations) animation.cancel()
  }
  running.set(box, end)
  Promise.all(animations.map((animation) => animation.finished)).then(end, () => {})
}

export default function smoothDetails() {
  document.addEventListener('click', (event) => {
    const summary = event.target.closest?.('summary')
    if (!summary || event.defaultPrevented || matchMedia('(prefers-reduced-motion: reduce)').matches) return
    event.preventDefault()
    move(summary.parentElement)
  })
}
