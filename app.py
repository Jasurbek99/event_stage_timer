"""
Event Stage Timer v2
pip install flask flask-socketio qrcode pillow
python app.py
"""
import json, time, os, io, base64, threading
from flask import Flask, Response, jsonify, request, redirect
from flask_socketio import SocketIO, emit

app = Flask(__name__)
app.config['SECRET_KEY'] = 'eventtimer2025'
socketio = SocketIO(app, cors_allowed_origins="*", async_mode='threading')
state_lock = threading.Lock()

MASTER_PIN = "2025"  # Change this to your PIN
DATA_FILE = "event_data.json"

# ════════════════════════════════
# DEFAULT DATA
# ════════════════════════════════
DEFAULT_SCHEDULE = [
    {"id":"s1","title":"(No data imported)","dur":1,"type":"break"},
    {"id":"s2","title":"Run: python import_excel.py your_file.xlsx","dur":1,"type":"speech"},
]

# ════════════════════════════════
# STATE (persisted)
# ════════════════════════════════
schedule = []
timer_state = {"currentIdx":-1,"status":"idle","startedAt":None,"elapsed":0,"ver":0}
settings = {"autoAdvance":False,"startH":14,"startM":0}
client_count = 0

def save_data():
    try:
        with open(DATA_FILE, 'w', encoding='utf-8') as f:
            json.dump({"schedule":schedule,"state":timer_state,"settings":settings}, f, ensure_ascii=False)
    except Exception as e:
        print(f"[ERROR] save_data failed: {e}")

def load_data():
    global schedule, timer_state, settings
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, 'r', encoding='utf-8') as f:
                d = json.load(f)
            schedule = d.get("schedule", DEFAULT_SCHEDULE[:])
            timer_state = d.get("state", {"currentIdx":-1,"status":"idle","startedAt":None,"elapsed":0,"ver":0})
            settings = d.get("settings", {"autoAdvance":False,"startH":14,"startM":0})
            # Fix stale running/paused state from previous session
            if timer_state.get('status') == 'running' and timer_state.get('startedAt'):
                age = time.time() - timer_state['startedAt']
                cur_idx = timer_state.get('currentIdx', -1)
                cur = schedule[cur_idx] if 0 <= cur_idx < len(schedule) else None
                if not cur or age > cur['dur'] * 60 + 60:
                    # Stale: segment would have ended long ago
                    timer_state['status'] = 'stopped'
                    timer_state['startedAt'] = None
                    timer_state['elapsed'] = cur['dur'] * 60 if cur else 0
                    print(f"[INFO] Reset stale running state (was {age:.0f}s old)")
            elif timer_state.get('status') == 'paused':
                pass  # Paused state is fine to restore
            return
        except Exception as e:
            print(f"[ERROR] load_data failed: {e}")
    schedule = DEFAULT_SCHEDULE[:]

load_data()

def get_lan_ip():
    import socket as sock
    try:
        s = sock.socket(sock.AF_INET, sock.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"

# ════════════════════════════════
# QR CODE
# ════════════════════════════════
def make_qr_data_uri(url):
    try:
        import qrcode
        qr = qrcode.make(url, box_size=6, border=2)
        buf = io.BytesIO()
        qr.save(buf, format='PNG')
        b64 = base64.b64encode(buf.getvalue()).decode()
        return f"data:image/png;base64,{b64}"
    except Exception:
        return ""

# ════════════════════════════════
# AUTO-ADVANCE TIMER
# ════════════════════════════════
auto_advance_thread = None

def check_auto_advance():
    """Called periodically to auto-advance when segment ends"""
    global timer_state
    with state_lock:
        if not settings.get('autoAdvance'): return
        if timer_state['status'] != 'running': return
        if timer_state.get('startedAt') is None: return
        cur = schedule[timer_state['currentIdx']] if 0 <= timer_state['currentIdx'] < len(schedule) else None
        if not cur: return
        elapsed = timer_state.get('elapsed',0) + (time.time() - timer_state['startedAt'])
        remaining = cur['dur']*60 - elapsed
        if remaining <= -1:  # 1 second grace
            nxt = timer_state['currentIdx'] + 1
            if nxt < len(schedule):
                timer_state = {"currentIdx":nxt,"status":"running","startedAt":time.time(),"elapsed":0,"ver":timer_state['ver']+1}
            else:
                # Last segment ended - stop
                timer_state = {"currentIdx":timer_state['currentIdx'],"status":"stopped","startedAt":None,"elapsed":cur['dur']*60,"ver":timer_state['ver']+1}
            save_data()
            socketio.emit('state_update', timer_state)

def auto_advance_loop():
    while True:
        time.sleep(1)
        check_auto_advance()

# ════════════════════════════════
# Shared JS
# ════════════════════════════════
def build_shared_js():
    return (
        'var ICONS={speech:"\\u{1F3A4}",video:"\\u{1F3AC}",break:"\\u2615",comments:"\\u{1F4AC}",anons:"\\u{1F4E2}"};\n'
        'var LABELS={speech:"Cykys",video:"Wideo",break:"Arakesme",comments:"Teswir",anons:"Anons"};\n'
        'var TCOLORS={speech:"#4fc3f7",video:"#ba68c8",break:"#81c784",comments:"#ffb74d",anons:"#90a4ae"};\n'
        'var schedule=__SCHED__;\nvar state=__STATE__;\nvar stg=__SETTINGS__;\nvar serverDelta=0;\n'
        'var socket=io({transports:["websocket","polling"],reconnection:true,reconnectionDelay:500,reconnectionDelayMax:3000,reconnectionAttempts:Infinity});\n'
        'var _connected=false,_lastTick=Date.now();\n'
        'socket.on("connect",function(){_connected=true;socket.emit("ping_time",{t0:Date.now()/1000});socket.emit("resync",{});if(typeof onConn==="function")onConn(true)});\n'
        'socket.on("disconnect",function(){_connected=false;if(typeof onConn==="function")onConn(false)});\n'
        'socket.on("reconnect",function(){socket.emit("ping_time",{t0:Date.now()/1000});if(typeof onConn==="function")onConn(true)});\n'
        'socket.on("pong_time",function(d){var rtt=Date.now()/1000-d.t0;serverDelta=Date.now()/1000-(d.server_time+rtt/2)});\n'
        'socket.on("state_update",function(d){state=d;if(typeof onSU==="function")onSU()});\n'
        'socket.on("schedule_update",function(d){schedule=d;if(typeof onSchU==="function")onSchU()});\n'
        'socket.on("settings_update",function(d){stg=d;if(typeof onStgU==="function")onStgU()});\n'
        'function sNow(){return Date.now()/1000-serverDelta}\n'
        'function gElap(){if(state.status==="running"&&state.startedAt)return(state.elapsed||0)+(sNow()-state.startedAt);return state.elapsed||0}\n'
        'function gRem(){var c=schedule[state.currentIdx];if(!c)return 0;return Math.max(0,c.dur*60-gElap())}\n'
        'function gProg(){var c=schedule[state.currentIdx];if(!c)return 0;var t=c.dur*60;return t>0?Math.min(100,gElap()/t*100):0}\n'
        'function gPh(){var r=gRem();if(state.status!=="running")return"normal";if(r<=5)return"red";if(r<=30)return"yellow";return"normal"}\n'
        'function fmt(sec){if(sec<0)sec=0;var m=Math.floor(sec/60);var s=Math.floor(sec-m*60);return(m<10?"0":"")+m+":"+(s<10?"0":"")+s}\n'
        'function esc(s){var d=document.createElement("div");d.textContent=s;return d.innerHTML}\n'
        'function calcEndTime(){var h=typeof stg.startH==="number"?stg.startH:14,m=typeof stg.startM==="number"?stg.startM:0,tot=0;for(var i=0;i<schedule.length;i++)tot+=schedule[i].dur;var em=h*60+m+tot;var eh=Math.floor(em/60)%24,emin=em%60;return(eh<10?"0":"")+eh+":"+(emin<10?"0":"")+emin}\n'
        'function calcSegTime(idx){var h=typeof stg.startH==="number"?stg.startH:14,m=typeof stg.startM==="number"?stg.startM:0,mins=h*60+m;for(var i=0;i<idx;i++)mins+=schedule[i].dur;var hh=Math.floor(mins/60)%24,mm=mins%60;return(hh<10?"0":"")+hh+":"+(mm<10?"0":"")+mm}\n'
        # ── Ahead/Behind ──
        'function calcDelta(){'
        'if(state.currentIdx<0||state.status==="idle")return{text:"",min:0};'
        'var h=typeof stg.startH==="number"?stg.startH:14,m=typeof stg.startM==="number"?stg.startM:0;'
        'var plannedSec=(h*60+m)*60;for(var i=0;i<state.currentIdx;i++)plannedSec+=schedule[i].dur*60;'
        'var now=new Date();var nowSec=now.getHours()*3600+now.getMinutes()*60+now.getSeconds();'
        'var actualStart=nowSec-gElap();'
        'var diffSec=actualStart-plannedSec;'
        'var diffMin=Math.round(diffSec/60);'
        'if(Math.abs(diffMin)<1)return{text:"\\u2713 wagtynda",cls:"on-time",min:0};'
        'if(diffMin>0)return{text:"+"+diffMin+" min gija",cls:"behind",min:diffMin};'
        'return{text:Math.abs(diffMin)+" min ir",cls:"ahead",min:diffMin}}\n'
        # ── Wake Lock ──
        'var _wakeLock=null;\n'
        'async function reqWakeLock(){'
        'try{if("wakeLock" in navigator){_wakeLock=await navigator.wakeLock.request("screen")}}'
        'catch(e){console.log("Wake lock failed:",e)}}\n'
        'document.addEventListener("visibilitychange",function(){if(document.visibilityState==="visible"){reqWakeLock();socket.connect();socket.emit("ping_time",{t0:Date.now()/1000});socket.emit("resync",{});if(typeof onSU==="function")onSU()}});\n'
        'reqWakeLock();\n'
        # ── Freeze detection ──
        'function checkFreeze(){var now=Date.now();if(now-_lastTick>3000&&_connected){socket.emit("resync",{});socket.emit("ping_time",{t0:Date.now()/1000})}_lastTick=now}\n'
        # ── Vibration ──
        'function vib(pattern){try{if(navigator.vibrate)navigator.vibrate(pattern)}catch(e){}}\n'
        # ── Commenter name rendering ──
        'function renderTitle(s,big){var t=esc(s.title);if(s.commenter){if(big)return ICONS[s.type]+" "+t+"<div style=\\"font-size:clamp(24px,7vw,48px);font-weight:900;color:#ffc107;margin-top:4px\\">"+esc(s.commenter)+"</div>";return t+"<br><span style=\\"font-weight:800;color:#ffc107;font-size:1.1em\\">"+esc(s.commenter)+"</span>"}return ICONS[s.type]+" "+t}\n'
        # ── Audio ──
        'var _ac=null;\n'
        'function gA(){if(!_ac||_ac.state==="closed")_ac=new(window.AudioContext||window.webkitAudioContext)();if(_ac.state==="suspended")_ac.resume();return _ac}\n'
        'function bp(f,du,v,ty){v=v||0.3;ty=ty||"sine";try{var c=gA(),o=c.createOscillator(),g=c.createGain();o.connect(g);g.connect(c.destination);o.frequency.value=f;o.type=ty;g.gain.setValueAtTime(v,c.currentTime);g.gain.exponentialRampToValueAtTime(0.01,c.currentTime+du);o.start(c.currentTime);o.stop(c.currentTime+du)}catch(e){}}\n'
        'function pWarn(){bp(880,0.4);setTimeout(function(){bp(880,0.4)},500)}\n'
        'function pBuzz(){for(var i=0;i<6;i++)(function(j){setTimeout(function(){bp(350,0.12,0.5,"square")},j*180)})(i)}\n'
        'function pNotify(){bp(660,0.15);setTimeout(function(){bp(880,0.15)},200);setTimeout(function(){bp(1100,0.25)},400)}\n'
    )

def inject_data(html_str):
    js = build_shared_js().replace('__SCHED__', json.dumps(schedule)).replace('__STATE__', json.dumps(timer_state)).replace('__SETTINGS__', json.dumps(settings))
    return html_str.replace('/*__SHARED_JS__*/', js)

SCSS = """*{box-sizing:border-box;margin:0;padding:0}
html,body{height:100%;height:100dvh;overflow:hidden;background:#0a0a0a;font-family:'Outfit',sans-serif;color:#fff;-webkit-tap-highlight-color:transparent;user-select:none}
::-webkit-scrollbar{width:5px}::-webkit-scrollbar-track{background:#111}::-webkit-scrollbar-thumb{background:#333;border-radius:3px}
@keyframes pulseRed{0%{background:#1a0000}100%{background:#3a0000}}
@keyframes slideIn{from{opacity:0;transform:translateY(10px)}to{opacity:1;transform:translateY(0)}}
@keyframes countPulse{0%,100%{transform:scale(1)}50%{transform:scale(1.03)}}
@keyframes blink{0%,100%{opacity:1}50%{opacity:0.3}}
.hdr{display:flex;justify-content:space-between;align-items:center;padding:6px 10px;border-bottom:1px solid #222;background:rgba(0,0,0,0.7);backdrop-filter:blur(10px);flex-shrink:0;gap:4px}
@media(max-width:600px){.hdr{padding:5px 8px}.hdr .logo{font-size:15px}.hdr .clk{font-size:11px}}
.logo{font-size:18px;font-weight:900;color:#ffc107;font-family:'JetBrains Mono',monospace}
.clk{font-size:13px;color:#fff;font-family:'JetBrains Mono',monospace;font-weight:700}
.bdg{display:inline-block;border:1px solid #444;border-radius:20px;padding:3px 14px;font-size:12px;color:#ddd;background:rgba(255,255,255,0.04)}
.ptr{width:100%;height:8px;background:#222;border-radius:4px;overflow:hidden}
.pfill{height:100%;border-radius:4px;transition:width 0.3s,background 0.3s}
.wb{background:rgba(255,193,7,0.12);border:1px solid #ffc107;border-radius:12px;padding:10px 24px;color:#ffc107;font-size:16px;font-weight:700;display:none;margin-top:14px}
.db{background:rgba(255,32,32,0.12);border:1px solid #ff2020;border-radius:12px;padding:10px 24px;color:#ff2020;font-size:16px;font-weight:700;display:none;margin-top:14px}
.nbox{display:flex;align-items:center;gap:12px;background:rgba(255,255,255,0.04);border:1px solid #222;border-radius:10px;padding:10px 18px;margin-top:18px;justify-content:center;flex-wrap:wrap}
.btn{border:none;border-radius:10px;padding:10px 18px;font-size:14px;font-weight:600;cursor:pointer;font-family:'Outfit'}.btn:active{opacity:0.7}
.bg{background:rgba(0,200,83,0.2);border:1px solid #00c853;color:#00e676}
.by{background:rgba(255,193,7,0.2);border:1px solid #ffc107;color:#ffc107}
.br{background:rgba(255,32,32,0.15);border:1px solid #f44;color:#f44}
.bw{background:rgba(255,255,255,0.08);border:1px solid #333;color:#fff}
.ib{background:rgba(255,255,255,0.08);border:1px solid #333;border-radius:6px;color:#fff;padding:4px 8px;cursor:pointer;font-size:14px;text-decoration:none;font-family:'Outfit'}
.footer{padding:4px 10px;border-top:1px solid #1a1a1a;background:rgba(0,0,0,0.4);display:flex;justify-content:space-between;align-items:center;flex-shrink:0;flex-wrap:wrap;gap:2px;font-size:10px;color:#555}
.conn-status{font-size:10px;font-weight:700;letter-spacing:0.5px}
.conn-ok{color:#00e676}.conn-lost{color:#ff2020;animation:blink 1s infinite}
.delta{font-size:11px;font-weight:700;padding:2px 8px;border-radius:6px}
.on-time{color:#00e676}.behind{color:#ff2020;background:rgba(255,32,32,0.1)}.ahead{color:#4fc3f7;background:rgba(79,195,247,0.1)}
.reconn-bar{position:fixed;top:0;left:0;right:0;padding:8px;background:#ff2020;color:#fff;text-align:center;font-size:13px;font-weight:700;z-index:999;display:none;font-family:'Outfit',sans-serif}
.reconn-bar button{margin-left:12px;background:#fff;color:#ff2020;border:none;border-radius:6px;padding:4px 12px;font-weight:700;cursor:pointer;font-family:'Outfit'}"""

# ════════════════════════════════
# HOME
# ════════════════════════════════
@app.route('/')
def home():
    ip = get_lan_ip()
    base = f"http://{ip}:5000"
    qr_speaker = make_qr_data_uri(f"{base}/speaker")
    qr_display = make_qr_data_uri(f"{base}/display")

    return Response("""<!DOCTYPE html><html><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<title>Event Timer</title>
<link href="https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;700;800&family=Outfit:wght@300;500;700;900&display=swap" rel="stylesheet">
<style>*{box-sizing:border-box;margin:0;padding:0}body{min-height:100vh;min-height:100dvh;display:flex;align-items:center;justify-content:center;background:linear-gradient(135deg,#0a0a0a,#1a1a2e,#0a0a0a);font-family:'Outfit',sans-serif;color:#fff;padding:16px}
.c{text-decoration:none;border:1px solid;border-radius:16px;padding:24px 20px;width:170px;display:flex;flex-direction:column;align-items:center;gap:8px;transition:transform 0.15s}.c:active{transform:scale(0.96)}
.qr-section{margin-top:32px;display:flex;gap:24px;justify-content:center;flex-wrap:wrap}
.qr-box{text-align:center;background:rgba(255,255,255,0.03);border:1px solid #222;border-radius:12px;padding:16px}
.qr-box img{width:160px;height:160px;border-radius:8px;background:#fff;padding:4px}
.qr-box p{font-size:11px;color:#888;margin-top:8px}
</style></head><body>
<div style="text-align:center">
<div style="font-size:96px;font-weight:900;color:#ffc107;text-shadow:0 0 40px rgba(255,193,7,0.3);letter-spacing:-4px;font-family:'JetBrains Mono',monospace">EST</div>
<h1 style="font-size:22px;margin-top:6px">Event Stage Timer</h1>
<p style="font-size:13px;color:#888;margin:2px 0 28px">Multi-device event timer</p>
<div style="display:flex;gap:14px;flex-wrap:wrap;justify-content:center">
<a class="c" href="/master-login" style="background:linear-gradient(135deg,#1a237e,#283593);border-color:#3949ab"><span style="font-size:40px">&#x1F39B;&#xFE0F;</span><span style="font-size:16px;font-weight:800;color:#fff;letter-spacing:2px">MASTER</span><span style="font-size:10px;color:rgba(255,255,255,0.55)">&#x1F512; PIN gerek</span></a>
<a class="c" href="/display" style="background:linear-gradient(135deg,#004d40,#00695c);border-color:#00897b"><span style="font-size:40px">&#x1F4FA;</span><span style="font-size:16px;font-weight:800;color:#fff;letter-spacing:2px">DISPLAY</span><span style="font-size:10px;color:rgba(255,255,255,0.55)">Uly ekran</span></a>
<a class="c" href="/speaker" style="background:linear-gradient(135deg,#4a148c,#6a1b9a);border-color:#8e24aa"><span style="font-size:40px">&#x1F3A4;</span><span style="font-size:16px;font-weight:800;color:#fff;letter-spacing:2px">SPEAKER</span><span style="font-size:10px;color:rgba(255,255,255,0.55)">Tertip we wagt</span></a>
</div>
<div class="qr-section">
""" + (f'<div class="qr-box"><img src="{qr_speaker}" alt="QR"><p>&#x1F3A4; Speaker QR<br>{base}/speaker</p></div>' if qr_speaker else '') +
(f'<div class="qr-box"><img src="{qr_display}" alt="QR"><p>&#x1F4FA; Display QR<br>{base}/display</p></div>' if qr_display else '') + """
</div>
<p style="font-size:12px;color:#666;margin-top:20px;font-family:'JetBrains Mono';line-height:1.8">""" + base + """</p>
<p style="font-size:11px;color:#444;margin-top:4px">Ahli enjamlar bir WiFi-de bolmaly</p>
</div></body></html>""", content_type='text/html')

# ════════════════════════════════
# MASTER LOGIN
# ════════════════════════════════
@app.route('/master-login', methods=['GET','POST'])
def master_login():
    if request.method == 'POST':
        pin = request.form.get('pin','')
        if pin == MASTER_PIN:
            resp = redirect('/master')
            resp.set_cookie('master_auth', 'yes', max_age=86400, httponly=True, samesite='Lax')
            return resp
        else:
            return Response(login_html("Nadogry PIN!"), content_type='text/html')
    return Response(login_html(""), content_type='text/html')

def login_html(err):
    return """<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Master Login</title>
<link href="https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@700&family=Outfit:wght@500;700&display=swap" rel="stylesheet">
<style>*{box-sizing:border-box;margin:0;padding:0}body{min-height:100vh;min-height:100dvh;display:flex;align-items:center;justify-content:center;background:#0a0a0a;font-family:'Outfit',sans-serif;color:#fff;padding:16px}
input{width:200px;padding:14px;background:#111;border:1px solid #333;border-radius:12px;color:#ffc107;font-size:28px;text-align:center;font-family:'JetBrains Mono';letter-spacing:8px}
button{margin-top:16px;padding:14px 40px;background:linear-gradient(135deg,#1a237e,#283593);border:1px solid #3949ab;border-radius:12px;color:#fff;font-size:16px;font-weight:700;cursor:pointer;font-family:'Outfit'}
.err{color:#f44;font-size:13px;margin-top:8px}
</style></head><body>
<form method="POST" style="text-align:center">
<div style="font-size:48px;margin-bottom:16px">&#x1F512;</div>
<h2 style="margin-bottom:16px">Master PIN</h2>
<input type="password" name="pin" maxlength="8" placeholder="****" autofocus><br>
<button type="submit">Gir &#x2192;</button>
""" + (f'<p class="err">{err}</p>' if err else '') + """
<p style="font-size:11px;color:#555;margin-top:20px"><a href="/" style="color:#888">&#x2190; Yza</a></p>
</form></body></html>"""

def check_master_auth():
    return request.cookies.get('master_auth') == 'yes'

# ════════════════════════════════
# DISPLAY
# ════════════════════════════════
@app.route('/display')
def display_page():
    h = ('<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no"><title>Display</title>'
         '<link href="https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;700;800&family=Outfit:wght@300;500;700;900&display=swap" rel="stylesheet">'
         '<style>' + SCSS + '\n#app{height:100%;height:100dvh;display:flex;flex-direction:column;transition:background 0.3s;overflow:hidden}'
         '.mn{flex:1;display:flex;align-items:center;justify-content:center;padding:16px;text-align:center;overflow-y:auto;-webkit-overflow-scrolling:touch;min-height:0}'
         '@media(max-width:600px){.mn{padding:10px 8px}}'
         '</style></head><body>'
         '<div id="app"><div class="reconn-bar" id="rbar">Baglanyshyk uzuldi... <button onclick="location.reload()">Tazeden baglan</button></div>'
         '<div class="hdr"><div style="display:flex;align-items:center;gap:10px"><span class="logo">EST</span><span style="font-size:12px;color:#888">Event Stage Timer</span></div>'
         '<div style="display:flex;align-items:center;gap:10px"><span id="connSt" class="conn-status conn-ok">&#x25CF;</span><span id="ldot" style="font-size:11px;font-weight:700;color:#666">READY</span><span class="clk" id="clk"></span>'
         '<button class="ib" onclick="try{document.documentElement.requestFullscreen()}catch(e){}">&#x26F6;</button><a href="/" class="ib">&#x2190;</a></div></div>'
         '<div class="mn" id="ct"></div>'
         '<div class="footer"><span id="endtime"></span><span class="delta" id="delta"></span><span id="aadv"></span></div>'
         '<div style="padding:6px;text-align:center;border-top:1px solid #1a1a1a;flex-shrink:0;background:rgba(0,0,0,0.3)"><span style="font-size:9px;letter-spacing:1px;background:linear-gradient(90deg,#4fc3f7,#ffc107,#ba68c8);-webkit-background-clip:text;-webkit-text-fill-color:transparent;background-clip:text;font-weight:700">Developed by AI Team</span></div>'
         '</div>'
         '<script src="https://cdn.socket.io/4.7.5/socket.io.min.js"></script><script>\n/*__SHARED_JS__*/\n'
         'var w30={},w5={},lastWarnIdx=-1,_expired=false;\n'
         'function dCmd(n,d){d=d||{};d.cmd=n;socket.emit("master_cmd",d)}\n'
         'function onConn(ok){document.getElementById("rbar").style.display=ok?"none":"block";var cs=document.getElementById("connSt");if(cs){cs.className=ok?"conn-status conn-ok":"conn-status conn-lost";cs.innerHTML=ok?"\\u25CF":"\\u25CB"}}\n'
         'function onSU(){if(state.currentIdx!==lastWarnIdx){w30={};w5={};lastWarnIdx=state.currentIdx;_expired=false}rD()}function onSchU(){rD()}function onStgU(){rD()}\n'
         'function rD(){\n'
         'document.getElementById("endtime").textContent="Gutarys: ~"+calcEndTime();\n'
         'document.getElementById("aadv").textContent=stg.autoAdvance?"Auto-advance: ON":"";\n'
         'var dl=calcDelta();var dEl=document.getElementById("delta");if(dEl){dEl.textContent=dl.text;dEl.className="delta "+dl.cls}\n'
         'var cur=(state.currentIdx>=0&&state.currentIdx<schedule.length)?schedule[state.currentIdx]:null;\n'
         'var nxt=(state.currentIdx+1<schedule.length)?schedule[state.currentIdx+1]:null;\n'
         'var el=document.getElementById("ct"),dot=document.getElementById("ldot");\n'
         'if(state.status==="running"){dot.textContent="\\u25CF LIVE";dot.style.color="#00e676"}\n'
         'else if(state.status==="paused"){dot.textContent="\\u23F8 PAUSED";dot.style.color="#ffc107"}\n'
         'else{dot.textContent="\\u25CB READY";dot.style.color="#666"}\n'
         'if(!cur||state.status==="idle"){document.getElementById("app").style.background="#0a0a0a";document.getElementById("app").style.animation="none";\n'
         'el.innerHTML="<div><div style=\\"font-size:clamp(48px,12vw,80px)\\">\\u23F1</div><p style=\\"font-size:clamp(18px,5vw,28px);font-weight:700;margin-top:12px\\">Baslamaga tayyn</p><p style=\\"color:#888;font-size:clamp(11px,3vw,14px);margin-top:8px\\">"+schedule.length+" bolum \\u00B7 "+calcEndTime()+" cenli</p><button onclick=\\"dCmd(\'start\',{idx:0})\\" style=\\"margin-top:20px;padding:14px 40px;font-size:18px;font-weight:800;background:linear-gradient(135deg,#00c853,#00e676);border:none;border-radius:14px;color:#000;cursor:pointer;font-family:Outfit\\">\\u25B6 BASLA</button></div>";return}\n'
         'var r=gRem(),ph=gPh(),p=gProg(),pc=ph==="red"?"#ff2020":ph==="yellow"?"#ffc107":"#00e676",tc=ph==="red"?"#ff2020":ph==="yellow"?"#ffc107":"#fff";\n'
         'var h="<div style=\\"width:100%;max-width:900px;animation:slideIn 0.3s\\">";\n'
         'h+="<div style=\\"display:flex;justify-content:center;gap:16px;align-items:center;margin-bottom:8px\\"><span class=\\"bdg\\" style=\\"border-color:"+TCOLORS[cur.type]+"\\">"+ICONS[cur.type]+" "+LABELS[cur.type]+"</span>";\n'
         'h+="<span style=\\"font-size:14px;color:#666;font-family:JetBrains Mono\\">"+(state.currentIdx+1)+"/"+schedule.length+"</span></div>";\n'
         'h+="<h1 style=\\"font-size:clamp(20px,5vw,52px);font-weight:900;line-height:1.15;margin-bottom:4px;padding:0 8px\\">"+renderTitle(cur,true)+"</h1>";\n'
         'h+="<p style=\\"font-size:clamp(11px,2.5vw,14px);color:#888\\">"+calcSegTime(state.currentIdx)+" \\u00B7 "+cur.dur+" minut</p>";\n'
         'h+="<div id=\\"cd\\" style=\\"font-size:clamp(56px,15vw,200px);font-weight:800;font-family:JetBrains Mono,monospace;letter-spacing:clamp(-6px,-0.5vw,-2px);line-height:1;margin:8px 0;color:"+tc+"\\">"+fmt(r)+"</div>";\n'
         'h+="<div class=\\"ptr\\" style=\\"max-width:90%;margin:0 auto\\"><div class=\\"pfill\\" id=\\"pb\\" style=\\"width:"+p+"%;background:"+pc+"\\"></div></div>";\n'
         'h+="<div class=\\"wb\\" id=\\"wb\\" style=\\"font-size:clamp(14px,3.5vw,22px);display:"+(ph==="yellow"?"inline-block":"none")+"\\">\\u26A0\\uFE0F 30 sekunt galdy!</div>";\n'
         'h+="<div class=\\"db\\" id=\\"dbn\\" style=\\"font-size:clamp(14px,3.5vw,22px);display:"+(ph==="red"?"inline-block":"none")+"\\">\\u{1F534} WAGT GUTARDY!</div>";\n'
         'if(state.status==="stopped")h+="<div style=\\"margin-top:14px;font-size:18px;color:#4fc3f7;font-weight:700\\">\\u2713 Tamamlandy</div>";\n'
         'if(nxt&&(state.status==="stopped"||r<=0))h+="<button onclick=\\"dCmd(\'next\');\\" style=\\"margin-top:16px;padding:14px 40px;font-size:clamp(16px,4vw,22px);font-weight:800;background:linear-gradient(135deg,#00c853,#00e676);border:none;border-radius:14px;color:#000;cursor:pointer;font-family:Outfit;letter-spacing:1px\\">INDIKI \\u25B6</button>";\n'
         'if(nxt&&state.status!=="stopped"&&r>0)h+="<div class=\\"nbox\\" style=\\"margin-top:12px\\"><span style=\\"font-size:11px;color:#ffc107;font-weight:700\\">INDIKI \\u2192</span><span style=\\"font-size:clamp(13px,3vw,18px);color:#ddd\\">"+ICONS[nxt.type]+" "+esc(nxt.title)+(nxt.commenter?" \\u2014 <b style=\\"color:#ffc107\\">"+esc(nxt.commenter)+"</b>":"")+"</span><span style=\\"font-size:clamp(11px,2.5vw,13px);color:#666\\">"+nxt.dur+"m</span></div>";\n'
         'h+="</div>";el.innerHTML=h}\n'
         'setInterval(function(){\n'
         'checkFreeze();\n'
         'document.getElementById("clk").textContent=new Date().toLocaleTimeString("en-GB",{hour:"2-digit",minute:"2-digit",second:"2-digit"});\n'
         'var r=gRem(),ph=gPh(),p=gProg(),a=document.getElementById("app");\n'
         'if(ph==="red"){a.style.background="#1a0000";a.style.animation="pulseRed 0.5s infinite alternate"}\n'
         'else if(ph==="yellow"){a.style.background="#1a1500";a.style.animation="none"}\n'
         'else{a.style.background="#0a0a0a";a.style.animation="none"}\n'
         'if(state.status==="running"){var k=""+state.currentIdx;if(r<=30&&r>5&&!w30[k]){w30[k]=1;pWarn()}if(r<=5&&r>0&&!w5[k]){w5[k]=1;pBuzz()}}\n'
         'var cd=document.getElementById("cd");if(cd){cd.textContent=fmt(r);cd.style.color=ph==="red"?"#ff2020":ph==="yellow"?"#ffc107":"#fff";cd.style.animation=ph!=="normal"?"countPulse 1s infinite":"none"}\n'
         'var pb=document.getElementById("pb");if(pb){pb.style.width=p+"%";pb.style.background=ph==="red"?"#ff2020":ph==="yellow"?"#ffc107":"#00e676"}\n'
         'var wb=document.getElementById("wb");if(wb)wb.style.display=ph==="yellow"?"inline-block":"none";\n'
         'var dbn=document.getElementById("dbn");if(dbn)dbn.style.display=ph==="red"?"inline-block":"none";\n'
         'if(r<=0&&state.status==="running"&&!_expired){_expired=true;rD()}\n'
         '},200);rD();\n</script></body></html>')
    return Response(inject_data(h), content_type='text/html')

# ════════════════════════════════
# SPEAKER
# ════════════════════════════════
SPEAKER_JS = r"""
var w30={},w5={},lastWarnIdx2=-1,lastRendered="";
function onConn(ok){
  document.getElementById("rbar").style.display=ok?"none":"block";
  var cs=document.getElementById("connSt");
  if(cs){cs.className=ok?"conn-status conn-ok":"conn-status conn-lost";cs.innerHTML=ok?"\u25CF":"\u25CB"}
}
function onSU(){
  if(state.currentIdx!==lastWarnIdx2){w30={};w5={};lastWarnIdx2=state.currentIdx}
  renderSp();
}
function onSchU(){renderSp()}
function onStgU(){}

function renderSp(){
  var ci=state.currentIdx;
  var cur=(ci>=0&&ci<schedule.length)?schedule[ci]:null;
  var nw=document.getElementById("nowArea");
  var up=document.getElementById("upArea");

  if(!cur||state.status==="idle"){
    nw.innerHTML="";
    var idle='<div class="idle-box"><div>';
    idle+='<div style="font-size:clamp(48px,12vw,72px)">\u23F1</div>';
    idle+='<p style="font-size:clamp(16px,4vw,22px);font-weight:700;margin-top:12px;color:#fff">Baslamaga tayyn</p>';
    idle+='<p style="color:#888;font-size:13px;margin-top:6px">'+schedule.length+' bolum</p>';
    idle+='</div></div>';
    up.innerHTML=idle;
    return;
  }

  var r=gRem(),ph=gPh(),p=gProg();
  var tc=ph==="red"?"#ff2020":ph==="yellow"?"#ffc107":"#fff";
  var pc=ph==="red"?"#ff2020":ph==="yellow"?"#ffc107":"#00e676";
  var bg=ph==="red"?"#1a0000":ph==="yellow"?"#1a1500":"rgba(0,200,83,0.04)";
  var anim=ph==="red"?"animation:pulseRed 0.5s infinite alternate":"";
  var cdAnim=ph!=="normal"?"animation:countPulse 1s infinite":"";

  var n='<div class="now-box" style="background:'+bg+';'+anim+'">';
  n+='<div class="now-label" style="color:'+pc+'">\u25B6 HAZIRKI \u2014 '+(ci+1)+'/'+schedule.length+'</div>';
  n+='<div class="now-title" style="color:#fff">'+renderTitle(cur,true)+'</div>';
  n+='<div class="now-cd" id="cd" style="font-size:clamp(44px,14vw,80px);color:'+tc+';'+cdAnim+'">'+fmt(r)+'</div>';
  n+='<div class="ptr" style="max-width:80%;margin:8px auto 0"><div class="pfill" id="pb" style="width:'+p+'%;background:'+pc+'"></div></div>';
  n+='<div class="wb" id="wb" style="font-size:clamp(12px,3vw,16px);display:'+(ph==="yellow"?"inline-block":"none")+'">\u26A0\uFE0F 30 sekunt!</div>';
  n+='<div class="db" id="dbn" style="font-size:clamp(12px,3vw,16px);display:'+(ph==="red"?"inline-block":"none")+'">\u{1F534} WAGT GUTARDY!</div>';
  n+='</div>';
  nw.innerHTML=n;

  var key=ci+"-"+schedule.length;
  if(key===lastRendered) return;
  lastRendered=key;

  var h="";
  var rest=schedule.length-ci-1;
  if(rest<=0){
    h='<div style="text-align:center;padding:24px;color:#888">\u{1F389} Sonky bolum!</div>';
  } else {
    h+='<div class="up-label">INDIKI</div>';
    for(var i=ci+1;i<Math.min(ci+4,schedule.length);i++){
      var s=schedule[i]; var isF=i===ci+1;
      var cls="seg seg-big"+(isF?" seg-next1":"");
      h+='<div class="'+cls+'">';
      h+='<span class="seg-num">'+(i+1)+'</span>';
      h+='<span class="seg-icon" style="color:'+TCOLORS[s.type]+'">'+ICONS[s.type]+'</span>';
      h+='<div class="seg-info"><div class="seg-title">'+esc(s.title)+'</div>';
      if(s.commenter) h+='<div style="font-weight:800;color:#ffc107;font-size:clamp(16px,4.5vw,22px)">'+esc(s.commenter)+'</div>';
      h+='<div class="seg-meta">'+calcSegTime(i)+' \u00B7 '+LABELS[s.type]+'</div></div>';
      h+='<span class="seg-dur" style="color:'+(isF?"#ffc107":"#aaa")+'">'+s.dur+'m</span></div>';
    }
    if(ci+4<schedule.length){
      h+='<div class="up-label" style="margin-top:8px">SONRA</div>';
      for(var i=ci+4;i<schedule.length;i++){
        var s=schedule[i];
        h+='<div class="seg seg-sm">';
        h+='<span class="seg-num">'+(i+1)+'</span>';
        h+='<span class="seg-icon" style="color:'+TCOLORS[s.type]+'">'+ICONS[s.type]+'</span>';
        h+='<div class="seg-info"><div class="seg-title">'+esc(s.title);
        if(s.commenter) h+=' \u2014 <b style="color:#ffc107">'+esc(s.commenter)+'</b>';
        h+='</div></div>';
        h+='<span class="seg-dur">'+s.dur+'m</span></div>';
      }
    }
  }
  up.innerHTML=h;
}

setInterval(function(){
  checkFreeze();
  document.getElementById("clk").textContent=new Date().toLocaleTimeString("en-GB",{hour:"2-digit",minute:"2-digit",second:"2-digit"});
  var r=gRem(),ph=gPh(),p=gProg();
  if(state.status==="running"){var k=""+state.currentIdx;if(r<=30&&r>5&&!w30[k]){w30[k]=1;pWarn();vib([200,100,200])}if(r<=5&&r>0&&!w5[k]){w5[k]=1;pBuzz();vib([500,200,500,200,500])}}
  var cd=document.getElementById("cd");
  if(cd){cd.textContent=fmt(r);cd.style.color=ph==="red"?"#ff2020":ph==="yellow"?"#ffc107":"#fff";cd.style.animation=ph!=="normal"?"countPulse 1s infinite":"none"}
  var pb=document.getElementById("pb");
  if(pb){pb.style.width=p+"%";pb.style.background=ph==="red"?"#ff2020":ph==="yellow"?"#ffc107":"#00e676"}
  var wb=document.getElementById("wb");if(wb)wb.style.display=ph==="yellow"?"inline-block":"none";
  var dbn=document.getElementById("dbn");if(dbn)dbn.style.display=ph==="red"?"inline-block":"none";
  var nb=document.querySelector(".now-box");
  if(nb){nb.style.background=ph==="red"?"#1a0000":ph==="yellow"?"#1a1500":"rgba(0,200,83,0.04)";nb.style.animation=ph==="red"?"pulseRed 0.5s infinite alternate":"none"}
},200);

renderSp();
"""

SPEAKER_CSS = (
    '#app{height:100%;height:100dvh;display:flex;flex-direction:column;transition:background 0.3s;overflow:hidden}'
    '.now-box{padding:16px;text-align:center;flex-shrink:0;border-bottom:1px solid #222;transition:background 0.3s}'
    '.now-label{font-size:11px;font-weight:700;letter-spacing:2px;text-transform:uppercase;margin-bottom:4px}'
    '.now-title{font-size:clamp(18px,5vw,32px);font-weight:900;line-height:1.2;margin-bottom:4px}'
    '.now-cd{font-family:"JetBrains Mono",monospace;font-weight:800;letter-spacing:clamp(-2px,-0.3vw,-4px);line-height:1}'
    '.upcoming{flex:1;overflow-y:auto;-webkit-overflow-scrolling:touch;padding:8px;min-height:0}'
    '.up-label{font-size:10px;color:#666;font-weight:700;letter-spacing:1px;text-transform:uppercase;padding:4px 8px}'
    '.seg{display:flex;align-items:center;gap:10px;padding:10px 12px;border-radius:10px;margin-bottom:4px;transition:all 0.2s}'
    '.seg-big{background:rgba(255,255,255,0.05);border:1px solid #2a2a2a;padding:14px 16px;margin-bottom:6px}'
    '.seg-big .seg-title{font-size:clamp(15px,4vw,20px);font-weight:700;color:#fff}'
    '.seg-big .seg-dur{font-size:clamp(13px,3vw,16px);font-weight:700}'
    '.seg-sm{background:rgba(255,255,255,0.02);border:1px solid #1a1a1a;padding:8px 12px}'
    '.seg-sm .seg-title{font-size:12px;color:#999}'
    '.seg-sm .seg-dur{font-size:11px;color:#666}'
    '.seg-icon{font-size:clamp(16px,4vw,24px);flex-shrink:0}'
    '.seg-info{flex:1;min-width:0}'
    '.seg-title{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}'
    '.seg-meta{font-size:10px;color:#666;margin-top:1px}'
    '.seg-dur{flex-shrink:0;font-family:"JetBrains Mono",monospace}'
    '.seg-num{font-size:10px;color:#555;font-family:"JetBrains Mono",monospace;min-width:20px;text-align:center;flex-shrink:0}'
    '.seg-next1{border-color:#ffc107;background:rgba(255,193,7,0.06)}'
    '.seg-next1 .seg-title{color:#ffc107}'
    '.idle-box{flex:1;display:flex;align-items:center;justify-content:center;text-align:center;padding:20px}'
    '.ai-footer{padding:6px;text-align:center;border-top:1px solid #1a1a1a;flex-shrink:0;background:rgba(0,0,0,0.3)}'
    '.ai-footer span{font-size:9px;letter-spacing:1px;background:linear-gradient(90deg,#4fc3f7,#ffc107,#ba68c8);-webkit-background-clip:text;-webkit-text-fill-color:transparent;background-clip:text;font-weight:700}'
)

@app.route('/speaker')
def speaker_page():
    h = ('<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no"><title>Speaker</title>'
         '<link href="https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;700;800&family=Outfit:wght@300;500;700;900&display=swap" rel="stylesheet">'
         '<style>' + SCSS + '\n' + SPEAKER_CSS + '</style></head><body>'
         '<div id="app"><div class="reconn-bar" id="rbar">Baglanyshyk uzuldi... <button onclick="location.reload()">Tazeden baglan</button></div>'
         '<div class="hdr"><div style="display:flex;align-items:center;gap:8px"><span class="logo">EST</span><span style="font-size:12px;color:#888">Event Timer</span></div>'
         '<div style="display:flex;align-items:center;gap:8px"><span id="connSt" class="conn-status conn-ok">&#x25CF;</span><span class="clk" id="clk"></span><a href="/" class="ib">&#x2190;</a></div></div>'
         '<div id="nowArea"></div>'
         '<div class="upcoming" id="upArea"></div>'
         '<div class="ai-footer"><span>Developed by AI Team</span></div>'
         '</div>'
         '<script src="https://cdn.socket.io/4.7.5/socket.io.min.js"></script><script>\n/*__SHARED_JS__*/\n'
         + SPEAKER_JS +
         '</script></body></html>')
    return Response(inject_data(h), content_type='text/html')

# ════════════════════════════════
# MASTER
# ════════════════════════════════
@app.route('/master')
def master_page():
    if not check_master_auth():
        return redirect('/master-login')
    h = ('<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no"><title>Master</title>'
         '<link href="https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;700;800&family=Outfit:wght@300;500;700;900&display=swap" rel="stylesheet">'
         '<style>' + SCSS + '\n#app{height:100%;height:100dvh;display:flex;flex-direction:column;overflow:hidden}.lay{display:flex;flex:1;overflow:hidden;min-height:0}@media(max-width:768px){.lay{flex-direction:column}}'
         '.tp{flex:0 0 auto;width:clamp(280px,38%,440px);display:flex;flex-direction:column;border-right:1px solid #222;justify-content:center;overflow-y:auto;transition:background 0.3s}@media(max-width:768px){.tp{width:100%;max-height:40dvh;border-right:none;border-bottom:1px solid #222}}'
         '.cr{display:flex;gap:6px;justify-content:center;margin-top:12px;flex-wrap:wrap}'
         '.lp{flex:1;display:flex;flex-direction:column;overflow:hidden}.lh{display:flex;justify-content:space-between;align-items:center;padding:8px 12px;border-bottom:1px solid #222;flex-wrap:wrap;gap:6px;flex-shrink:0}'
         '.lh input{width:36px;background:#1a1a1a;border:1px solid #333;border-radius:4px;color:#fff;padding:2px 4px;font-size:12px;text-align:center;font-family:JetBrains Mono}'
         '.ls{flex:1;overflow-y:auto;-webkit-overflow-scrolling:touch}'
         '.si{display:flex;align-items:center;gap:4px;padding:6px 8px;border-bottom:1px solid #1a1a1a;border-left:3px solid transparent;font-size:12px}.si.act{background:rgba(255,193,7,0.08);border-left-color:#ffc107}.si.past{opacity:0.3}.si.dragover{border-top:2px solid #ffc107}'
         '.si .t{font-family:JetBrains Mono;font-size:10px;color:#666;min-width:34px}.si .ic{font-size:12px;flex-shrink:0}.si .nm{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;padding:2px 4px;cursor:pointer}.si .dr{font-size:10px;color:#666;min-width:22px;text-align:right}'
         '.mb{background:rgba(255,255,255,0.06);border:1px solid #333;border-radius:4px;color:#aaa;padding:2px 6px;cursor:pointer;font-size:11px;flex-shrink:0;font-family:Outfit}.mb:active{background:rgba(255,255,255,0.15)}'
         '.ro{display:flex;flex-direction:column;margin-right:2px}.ro button{background:none;border:none;color:#555;font-size:9px;cursor:pointer;padding:1px 3px;line-height:1}.ro button:active{color:#ffc107}'
         '.ab{width:100%;padding:10px;background:none;border:none;border-top:1px dashed #333;color:#555;font-size:12px;cursor:pointer;font-family:Outfit}'
         '.ei{background:#111;border:1px solid #444;border-radius:4px;color:#fff;padding:3px 6px;font-size:12px;font-family:Outfit}.es{background:#111;border:1px solid #444;border-radius:4px;color:#fff;padding:2px 4px;font-size:11px}'
         '.toggle{position:relative;width:40px;height:22px;display:inline-block}.toggle input{opacity:0;width:0;height:0}'
         '.toggle .slider{position:absolute;cursor:pointer;top:0;left:0;right:0;bottom:0;background:#333;border-radius:11px;transition:0.3s}'
         '.toggle .slider:before{content:"";position:absolute;height:16px;width:16px;left:3px;bottom:3px;background:#888;border-radius:50%;transition:0.3s}'
         '.toggle input:checked+.slider{background:#00c853}.toggle input:checked+.slider:before{transform:translateX(18px);background:#fff}'
         '.drag-handle{cursor:grab;padding:0 4px;color:#444;font-size:14px;touch-action:none}'
         '</style></head><body>'
         '<div id="app"><div class="reconn-bar" id="rbar">Baglanyshyk uzuldi... <button onclick="location.reload()">Tazeden baglan</button></div>'
         '<div class="hdr"><div style="display:flex;align-items:center;gap:8px"><span class="logo">EST</span><span style="font-size:12px;color:#888;font-weight:600">MASTER</span><span id="cc" style="font-size:10px;color:#00e676;margin-left:8px"></span></div>'
         '<div style="display:flex;align-items:center;gap:8px">'
         '<label class="toggle" title="Auto-advance"><input type="checkbox" id="aa" onchange="toggleAA()"><span class="slider"></span></label><span style="font-size:10px;color:#888" id="aaL">Auto</span>'
         '<span id="connSt" class="conn-status conn-ok">&#x25CF;</span><span id="ldot" style="font-size:11px;font-weight:700;color:#666"></span><span class="clk" id="clk"></span><a href="/" class="ib">\\u2190</a></div></div>'
         '<div class="lay"><div class="tp" id="tp"></div><div class="lp"><div class="lh"><span style="font-weight:700;color:#aaa;font-size:13px" id="sc"></span>'
         '<div style="display:flex;gap:4px;align-items:center"><span style="font-size:10px;color:#666">Baslangych:</span><input id="sh" type="number" value="__SH__" min="0" max="23" onchange="setStart()"><span style="color:#666">:</span><input id="sm" type="number" value="__SM__" min="0" max="59" onchange="setStart()"></div></div>'
         '<div class="ls" id="ls"></div></div></div>'
         '<div class="footer"><span id="endtime"></span><span class="delta" id="delta"></span><span id="segcount"></span></div>'
         '</div>'
         '<script src="https://cdn.socket.io/4.7.5/socket.io.min.js"></script><script>\n/*__SHARED_JS__*/\n'
         'var eId=null,eT="",eD="",w30={},w5={},dragSrcIdx=null,lastWarnIdx3=-1;\n'
         'document.getElementById("aa").checked=stg.autoAdvance||false;\n'
         'function onConn(ok){document.getElementById("rbar").style.display=ok?"none":"block";var cs=document.getElementById("connSt");if(cs){cs.className=ok?"conn-status conn-ok":"conn-status conn-lost";cs.innerHTML=ok?"\\u25CF":"\\u25CB"}}\n'
         'socket.on("client_count",function(d){document.getElementById("cc").textContent="\\u{1F4E1} "+d.count+" bagly"});\n'
         'function onSU(){if(state.currentIdx!==lastWarnIdx3){w30={};w5={};lastWarnIdx3=state.currentIdx}rr()}function onSchU(){rr()}function onStgU(){document.getElementById("aa").checked=stg.autoAdvance;rr()}\n'
         'function cmd(n,d){d=d||{};d.cmd=n;socket.emit("master_cmd",d)}\n'
         'function toggleAA(){cmd("toggle_auto",{val:document.getElementById("aa").checked})}\n'
         'function setStart(){cmd("set_start",{h:parseInt(document.getElementById("sh").value)||14,m:parseInt(document.getElementById("sm").value)||0})}\n'
         'function rr(){\n'
         'var cur=(state.currentIdx>=0&&state.currentIdx<schedule.length)?schedule[state.currentIdx]:null;\n'
         'var nxt=(state.currentIdx+1<schedule.length)?schedule[state.currentIdx+1]:null;\n'
         'var r=gRem(),ph=gPh(),p=gProg(),isA=state.status==="running"||state.status==="paused";\n'
         'var tp=document.getElementById("tp"),dot=document.getElementById("ldot");\n'
         'document.getElementById("endtime").textContent="Gutarys: ~"+calcEndTime();\n'
         'document.getElementById("segcount").textContent=schedule.length+" bolum";\n'
         'var dl=calcDelta();var dEl=document.getElementById("delta");if(dEl){dEl.textContent=dl.text;dEl.className="delta "+dl.cls}\n'
         'document.getElementById("aaL").textContent=stg.autoAdvance?"Auto ON":"Auto";\n'
         'document.getElementById("aaL").style.color=stg.autoAdvance?"#00e676":"#888";\n'
         'dot.textContent=state.status==="running"?"\\u25CF LIVE":"\\u25CB";dot.style.color=state.status==="running"?"#00e676":"#666";\n'
         'if(ph==="red")tp.style.background="rgba(255,0,0,0.06)";else if(ph==="yellow")tp.style.background="rgba(255,193,7,0.06)";else tp.style.background="transparent";\n'
         'if(!cur||state.status==="idle"){tp.innerHTML="<div style=\\"text-align:center;padding:40px\\"><p style=\\"color:#888;font-size:16px\\">Bolumi saylan we \\u25B6 basyn</p></div>"}\n'
         'else{var ct="";if(state.status==="running")ct="<button class=\\"btn by\\" onclick=\\"cmd(\'pause\')\\">\\u23F8 Dur</button>";else if(state.status==="paused")ct="<button class=\\"btn bg\\" onclick=\\"cmd(\'resume\')\\">\\u25B6 Dowam</button>";\n'
         'var tc=ph==="red"?"#ff2020":ph==="yellow"?"#ffc107":"#fff",pc=ph==="red"?"#ff2020":ph==="yellow"?"#ffc107":"#00e676";\n'
         'tp.innerHTML="<div style=\\"text-align:center;padding:16px 10px\\"><span class=\\"bdg\\" style=\\"border-color:"+TCOLORS[cur.type]+"\\">"+ICONS[cur.type]+" "+esc(cur.title)+"</span>"+'
         '"<div id=\\"cd\\" style=\\"font-size:clamp(48px,10vw,110px);font-weight:800;font-family:JetBrains Mono,monospace;letter-spacing:-3px;line-height:1;margin:8px 0;color:"+tc+"\\">"+fmt(r)+"</div>"+'
         '"<div class=\\"ptr\\" style=\\"max-width:400px;margin:0 auto\\"><div class=\\"pfill\\" id=\\"pb\\" style=\\"width:"+p+"%;background:"+pc+"\\"></div></div>"+'
         '"<div class=\\"wb\\" id=\\"wb\\" style=\\"display:"+(ph==="yellow"?"inline-block":"none")+"\\">\\u26A0 30 sek</div>"+'
         '"<div class=\\"db\\" id=\\"dbn\\" style=\\"display:"+(ph==="red"?"inline-block":"none")+"\\">\\u{1F534} GUTARDY</div>"+'
         '"<div class=\\"cr\\"><button class=\\"btn bw\\" onclick=\\"cmd(\'prev\')\\" "+(state.currentIdx<=0?"disabled":"")+">\\u23EE</button>"+ct+"<button class=\\"btn br\\" onclick=\\"cmd(\'stop\')\\">\\u23F9</button><button class=\\"btn bg\\" onclick=\\"cmd(\'next\')\\" "+(state.currentIdx>=schedule.length-1?"disabled":"")+">\\u23ED</button></div>"+'
         '(nxt?"<div class=\\"nbox\\" style=\\"font-size:12px\\"><span style=\\"color:#ffc107;font-weight:700\\">INDIKI \\u2192</span> "+ICONS[nxt.type]+" "+esc(nxt.title)+(nxt.commenter?" \\u2014 <b style=\\"color:#ffc107\\">"+esc(nxt.commenter)+"</b>":"")+" ("+nxt.dur+"m)</div>":"")+'
         '"<div style=\\"margin-top:12px\\"><button class=\\"btn br\\" style=\\"font-size:11px\\" onclick=\\"cmd(\'reset\')\\">\\u21BA Reset</button></div></div>"}\n'
         'document.getElementById("sc").textContent="Tertip ("+schedule.length+")";\n'
         'var ls=document.getElementById("ls"),h="",types=["speech","video","break","comments","anons"];\n'
         'for(var i=0;i<schedule.length;i++){var s=schedule[i],isP=state.currentIdx===i&&isA,isPst=state.currentIdx>i&&isA,cls="si"+(isP?" act":"")+(isPst?" past":"");\n'
         'if(eId===s.id){h+="<div class=\\""+cls+"\\"><div style=\\"display:flex;gap:4px;align-items:center;flex:1;flex-wrap:wrap\\"><input class=\\"ei\\" id=\\"et\\" value=\\""+esc(eT)+"\\" style=\\"flex:1;min-width:100px\\"><input class=\\"ei\\" id=\\"ed\\" type=\\"number\\" min=\\"1\\" value=\\""+eD+"\\" style=\\"width:48px\\"><span style=\\"font-size:10px;color:#888\\">min</span><select class=\\"es\\" id=\\"ety\\">";\n'
         'for(var ti=0;ti<types.length;ti++)h+="<option value=\\""+types[ti]+"\\""+(s.type===types[ti]?" selected":"")+">"+LABELS[types[ti]]+"</option>";\n'
         'h+="</select><button class=\\"mb\\" style=\\"color:#00e676;border-color:#00c853\\" onclick=\\"svEd(\'"+s.id+"\')\\">\\u2713</button><button class=\\"mb\\" style=\\"color:#f44\\" onclick=\\"cnEd()\\">\\u2715</button></div></div>"}\n'
         'else{h+="<div class=\\""+cls+"\\" draggable=\\"true\\" data-idx=\\""+i+"\\" ondragstart=\\"dStart(event,"+i+")\\" ondragover=\\"dOver(event)\\" ondrop=\\"dDrop(event,"+i+")\\" ondragend=\\"dEnd(event)\\">"+'
         '"<span class=\\"drag-handle\\">\\u2800\\u2800\\u283F</span>"+'
         '"<div class=\\"ro\\"><button onclick=\\"cmd(\'move\',{idx:"+i+",dir:-1})\\" "+(i===0?"disabled":"")+">\\u25B2</button><button onclick=\\"cmd(\'move\',{idx:"+i+",dir:1})\\" "+(i>=schedule.length-1?"disabled":"")+">\\u25BC</button></div>"+'
         '"<span class=\\"t\\">"+calcSegTime(i)+"</span><span class=\\"ic\\" style=\\"color:"+TCOLORS[s.type]+"\\">"+ICONS[s.type]+"</span>"+'
         '"<span class=\\"nm\\" style=\\"color:"+(isP?"#fff":"#ccc")+"\\" onclick=\\"stEd(\'"+s.id+"\')\\">"+esc(s.title)+(s.commenter?" <b style=\\"color:#ffc107\\">"+esc(s.commenter)+"</b>":"")+"</span><span class=\\"dr\\">"+s.dur+"m</span>"+'
         '(!isP?"<button class=\\"mb\\" onclick=\\"cmd(\'start\',{idx:"+i+"})\\">\\u25B6</button>":"<button class=\\"mb\\" style=\\"color:#ffc107\\">\\u25CF</button>")+'
         '"<button class=\\"mb\\" onclick=\\"stEd(\'"+s.id+"\')\\">\\u270E</button>"+'
         '"<button class=\\"mb\\" style=\\"color:#f44\\" onclick=\\"cmd(\'remove\',{id:\'"+s.id+"\'})\\">\\u2715</button></div>"}}\n'
         'h+="<button class=\\"ab\\" onclick=\\"cmd(\'add\')\\">+ Taze bolum gos</button>";ls.innerHTML=h;\n'
         'var ae=document.querySelector(".si.act");if(ae)ae.scrollIntoView({block:"nearest",behavior:"smooth"})}\n'
         '// Drag and drop\n'
         'function dStart(e,i){dragSrcIdx=i;e.dataTransfer.effectAllowed="move";e.dataTransfer.setData("text/plain",i);e.target.style.opacity="0.3"}\n'
         'function dOver(e){e.preventDefault();e.dataTransfer.dropEffect="move";var t=e.target.closest(".si");if(t)t.classList.add("dragover")}\n'
         'function dDrop(e,i){e.preventDefault();e.stopPropagation();document.querySelectorAll(".si").forEach(function(el){el.classList.remove("dragover")});\n'
         'if(dragSrcIdx!==null&&dragSrcIdx!==i){cmd("move_to",{from:dragSrcIdx,to:i})}dragSrcIdx=null}\n'
         'function dEnd(e){e.target.style.opacity="1";document.querySelectorAll(".si").forEach(function(el){el.classList.remove("dragover")})}\n'
         'function stEd(id){for(var i=0;i<schedule.length;i++)if(schedule[i].id===id){eId=id;eT=schedule[i].title;eD=String(schedule[i].dur);break}rr();var el=document.getElementById("et");if(el)el.focus()}\n'
         'function svEd(id){var t=document.getElementById("et"),d=document.getElementById("ed"),ty=document.getElementById("ety");eId=null;cmd("edit",{id:id,title:t?t.value:eT,dur:Math.max(1,parseInt(d?d.value:eD)),type:ty?ty.value:"speech"})}\n'
         'function cnEd(){eId=null;rr()}\n'
         'setInterval(function(){\n'
         'checkFreeze();\n'
         'document.getElementById("clk").textContent=new Date().toLocaleTimeString("en-GB",{hour:"2-digit",minute:"2-digit",second:"2-digit"});\n'
         'var r=gRem(),ph=gPh(),p=gProg(),tp=document.getElementById("tp");\n'
         'if(ph==="red")tp.style.background="rgba(255,0,0,0.06)";else if(ph==="yellow")tp.style.background="rgba(255,193,7,0.06)";else tp.style.background="transparent";\n'
         'if(state.status==="running"){var k=""+state.currentIdx;if(r<=30&&r>5&&!w30[k]){w30[k]=1;pWarn()}if(r<=5&&r>0&&!w5[k]){w5[k]=1;pBuzz()}}\n'
         'var cd=document.getElementById("cd");if(cd){cd.textContent=fmt(r);cd.style.color=ph==="red"?"#ff2020":ph==="yellow"?"#ffc107":"#fff"}\n'
         'var pb=document.getElementById("pb");if(pb){pb.style.width=p+"%";pb.style.background=ph==="red"?"#ff2020":ph==="yellow"?"#ffc107":"#00e676"}\n'
         'var wb=document.getElementById("wb");if(wb)wb.style.display=ph==="yellow"?"inline-block":"none";\n'
         'var dbn=document.getElementById("dbn");if(dbn)dbn.style.display=ph==="red"?"inline-block":"none"\n'
         '},200);rr();\n</script></body></html>')
    h = h.replace('__SH__', str(settings.get('startH',14))).replace('__SM__', str(settings.get('startM',0)))
    return Response(inject_data(h), content_type='text/html')

# ════════════════════════════════
# API & SOCKETS
# ════════════════════════════════
@app.route('/api/ip')
def get_ip():
    return jsonify({"addresses": [get_lan_ip()]})

@socketio.on('connect')
def on_connect():
    global client_count
    client_count += 1
    emit('state_update', timer_state, broadcast=False)
    emit('schedule_update', schedule, broadcast=False)
    emit('settings_update', settings, broadcast=False)
    socketio.emit('client_count', {'count': client_count})

@socketio.on('disconnect')
def on_disconnect():
    global client_count
    client_count = max(0, client_count - 1)
    socketio.emit('client_count', {'count': client_count})

@socketio.on('ping_time')
def on_ping(data):
    emit('pong_time', {'t0': data.get('t0', 0), 'server_time': time.time()})

@socketio.on('resync')
def on_resync(data=None):
    emit('state_update', timer_state, broadcast=False)
    emit('schedule_update', schedule, broadcast=False)
    emit('settings_update', settings, broadcast=False)

@socketio.on('master_cmd')
def on_master_cmd(data):
    global schedule, timer_state, settings
    with state_lock:
        c = data.get('cmd')
        v = timer_state['ver'] + 1
        if c == 'start':
            timer_state = {"currentIdx":data.get('idx',0),"status":"running","startedAt":time.time(),"elapsed":0,"ver":v}
        elif c == 'stop' and timer_state['status'] in ('running','paused'):
            e = timer_state.get('elapsed',0)
            if timer_state['status']=='running' and timer_state.get('startedAt'): e += time.time()-timer_state['startedAt']
            timer_state = {**timer_state,"status":"stopped","startedAt":None,"elapsed":e,"ver":v}
        elif c == 'pause' and timer_state['status']=='running':
            e = timer_state.get('elapsed',0)
            if timer_state.get('startedAt'): e += time.time()-timer_state['startedAt']
            timer_state = {**timer_state,"status":"paused","startedAt":None,"elapsed":e,"ver":v}
        elif c == 'resume' and timer_state['status']=='paused':
            timer_state = {**timer_state,"status":"running","startedAt":time.time(),"ver":v}
        elif c == 'next':
            n = timer_state['currentIdx']+1
            if n < len(schedule): timer_state = {"currentIdx":n,"status":"running","startedAt":time.time(),"elapsed":0,"ver":v}
        elif c == 'prev':
            p = timer_state['currentIdx']-1
            if p >= 0: timer_state = {"currentIdx":p,"status":"running","startedAt":time.time(),"elapsed":0,"ver":v}
        elif c == 'reset':
            timer_state = {"currentIdx":-1,"status":"idle","startedAt":None,"elapsed":0,"ver":v}
        elif c == 'edit':
            for s in schedule:
                if s['id']==data.get('id'):
                    if 'title' in data: s['title']=data['title']
                    if 'dur' in data: s['dur']=max(1,int(data['dur']))
                    if 'type' in data: s['type']=data['type']
                    break
            socketio.emit('schedule_update', schedule)
        elif c == 'move':
            idx,d = data.get('idx',0),data.get('dir',0)
            ni = idx+d
            if 0<=ni<len(schedule):
                schedule[idx],schedule[ni]=schedule[ni],schedule[idx]
                if timer_state['currentIdx']==idx: timer_state['currentIdx']=ni
                elif timer_state['currentIdx']==ni: timer_state['currentIdx']=idx
            socketio.emit('schedule_update', schedule)
        elif c == 'move_to':
            fr,to = data.get('from',0),data.get('to',0)
            if 0<=fr<len(schedule) and 0<=to<len(schedule) and fr!=to:
                item = schedule.pop(fr)
                schedule.insert(to, item)
                ci = timer_state['currentIdx']
                if ci == fr: timer_state['currentIdx'] = to
                elif fr < ci <= to: timer_state['currentIdx'] = ci - 1
                elif to <= ci < fr: timer_state['currentIdx'] = ci + 1
            socketio.emit('schedule_update', schedule)
        elif c == 'remove':
            rid = data.get('id')
            rm_idx = next((i for i,s in enumerate(schedule) if s['id']==rid), -1)
            schedule = [s for s in schedule if s['id']!=rid]
            if rm_idx >= 0:
                ci = timer_state['currentIdx']
                if ci == rm_idx:
                    # Removing active segment → stop
                    timer_state = {**timer_state,"status":"stopped","startedAt":None,"elapsed":0,"ver":v}
                    if ci >= len(schedule): timer_state['currentIdx'] = len(schedule)-1
                elif ci > rm_idx:
                    timer_state['currentIdx'] = ci - 1
            socketio.emit('schedule_update', schedule)
        elif c == 'add':
            schedule.append({"id":"s"+str(int(time.time()*1000)),"title":"Taze bolum","dur":5,"type":"speech"})
            socketio.emit('schedule_update', schedule)
        elif c == 'toggle_auto':
            settings['autoAdvance'] = bool(data.get('val', False))
            socketio.emit('settings_update', settings)
        elif c == 'set_start':
            settings['startH'] = data.get('h', 14)
            settings['startM'] = data.get('m', 0)
            socketio.emit('settings_update', settings)
        socketio.emit('state_update', timer_state)
        save_data()

# ════════════════════════════════
# RUN
# ════════════════════════════════
if __name__ == '__main__':
    ip = get_lan_ip()
    print(f"""
 ══════════════════════════════════════════════
   Event Stage Timer v2
 ══════════════════════════════════════════════

  Home:     http://{ip}:5000
  Master:   http://{ip}:5000/master  (PIN: {MASTER_PIN})
  Display:  http://{ip}:5000/display
  Speaker:  http://{ip}:5000/speaker

  All devices must be on same WiFi!

  New: PIN protection, auto-advance, QR codes,
       drag-drop, persistence, estimated end time
 ══════════════════════════════════════════════
    """)
    # Start auto-advance background thread
    t = threading.Thread(target=auto_advance_loop, daemon=True)
    t.start()
    socketio.run(app, host='0.0.0.0', port=5000, debug=False, allow_unsafe_werkzeug=True)
