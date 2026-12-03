# Ora Delivery Intelligence

A platform that shows which parts of a software project depend on too few people and which tasks
are likely to overrun, with plain-language reasons. Built step by step as a capstone project.

## Quick start (Step 1)

1. Copy `.env.example` to `.env`.
2. Start the database and test mailbox: `docker compose up -d`
3. Create a virtual environment and install packages (see `docs/` or the Step 1 guide).
4. From the `backend` folder run: `uvicorn app.main:app --reload`
5. Open http://localhost:8000/health and http://localhost:8000/docs
6. Run the tests from the `backend` folder: `pytest`

## Security rules for this repository
- Never commit `.env` or real data.
- Developer names are replaced by codes before analysis; only metadata is processed.
