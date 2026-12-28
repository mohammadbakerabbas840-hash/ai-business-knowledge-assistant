

**Version 1.0 local candidate, 27 December 2026. Public release is on hold.** Use the [strict installation guide](DEPLOYMENT.md), [system boundaries](ARCHITECTURE.md), [acceptance evidence and release gates](PHASE-G-ACCEPTANCE.md) and [manual checklist](ACCESSIBILITY-CHECKLIST.md). Existing demo URLs, hosting diagrams and historical project checkboxes below refer to earlier environments. They do not attest to this candidate.

# AI Business Knowledge Assistant

An AI-powered enterprise knowledge management platform designed to help organizations analyze documents, retrieve information, generate business insights, and collaborate securely.

## 🚀 Live Demo

[Launch AI Business Knowledge Assistant](YOUR_VERCEL_URL)

> Public Beta — Under active development.
> Please use fictional documents for testing.

## 🛠️ Technology Stack

![Next.js](https://img.shields.io/badge/Next.js-black?logo=next.js)
![Laravel](https://img.shields.io/badge/Laravel-red?logo=laravel&logoColor=white)
![Python](https://img.shields.io/badge/Python-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?logo=postgresql&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white)
![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?logo=typescript&logoColor=white)

## ✨ Key Features

### AI-Powered Knowledge Assistant

- Retrieval-Augmented Generation (RAG)
- Intelligent document-based question answering
- OpenAI and Google Gemini integration support
- Real-time streaming responses
- Source citations and evidence-based answers
- Conversation history and contextual follow-up questions
- Hallucination prevention mechanisms
- Multilingual document processing

### Document Management

- PDF, DOCX, TXT, CSV, XLSX, and PowerPoint processing
- English and Arabic OCR
- Automatic document indexing
- Enterprise knowledge search
- Document comparison
- Document version management
- Document previews and metadata management
- Background processing and indexing retries

### Business Intelligence

- Spreadsheet analytics
- Financial data analysis
- Business report generation
- Executive summaries
- Data visualization and report exports
- AI-powered business insights
- Usage and performance analytics

### Enterprise Collaboration

- Organization and workspace management
- Role-based access control
- Document access permissions
- Conversation sharing
- Threaded discussions
- User mentions
- Review and approval workflows
- Notification inbox and preferences

### Security and Reliability

- Laravel Sanctum authentication
- Workspace-level data isolation
- Internal service authentication
- API rate limiting
- Daily workspace request limits
- Prompt injection screening
- Background queue processing
- Scheduled maintenance tasks
- Health and readiness monitoring
- AI usage and cost tracking

## 🏗️ System Architecture

```mermaid
flowchart TD
    User[User] --> Frontend[Next.js Frontend]
    Frontend --> Backend[Laravel REST API]
    Backend --> Database[(PostgreSQL)]
    Backend --> Worker[Queue Worker]
    Backend --> AI[FastAPI AI Service]
    Worker --> AI
    AI --> RAG[RAG Retrieval Engine]
    AI --> Parser[Document Processing and OCR]
    AI --> OpenAI[OpenAI]
    AI --> Gemini[Google Gemini]
```

## ☁️ Deployment

| Component | Technology | Hosting |
|---|---|---|
| Frontend | Next.js | Vercel |
| Backend | Laravel | Render |
| AI Service | FastAPI | Render |
| Database | PostgreSQL | Neon |
| Background Jobs | Laravel Queue | Render |
| Process Management | Supervisor | Render |
| Containerization | Docker | Render |
| Version Control | Git | GitHub |

## 📁 Project Structure

```text
AI-Business-Knowledge-Assistant/
├── frontend/
│   └── Next.js application
├── backend/
│   ├── app/
│   ├── config/
│   ├── database/
│   ├── routes/
│   ├── Dockerfile
│   └── supervisord.conf
├── ai-service/
│   ├── main.py
│   ├── provider_config.py
│   ├── retrieval.py
│   ├── documents.py
│   ├── spreadsheet_analytics.py
│   ├── parser_worker.py
│   └── Dockerfile
└── README.md
```

## ⚙️ Environment Configuration

The application uses environment variables to configure:

- PostgreSQL database connectivity
- Laravel application security
- Internal AI service authentication
- OpenAI and Gemini credentials
- AI model selection
- Retrieval and embedding configuration
- Workspace usage limits
- Background job processing

Never commit API keys, passwords, private tokens,
or production environment files to version control.

## 🧪 Testing and Quality Assurance

The project includes automated testing and verification for:

- REST API functionality
- Authentication and authorization
- RAG retrieval accuracy
- Citation correctness
- Document extraction and indexing
- Spreadsheet calculations
- Workspace data isolation
- AI provider error handling
- Background job processing
- Streaming response behavior

## 📊 Project Status

### Completed Milestones

- [x] Frontend deployment
- [x] Laravel backend deployment
- [x] PostgreSQL database integration
- [x] FastAPI service deployment
- [x] Authentication
- [x] Background queue worker
- [x] Scheduler startup
- [x] Document indexing
- [x] Knowledge retrieval
- [x] Source citations
- [x] Custom AI questions
- [x] Service health and readiness checks

### Upcoming Milestones

- [ ] Persistent document storage
- [ ] Persistent vector storage
- [ ] Full hosted OpenAI and Gemini verification
- [ ] Complete online feature acceptance testing
- [ ] Production security hardening
- [ ] Production monitoring and alerting
- [ ] Backup and disaster recovery verification
- [ ] Complete accessibility and RTL verification

## ⚠️ Demo Limitations

The application currently runs on free-tier cloud
infrastructure.

- Services may experience cold starts.
- Uploaded files and indexes may not survive restarts.
- AI provider availability depends on configuration.
- Some advanced features require further hosted testing.

The application is currently a functional online
prototype and is not yet qualified for production use.

## 🎯 Project Objective

To build a scalable, secure, and intelligent business
knowledge platform that combines modern full-stack
development with large language models, retrieval
systems, document processing, and enterprise
collaboration.

## 👨‍💻 Author

**Mohammad Baker Abbas**

Software Developer | Full-Stack Development |
AI Engineering

## 🙏 Acknowledgements

Built using Laravel, Next.js, FastAPI, PostgreSQL,
OpenAI, Google Gemini, and other open-source technologies.
