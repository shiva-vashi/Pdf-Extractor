# Security policy

> Last updated: 2026-12-10

## Supported versions

Only the latest commit on `main` receives security fixes.

## Reporting a vulnerability

Please do **not** open a public issue. Report it privately through GitHub:
[Security → Report a vulnerability](https://github.com/shiva-vashi/Pdf-Extractor/security/advisories/new).

Include the affected file or command, steps to reproduce (a sample PDF if one is needed), and the impact you
expect. You can expect an acknowledgement within 7 days and a status update at least every 14 days until the
report is resolved.

## Scope

Pdf Extractor reads local PDF files and, when the LLM chooser is enabled, calls a local Ollama server. Reports
about crafted PDFs that crash or hang the extractors, unsafe output paths, or the handling of the Ollama response
are in scope. Vulnerabilities in PyMuPDF, pdfplumber or pypdf themselves belong to those projects.
