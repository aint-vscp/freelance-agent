# Freelance Auto-Agent

A local-first Windows automation tool for managing client workflows using a local LLM (Ollama).

## Features

- **Local LLM Integration**: Uses Ollama for private, offline AI processing
- **Document Generation**: Fill professional templates with AI-generated content
- **Email Automation**: Monitor inbox and draft responses automatically
- **Smart Scheduling**: Detect meeting requests and manage availability
- **Desktop Notifications**: Stay informed with Windows notifications

## Quick Start

### Prerequisites

1. **Python 3.11+** installed
2. **Ollama** installed (the app will guide you through this)

### Installation

```bash
# Clone the repository
git clone https://github.com/yourusername/freelance-agent.git
cd freelance-agent

# Create virtual environment
python -m venv venv
venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Run the application
python main.py
```

### Building the Executable

```bash
# Install PyInstaller
pip install pyinstaller

# Build the executable
pyinstaller freelance_agent.spec

# The executable will be in dist/FreelanceAutoAgent.exe
```

## Project Structure

```
freelance-agent/
├── main.py                 # Application entry point
├── requirements.txt        # Python dependencies
├── freelance_agent.spec    # PyInstaller configuration
├── src/
│   ├── __init__.py
│   ├── config/
│   │   ├── __init__.py
│   │   └── settings.py     # Application settings & secure storage
│   ├── core/
│   │   ├── __init__.py
│   │   ├── brain.py        # LocalBrain LLM wrapper
│   │   └── template_parser.py  # Document template engine
│   ├── email/
│   │   ├── __init__.py
│   │   └── handler.py      # IMAP/SMTP email client
│   ├── onboarding/
│   │   ├── __init__.py
│   │   └── wizard.py       # First-run setup wizard
│   ├── scheduler/
│   │   ├── __init__.py
│   │   └── worker.py       # Background task scheduler
│   └── gui/
│       ├── __init__.py
│       └── app.py          # CustomTkinter GUI
```

## First-Run Onboarding

When you first launch the application, the onboarding wizard will guide you through:

1. **System Check**: Verify your system meets requirements
2. **Ollama Setup**: Install Ollama if not present
3. **Model Download**: Pull the recommended LLM model based on your RAM
4. **Template Import**: Upload your existing document templates
5. **Email Configuration**: Set up IMAP/SMTP for email monitoring
6. **Fallback API** (Optional): Configure OpenAI as a backup

## Template System

### Supported Placeholders

The template parser recognizes these placeholder formats:
- `{{placeholder}}`
- `[[placeholder]]`
- `<<placeholder>>`
- `${placeholder}`
- `__PLACEHOLDER__`

### Example Template

Create a Word document with placeholders:

```
SERVICE AGREEMENT

This agreement is made between {{Company_Name}} ("Provider") and {{Client_Name}} ("Client") on {{Date}}.

SCOPE OF WORK:
{{Scope_Description}}

COMPENSATION:
The Client agrees to pay {{Total_Amount}} for the services described above.

Signed:
__________________________
{{Client_Name}}
Date: {{Signature_Date}}
```

## Configuration

Settings are stored in `%LOCALAPPDATA%\FreelanceAutoAgent\`:
- `settings.json`: Application configuration
- `templates/`: Imported document templates
- `generated/`: Output documents
- `data/`: Calendar and email state

Credentials (email password, API keys) are stored securely using Windows Credential Manager.

## API Reference

### LocalBrain

```python
from src.core.brain import LocalBrain

brain = LocalBrain()
await brain.initialize()

response = await brain.think(
    prompt="Generate a project proposal for a website redesign",
    task_type="document_generation",
    temperature=0.7,
)
print(response.content)
```

### TemplateParser

```python
from src.core.template_parser import TemplateParser, OutputFormat

parser = TemplateParser()

# Analyze a template
fields = parser.get_required_fields("Contract_Template.docx")
print(f"Required fields: {fields}")

# Fill and generate document
output_path = parser.fill_template(
    template_path="Contract_Template.docx",
    data={
        "Client_Name": "Acme Corp",
        "Date": "2026-02-04",
        "Total_Amount": "$5,000",
    },
    output_format=OutputFormat.PDF,
)
print(f"Generated: {output_path}")
```

### EmailClient

```python
from src.email.handler import EmailClient, EmailAnalyzer

client = EmailClient()
emails = client.fetch_unread(limit=10)

analyzer = EmailAnalyzer()
for email in emails:
    intent = await analyzer.analyze_email(email)
    if intent.intent_type == "meeting_request":
        print(f"Meeting requested by {email.sender}")
```

## License

MIT License - See LICENSE file for details.
