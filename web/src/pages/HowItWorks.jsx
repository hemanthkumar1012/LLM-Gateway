export const repo = 'https://github.com/hemanthkumar1012/LLM-Gateway'
const file = (path) => `${repo}/blob/main/${path}`

const journey = [
  ['Check the key', 'Each team has its own key, limits and budget.', 'gateway/main.py'],
  ['Hide personal data', 'Emails, phone numbers, Aadhaar, PAN and card numbers become markers such as [EMAIL_1].', 'gateway/privacy.py'],
  ['Look in the cache', 'If the same question is already on its way, this request waits for that answer.', 'gateway/cache.py'],
  ['Hold the money', 'The highest possible cost is set aside in Redis, so a burst cannot overspend.', 'gateway/lua/open.lua'],
  ['Choose the order', 'The learning router puts the cheapest provider that is good enough first.', 'gateway/learner.py'],
  ['Run the race', 'Ask the first provider. If it fails or is late, ask the next one. The first answer wins.', 'gateway/router.py'],
  ['Settle the bill', 'The real cost replaces the amount set aside, and personal data goes back into the answer.', 'gateway/main.py'],
]

const decisions = [
  ['Can hedging hide a dead provider?',
    'Yes. A slow call is cancelled before it can time out, so the circuit breaker would never see a failure. Here an overtaken call counts as a failure, and the breaker still opens.'],
  ['Why hold the budget before the call?',
    'If 200 requests check the balance at the same moment, all of them see enough money. Holding the cost first, in one atomic Redis step, lets only as many through as the budget allows.'],
  ['Why does a stream not switch provider halfway?',
    'The user has already read the first words. Another model would write a different answer, so the gateway reports the break instead of joining two answers together.'],
  ['What happens to the money when a gateway crashes?',
    'Its hold expires and is charged in full, because the provider may already have written the answer. The first version gave it back. A model checker showed how that could cross the budget.'],
  ['What if Redis goes down?',
    'Requests are refused, because spending can no longer be checked. One setting changes this for teams that prefer to stay available.'],
  ['How do you stop the agent from inventing things?',
    'The model only reads and writes. An order number counts only if the customer wrote it, the refund comes from a rule in code, every amount and policy in the reply is checked against the facts, and a person approves the money.'],
  ['What happens when the provider changes in the middle of a tool call?',
    'The conversation continues. The gateway translates tool calls between the OpenAI, Gemini and Anthropic formats, and remembers the hidden signature that Gemini needs for the next step.'],
  ['When is a new model taken off?',
    'When the range of failure rates that is still believable for it lies completely above the range of the old one. These ranges stay valid however often you look, which an ordinary significance test does not.'],
  ['How do you keep customers apart?',
    'Every query in the console carries the workspace id, and tests try to read, change and delete another workspace’s data. Limits, circuit breakers and the cache are separate too, so one customer’s failing provider never closes a line for another.'],
  ['Where do provider keys live?',
    'Encrypted with AES-GCM, bound to their workspace, and never sent back to the browser. A stolen database is useless without the master key, which is kept outside it.'],
  ['What stops the AI engineer from making things worse?',
    'The facts come from ordinary code: the log and a live test of every line. A model may only choose between causes that these facts support, and between changes from a fixed list. A person approves, real requests check the result, and a change that does not help is taken back.'],
  ['Can one model judge the answers of another?',
    'Only with care. Judges like the answer they read first, so each pair is judged twice with the order swapped. If the two verdicts disagree, the pair counts as equal.'],
  ['How did it get four times faster?',
    'By measuring first. A profile showed 41% of the time in the HTTP client and 26% in six separate trips to Redis. A lighter client, atomic scripts, and sending the scripts of many requests together brought a request from 3.9 ms of CPU time to 1 ms.'],
  ['Why is LangChain not inside the gateway?',
    'The gateway needs exact control over timeouts, cancelling and streaming, so it calls providers directly. LangGraph runs the agent, where steps, state and loops are the real problem.'],
]

export default function HowItWorks() {
  return (
    <section className="how">
      <h1>The journey of one request</h1>
      <ol className="journey">
        {journey.map(([title, text, path]) => (
          <li key={title}>
            <h3>{title}</h3>
            <p>{text}</p>
            <a href={file(path)}>{path}</a>
          </li>
        ))}
      </ol>

      <div className="decisions">
        <h2>Why it is built this way</h2>
        <div>
          {decisions.map(([question, answer]) => (
            <details key={question}>
              <summary>{question}</summary>
              <p>{answer}</p>
            </details>
          ))}
        </div>
      </div>

      <div className="use">
        <div>
          <h2>Use it from your own code</h2>
          <p>It speaks the OpenAI format. Change the address and keep the rest of your code.</p>
          <a className="button primary" href={repo}>View the code on GitHub</a>
        </div>
        <pre><code>{`from openai import OpenAI

client = OpenAI(
    base_url="http://localhost:8000/v1",
    api_key="demo-search",
)
client.chat.completions.create(
    model="demo",
    messages=[{"role": "user", "content": "Hello"}],
)`}</code></pre>
      </div>
    </section>
  )
}
