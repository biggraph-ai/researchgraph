# Deploy KGEC as a BigGraph AI agent

KGEC runs as two parts on the same computer:

| Part | Where it comes from | Address |
| --- | --- | --- |
| KGEC paper service | this repository | `127.0.0.1:8790`, with only `/l/` public at `https://papers.biggraph.ai` |
| KGEC runtime (login, chat, billing, agent) | `config/biggraph/**/kgec*` in the LibreChat fork | `127.0.0.1:3101`, public at `https://kgec.biggraph.ai` |

Nothing here goes live until you do step 7. The commands below are for Windows. On macOS and Linux, use `.venv/bin/python`.

## 1. Install the service

The agent's `editor_link` tool needs the editing page (pull request 8), so merge that first.

```bat
uv sync --locked --extra service
```

## 2. Make the secrets folder

```bat
.venv\Scripts\python deploy\service.py init --from PATH\TO\agent0.env --data D:\kgec-papers
```

This makes two files in `deploy\secrets`, which Git ignores. It generates the session and service keys. With `--from`, it also copies the shared values (model, database, sign-in, Stripe) from a runtime that already works. It never copies another runtime's session keys or webhook secret. Running it again keeps every value that is already there. To keep the folder elsewhere, add `--secrets FOLDER` to each command and set `KGEC_SECRETS` for pm2.

## 3. Add your keys

Open the two files and fill in what is empty.

| Key | File | Needed for |
| --- | --- | --- |
| `OPENAI_API_KEY` | `kgec-runtime.env` | The agent's model, GPT-5.2 |
| `ALPHAXIV_API_KEY` | `kgec-runtime.env` | Literature search. Create it at alphaxiv.org under Settings > API Keys |
| `PANGRAM_API_KEY` | `kgec-service.env` | Optional. The author's Pangram report |
| `BIGGRAPH_KGEC_STRIPE_WEBHOOK` | `kgec-runtime.env` | Subscriptions. See step 6 |
| Google, Facebook, OIDC, Stripe, Mongo | `kgec-runtime.env` | Login, payments and the database |

- All authors share the one alphaXiv account, so use one with nothing private in it.
- Keep the Pangram key in `kgec-service.env` only. Agents must never see a detector result.

```bat
.venv\Scripts\python deploy\service.py check
```

It names what is missing and never shows a value. It does not test whether a key works.

## 4. Start the service

```bat
pm2 start deploy\pm2.config.cjs
curl http://127.0.0.1:8790/health
```

Run one process only, because papers are stored in local SQLite files. Back up the `KGEC_DATA` folder and keep it on an encrypted disk.

## 5. Publish the links address

1. Add DNS records for `papers.biggraph.ai` and `kgec.biggraph.ai`, like those of your other runtimes.
2. Copy `deploy/nginx/papers.biggraph.ai.conf.example` to NGINX's `conf/biggraph-runtimes/papers.biggraph.ai.conf` and set the two certificate paths.
3. Run `nginx -t`, then `nginx -s reload`.

`https://papers.biggraph.ai/mcp` and `/api/paper_list` must answer 404.

## 6. Set up sign-in and payments

1. Add `https://kgec.biggraph.ai/oauth/openid/callback` and `https://kgec.biggraph.ai/oauth/facebook/callback` to those sign-in apps. Google needs `https://kgec.biggraph.ai/oauth/google/callback` only if you do not use the shared `auth.biggraph.ai` relay.
2. In Stripe, create the KGEC product and its monthly price. Put the price ID in `billing.priceIds` of `config/biggraph/librechat/kgec.yaml` and in `stripePrice` of `config/biggraph/runtimes.yaml`. The checked-in `price_kgec_monthly` and $9.99 are placeholders.
3. In Stripe, add a webhook for `https://kgec.biggraph.ai/api/billing/webhook`. Put its signing secret in `BIGGRAPH_KGEC_STRIPE_WEBHOOK`.

## 7. Start the runtime

In the LibreChat folder, set `enabled: true` for `kgec` in `config/biggraph/runtimes.yaml`. Then, with the NGINX variables from `docs/biggraph-runtime-runbook.md` set:

```bat
set BIGGRAPH_KGEC_ENV=PATH\TO\deploy\secrets\kgec-runtime.env
npm run biggraph:validate
npm run biggraph:start -- kgec --reload
```

The A-Sharp engine must be running, as for your other runtimes. It holds risky tool calls for approval.

## 8. Create the agent

1. Sign in to `https://kgec.biggraph.ai` with the account that will be the administrator.
2. Create the agent from `config/biggraph/agents/kgec/pack.json` with the admin MCP tool `create_runtime_agent`. Leave `publishGlobally` off. Add the avatar in the agent builder.
3. Run `test_runtime_agent`. Then upload a paper, accept one suggestion and export it.
4. Put the agent's ID in `BIGGRAPH_KGEC_AGENT_ID` and restart the runtime.
5. Publish it with `publish_runtime_agent`, and set the launcher's `visibility` to `public` when you want it listed.

## Undo

`npm run biggraph:remove -- kgec` takes the site offline and keeps its data. `pm2 delete kgec-papers` stops the service. Authors' papers stay in `KGEC_DATA`.

## Before you charge customers

- PyMuPDF, which reads PDFs, is licensed under AGPL or a commercial license. Settle which one applies.
- Run one Pangram report on a paper you are happy to send. So far it was tested with a stand-in only.
