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
![Terraform](https://img.shields.io/badge/Terraform-Google%20Cloud-844FBA?logo=terraform&logoColor=white)
![Pytest](https://img.shields.io/badge/Pytest-Automated%20Testing-0A9EDC?logo=pytest&logoColor=white)
![Hackathon](https://img.shields.io/badge/Hackathon-Build%20with%20Gemini-blue)

A conversational AI assistant built with Google's **Agent Development Kit (ADK)** that helps individuals and small business owners track expenses, manage recurring subscriptions, locate nearby financial services, and generate payment receipts and motion summary graphics.

![PayWise AI Demo](demo.gif)

---

## 🚀 Features & Capabilities

PayWise AI integrates directly with Google Cloud services and specialized tools:

- **📄 Invoice & Payment Management (Cloud Firestore)**:
  - `list_invoices`: Query pending or paid invoices.
  - `get_invoice`: Retrieve detailed invoice records by ID.
  - `create_or_update_invoice`: Create new vendor invoices or update existing ones. An update changes only the fields you give.
  - `pay_invoice`: Mark an invoice as paid. This only changes its status in Firestore; no money is moved.

- **📊 Subscription Analysis (Cloud Firestore)**:
  - `analyze_subscriptions`: Add up all invoices marked as recurring and flag charges above a threshold (default $20). Every recurring invoice counts as one monthly charge.

- **🖼️ Payment Receipt Generation (Gemini 3.1 Flash Lite Image)**:
  - `generate_payment_receipt_image`: Generates custom digital payment receipts using `gemini-3.1-flash-lite-image`, saves artifacts to the agent playground, and uploads public image assets to Google Cloud Storage.

- **🎬 Motion Summary Video Generation (Gemini Omni Model)**:
  - `generate_payment_summary_video`: Generates short motion graphic videos using `gemini-omni-flash-preview`, saves artifacts to the agent playground, and publishes public MP4 assets to Google Cloud Storage.

- **🧠 Cross-Session Long-Term Memory (Vertex AI Memory Bank)**:
  - Remembers user payment preferences, budget limits, vendor rules, and personal facts using `PreloadMemoryTool` and Vertex AI Memory Bank callbacks.
  - Memories belong to a user ID, so they carry over between sessions when the caller sends one (for example in the console playground). The web chat has no sign-in: there, each conversation counts as its own user and starts without earlier memories.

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

- **Framework**: Python Agent Development Kit (ADK) 2.x, scaffolded with agents-cli 1.1.0
- **Models**:
  - `gemini-flash-latest` (Core Reasoning Agent)
  - `gemini-3.1-flash-lite-image` (Receipt Image Generation)
  - `gemini-omni-flash-preview` (Motion Video Generation)
- **Database & Storage**: Google Cloud Firestore & Google Cloud Storage
- **Memory**: Vertex AI Memory Bank
- **Execution Environment**: Google Cloud Agent Engine / Agent Runtime
- **Frontend**: Lightweight FastAPI Proxy & Custom Chat Web UI with built-in A2UI Renderer

---

## 🏃 Local Setup & Running Instructions

### Prerequisites
- Python 3.11 to 3.13 and [uv](https://docs.astral.sh/uv/)
- Node.js 18+ (only for the chat UI tests)
- Google Cloud SDK (`gcloud`) with application default credentials: `gcloud auth application-default login`

### 1. Environment Setup
Clone the repository, copy `.env.example` to `.env` and fill in your own values:

```bash
GOOGLE_GENAI_USE_VERTEXAI=true
GOOGLE_CLOUD_PROJECT=your-gcp-project-id
GOOGLE_CLOUD_LOCATION=global
GOOGLE_MAPS_API_KEY=your_google_maps_api_key
```

The code still points at the temporary lab project it was built in. To run it in your own project, also change `PROJECT_ID`, `BUCKET_NAME` and `AGENT_ENGINE_RESOURCE_NAME` at the top of `app/agent.py` and `PROJECT_ID` in `scripts/seed_firestore.py`. The project needs a Firestore database and a Cloud Storage bucket with public read access.

### 2. Install Dependencies
Install the Python dependencies of the agent and the chat proxy:

```bash
uv sync
```

### 3. Load the Sample Invoices
Write four sample invoices to Firestore:

```bash
uv run python scripts/seed_firestore.py
```

### 4. Run the Agent Application Locally

Start the local agent dev web UI from the repository root:

```bash
uv run adk web .
```

Open `http://localhost:8000` and pick `app`. Sessions and memories stay on your machine here, not in Memory Bank.

### 5. Run the Chat Frontend Proxy Locally

The chat page talks to a deployed agent. Set your environment variables and start the FastAPI proxy server:

```bash
AGENT_ENGINE_RESOURCE_NAME="projects/<project-number>/locations/<region>/reasoningEngines/<engine-id>" \
AGENT_DIRECTORY="app" \
uv run python frontend/main.py
```

Open your web browser and navigate to `http://localhost:8080` (or the port set in `PORT`) to interact with PayWise AI!

The proxy has no sign-in and listens on all network interfaces. Anyone who can reach it can read, change and mark as paid every invoice, and use your Gemini quota. Put it behind a sign-in before you make it public.

### 6. Run the Tests

```bash
uv run pytest tests/unit
npm ci && npm test
```

CI runs these two suites. `tests/integration` starts the real agent and needs Google Cloud credentials, so it runs only on your machine.
