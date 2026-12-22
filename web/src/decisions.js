import text from '../../docs/decisions.md?raw'

// The same file is read on GitHub, so the page and the repository can never disagree.
export default text.split('\n## ').slice(1).map((part) => {
  const [title, ...lines] = part.trim().split('\n')
  const field = (name) => lines.find((l) => l.startsWith(`- ${name}: `))?.slice(name.length + 4)
  return { title, chosen: field('Chosen'), leftOut: field('Left out'), price: field('Price'), proof: field('Proof') }
})
