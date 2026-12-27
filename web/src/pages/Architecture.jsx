import { Link } from 'react-router'
import chaos from '../../../bench/chaos.json'
import ChaosTimeline from '../charts/ChaosTimeline'
import Capacity from '../components/Capacity'
import SystemPlan from '../components/SystemPlan'
import decisions from '../decisions'
import { failures } from '../plan'
import { repo } from './HowItWorks'

const file = (path) => `${repo}/blob/main/${path}`
const usd = (v) => `$${v.toFixed(4)}`

export default function Architecture() {
  return (
    <div className="architecture">
      <section className="arch-top">
        <h1>What happens when something breaks?</h1>
        <p>Every part of this system was designed around that question. Choose a story and follow the signal, or press a part to see what it is for.</p>
        <SystemPlan />
      </section>

      <section className="band dark">
        <h2>Five things broken in 84 seconds</h2>
        <p>
          Three gateways, {chaos.all.requests.toLocaleString()} requests, and a client that tries again twice, as the OpenAI library does.
          {' '}{chaos.all.answered_pct}% were answered, {chaos.all.first_try_pct}% on the first try.
        </p>
        <ChaosTimeline />
        <div className="books">
          <h3>And the money?</h3>
          <p>
            A second team had a budget of {usd(chaos.money.budget_usd)}, which ran out while things were breaking. The provider keeps its own books, so nobody has to trust the gateway’s count.
          </p>
          <dl>
            <div><dt>Budget</dt><dd>{usd(chaos.money.budget_usd)}</dd></div>
            <div><dt>Counted by the gateway</dt><dd>{usd(chaos.money.counted_usd)}</dd></div>
            <div><dt>Really billed</dt><dd>{usd(chaos.money.billed_usd)}</dd></div>
          </dl>
        </div>
      </section>

      <section className="band arch-proof">
        <div>
          <h2>The bug that no test had found</h2>
          <p>
            The rules for money and for the circuit breaker are also written as models in TLA+, the language that Amazon uses to check its cloud services.
            A program tries every possible order of events: 247,179 situations for the budget.
          </p>
          <p>It broke the first version of the budget. The fix is one line: charge an expired hold instead of giving it back.</p>
          <p><a href={file('spec/Budget.tla')}>Read the model</a></p>
        </div>
        <ol className="track-log">
          <li><strong>Request 1 holds its highest cost</strong><p>There is enough money, so it may start.</p></li>
          <li><strong>The provider writes the answer</strong><p>From now on there will be a bill.</p></li>
          <li className="bad"><strong>The gateway stalls, and the hold expires</strong><p>The old rule gave the money back.</p></li>
          <li><strong>Requests 2, 3 and 4 hold the same money</strong><p>The budget looks untouched, so they may start too.</p></li>
          <li className="bad"><strong>The bill for request 1 arrives</strong><p>Now more is promised than the budget allows.</p></li>
        </ol>
      </section>

      <section className="band">
        <h2>If this part fails</h2>
        <div className="scroll">
          <table className="failures">
            <thead><tr><th>Part</th><th>What users notice</th><th>What the system does</th></tr></thead>
            <tbody>{failures.map(([part, users, system]) => <tr key={part}><td><strong>{part}</strong></td><td>{users}</td><td>{system}</td></tr>)}</tbody>
          </table>
        </div>
      </section>

      <section className="band arch-size">
        <h2>How big does it need to be?</h2>
        <Capacity />
        <p>
          The Kubernetes setup adds copies by itself. Every change to the code replaces all gateways under load in a small test cluster, and one lost request fails the check. <a href={file('deploy/base/gateway.yaml')}>See the setup</a>
        </p>
      </section>

      <section className="band grows">
        <h2>Decisions, and what each one costs</h2>
        <div className="ledger">
          {decisions.map((d) => (
            <details key={d.title}>
              <summary>{d.title}</summary>
              <dl>
                <div><dt>Chosen</dt><dd>{d.chosen}</dd></div>
                <div><dt>Left out</dt><dd>{d.leftOut}</dd></div>
                <div><dt>The price</dt><dd>{d.price}</dd></div>
                <div><dt>Proof</dt><dd><a href={file(d.proof)}>{d.proof}</a></dd></div>
              </dl>
            </details>
          ))}
        </div>
      </section>

      <div className="more">
        <Link to="/how"><strong>The journey of one request</strong> Seven steps, and answers to the questions people ask most.</Link>
        <Link to="/results"><strong>All measurements</strong> Outages, cost, overload, speed, and how to repeat them.</Link>
        <Link to="/console/design"><strong>Design a route yourself</strong> Compare every order of your providers on your own traffic.</Link>
      </div>
    </div>
  )
}
