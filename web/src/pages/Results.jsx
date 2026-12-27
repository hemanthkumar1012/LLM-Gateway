import { Link } from 'react-router'
import outage from '../../../bench/results.json'
import learning from '../../../bench/learning.json'
import overload from '../../../bench/overload.json'
import design from '../../../bench/design.json'
import speed from '../../../bench/speed.json'
import releases from '../../../bench/releases.json'
import storm from '../../../bench/storm.json'
import { asked, answered, right, p50_ms as half, p95_ms as slowest, cost_usd as spent, date } from '../../../bench/real.json'
import routing from '../../../evals/baselines/simulation-v2.json'
import trained from '../../../evals/baselines/trained-v2-seeds.json'
import { repo } from './HowItWorks'

const find = (name) => outage.results.find((r) => r.case === name)
const quick = (name) => {
  const { success_pct: answered, slower_than_1s_pct: slow } = find(name).outage
  return (answered * (100 - slow)) / 100
}
const overhead = find('overhead').added_p50_ms

const strong = learning.results['always strong'].settled
const small = learning.results['always small'].settled
const learned = learning.results.learned.settled
const saving = Math.floor(100 * (1 - learned.usd_per_1000 / strong.usd_per_1000))

const percent = (value) => `${Number(value.toFixed(1))}%`

function Bars({ caption, rows, format = percent, max = 100 }) {
  return (
    <table className="bars">
      <caption>{caption}</caption>
      <tbody>
        {rows.map(([label, value, best]) => (
          <tr key={label} className={best ? 'best' : ''}>
            <th scope="row">{label}</th>
            <td><span className="bar" style={{ width: `${Math.max(0.6, (value / max) * 100)}%` }} /></td>
            <td className="value">{format(value)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

export default function Results() {
  return (
    <div className="results">
      <header>
        <h1>What the load tests showed</h1>
        <p className="lead">
          The first test asked real Gemini models. In all the others the providers and votes are simulated, and everything
          ran on one 2-core machine. The scripts are in the repository, so you can run them yourself.
        </p>
      </header>

      <article>
        <div>
          <h3>Real Gemini, on a bad day for Google</h3>
          <p>
            On {new Date(date).toLocaleDateString(undefined, { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' })} this website’s own gateway
            got {asked} questions with known answers. The first model, Gemini 3.8 Flash, answered none of them: it was too slow
            or Google reported high demand, and later the quota of the key was used up. Smaller Gemini models took over each time.
            Half of the answers came within {(half / 1000).toFixed(1)} seconds and 95% within {(slowest / 1000).toFixed(1)}. All of it
            cost ${spent.toFixed(4)}. This is one small run, so it says little about how good the models are.
          </p>
          <p><a href={`${repo}/blob/main/bench/real.json`}>Every question’s result</a></p>
        </div>
        <Bars
          caption={`Out of ${asked} real questions`}
          max={asked}
          format={(n) => n}
          rows={[
            ['Answered by the first model', 0],
            ['Answered through the gateway', answered, true],
            ['And the answer was right', right],
          ]}
        />
      </article>

      <article>
        <div>
          <h3>A provider stops answering for 10 seconds</h3>
          <p>
            A backup alone is not enough: every user first waits for the timeout. The breaker stops asking a dead
            provider. Hedging asks the backup as soon as an answer is later than usual.
          </p>
        </div>
        <Bars
          caption="Requests answered within 1 second during the outage"
          rows={[
            ['One provider', quick('outage: one provider, no backup')],
            ['With a backup', quick('outage: backup only')],
            ['And circuit breaker', quick('outage: backup + breaker')],
            ['And hedging', quick('outage: backup + breaker + hedging'), true],
          ]}
        />
      </article>

      <article>
        <div>
          <h3>{saving}% lower cost with the learning router</h3>
          <p>
            It saw votes on 3 answers in 10 and worked out which model is good enough for each kind of task.
            Good answers were {learned.good_pct}%, against {strong.good_pct}% for always using the strongest model
            and {small.good_pct}% for always using the cheapest.
          </p>
        </div>
        <Bars
          caption="Cost of 1,000 requests"
          max={strong.usd_per_1000}
          format={(v) => `$${v.toFixed(3)}`}
          rows={[
            ['Strongest model', strong.usd_per_1000],
            ['Learning router', learned.usd_per_1000, true],
            ['Cheapest model', small.usd_per_1000],
          ]}
        />
      </article>

      <article>
        <div>
          <h3>Checking the answers, not only the bill</h3>
          <p>
            A second test asks every model the same {(routing.split.train + routing.split.test).toLocaleString()} tasks and compares four ways to choose between them.
            After only {routing.split.train} tasks to learn from, the router costs {Math.round(100 * (1 - routing.policies.learned.usd_per_1000 / routing.policies.strongest.usd_per_1000))}% less
            than the strongest model, but gives fewer good answers. These models are simulated too, so this shows that the method works, not what real models would do.
          </p>
          <p><a href={`${repo}/blob/main/evals/README.md`}>Run it with real models and a fixed budget</a></p>
        </div>
        <Bars
          caption="Good answers on tasks the router had not seen"
          rows={[
            ['Strongest model', 100 * routing.policies.strongest.quality],
            ['Learning router', 100 * routing.policies.learned.quality, true],
            ['Simple rules', 100 * routing.policies.rules.quality],
            ['Cheapest model', 100 * routing.policies.cheapest.quality],
          ]}
        />
      </article>

      <article>
        <div>
          <h3>A router that guesses before it asks</h3>
          <p>
            A classifier reads the request and guesses which models will get it right. Repeated with {trained.seeds.length} different splits, it costs
            {' '}{Math.round(100 * (1 - trained.mean.trained.usd_per_1000 / trained.mean.learned.usd_per_1000))}% less than the learning router and gives {percent(100 * trained.mean.trained.quality)} good answers
            against {percent(100 * trained.mean.learned.quality)}. In {trained.below_floor} of the {trained.seeds.length} runs it missed its floor of {100 * trained.floor}%, so it is off by default and first only watches.
          </p>
        </div>
        <Bars
          caption="Cost of 1,000 requests, simulated models"
          max={trained.mean.strongest.usd_per_1000}
          format={(v) => `$${v.toFixed(3)}`}
          rows={[
            ['Strongest model', trained.mean.strongest.usd_per_1000],
            ['Learning router', trained.mean.learned.usd_per_1000],
            ['Trained router', trained.mean.trained.usd_per_1000, true],
          ]}
        />
      </article>

      <article>
        <div>
          <h3>Retries that do not make an outage worse</h3>
          <p>
            When all providers fail for {storm.outages.short.seconds} seconds, asking again answers {percent(storm.outages.short.bounded.answered_pct)} of the requests, against {percent(storm.outages.short.off.answered_pct)} without
            retries. In an outage of {storm.outages.long.seconds} seconds the same retries would flood the provider, so requests share an allowance.
          </p>
        </div>
        <Bars
          caption={`Provider calls for each request in an outage of ${storm.outages.long.seconds} seconds`}
          max={storm.outages.long.unbounded.provider_calls_per_request}
          format={(v) => v.toFixed(1)}
          rows={[
            ['No retries', storm.outages.long.off.provider_calls_per_request],
            ['With an allowance', storm.outages.long.bounded.provider_calls_per_request, true],
            ['Without a limit', storm.outages.long.unbounded.provider_calls_per_request],
          ]}
        />
      </article>

      <article>
        <div>
          <h3>150 requests a second, with room for 100</h3>
          <p>
            Without protection nobody gets an answer, although the provider is busy the whole time: each reply
            arrives after its user has given up. The gateway lets live users go before background jobs.
          </p>
        </div>
        <Bars
          caption="Live users who got an answer"
          rows={[
            ['No protection', overload.results[0].live.answered_pct],
            ['Circuit breaker only', overload.results[1].live.answered_pct],
            ['With overload control', overload.results[2].live.answered_pct, true],
          ]}
        />
      </article>

      <article>
        <div>
          <h3>Judging a new model without false alarms</h3>
          <p>
            Two equally good models were compared {releases.runs} times. Looking at the usual test after every request
            finds a difference that is not there. The gateway's test may be looked at any time. Its price is patience:
            a model that fails 10% instead of 2% is caught after about {releases.cases[2].ours.typical_requests} requests, not {releases.cases[2].usual.typical_requests}.
          </p>
        </div>
        <Bars
          caption="Good models thrown out by mistake"
          rows={[
            ['Usual test', 100 * releases.cases[0].usual.stopped],
            ['This gateway', 100 * releases.cases[0].ours.stopped, true],
          ]}
        />
      </article>

      <article>
        <div>
          <h3>Predictions that came true</h3>
          <p>
            From the log of one route, the design studio predicted six other designs. Then each one was really run with {design.requests.toLocaleString()} requests.
            The share of answered requests was off by up to {design.largest_error.answered_points} points, cost by up to {design.largest_error.cost_pct}%,
            and the slowest 5% by up to {Math.round(design.largest_error.p95_pct)}%.
          </p>
        </div>
        <table className="predictions">
          <caption>Slowest 5% take at least, in ms</caption>
          <thead><tr><th>Design</th><th>Predicted</th><th>Measured</th></tr></thead>
          <tbody>
            {design.designs.map((d) => (
              <tr key={d.design}><td>{d.order.map((i) => 'ABC'[i]).join(', then ')}{d.hedge ? ', racing' : ''}</td><td>{Math.round(d.predicted.p95)}</td><td>{Math.round(d.real.p95)}</td></tr>
            ))}
          </tbody>
        </table>
      </article>

      <article>
        <div>
          <h3>Four times more requests on the same machine</h3>
          <p>
            Processor time of one gateway for each request, before and after the rewrite of the hot path.
            It fell from {speed.before.cpu_ms_per_request} ms to {speed.after.cpu_ms_per_request} ms.
          </p>
        </div>
        <Bars
          caption="Requests a second on one processor core"
          max={speed.after.requests_per_second_per_core}
          format={(v) => Math.round(v)}
          rows={[
            ['Before', speed.before.requests_per_second_per_core],
            ['Now', speed.after.requests_per_second_per_core, true],
          ]}
        />
      </article>

      <p className="lead">
        The gateway itself adds about {overhead} ms to each request. To see your own traffic, open the <Link to="/monitor">monitoring page</Link>.
      </p>
    </div>
  )
}
