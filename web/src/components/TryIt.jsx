import { useState } from 'react'
import { FiCheck, FiChevronDown, FiCopy } from 'react-icons/fi'
import { ask, demoKeys } from '../api'
import { useGateway } from '../gateway'
import { money } from '../providers'
import Path from './Path'

const address = 'https://llm-gateway-demo-vu6u.onrender.com/v1'
const models = { demo: ['Simulated models', demoKeys.search], smart: ['Real Gemini', demoKeys.visitor] }

// The same request in three languages, with the question and the model that are chosen above.
const code = {
  Python: (model, key, text) => `from openai import OpenAI

client = OpenAI(
    base_url="${address}",
    api_key="${key}",
)
reply = client.chat.completions.create(
    model="${model}",
    messages=[{"role": "user", "content": ${JSON.stringify(text)}}],
)
print(reply.choices[0].message.content)`,
  JavaScript: (model, key, text) => `import OpenAI from 'openai'

const client = new OpenAI({
  baseURL: '${address}',
  apiKey: '${key}',
})
const reply = await client.chat.completions.create({
  model: '${model}',
  messages: [{ role: 'user', content: ${JSON.stringify(text)} }],
})
console.log(reply.choices[0].message.content)`,
  curl: (model, key, text) => `curl ${address}/chat/completions \\
  -H "authorization: Bearer ${key}" \\
  -H "content-type: application/json" \\
  -d '${JSON.stringify({ model, messages: [{ role: 'user', content: text }] }, null, 2).replaceAll("'", "'\\''")}'`,
}

// Sends a real request to the running gateway. The code for it is one click away.
export default function TryIt() {
  const { hasGemini } = useGateway()
  const [text, setText] = useState('What does an LLM gateway do?')
  const [model, setModel] = useState('demo')
  const [reply, setReply] = useState(null)
  const [busy, setBusy] = useState(false)
  const [open, setOpen] = useState(false)
  const [language, setLanguage] = useState('Python')
  const [copied, setCopied] = useState(false)
  const key = models[model][1]
  const shown = code[language](model, key, text)

  async function run(event) {
    event.preventDefault()
    setBusy(true)
    try {
      setReply(await ask({ key, route: model, prompt: text, maxTokens: 300 }))
    } catch (error) {
      setReply({ error: error.message, attempts: error.attempts ?? [] })
    }
    setBusy(false)
  }

  function copy() {
    navigator.clipboard.writeText(shown).then(() => {
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    }).catch(() => {})
  }

  return (
    <div className="try-it">
      <form onSubmit={run}>
        <div className="try-row">
          <label htmlFor="try-text">Ask something</label>
          <select aria-label="Model" value={model} onChange={(e) => setModel(e.target.value)}>
            {Object.entries(models).map(([id, [title]]) => <option key={id} value={id} disabled={id === 'smart' && !hasGemini}>{title}</option>)}
          </select>
        </div>
        <div className="try-row ask-row">
          <input id="try-text" type="text" required maxLength={300} value={text} onChange={(e) => setText(e.target.value)} />
          <button className="primary" disabled={busy}>{busy ? 'Running' : 'Run'}</button>
        </div>
      </form>

      <div className="try-reply" aria-live="polite">
        {busy
          ? <p className="quiet">Waiting for the answer…</p>
          : !reply
            ? <p className="quiet">Press Run. The answer comes from the running gateway.</p>
            : (
              <>
                <p className={reply.error ? 'problem' : ''}>{reply.error ?? reply.text}</p>
                <div className="try-facts">
                  {reply.attempts.length > 0 && <Path stops={reply.attempts} />}
                  {!reply.error && <span>{reply.ms} ms</span>}
                  {!reply.error && <span>{money(reply.cost)}</span>}
                </div>
              </>
            )}
      </div>

      <button type="button" className="try-more" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? 'Hide the code' : 'Use it in your own app'} <FiChevronDown aria-hidden="true" /></button>
      {open && (
        <div className="try-code">
          <div className="try-row">
            <div className="choices" role="group" aria-label="Language">
              {Object.keys(code).map((name) => <button key={name} type="button" aria-pressed={language === name} onClick={() => { setLanguage(name); setCopied(false) }}>{name}</button>)}
            </div>
            <button type="button" className="small-button" onClick={copy}>{copied ? <FiCheck aria-hidden="true" /> : <FiCopy aria-hidden="true" />} {copied ? 'Copied' : 'Copy'}</button>
          </div>
          <pre><code>{shown}</code></pre>
        </div>
      )}
    </div>
  )
}
