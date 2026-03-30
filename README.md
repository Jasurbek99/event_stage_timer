# 🎤 Event Stage Timer

Real-time multi-device event timer for managing speeches, presentations, and ceremonies. Built with Flask + Socket.IO for instant sync across phones, tablets, and projector screens over local WiFi.

**No internet required. No accounts. No setup fees. Just `python app.py`.**

![Python](https://img.shields.io/badge/Python-3.8+-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-SocketIO-000000?logo=flask)
![License](https://img.shields.io/badge/License-MIT-green)

---

## The Problem

You're running a corporate event with 30+ speakers, 70+ segments across 9 hours. You need to:
- Keep speakers on time with visible countdown warnings
- Let everyone see the live schedule on their phones
- Manage the flow from one device while projecting on a big screen
- Handle phone calls, WiFi drops, and 60-minute dinner breaks without the app crashing

Existing tools like Stagetimer.io cost $10+/month and don't work offline.

## The Solution

A single Python file that runs on any laptop. Three browser pages — Master, Display, Speaker — synced in real-time via WebSocket. Import your schedule from Excel. Works on any device with a browser.

---

## Three Modes

### 🎛️ Master — Full Control
The operator's dashboard. Edit schedule, reorder segments, start/stop/pause, adjust timing.

- Start any segment manually with ▶ or let auto-advance handle it
- Inline edit: title, duration, type — changes sync instantly
- Drag-and-drop or ▲▼ to reorder segments on the fly
- Add/remove segments during the event
- Ahead/behind schedule indicator in footer
- PIN protected (default: `2025`)

### 📺 Display — Projector Screen
Giant countdown timer for the audience and speakers to see.

- Full-screen countdown with segment name and progress bar
- 🟡 Yellow warning at 30 seconds + audio chime
- 🔴 Red pulsing screen at 5 seconds + buzzer
- Shows "NEXT →" with upcoming segment info
- **Backup "NEXT ▶" button** — projector person can advance if Master is busy
- Estimated end time and ahead/behind indicator
- Screen wake lock prevents display from sleeping

### 🎤 Speaker — Live Schedule View
Every speaker opens this on their phone. No login, no selection — just the live schedule.

- **Now Playing**: current segment with live countdown and color warnings
- **Next 3**: upcoming segments shown as big cards (easy to find your name)
- **Rest**: remaining schedule in compact list
- Commenter names highlighted in gold
- Phone vibration at critical moments (even on silent)
- Works through phone calls and screen locks

---

## Quick Start

### 1. Install

```bash
pip install flask flask-socketio pandas openpyxl qrcode pillow
```

> `qrcode` and `pillow` are optional — they add QR codes on the home page for easy phone scanning.

### 2. Import Your Schedule

```bash
python import_excel.py your_schedule.xlsx
```

This reads your Excel and creates `event_data.json`. See [Excel Format](#excel-format) below.

A sample schedule is included: `sample_event_schedule.xlsx`

### 3. Run

```bash
python app.py
```

Output:
```
 ══════════════════════════════════════════════
   Event Stage Timer v2
 ══════════════════════════════════════════════

  Home:     http://192.168.1.50:5000
  Master:   http://192.168.1.50:5000/master  (PIN: 2025)
  Display:  http://192.168.1.50:5000/display
  Speaker:  http://192.168.1.50:5000/speaker

  All devices must be on same WiFi!
 ══════════════════════════════════════════════
```

### 4. Connect Devices

- **Projector laptop**: open `/display` → click fullscreen (⛶)
- **Your phone (operator)**: open `/master` → enter PIN
- **Speaker phones**: scan the QR code on home page, or open `/speaker`

---

## Excel Format

| Column A | Column B | Column C | Column D |
|----------|----------|----------|----------|
| Time (HH:MM) | Segment title | Duration (minutes) | Commenter name |

The importer auto-detects segment types from titles:

| Title contains | Type | Display |
|---|---|---|
| `comments` | 💬 Comments | Commenter name from column D shown in gold |
| `anons` | 📢 Announcement | |
| `video` / `wideo` | 🎬 Video | |
| `lunch`, `break`, `ceremony`, etc | ☕ Break | |
| Everything else | 🎤 Speech | |

### Example:

| Time | Segment | Duration | Commenter |
|------|---------|----------|-----------|
| 10:00 | Welcome & Registration | 30 | |
| 10:30 | Opening Speech — CEO | 10 | |
| 10:40 | Sales Department | 8 | |
| 10:48 | comments | 3 | Ali |
| 10:51 | anons | 1 | |
| 10:52 | Marketing Department | 8 | |

---

## Features

### Timer & Warnings
- Green → Yellow (30 sec) → Red pulsing (5 sec) countdown phases
- Audio chime at 30 seconds, buzzer at 5 seconds
- Phone vibration for speaker devices (even on silent mode)
- Warnings only fire once per segment, don't repeat on pause/resume

### Schedule Management
- Import from Excel with `import_excel.py`
- Inline edit title, duration, and type in Master
- Drag-and-drop reorder + ▲▼ buttons (mobile friendly)
- Add/remove segments during the event
- Adjustable start time recalculates all planned times
- Auto-advance toggle (segments advance automatically when timer expires)

### Multi-Device Sync
- WebSocket push — changes appear on all devices instantly
- Server time sync corrects for clock drift between devices
- Phone call / screen lock resilience (freeze detection + auto-resync)
- Red "Connection lost" banner with reconnect button
- Infinite reconnection attempts with fast retry (500ms)
- Green/red dot shows connection status on every page

### Data & Persistence
- Schedule + timer state saved to `event_data.json`
- Survives server restarts (detects stale running state)
- Thread-safe state management
- Commenter names stored and displayed prominently

### Security & Access
- Master page protected by PIN (configurable)
- HttpOnly cookie for auth session
- Display and Speaker are open — no login needed
- QR codes on home page for easy phone connection

### Mobile Optimized
- `100dvh` viewport for proper mobile browser height
- Responsive `clamp()` font sizing
- Touch-friendly buttons and scrollable lists
- Screen Wake Lock API prevents display sleep
- Works on iOS Safari, Android Chrome, desktop browsers

---

## Architecture

```
┌──────────────┐     WebSocket      ┌───────────────┐
│  Master      │◄──────────────────►│               │
│  (phone)     │                    │  Flask Server  │
└──────────────┘                    │  (laptop)      │
                                    │               │
┌──────────────┐     WebSocket      │  app.py       │
│  Display     │◄──────────────────►│  port 5000    │
│  (projector) │                    │               │
└──────────────┘                    │  event_data   │
                                    │  .json        │
┌──────────────┐     WebSocket      │               │
│  Speaker     │◄──────────────────►│               │
│  (phones)    │                    └───────────────┘
└──────────────┘

Timer math: remaining = segment.duration - (server_now - startedAt + elapsed)
All devices compute countdown independently from server timestamp.
No polling. No Firebase. No internet. Just LAN + WebSocket.
```

---

## Configuration

### Change Master PIN
Edit line 15 in `app.py`:
```python
MASTER_PIN = "2025"  # Change to your PIN
```

### Change Port
```python
socketio.run(app, host='0.0.0.0', port=8080)
```

### Re-import Schedule
If you edit the Excel:
```bash
rm event_data.json
python import_excel.py your_updated_schedule.xlsx
python app.py
```

> Note: this resets any changes made through the Master UI.

---

## Files

| File | Purpose |
|------|---------|
| `app.py` | Main server — all 3 modes, WebSocket sync, state management |
| `import_excel.py` | Excel → JSON importer (run once before event) |
| `event_data.json` | Persisted schedule + timer state (auto-created) |
| `sample_event_schedule.xlsx` | Sample 42-segment event schedule |

---

## Requirements

- Python 3.8+
- Flask + Flask-SocketIO
- All devices on the same WiFi network
- A laptop to run the server (doesn't need to be powerful)

### Optional
- `qrcode` + `pillow` — QR codes on home page
- `pandas` + `openpyxl` — Excel import

---

## Troubleshooting

| Problem | Solution |
|---------|----------|
| Display shows old state after phone call | App auto-resyncs on tab resume. If stuck, pull-to-refresh |
| No sound on iPhone | iOS requires user interaction first — tap anywhere on the page |
| QR codes not showing | Install: `pip install qrcode pillow` |
| Port 5000 in use | Change port in `app.py` or kill the process using it |
| Timer wrong after server restart | App detects stale state and resets automatically |
| Speakers can't connect | Ensure all devices on same WiFi. Check firewall allows port 5000 |

---

## License

MIT — use it for any event, modify as needed.

---

*Built with Flask, Socket.IO, and a lot of attention to what actually goes wrong during live events.*
