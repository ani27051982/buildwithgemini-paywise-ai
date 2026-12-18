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
![Cloud Run](https://img.shields.io/badge/Cloud%20Run-Deploy-4285F4?logo=googlecloud&logoColor=white)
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
  - `create_or_update_invoice`: Create new vendor invoices or update existing ones.
  - `pay_invoice`: Process invoice payments and update payment status.

- **📊 Subscription Analysis (Cloud Firestore)**:
  - `analyze_subscriptions`: Analyze active recurring subscriptions and flag charges exceeding custom thresholds (default $20).

- **🖼️ Payment Receipt Generation (Gemini 3.1 Flash Lite Image)**:
  - `generate_payment_receipt_image`: Generates custom digital payment receipts using `gemini-3.1-flash-lite-image`, saves artifacts to the agent playground, and uploads public image assets to Google Cloud Storage.

- **🎬 Motion Summary Video Generation (Gemini Omni Model)**:
  - `generate_payment_summary_video`: Generates short motion graphic videos using `gemini-omni-flash-preview`, saves artifacts to the agent playground, and publishes public MP4 assets to Google Cloud Storage.

- **🧠 Cross-Session Long-Term Memory (Vertex AI Memory Bank)**:
  - Remembers user payment preferences, budget limits, vendor rules, and personal facts across chat sessions using `PreloadMemoryTool` and Vertex AI Memory Bank callbacks.

- **🎨 Rich Display UI (A2UI Protocol)**:
  - Dynamically formats agent responses into rich UI components (Cards, Columns, Rows, Text, and Images) using A2UI `BasicCatalog` protocols.

- **🧮 Secure Financial Code Execution (Agent Engine Sandbox)**:
  - Executes Python code in a secure Agent Engine sandbox (`AgentEngineSandboxCodeExecutor`) for compound interest calculations, budget forecasts, and financial math.

- **📍 Location & Currency Services**:
  - `geocode_address`: Geocodes physical vendor addresses using Google Maps Geocoding API.
  - `find_nearby_places`: Locates nearby banks, ATMs, and stores using Google Maps Places API.
  - `convert_currency`: Real-time foreign exchange currency conversions.

### 📌 Planned / Future Features
- **RAG Engine Document Retrieval**: Grounding over uploaded PDF invoices and financial contracts (planned, not yet implemented).

---

## 🛠️ Tech Stack & Architecture

- **Framework**: Python Agent Development Kit (ADK) `v1.1.0`
- **Models**:
  - `gemini-flash-latest` (Core Reasoning Agent)
  - `gemini-3.1-flash-lite-image` (Receipt Image Generation)
  - `gemini-omni-flash-preview` (Motion Video Generation)
- **Database & Storage**: Google Cloud Firestore & Google Cloud Storage
- **Memory**: Vertex AI Memory Bank
- **Execution Environment**: Google Cloud Agent Engine / Agent Runtime & Cloud Run
- **Frontend**: Lightweight FastAPI Proxy & Custom Chat Web UI with built-in A2UI Renderer

---

## 🏃 Local Setup & Running Instructions

### Prerequisites
- Python 3.10+
- Node.js 18+
- Google Cloud SDK (`gcloud`) logged in with active project permissions

### 1. Environment Setup
Clone the repository and set up environment variables in `.env`:

```bash
GOOGLE_GENAI_USE_VERTEXAI=true
GOOGLE_MAPS_API_KEY=your_google_maps_api_key
```

### 2. Install Agent Dependencies
Install Python dependencies for the agent application:

```bash
pip install -r app/requirements.txt
```

### 3. Install Frontend Proxy Dependencies
Navigate to the `frontend/` directory and install Node.js dependencies:

```bash
cd frontend
npm install
```

### 4. Run the Agent Application Locally

Start the local agent dev web UI:

```bash
adk web app/agent.py
```

### 5. Run the Chat Frontend Proxy Locally

Set your environment variables and start the FastAPI proxy server:

```bash
cd frontend
AGENT_ENGINE_RESOURCE_NAME="projects/<project-number>/locations/<region>/reasoningEngines/<engine-id>" \
AGENT_DIRECTORY="app" \
npm start
```

Open your web browser and navigate to `http://localhost:8080` (or your configured local host port) to interact with PayWise AI!
