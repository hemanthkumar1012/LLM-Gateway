import { useState } from 'react'

const address = 'https://llm-gateway-demo-vu6u.onrender.com/v1'
const code = {
  Python: `from openai import OpenAI

client = OpenAI(
    base_url="${address}",
    api_key="demo-search",
)
reply = client.chat.completions.create(
    model="demo",
    messages=[{"role": "user", "content": "Hello"}],
)`,
  JavaScript: `import OpenAI from 'openai'

const client = new OpenAI({
  baseURL: '${address}',
  apiKey: 'demo-search',
})
const reply = await client.chat.completions.create({
  model: 'demo',
  messages: [{ role: 'user', content: 'Hello' }],
})`,
  curl: `curl ${address}/chat/completions \\
  -H "authorization: Bearer demo-search" \\
  -H "content-type: application/json" \\
  -d '{"model": "demo",
       "messages": [{"role": "user", "content": "Hello"}]}'`,
}

export default function Snippet() {
  const [language, setLanguage] = useState('Python')
  const [copied, setCopied] = useState(false)
  return (
    <div className="snippet">
      <div className="room-head">
        <div className="choices" role="group" aria-label="Language">
          {Object.keys(code).map((name) => <button key={name} aria-pressed={language === name} onClick={() => { setLanguage(name); setCopied(false) }}>{name}</button>)}
        </div>
        <button className="link" onClick={() => navigator.clipboard.writeText(code[language]).then(() => setCopied(true))}>{copied ? 'Copied' : 'Copy'}</button>
      </div>
      <pre><code>{code[language]}</code></pre>
      <p className="quiet small">This public demo key works right now, with simulated models.</p>
    </div>
  )
}
