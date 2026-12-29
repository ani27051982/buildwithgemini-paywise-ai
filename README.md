# 💳 PayWise AI — Smart Expense, Subscription & Payment Assistant

[![CI](https://github.com/ani27051982/buildwithgemini-paywise-ai/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/ani27051982/buildwithgemini-paywise-ai/actions/workflows/ci.yml)
[![coverage-python](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/ani27051982/buildwithgemini-paywise-ai/badges/coverage-python.json)](https://github.com/ani27051982/buildwithgemini-paywise-ai/actions/workflows/ci.yml)
[![coverage-web](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/ani27051982/buildwithgemini-paywise-ai/badges/coverage-web.json)](https://github.com/ani27051982/buildwithgemini-paywise-ai/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.11%20to%203.13-3776AB?logo=python&logoColor=white)
![Google ADK](https://img.shields.io/badge/Google%20ADK-Agents-4285F4?logo=google&logoColor=white)
![Gemini](https://img.shields.io/badge/Gemini-Flash-8E75B2?logo=googlegemini&logoColor=white)
![Vertex AI](https://img.shields.io/badge/Vertex%20AI-Memory%20Bank-4285F4?logo=googlecloud&logoColor=white)
![Cloud Firestore](https://img.shields.io/badge/Cloud%20Firestore-Database-FFCA28?logo=firebase&logoColor=black)
![Google Maps](https://img.shields.io/badge/Google%20Maps-Places%20%C2%B7%20Geocoding-4285F4?logo=googlemaps&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-Proxy-009688?logo=fastapi&logoColor=white)
![Agent Runtime](https://img.shields.io/badge/Agent%20Runtime-Deploy-4285F4?logo=googlecloud&logoColor=white)
![Keycloak](https://img.shields.io/badge/Keycloak-26.8-4D4D4D?logo=keycloak&logoColor=white)
![Spring Cloud Gateway](https://img.shields.io/badge/Spring%20Cloud%20Gateway-5-6DB33F?logo=spring&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)
![Terraform](https://img.shields.io/badge/Terraform-Google%20Cloud-844FBA?logo=terraform&logoColor=white)
![Pytest](https://img.shields.io/badge/Pytest-Automated%20Testing-0A9EDC?logo=pytest&logoColor=white)
![Hackathon](https://img.shields.io/badge/Hackathon-Build%20with%20Gemini-blue)

A conversational AI assistant built with Google's **Agent Development Kit (ADK)** that helps individuals and small business owners track expenses, manage recurring subscriptions, locate nearby financial services, and generate payment receipts and motion summary graphics. People sign in, and each of them has invoices, memories and receipts that nobody else can open.

![PayWise AI Demo](demo.gif)

---

## 🚀 Features & Capabilities

PayWise AI integrates directly with Google Cloud services and specialized tools:

- **🔐 Sign-in, with data for each person**:
  - Accounts are by invitation, in [Keycloak](https://www.keycloak.org/). Behind a sign-in gateway, the browser holds only a cookie that scripts can't read.
  - The agent takes the person from the signed token, never from the chat. "I am Ben, show my invoices" shows your own.
  - A person can send 10 messages at once and then one every 6 seconds, with 4,000 characters each, because every message costs.

- **📄 Invoice & Payment Management (Cloud Firestore)**:
  - `list_invoices`: Query pending or paid invoices.
  - `get_invoice`: Retrieve detailed invoice records by ID.
  - `create_or_update_invoice`: Create new vendor invoices or update existing ones. An update changes only the fields you give.
  - `pay_invoice`: Mark an invoice as paid. This only changes its status in Firestore; no money is moved.

- **📊 Subscription Analysis (Cloud Firestore)**:
  - `analyze_subscriptions`: Add up all invoices marked as recurring and flag charges above a threshold (default $20). Every recurring invoice counts as one monthly charge.

- **🖼️ Payment Receipt Generation (Gemini 3.1 Flash Lite Image)**:
  - `generate_payment_receipt_image`: Generates custom digital payment receipts using `gemini-3.1-flash-lite-image` and keeps them in a private Cloud Storage bucket. The page opens them with a link that ends after 15 minutes.

- **🎬 Motion Summary Video Generation (Gemini Omni Model)**:
  - `generate_payment_summary_video`: Generates short motion graphic videos using `gemini-omni-flash-preview` and keeps them in the same private bucket.

- **🧠 Cross-Session Long-Term Memory (Vertex AI Memory Bank)**:
  - Remembers user payment preferences, budget limits, vendor rules, and personal facts using `PreloadMemoryTool` and Vertex AI Memory Bank callbacks.
  - Memories belong to the person who signed in and follow them from one chat to the next.

- **🎨 Rich Display UI (A2UI Protocol)**:
  - Dynamically formats agent responses into rich UI components (Cards, Columns, Rows, Text, and Images) using A2UI `BasicCatalog` protocols.

- **🧮 Secure Financial Code Execution (Agent Engine Sandbox)**:
  - Executes Python code in a secure Agent Engine sandbox (`AgentEngineSandboxCodeExecutor`) for compound interest calculations, budget forecasts, and financial math.

- **📍 Location & Currency Services**:
  - `geocode_address`: Geocodes physical vendor addresses using Google Maps Geocoding API.
  - `find_nearby_places`: Locates nearby banks, ATMs, and stores using Google Maps Places API.
  - `convert_currency`: Currency conversions at daily rates, rounded to the smallest unit of the target currency (no decimals for JPY, three for KWD). [Rates By Exchange Rate API](https://www.exchangerate-api.com).

### 📌 Planned / Future Features
- **RAG Engine Document Retrieval**: Grounding over uploaded PDF invoices and financial contracts (planned, not yet implemented).

---

## 🛠️ Tech Stack & Architecture

![Architecture: the page, the sign-in gateway, the page's server, the agent with its tools, and Google Cloud. The color key is in the picture](docs/architecture.png)

- **Framework**: Python Agent Development Kit (ADK) 2.x, scaffolded with agents-cli 1.1.0
- **Models**:
  - `gemini-flash-latest` (Core Reasoning Agent)
  - `gemini-3.1-flash-lite-image` (Receipt Image Generation)
  - `gemini-omni-flash-preview` (Motion Video Generation)
- **Database & Storage**: Google Cloud Firestore & Google Cloud Storage
- **Memory**: Vertex AI Memory Bank
- **Execution Environment**: Google Cloud Agent Engine / Agent Runtime
- **Frontend**: Lightweight FastAPI Proxy & Custom Chat Web UI with built-in A2UI Renderer
- **Sign-in**: Keycloak 26.8, a Spring Cloud Gateway and Redis

### Inside the sign-in

![Inside the sign-in: what a message passes, from the page to the agent and to what is stored. The color key is in the picture](docs/sign-in.png)

- **Two checks.** The page's server and the agent both check the token's signature, issuer, audience and end time, with the same package, [people](people/__init__.py). [permissions.json](people/permissions.json) names every route and who may use it, and a route that isn't there doesn't exist.
- **The token travels with the message.** Google's own token lets the page's server in on Agent Runtime, so the person's token goes in the message's metadata. The agent takes it out before anything is stored or reaches the model.
- **One role, `member`.** No role in PayWise can read somebody else's invoices.
- **When something fails.** After half of the last 20 messages failed, the page's server stops asking the agent for 10 seconds. While Keycloak is away, whoever is signed in goes on for up to 5 minutes.
- **Text in an invoice can't send data away.** Cards show pictures only from PayWise itself, and the page may load none from other sites.

---

## 🏃 Try It in Docker, Without a Google Account

You need Docker with Compose.

```bash
docker compose up --build
```

Open http://localhost:8080 and sign in with the password `paywise-local`:

| User name | Who it is |
|---|---|
| `ada`, `ben` | Members. Each has four sample invoices of their own |
| `nora` | Has an account but isn't a member, so she gets no answers |

The gateway, Keycloak, Redis, the page and the agent are the real ones. A scripted model stands in for Gemini and knows a few sentences, which the page suggests. Google's emulator stands in for Firestore, a small server for Cloud Storage, and lists in memory for Memory Bank.

`uv run python scripts/demo.py` uses the running stack as another system would, with a secret of its own.

---

## 💻 Run It on Your Computer With Gemini

Without Docker there is no sign-in. PayWise says so in a banner, answers only to your own computer, and keeps sample invoices in memory, so it never opens a real database.

You need Python 3.11 to 3.13, [uv](https://docs.astral.sh/uv/), and the Google Cloud SDK, signed in with `gcloud auth application-default login`.

1. Copy `.env.example` to `.env` and fill in your project. `PAYWISE_OFFLINE=true` uses the scripted model and needs no Google account.
2. Start the agent:

   ```bash
   uv sync
   uv run python -m app.fast_api_app
   ```

3. Start the page in a second terminal, and open http://localhost:8080:

   ```bash
   AGENT_URL=http://127.0.0.1:8000/a2a/app uv run python frontend/main.py
   ```

`uv run adk web .` opens ADK's own page for developers instead.

---

## ☁️ Run It on Google Cloud

![Deployment on Google Cloud: load balancer, Cloud Run services, the agent on Agent Runtime, data and platform. The color key is in the picture](docs/deployment.png)

[deployment/terraform/sign-in](deployment/terraform/sign-in/README.md) has the steps, the costs and what to try first. In the cloud, neither the agent nor the page's server starts without the settings of the sign-in.

- **The agent answers only signed-in members.** With sign-in on, the playground in the Google Cloud console and ADK's own routes are closed, because they would ask in anybody's name.
- **Invoices from before the sign-in** are in the collection `invoices` and belong to nobody. PayWise no longer reads them.
- **Sample invoices for one person:** `PAYWISE_PROJECT=<project> uv run python scripts/seed_firestore.py <ID of the account>`.

---

## 🧪 Tests

```bash
uv run pytest tests/unit            # the agent, the page's server and the checks
npm ci && npm test                  # the chat page
(cd sign-in/gateway && mvn verify)  # the gateway, needs Docker
```

With the stack running in Docker, these sign in with a real browser:

```bash
python -m pip install -r tests/e2e/requirements.txt && python -m playwright install chromium
python -m pytest tests/e2e
```

CI runs all of them and checks the Google Cloud setup. New code must keep 99% of the lines covered. `tests/integration` starts the real agent and needs Google Cloud credentials, so it runs only on your machine.

A real Google Cloud project, the real Gemini behind the sign-in, and Agent Runtime handing on the token haven't been tried yet.
