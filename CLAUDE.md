# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview
The task is to convert input graphic file with text and images or  pdf file that contains such graphics pages (for example scans of textbook pages)
into the standard pdf with extracted text and images preserving the layout of images and text in the input files or grapics opages .

## Key Architecture

## Commands

### Command-line options

## Configuration

## Log filenames

All gitignored / **never committed**.

## Important

- **Do not commit test folders**
- **Do not commit log folders**

## Development Rules

- Document all notable changes and git commits in `CHANGELOG.md`
- **Do not deploy**. Deployment is the user's action; only do it when the user explicitly instructs it for a specific change

## Testing

- anonymyze any committed output reports — **never commit real logins, usernames, real names, e-mails**.

## Working with Claude Code

- Don't pester the user. Never ask for confirmation on technical actions. The user provides the specifications and expects a result.
- Creating files, running tests, making commits, refactoring, choosing an approach—all of these are your decisions. Deploying to production is not (see Development Rules).
- Commit incrementally: generator/fix commits separately from fresh pipeline renders of the tracked output pages.

## Token & Activity Tracking
- After completing any major task, append a timestamped entry to `TOKEN_LOG.md` summarizing the model used, files modified, approximate prompt/output size, and remaining follow-up steps
- Note: Do not fabricate exact API token counts unless reading them from CLI JSON output or `/cost`.
