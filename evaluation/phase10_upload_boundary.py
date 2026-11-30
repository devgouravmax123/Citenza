"""Exercise an inert near-limit PDF and an oversized transfer against the local candidate."""
from argparse import ArgumentParser
import json
from pathlib import Path
from random import Random
from time import monotonic, sleep

import fitz
from httpx import Client

LIMIT = 10 * 1024 * 1024
SOURCE = "The synthetic tide recorder stores calibration runs for 28 days."


def fixture():
    with fitz.open() as document:
        page = document.new_page()
        page.insert_textbox(fitz.Rect(55, 60, 552, 200), SOURCE + " This local benchmark uses an inert synthetic thumbnail.")
        width, height = 1900, 1800
        bitmap = fitz.Pixmap(fitz.csRGB, width, height, Random(1971).randbytes(width * height * 3), False)
        page.insert_image(fitz.Rect(55, 210, 540, 700), pixmap=bitmap)
        data = document.tobytes(deflate=False)
    assert LIMIT * .95 < len(data) < LIMIT
    return data


def measure(client):
    guest = client.post("/guest/session")
    assert guest.status_code == 201
    client.headers["Authorization"] = "Bearer " + guest.json()["token"]
    try:
        collection = client.post("/guest/collections", json={"name": "Synthetic upload boundary"})
        assert collection.status_code == 201
        data = {"collection_id": collection.json()["id"], "title": "Synthetic tide recorder"}
        pdf = fixture()
        oversized = pdf + b" " * (LIMIT - len(pdf) + 1)
        rejected = client.post("/guest/upload", data=data, files={"file": ("too-large.pdf", oversized, "application/pdf")})
        assert rejected.status_code == 413
        assert client.get("/guest/documents").json() == []

        start = monotonic()
        accepted = client.post("/guest/upload", data=data, files={"file": ("recorder.pdf", pdf, "application/pdf")})
        assert accepted.status_code == 202
        for _ in range(90):
            documents = client.get("/guest/documents").json()
            if len(documents) == 1 and documents[0]["is_published"]:
                break
            sleep(1)
        else:
            raise AssertionError("Near-limit PDF did not finish indexing.")
        ready_ms = round((monotonic() - start) * 1000)
        reply = client.post("/query", json={"collection_id": data["collection_id"],
                                           "query": "How long are synthetic tide recorder calibration runs stored?"})
        assert reply.status_code == 200 and any(SOURCE in x["excerpt_text"] for x in reply.json()["verified_excerpts"])
        return {"accepted_bytes": len(pdf), "rejected_bytes": len(oversized), "rejected_status": rejected.status_code,
                "ready_ms": ready_ms, "verified_evidence": True}
    finally:
        assert client.post("/guest/session/terminate").status_code == 200


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with Client(base_url="http://127.0.0.1:8195/api/v1", timeout=25, trust_env=False) as api:
        result = measure(api)
    with args.output.open("x", encoding="utf-8") as target:
        json.dump(result, target, indent=2)
    print(json.dumps(result))
