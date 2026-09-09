"""Backend API tests for Archive Nepal Digital Collections."""
import os
import uuid
import time
import pytest
import requests
from pymongo import MongoClient
from datetime import datetime, timezone, timedelta

BASE_URL = os.environ.get('REACT_APP_BACKEND_URL', '').rstrip('/')
# fallback to reading frontend env
if not BASE_URL:
    with open('/app/frontend/.env') as f:
        for line in f:
            if line.startswith('REACT_APP_BACKEND_URL='):
                BASE_URL = line.split('=', 1)[1].strip().rstrip('/')

MONGO_URL = os.environ.get('MONGO_URL', 'mongodb://localhost:27017')
DB_NAME = os.environ.get('DB_NAME', 'test_database')
API = f"{BASE_URL}/api"

mc = MongoClient(MONGO_URL)
db = mc[DB_NAME]


def _seed_user(is_admin=False, email=None):
    user_id = f"user_test_{uuid.uuid4().hex[:10]}"
    token = f"test_session_{uuid.uuid4().hex}"
    email = email or f"curator_{uuid.uuid4().hex[:6]}@example.com"
    if is_admin:
        email = "monish.singh@archivenepal.org"
    db.users.insert_one({
        "user_id": user_id, "email": email, "name": "Test User",
        "picture": "https://ui-avatars.com/api/?name=TU", "is_admin": is_admin,
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    db.user_sessions.insert_one({
        "user_id": user_id, "session_token": token,
        "expires_at": (datetime.now(timezone.utc) + timedelta(days=7)).isoformat(),
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    return user_id, token


@pytest.fixture(scope="module")
def curator():
    uid, tok = _seed_user(is_admin=False)
    yield {"user_id": uid, "token": tok, "headers": {"Authorization": f"Bearer {tok}"}}
    db.users.delete_one({"user_id": uid})
    db.user_sessions.delete_one({"session_token": tok})
    db.collections.delete_many({"owner_id": uid})


@pytest.fixture(scope="module")
def admin():
    # cleanup any existing admin
    existing = db.users.find_one({"email": "monish.singh@archivenepal.org"})
    if existing:
        db.user_sessions.delete_many({"user_id": existing["user_id"]})
        db.users.delete_one({"user_id": existing["user_id"]})
    uid, tok = _seed_user(is_admin=True)
    yield {"user_id": uid, "token": tok, "headers": {"Authorization": f"Bearer {tok}"}}
    db.users.delete_one({"user_id": uid})
    db.user_sessions.delete_one({"session_token": tok})


# --- Health / root ---
def test_root():
    r = requests.get(f"{API}/")
    assert r.status_code == 200


# --- Auth ---
def test_auth_me_unauth():
    r = requests.get(f"{API}/auth/me")
    assert r.status_code == 401


def test_auth_me_with_token(curator):
    r = requests.get(f"{API}/auth/me", headers=curator["headers"])
    assert r.status_code == 200
    data = r.json()
    assert data["user_id"] == curator["user_id"]
    assert data["is_admin"] is False


def test_auth_me_admin(admin):
    r = requests.get(f"{API}/auth/me", headers=admin["headers"])
    assert r.status_code == 200
    assert r.json()["is_admin"] is True


# --- Search proxy ---
def test_search_returns_results():
    r = requests.get(f"{API}/search", params={"q": "rana", "size": 5}, timeout=30)
    assert r.status_code == 200, r.text
    data = r.json()
    assert "results" in data
    if data["results"]:
        item = data["results"][0]
        for k in ("archive_id", "title", "image_url"):
            assert k in item


# --- Collections CRUD ---
def test_collection_full_flow(curator):
    h = curator["headers"]
    # create
    r = requests.post(f"{API}/collections", json={"title": "TEST_Board", "description": "d"}, headers=h)
    assert r.status_code == 200, r.text
    col = r.json()
    cid = col["id"]
    assert col["status"] == "draft"
    assert col["items"] == []

    # mine
    r = requests.get(f"{API}/collections/mine", headers=h)
    assert r.status_code == 200
    assert any(c["id"] == cid for c in r.json())

    # get
    r = requests.get(f"{API}/collections/{cid}", headers=h)
    assert r.status_code == 200

    # update
    r = requests.put(f"{API}/collections/{cid}", json={"title": "TEST_Board2"}, headers=h)
    assert r.status_code == 200
    assert r.json()["title"] == "TEST_Board2"

    # add item -> auto cover
    payload = {"archive_id": "arch_1", "title": "Img1", "image_url": "https://ex.com/1.jpg"}
    r = requests.post(f"{API}/collections/{cid}/items", json=payload, headers=h)
    assert r.status_code == 200
    doc = r.json()
    assert len(doc["items"]) == 1
    assert doc["cover_image"] == "https://ex.com/1.jpg"

    # duplicate
    r = requests.post(f"{API}/collections/{cid}/items", json=payload, headers=h)
    assert r.status_code == 400

    # submit
    r = requests.post(f"{API}/collections/{cid}/submit", headers=h)
    assert r.status_code == 200
    assert r.json()["status"] == "submitted"

    # delete
    r = requests.delete(f"{API}/collections/{cid}", headers=h)
    assert r.status_code == 200


def test_submit_empty_collection_rejected(curator):
    h = curator["headers"]
    r = requests.post(f"{API}/collections", json={"title": "TEST_Empty"}, headers=h)
    cid = r.json()["id"]
    r = requests.post(f"{API}/collections/{cid}/submit", headers=h)
    assert r.status_code == 400
    requests.delete(f"{API}/collections/{cid}", headers=h)


def test_max_25_items_enforced(curator):
    h = curator["headers"]
    r = requests.post(f"{API}/collections", json={"title": "TEST_Max"}, headers=h)
    cid = r.json()["id"]
    for i in range(25):
        r = requests.post(f"{API}/collections/{cid}/items",
                          json={"archive_id": f"a{i}", "image_url": f"https://ex.com/{i}.jpg"}, headers=h)
        assert r.status_code == 200, f"item {i}: {r.text}"
    r = requests.post(f"{API}/collections/{cid}/items",
                      json={"archive_id": "a26", "image_url": "https://ex.com/26.jpg"}, headers=h)
    assert r.status_code == 400
    requests.delete(f"{API}/collections/{cid}", headers=h)


def test_remove_item_updates_cover(curator):
    h = curator["headers"]
    r = requests.post(f"{API}/collections", json={"title": "TEST_Cover"}, headers=h)
    cid = r.json()["id"]
    r1 = requests.post(f"{API}/collections/{cid}/items",
                       json={"archive_id": "c1", "image_url": "https://ex.com/c1.jpg"}, headers=h)
    r2 = requests.post(f"{API}/collections/{cid}/items",
                       json={"archive_id": "c2", "image_url": "https://ex.com/c2.jpg"}, headers=h)
    doc = r2.json()
    assert doc["cover_image"] == "https://ex.com/c1.jpg"
    item1_id = doc["items"][0]["item_id"]
    r = requests.delete(f"{API}/collections/{cid}/items/{item1_id}", headers=h)
    assert r.status_code == 200
    assert r.json()["cover_image"] == "https://ex.com/c2.jpg"
    requests.delete(f"{API}/collections/{cid}", headers=h)


# --- Admin RBAC ---
def test_admin_endpoints_forbidden_for_curator(curator):
    r = requests.get(f"{API}/admin/collections", headers=curator["headers"])
    assert r.status_code == 403


def test_admin_full_flow(curator, admin):
    ch = curator["headers"]
    ah = admin["headers"]
    # curator creates + submits
    r = requests.post(f"{API}/collections", json={"title": "TEST_AdminFlow"}, headers=ch)
    cid = r.json()["id"]
    requests.post(f"{API}/collections/{cid}/items",
                  json={"archive_id": "af1", "image_url": "https://ex.com/af1.jpg"}, headers=ch)
    requests.post(f"{API}/collections/{cid}/submit", headers=ch)

    # admin lists submitted
    r = requests.get(f"{API}/admin/collections", params={"status": "submitted"}, headers=ah)
    assert r.status_code == 200
    assert any(c["id"] == cid for c in r.json())

    # reject
    r = requests.post(f"{API}/admin/collections/{cid}/reject", json={"note": "needs work"}, headers=ah)
    assert r.status_code == 200
    doc = r.json()
    assert doc["status"] == "rejected"
    assert doc["review_note"] == "needs work"

    # resubmit
    requests.post(f"{API}/collections/{cid}/submit", headers=ch)
    # approve
    r = requests.post(f"{API}/admin/collections/{cid}/approve", headers=ah)
    assert r.status_code == 200
    doc = r.json()
    assert doc["status"] == "published"
    assert doc["published_at"] is not None

    # public list should include it
    r = requests.get(f"{API}/public/collections")
    assert r.status_code == 200
    assert any(c["id"] == cid for c in r.json())

    # public detail
    r = requests.get(f"{API}/public/collections/{cid}")
    assert r.status_code == 200

    # unpublish
    r = requests.post(f"{API}/admin/collections/{cid}/unpublish", headers=ah)
    assert r.status_code == 200
    assert r.json()["status"] == "submitted"

    # public detail 404 after unpublish
    r = requests.get(f"{API}/public/collections/{cid}")
    assert r.status_code == 404

    requests.delete(f"{API}/collections/{cid}", headers=ch)


def test_public_nonexistent_404():
    r = requests.get(f"{API}/public/collections/does-not-exist")
    assert r.status_code == 404


# --- Iteration 2: Captions ---
def test_update_item_caption_and_persist(curator):
    h = curator["headers"]
    r = requests.post(f"{API}/collections", json={"title": "TEST_Caption"}, headers=h)
    cid = r.json()["id"]
    r = requests.post(f"{API}/collections/{cid}/items",
                     json={"archive_id": "cap1", "image_url": "https://ex.com/cap1.jpg"}, headers=h)
    item_id = r.json()["items"][0]["item_id"]

    r = requests.put(f"{API}/collections/{cid}/items/{item_id}",
                     json={"caption": "A lovely photo"}, headers=h)
    assert r.status_code == 200
    doc = r.json()
    assert doc["items"][0]["caption"] == "A lovely photo"

    # GET verify persistence
    r = requests.get(f"{API}/collections/{cid}", headers=h)
    assert r.json()["items"][0]["caption"] == "A lovely photo"

    # unknown item -> 404
    r = requests.put(f"{API}/collections/{cid}/items/does-not-exist",
                     json={"caption": "x"}, headers=h)
    assert r.status_code == 404

    requests.delete(f"{API}/collections/{cid}", headers=h)


# --- Iteration 2: Reorder ---
def test_reorder_items(curator):
    h = curator["headers"]
    r = requests.post(f"{API}/collections", json={"title": "TEST_Reorder"}, headers=h)
    cid = r.json()["id"]
    ids = []
    for i in range(3):
        r = requests.post(f"{API}/collections/{cid}/items",
                         json={"archive_id": f"r{i}", "image_url": f"https://ex.com/r{i}.jpg"}, headers=h)
        ids.append(r.json()["items"][-1]["item_id"])

    reversed_order = list(reversed(ids))
    r = requests.put(f"{API}/collections/{cid}/reorder", json={"order": reversed_order}, headers=h)
    assert r.status_code == 200
    doc = r.json()
    assert [it["item_id"] for it in doc["items"]] == reversed_order

    # GET verify persistence
    r = requests.get(f"{API}/collections/{cid}", headers=h)
    assert [it["item_id"] for it in r.json()["items"]] == reversed_order

    requests.delete(f"{API}/collections/{cid}", headers=h)


# --- Iteration 2: Curator profile public ---
def test_public_curator_profile(curator, admin):
    ch = curator["headers"]
    ah = admin["headers"]
    # curator creates + publishes 2 collections
    ids = []
    for n in range(2):
        r = requests.post(f"{API}/collections", json={"title": f"TEST_Prof_{n}"}, headers=ch)
        cid = r.json()["id"]
        requests.post(f"{API}/collections/{cid}/items",
                     json={"archive_id": f"p{n}", "image_url": f"https://ex.com/p{n}.jpg"}, headers=ch)
        requests.post(f"{API}/collections/{cid}/submit", headers=ch)
        requests.post(f"{API}/admin/collections/{cid}/approve", headers=ah)
        ids.append(cid)

    # draft collection - should NOT appear
    r = requests.post(f"{API}/collections", json={"title": "TEST_Draft"}, headers=ch)
    draft_cid = r.json()["id"]

    r = requests.get(f"{API}/public/curators/{curator['user_id']}")
    assert r.status_code == 200
    data = r.json()
    assert data["curator"]["user_id"] == curator["user_id"]
    assert data["curator"]["collection_count"] == 2
    assert data["curator"]["image_count"] == 2
    assert "name" in data["curator"]
    returned_ids = {c["id"] for c in data["collections"]}
    assert returned_ids == set(ids)
    assert draft_cid not in returned_ids

    # unknown owner -> 404
    r = requests.get(f"{API}/public/curators/does-not-exist-owner")
    assert r.status_code == 404

    # cleanup
    for cid in ids + [draft_cid]:
        requests.delete(f"{API}/collections/{cid}", headers=ch)
