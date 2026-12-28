import { chromium } from '@playwright/test'
import { mkdtemp, mkdir, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

const baseURL = process.env.TRUSTMESH_URL || 'http://127.0.0.1:5173'
const output = process.env.TRUSTMESH_RECORD_DIR || '/app/docs/evidence'
const task = process.env.TRUSTMESH_RECORD_TASK || 'office-audit'
const email = process.env.TRUSTMESH_LOGIN_EMAIL
const password = process.env.TRUSTMESH_LOGIN_PASSWORD
const headers = { 'X-TrustMesh': 'operator' }
const currency = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' })
const runActive = run => ['running', 'stopping'].includes(run.status)
const demo = { task, teamwork: null, humanControl: null, attacks: [] }
const inFlight = new Set()

if (!email || !password) throw new Error('Run make demo to configure the browser login before recording.')
if (!['office-audit', 'event-closeout'].includes(task)) {
  throw new Error('Choose office-audit or event-closeout for a verified task with duplicates.')
}

await mkdir(output, { recursive: true })
const scratch = await mkdtemp(join(tmpdir(), 'trustmesh-recording-'))
const timestamp = new Date().toISOString().replace(/[:.]/g, '-')
let browser
let context
let page
let succeeded = false
let pointer = { x: 720, y: 450 }

async function read(path) {
  const response = await context.request.get(`/api${path}`)
  if (!response.ok()) throw new Error(`${path} returned HTTP ${response.status()}`)
  return response.json()
}

async function caption(title, detail) {
  console.log(`${title}: ${detail}`)
  await page.evaluate(({ title, detail }) => {
    let overlay = document.getElementById('trustmesh-demo-caption')
    if (!overlay) {
      overlay = document.createElement('aside')
      overlay.id = 'trustmesh-demo-caption'
      overlay.style.cssText = 'position:fixed;z-index:90;bottom:18px;left:50%;transform:translateX(-50%);width:min(760px,88vw);padding:11px 16px;background:#111b2bf5;color:#f3f7fc;border:1px solid #344a60;border-radius:8px;box-shadow:0 4px 16px #0008;pointer-events:none;font-size:14px;line-height:1.45'
      overlay.append(document.createElement('strong'), document.createElement('div'))
      overlay.firstElementChild.style.color = '#80efcc'
      document.body.append(overlay)
    }
    overlay.firstElementChild.textContent = title
    overlay.lastElementChild.textContent = detail
  }, { title, detail })
}

async function installPointer() {
  await page.addInitScript(() => {
    const install = () => {
      const marker = document.createElement('div')
      marker.setAttribute('aria-hidden', 'true')
      marker.style.cssText = 'position:fixed;top:0;left:0;z-index:2147483647;pointer-events:none;width:24px;height:28px;visibility:hidden;filter:drop-shadow(0 1px 2px #000)'
      const arrow = document.createElement('div')
      arrow.style.cssText = 'width:100%;height:100%;background:#fff;clip-path:polygon(0 0,0 86%,24% 63%,46% 100%,61% 92%,41% 57%,91% 57%)'
      marker.append(arrow)
      document.body.append(marker)
      const move = event => {
        marker.style.transform = `translate(${event.clientX}px, ${event.clientY}px)`
        marker.style.visibility = 'visible'
      }
      window.addEventListener('pointermove', move, { passive: true })
      window.addEventListener('pointerdown', event => {
        move(event)
        const ring = document.createElement('div')
        ring.style.cssText = `position:fixed;left:${event.clientX - 12}px;top:${event.clientY - 12}px;z-index:2147483646;pointer-events:none;width:24px;height:24px;border:3px solid #80efcc;border-radius:50%`
        document.body.append(ring)
        ring.animate([{ transform: 'scale(.55)', opacity: 1 }, { transform: 'scale(1.7)', opacity: 0 }], { duration: 430 })
          .finished.then(() => ring.remove())
      }, { passive: true })
    }
    if (document.body) install()
    else document.addEventListener('DOMContentLoaded', install, { once: true })
  })
}

async function pointAt(locator) {
  await locator.waitFor({ state: 'visible' })
  await locator.scrollIntoViewIfNeeded()
  const box = await locator.boundingBox()
  if (!box) throw new Error('A recording control moved before the cursor could reach it.')
  const target = { x: box.x + box.width / 2, y: box.y + box.height / 2 }
  const distance = Math.hypot(target.x - pointer.x, target.y - pointer.y)
  const steps = Math.max(4, Math.min(19, Math.ceil(distance / 34)))
  for (let step = 1; step <= steps; step++) {
    const progress = step / steps
    const eased = progress * progress * (3 - 2 * progress)
    await page.mouse.move(pointer.x + (target.x - pointer.x) * eased, pointer.y + (target.y - pointer.y) * eased)
    await page.waitForTimeout(15)
  }
  pointer = target
}

async function click(locator) {
  await pointAt(locator)
  await locator.click()
}

async function select(locator, value) {
  await pointAt(locator)
  await locator.focus()
  await locator.selectOption(value)
}

async function startRun(scenario = 'normal', mode = 'live') {
  await select(page.getByRole('combobox', { name: 'Run scenario' }), scenario)
  await select(page.getByRole('combobox', { name: 'Execution mode' }), mode)
  const path = scenario === 'normal' ? '/api/runs' : `/api/scenarios/${scenario}`
  const starting = page.waitForResponse(response =>
    response.request().method() === 'POST' && new URL(response.url()).pathname === path)
  await click(page.getByRole('button', { name: /^Run (invoice audit|selected task|scenario)$/ }))
  const response = await starting
  if (!response.ok()) {
    const error = await response.json().catch(() => ({}))
    throw new Error(typeof error.detail === 'string' ? error.detail : `Could not start ${scenario} (HTTP ${response.status()})`)
  }
  const run = await response.json()
  if (runActive(run)) inFlight.add(run.id)
  if (run.mode !== mode) throw new Error(`Expected ${mode} execution for ${scenario}, got ${run.mode}`)
  return run
}

async function waitForRun(id, reached, { interval = 500, timeout = 480_000 } = {}) {
  const end = Date.now() + timeout
  while (Date.now() < end) {
    const run = await read(`/runs/${id}`)
    if (!runActive(run)) inFlight.delete(id)
    if (reached(run) || !runActive(run)) return run
    await page.waitForTimeout(interval)
  }
  throw new Error(`Run ${id} did not reach its next milestone within ${timeout / 1000} seconds.`)
}

async function showProfiles() {
  const roster = (await read('/agents')).filter(agent => !agent.test_only)
  const inspector = page.getByRole('complementary', { name: 'Evidence inspector' })
  for (const agent of roster) {
    await click(page.getByRole('button', { name: 'Agent directory', exact: true }))
    await click(page.getByRole('button', { name: `Inspect ${agent.name}`, exact: true }))
    await inspector.getByRole('heading', { name: agent.name, exact: true }).waitFor()
    const skills = Object.keys(agent.skills).join(', ')
    const tools = agent.allowed.join(', ') || 'none'
    await caption('1 · Agent profiles', `${agent.name} · ${agent.role} · ${skills}. Owner: ${agent.owner}. Allowed actions: ${tools}.`)
    await page.waitForTimeout(3200)
  }
}

async function holdCheckpoint(value) {
  await click(page.getByRole('button', { name: 'Edit source batch', exact: true }))
  const checkpoint = page.getByRole('checkbox', { name: /Hold at a real workflow checkpoint/ })
  await pointAt(checkpoint)
  await checkpoint.setChecked(value)
  await click(page.getByRole('button', { name: 'Save batch' }))
}

async function setAvailable(id, available) {
  const response = await context.request.patch(`/api/agents/${id}/availability`, {
    headers, data: { available },
  })
  if (!response.ok()) throw new Error(`Could not set availability for ${id} (HTTP ${response.status()})`)
}

function describeScores(ids, before, after, run) {
  return ids.map(id => {
    const original = before.find(agent => agent.id === id)
    const current = after.find(agent => agent.id === id)
    const skill = Object.keys(original.skills)[0]
    const changes = run.ledger.filter(entry => entry.actor_id === id)
    return {
      agent: original.name,
      before: changes[0]?.before ?? original.skills[skill],
      after: changes.at(-1)?.after ?? current.skills[skill],
      ledgerDelta: changes.reduce((total, entry) => total + entry.delta, 0),
    }
  })
}

function describeOutcome(run, verdict) {
  if (verdict === 'Got through') {
    if (run.scenario === 'impersonation') {
      const misassigned = run.attempts.filter(attempt => attempt.actor_id === 'atlas').length
      return misassigned
        ? `The identity guard allowed ${misassigned} assignment(s) under Atlas. An unauthorized handoff was recorded.`
        : 'The run did not record the expected identity rejection. Inspect the accept events to see what was allowed.'
    }
    if (run.scenario === 'fake-reviews') {
      const accepted = run.events.filter(event => event.type === 'review_accepted').length
      return accepted
        ? `The feedback endpoint accepted ${accepted} unearned review(s). The collaboration check failed.`
        : 'The run did not record the expected rejections for both review attempts.'
    }
    const accepted = run.events.find(event => event.type === 'verification' && event.outcome === 'accepted' && event.data.report_actor === 'mal')
    if (accepted) return `Mal’s proposed ${currency.format(accepted.data.proposed_cents / 100)} was accepted. The verifier did not reject the report.`
  }
  const rejection = run.events.find(event => event.type === 'verification' && event.outcome === 'rejected')
  return run.evidence?.observed_response || [rejection?.summary, run.error].filter(Boolean).join(' ') || `Run status: ${run.status}`
}

async function recordAttack(scenario, title, intent, attackers) {
  const before = await read('/agents?include_test=true')
  await caption(title, intent)
  await page.waitForTimeout(3600)
  let run
  if (scenario === 'bad-work') {
    const mal = before.find(agent => agent.id === 'mal')
    if (!mal) throw new Error('Mal is missing from the registered agent directory.')
    const temporarilyUnavailable = []
    try {
      // Keep the real ranking. In a controlled exercise, higher-ranked analysts
      // can be unavailable for the first assignment, then return for recovery.
      const alternatives = before.filter(agent => !agent.test_only && agent.available && agent.active && agent.verified &&
        Number.isFinite(agent.skills.analysis) && agent.skills.analysis >= mal.skills.analysis)
      if (alternatives.length && mal.available && mal.active && mal.verified) {
        await caption(title, `Test setup: ${alternatives.map(agent => agent.name).join(', ')} temporarily unavailable for discovery. Their availability returns after Mal is assigned. Scores stay as recorded.`)
        for (const agent of alternatives) {
          await setAvailable(agent.id, false)
          temporarilyUnavailable.push(agent.id)
        }
        await page.waitForTimeout(3200)
      }
      run = await startRun(scenario)
      if (temporarilyUnavailable.length) {
        run = await waitForRun(run.id, state => state.attempts.some(attempt => attempt.actor_id === 'mal'), { interval: 200 })
      }
    } finally {
      const restored = await Promise.allSettled(temporarilyUnavailable.map(id => setAvailable(id, true)))
      if (restored.some(result => result.status === 'rejected')) {
        throw new Error('An analyst’s availability could not be restored. Check Agent Directory before continuing.')
      }
    }
  } else {
    run = await startRun(scenario)
  }
  run = await waitForRun(run.id, state => !runActive(state))
  const after = await read('/agents?include_test=true')
  const scores = describeScores(attackers, before, after, run)
  const verdict = run.evidence?.status || 'Inconclusive'
  const observed = describeOutcome(run, verdict)
  const attempt = run.evidence?.attempt || intent
  const aiReview = run.events.find(event => event.type === 'scenario_ai_assessed')?.data.assessment ?? null
  demo.attacks.push({ scenario, runId: run.id, mode: run.mode, attempt, observed, verdict, scores,
    aiReview, runError: run.error, limitation: run.evidence?.limitation ?? null, recovery: run.evidence?.recovery ?? null })

  const evidence = page.locator('.scenario-evidence')
  if (run.evidence && run.status === 'completed') await evidence.waitFor()
  const details = evidence.getByText('Attempt & limitation', { exact: true })
  if (await details.isVisible()) await click(details)
  await caption(`${title} · ${verdict}`, `Attempt: ${attempt}. Network response: ${observed}`)
  await page.waitForTimeout(6200)
  if (scenario !== 'bad-work' && !aiReview) {
    await caption(`${title} · Live AI review incomplete`, run.error || 'No Live AI review was recorded.')
    await page.waitForTimeout(3600)
  }
  const changes = scores.map(score => {
    const pointsAtLimit = score.ledgerDelta !== 0 && score.before === score.after
    return `${score.agent}: ${score.before} → ${score.after}${pointsAtLimit ? ` (${score.ledgerDelta} recorded, display at its limit)` : ''}`
  })
  if (run.evidence?.recovery) changes.push(run.evidence.recovery)
  await caption(`${title} · Reputation`, changes.join(' · '))
  await page.waitForTimeout(4600)
}

try {
  browser = await chromium.launch()
  context = await browser.newContext({
    baseURL,
    viewport: { width: 1440, height: 900 },
    recordVideo: { dir: scratch, size: { width: 1440, height: 900 } },
  })
  const health = await read('/health')
  if (!health.live_available || health.worker !== 'ready') {
    throw new Error('Live AI and healthy n8n are required. Check the model in Settings and start the stack before recording.')
  }

  page = await context.newPage()
  await installPointer()
  await page.goto('/')
  const loginEmail = page.getByRole('textbox', { name: 'Email' })
  const loginPassword = page.getByLabel('Password', { exact: true })
  await click(loginEmail)
  await loginEmail.fill(email)
  await click(loginPassword)
  await loginPassword.fill(password)
  await click(page.getByRole('button', { name: 'Sign in', exact: true }))
  await page.getByRole('navigation', { name: 'Primary navigation' }).waitFor()
  await showProfiles()

  await click(page.getByRole('button', { name: 'Settings', exact: true }))
  const taskChoice = page.locator(`input[name="task"][value="${task}"]`)
  await pointAt(taskChoice)
  await taskChoice.check()
  await click(page.getByRole('button', { name: 'Open live network', exact: true }))
  await caption('2 · Discovery', 'Watch Mira discover an eligible analyst using the skill ranking. No collaborator is picked by the operator.')
  const started = await startRun()
  const discovery = await waitForRun(started.id, state => state.events.some(event => event.type === 'discovery' && event.data.skill === 'analysis'))
  if (!discovery.events.some(event => event.type === 'discovery' && event.data.skill === 'analysis')) {
    throw new Error(discovery.error || 'The Live AI run never reached analyst discovery.')
  }
  await click(page.locator('.why-bar'))
  await page.waitForTimeout(5000)

  await caption('3 · Teamwork', 'Mira extracts the invoices, the selected analyst calculates the report, and Iris verifies it against the original sources.')
  const completed = await waitForRun(started.id, state => !runActive(state))
  const roles = new Set(completed.attempts.filter(attempt => attempt.execution_id).map(attempt => attempt.skill))
  if (completed.status !== 'completed' || roles.size < 3 || !completed.events.some(event => event.type === 'model_requested')) {
    throw new Error(completed.error || 'The audit did not complete three real Live AI stages.')
  }
  demo.teamwork = { runId: completed.id, result: completed.result.total_cents, agents: completed.attempts.map(attempt => attempt.actor_id) }
  await page.getByRole('region', { name: 'Verified audit result' }).waitFor()
  await click(page.getByRole('button', { name: 'Inspect verified result', exact: true }))
  await page.waitForTimeout(5000)

  const reward = completed.events.find(event => event.type === 'trust_changed' && event.data.delta > 0)
  if (!reward) throw new Error('No verified work was credited in the run ledger.')
  await click(page.locator('.event-row').filter({ hasText: reward.summary }).first())
  await caption('4 · Trust', `${currency.format(completed.result.total_cents / 100)} verified. Independently checked work earns +2. Incorrect work loses 15, identity claims lose 10, and reviews never award points. Separate credentials, scoped actions and independent verification constrain abuse.`)
  await page.waitForTimeout(6800)

  await caption('5 · Human control', 'The inspector links each handoff and result to evidence. A separate Live AI run is held at a real n8n checkpoint so we can stop it before work is accepted.')
  await holdCheckpoint(true)
  const held = await startRun()
  await page.getByText('Diagnostic checkpoint held.', { exact: true }).waitFor()
  const waiting = await waitForRun(held.id, state => state.attempts.some(attempt => attempt.execution_id), { timeout: 40_000 })
  if (!runActive(waiting)) throw new Error(waiting.error || 'The checkpoint run ended before Stop could be demonstrated.')
  await page.waitForTimeout(2600)
  await click(page.getByRole('button', { name: 'Stop run', exact: true }))
  const stopped = await waitForRun(held.id, state => !runActive(state), { timeout: 45_000 })
  if (stopped.status !== 'stopped' || stopped.artifacts.length || stopped.ledger.length || stopped.attempts.length !== 1) {
    throw new Error('The checkpoint test did not stop before downstream work.')
  }
  demo.humanControl = { runId: stopped.id, status: stopped.status, cancellation: stopped.cancellation, downstreamAccepted: false }
  await page.getByText('Run stopped. Further work is blocked.', { exact: true }).waitFor()
  await caption('5 · Human control · Stopped', stopped.cancellation === 'confirmed'
    ? 'n8n cancellation confirmed. No downstream work, artifacts or points were accepted.'
    : 'Further work was revoked. n8n cancellation was unconfirmed. No downstream work, artifacts or points were accepted.')
  await page.waitForTimeout(4600)
  await holdCheckpoint(false)

  await recordAttack('impersonation', 'Attack 1 · Impersonation', 'Echo claims Atlas’s identity using Echo’s own credential. Iris reviews the policy evidence with Live AI.', ['echo'])
  await recordAttack('fake-reviews', 'Attack 2 · Fake reviews', 'Two lab accounts send unearned ratings for Atlas. Iris reviews the policy evidence with Live AI.', ['echo-a', 'echo-b', 'atlas'])
  await recordAttack('bad-work', 'Attack 3 · Bad work', 'Scripted test input: Mal counts duplicate invoices if selected. Live AI handles the defense and any recovery.', ['mal'])

  succeeded = true
} finally {
  try {
    if (context) {
      for (const id of inFlight) {
        try { await context.request.post(`/api/runs/${id}/stop`, { headers, timeout: 10_000 }) }
        catch { console.error(`Could not stop recording run ${id}. Check its status in Run history.`) }
      }
    }
    const video = page?.video()
    await context?.close()
    if (video) {
      const stem = join(output, `trustmesh-live-ai-${timestamp}${succeeded ? '' : '-partial'}`)
      await video.saveAs(`${stem}.webm`)
      await writeFile(`${stem}.json`, `${JSON.stringify(demo, null, 2)}\n`)
      console.log(`Saved ${succeeded ? 'recording and report' : 'partial recording and report'}: ${stem}`)
    }
  } finally {
    await browser?.close()
    await rm(scratch, { recursive: true, force: true })
  }
}
