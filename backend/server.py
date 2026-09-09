from fastapi import FastAPI, APIRouter, HTTPException, Depends, Request, Response, Query, UploadFile, File
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
import os
import logging
from pathlib import Path
from pydantic import BaseModel, Field
from typing import List, Optional
import uuid
import httpx
import requests
from datetime import datetime, timezone, timedelta


ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ['DB_NAME']]

ADMIN_EMAILS = {e.strip().lower() for e in os.environ.get('ADMIN_EMAILS', '').split(',') if e.strip()}
ARCHIVE_ENDPOINT = os.environ['ARCHIVE_SEARCH_ENDPOINT']
ARCHIVE_KEY = os.environ['ARCHIVE_SEARCH_KEY']
EMERGENT_AUTH_URL = os.environ['EMERGENT_AUTH_URL']
MAX_ITEMS = 25

# ----------------------- Object Storage -----------------------
STORAGE_BASE = (os.environ.get("INTEGRATION_PROXY_URL") or "").strip() or "https://integrations.emergentagent.com"
STORAGE_URL = STORAGE_BASE.rstrip("/") + "/objstore/api/v1/storage"
EMERGENT_KEY = os.environ.get("EMERGENT_LLM_KEY")
APP_NAME = "archive-nepal"
ALLOWED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}
MAX_UPLOAD_BYTES = 15 * 1024 * 1024
storage_key = None


def init_storage(force: bool = False):
    global storage_key
    if storage_key and not force:
        return storage_key
    resp = requests.post(f"{STORAGE_URL}/init", json={"emergent_key": EMERGENT_KEY}, timeout=30)
    resp.raise_for_status()
    storage_key = resp.json()["storage_key"]
    return storage_key


def put_object(path: str, data: bytes, content_type: str) -> dict:
    key = init_storage()
    resp = requests.put(
        f"{STORAGE_URL}/objects/{path}",
        headers={"X-Storage-Key": key, "Content-Type": content_type},
        data=data, timeout=120,
    )
    if resp.status_code == 404:
        key = init_storage(force=True)
        resp = requests.put(
            f"{STORAGE_URL}/objects/{path}",
            headers={"X-Storage-Key": key, "Content-Type": content_type},
            data=data, timeout=120,
        )
    resp.raise_for_status()
    return resp.json()


def get_object(path: str):
    key = init_storage()
    resp = requests.get(f"{STORAGE_URL}/objects/{path}", headers={"X-Storage-Key": key}, timeout=60)
    if resp.status_code == 404:
        key = init_storage(force=True)
        resp = requests.get(f"{STORAGE_URL}/objects/{path}", headers={"X-Storage-Key": key}, timeout=60)
    resp.raise_for_status()
    return resp.content, resp.headers.get("Content-Type", "application/octet-stream")

app = FastAPI()
api_router = APIRouter(prefix="/api")

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def now_utc():
    return datetime.now(timezone.utc)


def iso(dt):
    return dt.isoformat() if isinstance(dt, datetime) else dt


# ----------------------- Models -----------------------
class CollectionItem(BaseModel):
    item_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    archive_id: str
    title: str = ""
    image_url: str
    link: str = ""
    source_collection: str = ""
    date: str = ""
    format: str = ""
    caption: str = ""
    is_upload: bool = False
    copyright_consent: bool = False


class CollectionCreate(BaseModel):
    title: str
    description: str = ""
    category: str = ""
    tags: List[str] = []


class CollectionUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    category: Optional[str] = None
    tags: Optional[List[str]] = None
    cover_image: Optional[str] = None


class ItemAdd(BaseModel):
    archive_id: str
    title: str = ""
    image_url: str
    link: str = ""
    source_collection: str = ""
    date: str = ""
    format: str = ""
    caption: str = ""
    is_upload: bool = False
    copyright_consent: bool = False


class ReviewAction(BaseModel):
    note: str = ""


class ItemUpdate(BaseModel):
    caption: str = ""


class ReorderPayload(BaseModel):
    order: List[str]


# ----------------------- Auth helpers -----------------------
def is_admin(email: str) -> bool:
    return (email or "").lower() in ADMIN_EMAILS


async def get_current_user(request: Request) -> dict:
    token = request.cookies.get("session_token")
    if not token:
        auth = request.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            token = auth[7:]
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")

    session = await db.user_sessions.find_one({"session_token": token}, {"_id": 0})
    if not session:
        raise HTTPException(status_code=401, detail="Invalid session")

    expires_at = session["expires_at"]
    if isinstance(expires_at, str):
        expires_at = datetime.fromisoformat(expires_at)
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at < now_utc():
        raise HTTPException(status_code=401, detail="Session expired")

    user = await db.users.find_one({"user_id": session["user_id"]}, {"_id": 0})
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    return user


async def require_admin(user: dict = Depends(get_current_user)) -> dict:
    if not user.get("is_admin"):
        raise HTTPException(status_code=403, detail="Admin access required")
    return user


def public_collection(doc: dict) -> dict:
    doc.pop("_id", None)
    return doc


# ----------------------- Auth routes -----------------------
@api_router.post("/auth/session")
async def create_session(request: Request, response: Response):
    session_id = request.headers.get("X-Session-ID")
    if not session_id:
        raise HTTPException(status_code=400, detail="Missing session id")

    async with httpx.AsyncClient(timeout=15) as hc:
        r = await hc.get(EMERGENT_AUTH_URL, headers={"X-Session-ID": session_id})
    if r.status_code != 200:
        raise HTTPException(status_code=401, detail="Failed to authenticate")
    data = r.json()

    email = data["email"]
    existing = await db.users.find_one({"email": email}, {"_id": 0})
    if existing:
        user_id = existing["user_id"]
        await db.users.update_one(
            {"user_id": user_id},
            {"$set": {"name": data.get("name"), "picture": data.get("picture"), "is_admin": is_admin(email)}},
        )
    else:
        user_id = f"user_{uuid.uuid4().hex[:12]}"
        await db.users.insert_one({
            "user_id": user_id,
            "email": email,
            "name": data.get("name"),
            "picture": data.get("picture"),
            "is_admin": is_admin(email),
            "created_at": iso(now_utc()),
        })

    session_token = data["session_token"]
    expires_at = now_utc() + timedelta(days=7)
    await db.user_sessions.insert_one({
        "user_id": user_id,
        "session_token": session_token,
        "expires_at": iso(expires_at),
        "created_at": iso(now_utc()),
    })

    response.set_cookie(
        key="session_token", value=session_token, httponly=True,
        secure=True, samesite="none", path="/", max_age=7 * 24 * 60 * 60,
    )
    user = await db.users.find_one({"user_id": user_id}, {"_id": 0})
    return user


@api_router.get("/auth/me")
async def auth_me(user: dict = Depends(get_current_user)):
    return user


@api_router.post("/auth/logout")
async def logout(request: Request, response: Response):
    token = request.cookies.get("session_token")
    if not token:
        auth = request.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            token = auth[7:]
    if token:
        await db.user_sessions.delete_one({"session_token": token})
    response.delete_cookie("session_token", path="/", samesite="none", secure=True)
    return {"ok": True}


# ----------------------- Archive search proxy -----------------------
@api_router.get("/search")
async def search(q: str = Query("", alias="q"), page: int = 1, size: int = 24, type: str = "image"):
    body = {
        "query": q or "",
        "page": {"size": min(size, 40), "current": max(page, 1)},
    }
    if type:
        body["filters"] = {"type": type}
    async with httpx.AsyncClient(timeout=20) as hc:
        r = await hc.post(
            ARCHIVE_ENDPOINT,
            headers={"Authorization": f"Bearer {ARCHIVE_KEY}", "Content-Type": "application/json"},
            json=body,
        )
    if r.status_code != 200:
        raise HTTPException(status_code=502, detail="Archive search failed")
    data = r.json()

    def g(item, key):
        v = item.get(key) or {}
        return (v.get("raw") if isinstance(v, dict) else v) or ""

    results = []
    for item in data.get("results", []):
        img = g(item, "object")
        if not img:
            continue
        results.append({
            "archive_id": g(item, "id"),
            "title": g(item, "title"),
            "image_url": img,
            "link": g(item, "link"),
            "source_collection": g(item, "collection"),
            "sub_collection": g(item, "sub_collection"),
            "date": g(item, "date"),
            "format": g(item, "format"),
            "description": g(item, "description"),
        })
    meta = data.get("meta", {}).get("page", {})
    return {"results": results, "page": meta}


# ----------------------- Uploads -----------------------
@api_router.post("/uploads")
async def upload_image(file: UploadFile = File(...), user: dict = Depends(get_current_user)):
    if file.content_type not in ALLOWED_IMAGE_TYPES:
        raise HTTPException(status_code=400, detail="Only JPG, PNG, WEBP or GIF images are allowed")
    data = await file.read()
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=400, detail="Image is too large (max 15MB)")
    ext = (file.filename.rsplit(".", 1)[-1] if file.filename and "." in file.filename else "jpg").lower()
    path = f"{APP_NAME}/uploads/{user['user_id']}/{uuid.uuid4()}.{ext}"
    try:
        result = put_object(path, data, file.content_type)
    except Exception as e:
        logger.error(f"Upload failed: {e}")
        raise HTTPException(status_code=502, detail="Upload failed, please try again")
    await db.files.insert_one({
        "id": str(uuid.uuid4()),
        "storage_path": result["path"],
        "original_filename": file.filename,
        "content_type": file.content_type,
        "size": result.get("size"),
        "owner_id": user["user_id"],
        "is_deleted": False,
        "created_at": iso(now_utc()),
    })
    return {
        "file_url": f"/api/files/{result['path']}",
        "storage_path": result["path"],
        "content_type": file.content_type,
        "original_filename": file.filename,
    }


@api_router.get("/files/{path:path}")
async def serve_file(path: str):
    record = await db.files.find_one({"storage_path": path, "is_deleted": False})
    if not record:
        raise HTTPException(status_code=404, detail="File not found")
    try:
        content, content_type = get_object(path)
    except Exception:
        raise HTTPException(status_code=404, detail="File not found")
    return Response(content=content, media_type=record.get("content_type") or content_type)


# ----------------------- Collections (curator) -----------------------
@api_router.post("/collections")
async def create_collection(payload: CollectionCreate, user: dict = Depends(get_current_user)):
    doc = {
        "id": str(uuid.uuid4()),
        "owner_id": user["user_id"],
        "owner_name": user.get("name"),
        "owner_picture": user.get("picture"),
        "title": payload.title,
        "description": payload.description,
        "category": payload.category,
        "tags": payload.tags,
        "cover_image": None,
        "items": [],
        "status": "draft",
        "review_note": "",
        "created_at": iso(now_utc()),
        "updated_at": iso(now_utc()),
        "submitted_at": None,
        "published_at": None,
    }
    await db.collections.insert_one(doc)
    return public_collection(doc)


@api_router.get("/collections/mine")
async def my_collections(user: dict = Depends(get_current_user)):
    docs = await db.collections.find({"owner_id": user["user_id"]}, {"_id": 0}).sort("updated_at", -1).to_list(200)
    return docs


async def _get_owned(cid: str, user: dict):
    doc = await db.collections.find_one({"id": cid}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Collection not found")
    if doc["owner_id"] != user["user_id"] and not user.get("is_admin"):
        raise HTTPException(status_code=403, detail="Not allowed")
    return doc


@api_router.get("/collections/{cid}")
async def get_collection(cid: str, user: dict = Depends(get_current_user)):
    return await _get_owned(cid, user)


@api_router.put("/collections/{cid}")
async def update_collection(cid: str, payload: CollectionUpdate, user: dict = Depends(get_current_user)):
    doc = await _get_owned(cid, user)
    updates = {k: v for k, v in payload.model_dump().items() if v is not None}
    updates["updated_at"] = iso(now_utc())
    await db.collections.update_one({"id": cid}, {"$set": updates})
    return await db.collections.find_one({"id": cid}, {"_id": 0})


@api_router.delete("/collections/{cid}")
async def delete_collection(cid: str, user: dict = Depends(get_current_user)):
    await _get_owned(cid, user)
    await db.collections.delete_one({"id": cid})
    return {"ok": True}


@api_router.post("/collections/{cid}/items")
async def add_item(cid: str, payload: ItemAdd, user: dict = Depends(get_current_user)):
    doc = await _get_owned(cid, user)
    if len(doc["items"]) >= MAX_ITEMS:
        raise HTTPException(status_code=400, detail=f"Maximum {MAX_ITEMS} images per collection")
    if payload.is_upload and not payload.copyright_consent:
        raise HTTPException(status_code=400, detail="Copyright consent is required for your own uploads")
    if any(it["archive_id"] == payload.archive_id for it in doc["items"] if payload.archive_id):
        raise HTTPException(status_code=400, detail="This image is already in the collection")
    item = CollectionItem(**payload.model_dump()).model_dump()
    update = {"$push": {"items": item}, "$set": {"updated_at": iso(now_utc())}}
    if not doc.get("cover_image"):
        update["$set"]["cover_image"] = item["image_url"]
    await db.collections.update_one({"id": cid}, update)
    return await db.collections.find_one({"id": cid}, {"_id": 0})


@api_router.delete("/collections/{cid}/items/{item_id}")
async def remove_item(cid: str, item_id: str, user: dict = Depends(get_current_user)):
    doc = await _get_owned(cid, user)
    items = [it for it in doc["items"] if it["item_id"] != item_id]
    cover = doc.get("cover_image")
    removed = next((it for it in doc["items"] if it["item_id"] == item_id), None)
    if removed and cover == removed["image_url"]:
        cover = items[0]["image_url"] if items else None
    await db.collections.update_one(
        {"id": cid}, {"$set": {"items": items, "cover_image": cover, "updated_at": iso(now_utc())}}
    )
    return await db.collections.find_one({"id": cid}, {"_id": 0})


@api_router.put("/collections/{cid}/items/{item_id}")
async def update_item(cid: str, item_id: str, payload: ItemUpdate, user: dict = Depends(get_current_user)):
    doc = await _get_owned(cid, user)
    found = False
    for it in doc["items"]:
        if it["item_id"] == item_id:
            it["caption"] = payload.caption
            found = True
            break
    if not found:
        raise HTTPException(status_code=404, detail="Item not found")
    await db.collections.update_one({"id": cid}, {"$set": {"items": doc["items"], "updated_at": iso(now_utc())}})
    return await db.collections.find_one({"id": cid}, {"_id": 0})


@api_router.put("/collections/{cid}/reorder")
async def reorder_items(cid: str, payload: ReorderPayload, user: dict = Depends(get_current_user)):
    doc = await _get_owned(cid, user)
    by_id = {it["item_id"]: it for it in doc["items"]}
    new_items = [by_id[i] for i in payload.order if i in by_id]
    for it in doc["items"]:
        if it["item_id"] not in payload.order:
            new_items.append(it)
    await db.collections.update_one({"id": cid}, {"$set": {"items": new_items, "updated_at": iso(now_utc())}})
    return await db.collections.find_one({"id": cid}, {"_id": 0})


@api_router.post("/collections/{cid}/submit")
async def submit_collection(cid: str, user: dict = Depends(get_current_user)):
    doc = await _get_owned(cid, user)
    if len(doc["items"]) == 0:
        raise HTTPException(status_code=400, detail="Add at least one image before submitting")
    await db.collections.update_one(
        {"id": cid},
        {"$set": {"status": "submitted", "submitted_at": iso(now_utc()), "review_note": "", "updated_at": iso(now_utc())}},
    )
    return await db.collections.find_one({"id": cid}, {"_id": 0})


# ----------------------- Admin -----------------------
@api_router.get("/admin/collections")
async def admin_list(status: Optional[str] = None, admin: dict = Depends(require_admin)):
    query = {"status": status} if status else {}
    docs = await db.collections.find(query, {"_id": 0}).sort("submitted_at", -1).to_list(500)
    return docs


@api_router.post("/admin/collections/{cid}/approve")
async def admin_approve(cid: str, admin: dict = Depends(require_admin)):
    doc = await db.collections.find_one({"id": cid}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Collection not found")
    await db.collections.update_one(
        {"id": cid},
        {"$set": {"status": "published", "published_at": iso(now_utc()), "review_note": "", "updated_at": iso(now_utc())}},
    )
    return await db.collections.find_one({"id": cid}, {"_id": 0})


@api_router.post("/admin/collections/{cid}/reject")
async def admin_reject(cid: str, payload: ReviewAction, admin: dict = Depends(require_admin)):
    doc = await db.collections.find_one({"id": cid}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Collection not found")
    await db.collections.update_one(
        {"id": cid},
        {"$set": {"status": "rejected", "review_note": payload.note, "updated_at": iso(now_utc())}},
    )
    return await db.collections.find_one({"id": cid}, {"_id": 0})


@api_router.post("/admin/collections/{cid}/unpublish")
async def admin_unpublish(cid: str, admin: dict = Depends(require_admin)):
    await db.collections.update_one(
        {"id": cid}, {"$set": {"status": "submitted", "published_at": None, "updated_at": iso(now_utc())}}
    )
    return await db.collections.find_one({"id": cid}, {"_id": 0})


# ----------------------- Public -----------------------
@api_router.get("/public/collections")
async def public_list(q: str = "", category: str = ""):
    query = {"status": "published"}
    if category:
        query["category"] = category
    if q:
        query["$or"] = [
            {"title": {"$regex": q, "$options": "i"}},
            {"description": {"$regex": q, "$options": "i"}},
            {"tags": {"$regex": q, "$options": "i"}},
        ]
    docs = await db.collections.find(query, {"_id": 0}).sort("published_at", -1).to_list(500)
    return docs


def _public_base(request: Request) -> str:
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or ""
    proto = request.headers.get("x-forwarded-proto") or ("https" if host and "localhost" not in host else "http")
    return f"{proto}://{host}" if host else ""


@api_router.get("/collections/{cid}/og-image")
async def og_image(cid: str):
    doc = await db.collections.find_one({"id": cid, "status": "published"}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Collection not found")
    candidates = [doc.get("cover_image")] + [it.get("image_url") for it in doc.get("items", [])]
    for url in candidates:
        if not url:
            continue
        try:
            async with httpx.AsyncClient(timeout=15, follow_redirects=True) as hc:
                r = await hc.get(url, headers={"User-Agent": "ArchiveNepalBot/1.0"})
            ct = r.headers.get("content-type", "")
            if r.status_code == 200 and ct.startswith("image/"):
                return Response(content=r.content, media_type=ct,
                                headers={"Cache-Control": "public, max-age=86400"})
        except Exception:
            continue
    raise HTTPException(status_code=404, detail="No image available")


@api_router.get("/collections/{cid}/share")
async def share_preview(cid: str, request: Request):
    doc = await db.collections.find_one({"id": cid, "status": "published"}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Collection not found")
    from html import escape
    base = _public_base(request)
    title = escape(doc["title"])
    desc = escape(doc.get("description") or f"A curated collection of {len(doc.get('items', []))} historic images from Archive Nepal, by {doc.get('owner_name','a curator')}.")
    # Proxy the thumbnail through our backend so social crawlers always get a clean, fetchable image.
    img = escape(f"{base}/api/collections/{cid}/og-image") if base else escape(doc.get("cover_image") or "")
    share_url = escape(f"{base}/api/collections/{cid}/share") if base else ""
    target = f"/c/{cid}"
    html = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} · Archive Nepal Digital Collections</title>
<meta name="description" content="{desc}">
<link rel="canonical" href="{share_url}">
<meta property="og:type" content="article">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{desc}">
<meta property="og:url" content="{share_url}">
<meta property="og:image" content="{img}">
<meta property="og:image:secure_url" content="{img}">
<meta property="og:image:type" content="image/jpeg">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="{title}">
<meta property="og:site_name" content="Archive Nepal Digital Collections">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{title}">
<meta name="twitter:description" content="{desc}">
<meta name="twitter:image" content="{img}">
<meta name="twitter:image:alt" content="{title}">
<meta http-equiv="refresh" content="0; url={target}">
<script>window.location.replace("{target}");</script>
</head><body style="font-family:sans-serif;background:#FBF9F5;color:#1A1D20;padding:2rem">
Redirecting to <a href="{target}">{title}</a>…</body></html>"""
    return Response(content=html, media_type="text/html")


@api_router.get("/public/curators/{owner_id}")
async def public_curator(owner_id: str):
    cols = await db.collections.find(
        {"owner_id": owner_id, "status": "published"}, {"_id": 0}
    ).sort("published_at", -1).to_list(500)
    user = await db.users.find_one({"user_id": owner_id}, {"_id": 0})
    if not user and not cols:
        raise HTTPException(status_code=404, detail="Curator not found")
    name = (user or {}).get("name") or (cols[0]["owner_name"] if cols else "Curator")
    picture = (user or {}).get("picture") or (cols[0].get("owner_picture") if cols else None)
    total_images = sum(len(c.get("items", [])) for c in cols)
    return {
        "curator": {"user_id": owner_id, "name": name, "picture": picture,
                    "collection_count": len(cols), "image_count": total_images},
        "collections": cols,
    }


@api_router.get("/public/collections/{cid}")
async def public_detail(cid: str):
    doc = await db.collections.find_one({"id": cid, "status": "published"}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Collection not found")
    return doc


@api_router.get("/")
async def root():
    return {"message": "Archive Nepal Digital Collections API"}


app.include_router(api_router)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get('CORS_ORIGINS', '*').split(','),
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
async def startup_storage():
    try:
        init_storage()
        logger.info("Object storage initialized")
    except Exception as e:
        logger.error(f"Storage init failed: {e}")


@app.on_event("shutdown")
async def shutdown_db_client():
    client.close()
