# Patient-identifier guard for Claude Code

A small local script that stops patient identifiers before they reach the model.

## What it does

- Checks every prompt before it is sent. If it finds an identifier, the prompt is not sent and you see which kinds were found.
- Checks text files before Claude opens them, and text files attached with `@path`.
- `python3 phi_guard.py --redact file.txt` prints a copy with placeholders such as `[NAME]` and `[CPF]`.

It runs on your computer only. It sends nothing anywhere and keeps no log.

## What it catches

| Identifier | How |
|---|---|
| CPF | pattern plus check digits, so ordinary 11-digit numbers are not flagged |
| CNS (SUS card) | 15 digits plus checksum |
| RG, medical record number | when written after a label (RG, Prontuário, MRN) |
| Date of birth | when written after a label (Data de nascimento, DN, DOB). Other dates are left alone |
| Name | after a label (Paciente:, Nome:, Patient:) or if listed in `patients.txt` |
| Email, Brazilian phone numbers | pattern |

## What it does not catch

- A name in free text with no label, unless it is in `patients.txt`.
- Identifiers in images, scanned PDFs and other non-text files.
- A blocked prompt is not sent to the model, but Claude Code can still keep it in its own history on your computer.

## Install

1. Copy `phi_guard.py` to `.claude/hooks/` in your project.
2. Merge `settings.example.json` into `.claude/settings.json`.
3. Optional: put one patient name per line in `.claude/hooks/patients.txt`. Keep that file out of any shared folder or repository.

## Tested

Claude Code 2.1.355, with fictional data only (`samples/`):

| Case | Result |
|---|---|
| Prompt with a labelled name and a CPF | blocked, not sent |
| Prompt with no identifiers (contains an ordinary date) | sent |
| Claude asked to read a file with identifiers | read blocked, Claude reported why |
| Claude asked to read a de-identified file | read normally |
| `@file` attachment with identifiers | blocked, not sent |
| `@file` attachment, de-identified | sent |
| Name from `patients.txt`, typed without accents or capitals | blocked |
| Free-text name, no label, not on the list | not caught (known limit) |
