import { Link } from 'react-router'
import { repo } from './HowItWorks'

export default function Privacy() {
  return (
    <section className="page privacy">
      <h1>Privacy</h1>
      <p>LLM Gateway is a student project by <a href="https://hemanthkumar1012.github.io/Hemanth-kumar-portfolio/portfolio-v3.html">V. Hemanth Kumar</a>. This page says what it keeps about you. Last changed on 28 December 2026.</p>

      <h2>When you sign in with Google</h2>
      <p>The site receives your e-mail address, whether Google has confirmed it, Google’s number for your account, your name and your profile photo. It keeps the address and the number to recognise you next time. The name and a copy of the photo are saved once for your Account page, where you can change or remove them. It does not ask for your contacts, mails or files, and it does not store any Google token.</p>

      <h2>When you use a password</h2>
      <p>The site keeps your e-mail address and a scrambled form of the password (scrypt). Nobody can read the password itself.</p>

      <h2>When you switch on two-step sign-in</h2>
      <p>The site keeps the secret that your authenticator app shares with it, encrypted, and a scrambled form of your spare codes. Both are deleted when you switch it off or delete your account.</p>

      <h2>Your Account page</h2>
      <p>You can add a photo, a phone number, a city, links and a few words about yourself. All of this is optional. The members of your workspaces can see it, other visitors cannot. The person who runs the site can see it too. The browser makes a photo small before it is sent, which also removes the place and time that phones save inside photos.</p>

      <h2>What a workspace keeps</h2>
      <ul>
        <li>Your providers, routes, limits and team. Provider keys are encrypted.</li>
        <li>For each request: time, route, provider, duration, tokens and cost, for 30 days. The text is kept only if you switch that on in Settings.</li>
        <li>If a route reuses answers, an answer is held for 5 minutes. If your app sends an Idempotency-Key, it is held for 24 hours.</li>
        <li>An activity log with the e-mail address of the person who changed something. Other members of the workspace can see your address.</li>
        <li>Everybody in a company has a key of their own there. The owner sees how many requests each person sent, what they cost and when the last one was, and can set limits, pause or remove people. The request log shows owners, editors and viewers which person sent a request.</li>
        <li>A recruiter can look around without an account. That workspace is counted for the person who runs the site, and it is deleted after 7 days without use.</li>
      </ul>

      <h2>What the person who runs the site can see</h2>
      <p>V. Hemanth Kumar has a page that lists the accounts: name, e-mail address, photo and contact details, when the account was made and last used, how it signs in, the names of its workspaces and providers, the latest entries of its activity log, and how many requests it sent. He can also change the plan of a company, its people and their limits, and pause or delete an account or a company. That page does not show passwords, provider keys, questions or answers.</p>

      <p>He also gets an e-mail when somebody makes an account, signs in or asks for the Business plan. It holds the name, the e-mail address and the time, and it is sent through Resend.</p>

      <h2>Where your text goes</h2>
      <p>The text you send goes to the provider that answers. Simulated providers run on this server. If you choose Google Gemini or connect your own provider, that company receives the text under its own rules. Hiding personal data replaces what it recognises, but it can miss something, so do not send secrets.</p>

      <h2>Cookies and addresses</h2>
      <p>One cookie keeps you signed in for up to 30 days, and another exists for a few minutes while you sign in with Google or wait to type a code. Your browser remembers dark mode. There is no advertising and no tracking. Your internet address is used to count sign-in tries, for one hour at most.</p>

      <h2>Who else handles the data</h2>
      <p>The site runs on Vercel and Render, and its database is at Supabase. They process the data to run the service. They may keep technical logs of their own. Your data is not sold.</p>

      <h2>Deleting your data</h2>
      <p>Open the <Link to="/console/account">Account page</Link> and choose Delete account. This removes your account, your photo and details, the link to Google and every workspace that only you are in. In a workspace that you shared, the activity log keeps your address until that workspace is deleted.</p>

      <h2>Questions</h2>
      <p>Write through the <a href="https://hemanthkumar1012.github.io/Hemanth-kumar-portfolio/portfolio-v3.html">portfolio</a> or open an <a href={`${repo}/issues`}>issue on GitHub</a>. Issues are public, so leave out personal data.</p>
    </section>
  )
}
