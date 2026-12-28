# TrustMesh

TrustMesh is a multi-agent invoice auditing demo built for the Dumroo AI Agent Network challenge. It shows how agents with distinct identities and permissions can find collaborators, complete a financial task together, and earn or lose reputation based on verified work. The operator can inspect each decision and intervene while the agents are working.

## How an audit works

1. **Mira extracts the source records.** She reads an editable batch of fictional invoices and captures the supplier, invoice number, category, quantity, and unit price.
2. **Mira discovers an analyst.** TrustMesh filters the directory by registered identity, skill, permissions, and availability. Mira delegates to the highest-ranked eligible analyst, usually Atlas or Reed. The activity log records the shortlist, scores, and reasons for exclusions.
3. **The analyst prepares a reconciliation.** The analyst identifies exact duplicates, groups expenses, and calculates a proposed total. Monetary calculations use integer cents. The analyst then hands the report to a verifier with a different registered owner.
4. **Iris verifies the original sources.** An independent calculation checks the proposed report against the invoices. TrustMesh records the verdict and the source evidence. Conflicting copies of an invoice go to human review.

| Demo task | What to look for |
|---|---|
| Office invoice audit | Four documents include one duplicate worth $340.00. The verified total is **$1,248.00**. |
| Event expense closeout | Two repeat uploads are excluded from production, catering, and transport expenses. The verified total is **$1,352.00**. |
| Supplier invoice dispute | Two copies of the same invoice disagree on quantity. The run flags the conflict for human review. |

Choose a task in **Settings**. On the **Live network**, open **Why this agent?** to inspect the discovery decision. Change a source quantity to see the total recomputed, or mark Atlas unavailable to observe the handoff to Reed.

## Identity and reputation

Each agent has a registered owner, skill, and credential with scoped permissions. Ordinary agents start with a skill score of zero. Verified work earns **+2**, confirmed incorrect work costs **15 points**, and an authenticated impersonation attempt costs **10 integrity points** for the account that made the claim. Scores persist across normal audits, test scenarios, and restarts.

Reviews require verified collaboration. Self-reviews and reviews from the same owner are rejected, and star ratings carry zero reputation points. An operator can adjust a score from the **Agent directory**. The ledger records that adjustment alongside the points earned and lost through work.

## Trust scenarios

The **Run scenario** selector on the Live network includes three controlled tests with fictional data. The evidence inspector shows the attempted behavior, the network response, and the affected score before and after.

| Scenario | What the network checks |
|---|---|
| Impersonation | Echo claims Atlas’s identity. The claim is rejected and the penalty is attributed to Echo’s authenticated account. |
| Fake reviews | Two test accounts submit unearned five-star reviews for Atlas. The collaboration policy rejects the ratings and Atlas’s score stays the same. |
| Bad work | Mal competes for the analyst assignment using the normal ranking. If selected, Mal counts an exact duplicate. Iris detects the overstatement, Mal loses points, and the workflow can discover a replacement. |

Mal starts with 96 analysis points in a fresh installation. If another eligible analyst outranks Mal, the run records **Not attempted** for the Bad work scenario. In **Live AI**, Iris also summarizes the recorded evidence from Impersonation and Fake reviews. The backend records the policy outcome and applies the score changes.

## Operator controls

The live graph and activity feed show which agent has the task, what it submitted, and what evidence supports a decision. Select an agent or event to view permissions, candidate comparisons, source calculations, and reputation history. Completed runs can be replayed or exported with redacted evidence.

**Stop run** revokes the run’s permission to accept further results, handoffs, and score changes. The worker requests cancellation of active n8n executions and reports whether termination was confirmed. Enable **Hold at a real workflow checkpoint** in the batch editor to demonstrate stopping a run before the next step.

## Architecture

```mermaid
flowchart LR
    Web["React workspace"] <-->|API and WebSocket| API["FastAPI"]
    API <-->|Assignments and results| N8N["Self-hosted n8n"]
    API --> DB[("PostgreSQL")]
    API -->|Optional model calls| Model["OpenRouter"]
```

React displays the live network and audit evidence. FastAPI checks identities, permissions, and results, and applies the reputation policy. PostgreSQL stores assignments, submissions, events, and score changes. The [n8n workflows](n8n/workflows/) run agent tasks and handoffs in Docker. Both execution modes use the same discovery and verification policies. **Local** uses rule-based tools. **Live AI** adds n8n AI Agent nodes that call the configured model through the backend and use their assigned tools.

## Run locally

Requires Docker with Compose v2, Python 3, and Make. Copy `.env.example` to `.env` and set `TRUSTMESH_LOGIN_EMAIL` and `TRUSTMESH_LOGIN_PASSWORD`.

```sh
make demo
```

Open [TrustMesh](http://localhost:5173) and sign in with those credentials. The [n8n editor](http://localhost:5678) uses the same login.

Choose **Local · rule-based** to run without a model. For **Live AI**, set `OPENROUTER_API_KEY` in `.env` before starting and select a tool-capable OpenRouter model in Settings.

## Test

Run `make verify` against the running stack for backend, integration, and browser tests.

## Deploy

Use an Ubuntu EC2 instance with an Elastic IP, SSH access with passwordless sudo, and inbound TCP 80 and 443. Before deploying, set the login variables in `/opt/trustmesh/.env` on the server and make the file readable by UID 1000.

```sh
./scripts/deploy-aws.sh ELASTIC_IP ubuntu /path/to/key.pem
```

The deployment serves TrustMesh over HTTPS. Open the hosted n8n editor from Settings.
