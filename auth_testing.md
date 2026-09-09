# Auth-Gated App Testing Playbook (Archive Nepal Digital Collections)

Auth: Emergent Google OAuth. Backend accepts `session_token` cookie OR `Authorization: Bearer <token>`.
DB name: read from `/app/backend/.env` (`DB_NAME`, currently `test_database`).

## Step 1: Create Test User & Session (curator)
```
mongosh --eval "
use('test_database');
var userId = 'user_test' + Date.now();
var token = 'test_session_' + Date.now();
db.users.insertOne({ user_id: userId, email: 'curator.'+Date.now()+'@example.com', name: 'Test Curator', picture: 'https://ui-avatars.com/api/?name=TC', is_admin: false, created_at: new Date().toISOString() });
db.user_sessions.insertOne({ user_id: userId, session_token: token, expires_at: new Date(Date.now()+7*24*3600*1000).toISOString(), created_at: new Date().toISOString() });
print('TOKEN='+token); print('USER='+userId);
"
```

## Admin test user
Same as above but set `is_admin: true` and `email: 'monish.singh@archivenepal.org'`.

## Step 2: Backend API tests
```
curl -X GET "$API/api/auth/me" -H "Authorization: Bearer $TOKEN"
curl -X GET "$API/api/search?q=rana&size=5"
curl -X POST "$API/api/collections" -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"title":"My Board"}'
curl -X POST "$API/api/collections/<id>/items" -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"archive_id":"x1","image_url":"https://example.com/a.jpg","title":"T"}'
curl -X POST "$API/api/collections/<id>/submit" -H "Authorization: Bearer $TOKEN"
# Admin:
curl -X GET "$API/api/admin/collections?status=submitted" -H "Authorization: Bearer $ADMIN_TOKEN"
curl -X POST "$API/api/admin/collections/<id>/approve" -H "Authorization: Bearer $ADMIN_TOKEN"
```

## Step 3: Browser testing
Set cookie then navigate:
```
await page.context.add_cookies([{ "name":"session_token","value":TOKEN,"domain":"<host>","path":"/","httpOnly":True,"secure":True,"sameSite":"None"}])
await page.goto("https://<host>/collections")
```

## Checklist
- Max 25 images enforced (adding 26th returns 400).
- Duplicate image rejected.
- Only draft/rejected collections are editable / appear in PinDialog.
- Admin approve → status published → appears in `/api/public/collections`.
- Admin reject with note → curator sees feedback banner.
