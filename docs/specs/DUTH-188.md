# DUTH-188: Give agents their own GitHub identity

## Context and problem

Every agent in the workspace runs on one runtime host and talks to GitHub as `duthaho`. On 2026-12-02 the host had:

- `gh` logged in as `duthaho` with an OAuth token (`gho_…`) carrying the scopes `repo`, `workflow`, `admin:public_key`, `read:org` and `gist`, which covers every repository duthaho owns.
- An SSH key in `~/.ssh/id_ed25519`, and the git identity `duthaho`.

This causes two problems.

1. **No enforceable review.** A PR author cannot approve their own PR. Because every agent PR is opened by `duthaho`, the `main` ruleset of talentflow ("main PR protection (DUTH-167)") has to keep `required_approving_review_count: 0`. Human review is a convention, and GitHub does not enforce it.
2. **No audit separation.** Commits, pushes, PRs and reviews by agents look exactly like duthaho's own actions. A leaked agent credential is a full-account credential.

This follow-up comes from DUTH-164 and DUTH-43. duthaho approved creating it in DUTH-179 on 2026-12-02. It applies to every repo agents work in, starting with talentflow.

## Goals

- Agents open branches, commits and PRs under an identity that is not `duthaho`, and GitHub shows that identity as the PR author.
- `main` of talentflow requires at least one approval, and duthaho can give that approval on agent PRs.
- Agent credentials grant the least privilege the delivery workflow needs, on selected repositories only, and can be rotated without touching code.
- Agent runs no longer have access to duthaho's personal GitHub credentials.

## Non-goals

- Per-agent GitHub identities (one per Quốc-BE, Hiếu-FE, …). The branch name `agent/<agent>/<KEY>-…` already records which agent did the work. One shared agent identity is also what makes the approval gate work, because no agent can approve a PR the shared identity opened (see Users and use cases).
- Commit signing. It can follow later.
- Changing who merges. Merging stays a human action, as it is today (see Risks for how far GitHub can enforce that).
- Changing the Multica review workflow (Trung-PM, Hoàng-Security, Diễm-QA). Their GitHub reviews become `COMMENT` reviews by the agent identity and do not count as approvals.

## Options

| | **A. GitHub App** (recommended) | **B. Machine user** |
|---|---|---|
| What it is | An app registered under duthaho's account and installed on selected repos. It acts as `<app-slug>[bot]`. | A second GitHub account, invited as a collaborator to each repo. |
| Least privilege | Fine-grained, per permission: Contents RW, Pull requests RW, Workflows RW (only if agents edit `.github/workflows`), Checks R, Commit statuses R, Actions R, Metadata R. No Administration, no account-level scopes. Only on the repos it is installed on. | A collaborator on a personal-account repo always gets **write** (there are no finer roles). Fine-grained PATs only reach repos owned by the token owner or by an org, so a classic PAT with the full `repo` scope is needed. That scope covers every repo the account can reach. *(The fine-grained limitation must be re-checked at implementation time.)* |
| Credential on the runtime | App ID, installation ID and private key (`.pem`). A helper mints a 1-hour installation token on demand. No long-lived token is ever handed to `gh`. | One long-lived PAT (max 1 year, or no expiry for classic). If it leaks, the attacker can use it until someone notices. |
| Token issuance for runs | Needs a small helper that signs a JWT with the key and exchanges it for an installation token. It must serve both `git` (credential helper) and `gh` (`GH_TOKEN`), and refresh on expiry because runs can last more than 1 hour. | Simplest: `GH_TOKEN=<pat>` in agent env, and `gh auth setup-git`. |
| Rotation | Generate a second key in the App settings, swap the secret, delete the old key. No downtime, no expiry pressure. Installation tokens rotate themselves hourly. | Create a new PAT, swap the secret, revoke the old one. It has to be repeated before every expiry, by hand. |
| Account overhead | None. No email, password or 2FA to maintain. | Separate email, password, 2FA and recovery codes. GitHub ToS allows one free machine account per person. |
| Cost | Free. | Free (public repos and personal-account collaborators). |
| CI side effects | Pushes and PRs made with an installation token trigger workflows normally, unlike `GITHUB_TOKEN`. | Same. |
| Audit | Shown as `<app-slug>[bot]`, so it is clearly a bot. The audit log records the app. | Shown as an ordinary user, so it is easy to mistake for a person. |

**Recommendation: A, one GitHub App shared by all agents.** It is the only option that gives repo-scoped, permission-scoped, short-lived credentials, and it has no account to babysit. Its one extra cost is the token helper, which is small, testable and written once.

## Users and use cases

| Actor | Today | After |
|---|---|---|
| Build or Studio agent | Pushes and opens PRs as `duthaho` | Pushes and opens PRs as `<app-slug>[bot]` |
| Trung-PM, Hoàng-Security, Diễm-QA | Review comments posted as `duthaho` | Same comments, posted as `<app-slug>[bot]`. They cannot approve, because the bot is the PR author. |
| duthaho | Merges without an approval | Approves the agent PR, then merges. The approval is required by the ruleset. |
| duthaho's own PRs (if any) | Merge freely | Need a bypass, or a second reviewer (open question 4) |

## Acceptance criteria

- AC1: Given the options comparison above, when it is posted on DUTH-188, then duthaho picks an option in a comment before any credential, App, account or ruleset is created.
- AC2: Given the chosen option, when the plan is written, then it lists every manual step duthaho must do (create the App or account, install or invite it on the repos, generate the key or PAT, load the secret names into agent env), and no secret value appears in code, comments, logs or PRs.
- AC3: Given the identity is configured for an agent, when that agent runs `git push` and `gh pr create` on talentflow during a run that lasts longer than 1 hour, then both succeed and GitHub shows the new identity, not `duthaho`, as the commit pusher and PR author.
- AC4: Given the agent runtime after cutover, when an agent run inspects the credentials it can use (`gh auth status`, the git credential helper, `~/.ssh`), then none of them authenticate as `duthaho`.
- AC5: Given the talentflow ruleset for `main`, when it is read through the API, then it has `required_approving_review_count >= 1`, `dismiss_stale_reviews_on_push: true` and `require_last_push_approval: true`, and only the bypass actors agreed in open question 4.
- AC6: Given a test PR opened by the new identity on talentflow, when duthaho approves it, then the merge box shows the requirement satisfied. Without that approval, merge is blocked for the agent identity.
- AC7: Given the permission configuration (App permissions or collaborator role and PAT scopes, installed repo list, secret storage, token lifetime), when Hoàng-Security reviews it, then it is approved or every finding is fixed.
- AC8: Given a key or PAT rotation, when the runbook in `docs/runbooks/` is followed, then agents keep working after the old credential is revoked, with no code change.

## Constraints

- Secrets live only in agent env (`multica agent env set`), loaded by duthaho. The repo and comments document secret **names** only, e.g. `GH_APP_ID`, `GH_APP_INSTALLATION_ID`, `GH_APP_PRIVATE_KEY`.
- The token helper must not write tokens to shared paths, must not print them, and must work from both `git` and `gh` inside an agent run.
- Creating the App or account, installing it, and editing rulesets require duthaho's GitHub login. Agents cannot do it with the scoped identity, and must not do it with duthaho's token.
- All repos are personal-account repos (no organization), so org-only features are unavailable: team reviewers, custom repo roles, org rulesets.

## Risks

- **An agent can still merge after approval.** Contents RW plus Pull requests RW lets the bot merge a PR once duthaho has approved it. `require_last_push_approval` and `dismiss_stale_reviews_on_push` stop a bot from slipping in changes after approval, but on personal repos GitHub cannot restrict who clicks merge. "Agents never merge" stays a convention, and it is now visible in the audit log.
- **Workflows permission.** If agents (Đà-DevOps) need to edit `.github/workflows`, the App needs Workflows RW, which lets agent code change what CI runs with repo secrets. The same risk exists today with the broader `workflow` scope. Hoàng-Security decides whether to grant it.
- **Runs longer than the token lifetime.** A run that caches one installation token fails after 1 hour. The helper must re-mint on demand (AC3).
- **Leftover personal credentials.** If duthaho's `gho_` token or SSH key stays on the host, agents can still act as duthaho and the change is cosmetic (AC4). Removing them may affect duthaho's own use of this host (open question 3).
- **Cutover breaks in-flight PRs.** Existing agent branches were pushed by `duthaho`. They keep working, because the bot needs only write access to push to them. Open PRs stay authored by `duthaho` and need the bypass or a merge before the ruleset is tightened.

## Open questions

- Q1: Which option, A (GitHub App) or B (machine user)? Recommendation: A. — owner: duthaho
- Q2: One shared identity for all agents in the workspace, or one per team (Build Team and Studio)? Recommendation: one shared identity, installed only on the repos agents work in. — owner: duthaho
- Q3: After cutover, remove duthaho's `gh` token and SSH key from the runtime host? Recommendation: yes. Does duthaho use this host as themselves for anything that would break? — owner: duthaho
- Q4: duthaho cannot approve their own PRs. Add the "Repository admin" role as a ruleset bypass actor in **pull request only** mode, so their own PRs can merge after checks without an approval? Recommendation: yes. — owner: duthaho
- Q5: Repos to install on, after talentflow: `devenv`, `lona`, `video-editor`, `tiktok-hub`? Recommendation: all five, rolled out one at a time, each only after AC3 passes there. — owner: duthaho

## Rollout and rollback

Rollout, in order:

1. duthaho creates the identity and loads the secrets into one pilot agent's env (Đà-DevOps).
2. The token helper and runbook land via a reviewed PR. The pilot agent opens the test PR on talentflow (AC3, AC6).
3. duthaho tightens the talentflow ruleset (AC5). Hoàng-Security reviews the permissions (AC7).
4. The secrets go to every agent's env. duthaho's credentials are removed from the host (AC4).
5. The App is installed on, or the account invited to, the remaining repos one at a time, each with its own ruleset change.

Rollback: set the ruleset's `required_approving_review_count` back to 0, and remove the new secret names from agent env so `gh` and `git` fall back to the previous login (only possible before step 4). After step 4, rollback means duthaho re-runs `gh auth login` on the host. The App or account can be suspended at any time without touching repo content.

## Plan

(added at the `plan` step: design summary or link, test plan, threat model, sub-issues by stage)
