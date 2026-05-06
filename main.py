import json
import uuid
from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

app = FastAPI(title="Lean Proof Assistant API")

DB_FILE = "db.json"


# ─────────────────────────────────────────────
# Database helpers
# ─────────────────────────────────────────────

def load_db():
    try:
        with open(DB_FILE, "r") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        # Fallback if the file doesn't exist or is empty
        return {"theorems": {}, "proofs": {}, "axioms": {}}


def save_db(db):
    with open(DB_FILE, "w") as f:
        json.dump(db, f, indent=2)


# ─────────────────────────────────────────────
# Pydantic models
# ─────────────────────────────────────────────

class TheoremCreate(BaseModel):
    name: str
    statement: str
    namespace: str = ""
    tags: list[str] = Field(default_factory=list)


class TheoremUpdate(BaseModel):
    name: str
    statement: str
    namespace: str = ""
    tags: list[str] = Field(default_factory=list)


class TheoremPatch(BaseModel):
    name: str | None = None
    namespace: str | None = None
    tags: list[str] | None = None


class ProofCreate(BaseModel):
    tactic_script: str
    author: str = ""


class ProofPatch(BaseModel):
    tactic_script: str


class AxiomCreate(BaseModel):
    name: str
    statement: str
    namespace: str = ""


class AxiomUpdate(BaseModel):
    name: str
    statement: str
    namespace: str = ""


class VerifyRequest(BaseModel):
    statement: str
    tactic_script: str
    axioms: list[str] = Field(default_factory=list)


# ─────────────────────────────────────────────
# Verification helper
# ─────────────────────────────────────────────

def fake_verify(tactic_script: str):
    """
    Simulates Lean 4 verification.
    - If the tactic script contains 'sorry', it is considered invalid
      (in real Lean, 'sorry' is a placeholder that skips the proof).
    - Otherwise it is considered valid.
    Returns a dict with 'valid', 'errors', and 'goals_remaining'.
    """
    if "sorry" in tactic_script.lower():
        return {
            "valid": False,
            "errors": [
                {
                    "line": 1,
                    "column": tactic_script.lower().index("sorry"),
                    "message": "'sorry' found — proof is incomplete."
                }
            ],
            "goals_remaining": 1
        }
    return {
        "valid": True,
        "errors": [],
        "goals_remaining": 0
    }


# ─────────────────────────────────────────────
# THEOREMS
# ─────────────────────────────────────────────

@app.get("/theorems")
def list_theorems(namespace: str | None = None, tag: str | None = None, limit: int = 20, offset: int = 0):
    db = load_db()
    results = list(db["theorems"].values())

    if namespace:
        results = [t for t in results if t["namespace"] == namespace]
    if tag:
        results = [t for t in results if tag in t["tags"]]

    return results[offset: offset + limit]


@app.get("/theorems/{theorem_id}")
def get_theorem(theorem_id: str):
    db = load_db()
    theorem = db["theorems"].get(theorem_id)
    if not theorem:
        raise HTTPException(status_code=404, detail="Theorem not found")
    return theorem


@app.post("/theorems", status_code=201)
def create_theorem(body: TheoremCreate):
    if not body.name or not body.statement:
        raise HTTPException(status_code=400, detail="'name' and 'statement' are required")

    db = load_db()
    theorem_id = str(uuid.uuid4())
    theorem = {
        "id": theorem_id,
        "name": body.name,
        "statement": body.statement,
        "namespace": body.namespace,
        "tags": body.tags,
        "status": "unproved",
        "proof": None,
        "axioms": [],
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    db["theorems"][theorem_id] = theorem
    save_db(db)
    return theorem


@app.put("/theorems/{theorem_id}")
def replace_theorem(theorem_id: str, body: TheoremUpdate):
    db = load_db()
    if theorem_id not in db["theorems"]:
        raise HTTPException(status_code=404, detail="Theorem not found")

    if not body.name or not body.statement:
        raise HTTPException(status_code=400, detail="'name' and 'statement' are required")

    existing = db["theorems"][theorem_id]
    statement_changed = existing["statement"] != body.statement

    existing["name"] = body.name
    existing["statement"] = body.statement
    existing["namespace"] = body.namespace
    existing["tags"] = body.tags

    # If statement changed, reset proof status
    if statement_changed:
        existing["status"] = "unproved"
        existing["proof"] = None

    save_db(db)
    return existing


@app.patch("/theorems/{theorem_id}")
def patch_theorem(theorem_id: str, body: TheoremPatch):
    db = load_db()
    if theorem_id not in db["theorems"]:
        raise HTTPException(status_code=404, detail="Theorem not found")

    theorem = db["theorems"][theorem_id]

    if body.name is not None:
        theorem["name"] = body.name
    if body.namespace is not None:
        theorem["namespace"] = body.namespace
    if body.tags is not None:
        theorem["tags"] = body.tags

    save_db(db)
    return theorem


@app.delete("/theorems/{theorem_id}", status_code=204)
def delete_theorem(theorem_id: str):
    db = load_db()
    if theorem_id not in db["theorems"]:
        raise HTTPException(status_code=404, detail="Theorem not found")

    # Delete theorem
    del db["theorems"][theorem_id]

    # Cascade delete all proofs that belong to this theorem
    proofs_to_delete = [
        pid for pid, p in db["proofs"].items()
        if p["theorem_id"] == theorem_id
    ]
    for pid in proofs_to_delete:
        del db["proofs"][pid]

    save_db(db)


# ─────────────────────────────────────────────
# PROOFS
# ─────────────────────────────────────────────

@app.get("/theorems/{theorem_id}/proofs")
def list_proofs(theorem_id: str, status: str | None = None):
    db = load_db()
    if theorem_id not in db["theorems"]:
        raise HTTPException(status_code=404, detail="Theorem not found")

    results = [
        p for p in db["proofs"].values()
        if p["theorem_id"] == theorem_id
    ]

    if status:
        results = [p for p in results if p["status"] == status]

    return results


@app.post("/theorems/{theorem_id}/proofs", status_code=201)
def submit_proof(theorem_id: str, body: ProofCreate):
    db = load_db()
    if theorem_id not in db["theorems"]:
        raise HTTPException(status_code=404, detail="Theorem not found")

    if not body.tactic_script:
        raise HTTPException(status_code=400, detail="'tactic_script' is required")

    verification = fake_verify(body.tactic_script)

    proof_id = str(uuid.uuid4())
    proof = {
        "proof_id": proof_id,
        "theorem_id": theorem_id,
        "tactic_script": body.tactic_script,
        "author": body.author,
        "status": "valid" if verification["valid"] else "invalid",
        "errors": verification["errors"],
        "submitted_at": datetime.now(timezone.utc).isoformat()
    }
    db["proofs"][proof_id] = proof

    # If valid, update the theorem status and store the proof
    if verification["valid"]:
        db["theorems"][theorem_id]["status"] = "proved"
        db["theorems"][theorem_id]["proof"] = proof_id

    save_db(db)
    return proof


@app.patch("/theorems/{theorem_id}/proofs/{proof_id}")
def revise_proof(theorem_id: str, proof_id: str, body: ProofPatch):
    db = load_db()
    if theorem_id not in db["theorems"]:
        raise HTTPException(status_code=404, detail="Theorem not found")
    if proof_id not in db["proofs"]:
        raise HTTPException(status_code=404, detail="Proof not found")
    if db["proofs"][proof_id]["theorem_id"] != theorem_id:
        raise HTTPException(status_code=400, detail="Proof does not belong to this theorem")

    if not body.tactic_script:
        raise HTTPException(status_code=400, detail="'tactic_script' is required")

    verification = fake_verify(body.tactic_script)
    proof = db["proofs"][proof_id]
    proof["tactic_script"] = body.tactic_script
    proof["status"] = "valid" if verification["valid"] else "invalid"
    proof["errors"] = verification["errors"]

    # Update theorem status based on new result
    if verification["valid"]:
        db["theorems"][theorem_id]["status"] = "proved"
        db["theorems"][theorem_id]["proof"] = proof_id
    else:
        # If this was the accepted proof and it's now invalid, reset theorem
        if db["theorems"][theorem_id]["proof"] == proof_id:
            db["theorems"][theorem_id]["status"] = "unproved"
            db["theorems"][theorem_id]["proof"] = None

    save_db(db)
    return proof


@app.delete("/theorems/{theorem_id}/proofs/{proof_id}", status_code=204)
def delete_proof(theorem_id: str, proof_id: str):
    db = load_db()
    if theorem_id not in db["theorems"]:
        raise HTTPException(status_code=404, detail="Theorem not found")
    if proof_id not in db["proofs"]:
        raise HTTPException(status_code=404, detail="Proof not found")
    if db["proofs"][proof_id]["theorem_id"] != theorem_id:
        raise HTTPException(status_code=400, detail="Proof does not belong to this theorem")

    # If this was the accepted proof, reset theorem to unproved
    if db["theorems"][theorem_id]["proof"] == proof_id:
        db["theorems"][theorem_id]["status"] = "unproved"
        db["theorems"][theorem_id]["proof"] = None

    del db["proofs"][proof_id]
    save_db(db)


# ─────────────────────────────────────────────
# AXIOMS
# ─────────────────────────────────────────────

@app.get("/axioms")
def list_axioms(namespace: str | None = None):
    db = load_db()
    results = list(db["axioms"].values())
    if namespace:
        results = [a for a in results if a["namespace"] == namespace]
    return results


@app.post("/axioms", status_code=201)
def create_axiom(body: AxiomCreate):
    if not body.name or not body.statement:
        raise HTTPException(status_code=400, detail="'name' and 'statement' are required")

    db = load_db()
    axiom_id = str(uuid.uuid4())
    axiom = {
        "id": axiom_id,
        "name": body.name,
        "statement": body.statement,
        "namespace": body.namespace,
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    db["axioms"][axiom_id] = axiom
    save_db(db)
    return axiom


@app.put("/axioms/{axiom_id}")
def replace_axiom(axiom_id: str, body: AxiomUpdate):
    db = load_db()
    if axiom_id not in db["axioms"]:
        raise HTTPException(status_code=404, detail="Axiom not found")

    if not body.name or not body.statement:
        raise HTTPException(status_code=400, detail="'name' and 'statement' are required")

    axiom = db["axioms"][axiom_id]
    axiom["name"] = body.name
    axiom["statement"] = body.statement
    axiom["namespace"] = body.namespace

    # Re-flag all theorems that use this axiom for re-verification
    for theorem in db["theorems"].values():
        if axiom_id in theorem.get("axioms", []):
            theorem["status"] = "unproved"
            theorem["proof"] = None

    save_db(db)
    return axiom


@app.delete("/axioms/{axiom_id}", status_code=204)
def delete_axiom(axiom_id: str):
    db = load_db()
    if axiom_id not in db["axioms"]:
        raise HTTPException(status_code=404, detail="Axiom not found")

    # Check if any theorem still depends on this axiom
    in_use = any(
        axiom_id in t.get("axioms", [])
        for t in db["theorems"].values()
    )
    if in_use:
        raise HTTPException(
            status_code=409,
            detail="Cannot delete axiom — one or more theorems still depend on it"
        )

    del db["axioms"][axiom_id]
    save_db(db)


# ─────────────────────────────────────────────
# VERIFICATION (stateless dry-run)
# ─────────────────────────────────────────────

@app.post("/verify")
def verify(body: VerifyRequest):
    if not body.statement or not body.tactic_script:
        raise HTTPException(
            status_code=400,
            detail="'statement' and 'tactic_script' are required"
        )

    # Optionally check that all provided axiom IDs actually exist
    if body.axioms:
        db = load_db()
        for axiom_id in body.axioms:
            if axiom_id not in db["axioms"]:
                raise HTTPException(
                    status_code=404,
                    detail=f"Axiom '{axiom_id}' not found"
                )

    result = fake_verify(body.tactic_script)
    return result