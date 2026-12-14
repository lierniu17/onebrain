# Mobile Shortcuts & Quasi-Hooks Guide (`/inbox`)

Closed mobile apps (Doubao, WeChat, Meituan, Xiaohongshu) do not expose native MCP or exit hooks.
Use OneBrain's authenticated `POST /inbox` endpoint with iOS Shortcuts or Android automation so any screenshot, voice memo, shared text, or payment alert lands in your single cloud brain in 1–2 seconds.

All requests require `Authorization: Bearer <ONEBRAIN_AUTH_TOKEN>`.
All secrets (API keys, Bearer tokens) are automatically redacted before storage, and duplicate retries with the same `idempotency_key` are safely deduplicated.

---

## 1. Text / Share Sheet Capture (Doubao, Kimi, WeChat, Notes)

Map an iOS Shortcut ("Save to OneBrain") to the system Share Sheet or Clipboard:

```bash
curl -X POST "https://your-onebrain-host/inbox" \
  -H "Authorization: Bearer ${ONEBRAIN_AUTH_TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{
    "content": "刚跟老张吃火锅花了 240，他下周三去上海出差，顺便提醒我明晚买猫粮",
    "channel": "ios_share_sheet",
    "item_type": "text",
    "idempotency_key": "ios-20261215-001",
    "tags": ["life", "work"],
    "sensitivity": "normal"
  }'
```

## 2. iPhone Back-Tap Screenshot Upload (Zero-Copy Capture)

Bind iOS **Settings -> Accessibility -> Touch -> Back Tap (Double Tap)** to a Shortcut:
1. **Take Screenshot**
2. **Get Contents of URL** (`POST https://your-onebrain-host/inbox`, Body = `Form` / multipart):

```bash
curl -X POST "https://your-onebrain-host/inbox" \
  -H "Authorization: Bearer ${ONEBRAIN_AUTH_TOKEN}" \
  -H "Content-Type: multipart/form-data" \
  -F "content=豆包/美团截屏速存" \
  -F "channel=ios_backtap" \
  -F "item_type=media" \
  -F "idempotency_key=shot-20261215-001" \
  -F "file=@screenshot.png;type=image/png"
```

Binary files are stored deduplicated by SHA-256 under `attachments/YYYY/MM/<sha256>` (never as SQLite BLOBs).

## 3. iOS Apple Pay / Apple Health / Android Payment Notifications

- **iOS Apple Pay Trigger**: Automation -> Transaction -> POST merchant & amount JSON to `/inbox` with `"channel": "apple_pay"`.
- **iOS Morning Alarm Trigger (Apple Health)**: Read yesterday's sleep hours, steps, and weight -> POST to `/inbox` with `"sensitivity": "private"`, `"tags": ["life", "health"]`.
- **Android MacroDroid / Tasker**: Listen for WeChat Pay / Alipay / Bank SMS notifications -> POST raw text to `/inbox` with `"channel": "android_notification"`.

## 4. Email Forwarding & Anti-Loop Protection

When forwarding emails into `POST /inbox` (`"channel": "email"`), always pass a unique `idempotency_key` (such as the RFC `Message-ID`).
If an automated OneBrain notification email ever loops back into `/inbox`, include the header:

```text
X-OneBrain-Loop-Guard: 1
```

OneBrain structurally defers loop-guarded items without calling `ModelAdapter`, preventing runaway token spend.
