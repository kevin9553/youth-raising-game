# -*- coding: utf-8 -*-
"""
網頁遠端桌面 — 離家模式主機（裝在家裡要被連回的電腦）

不需要開瀏覽器、不需要有人按分享：這支程式自己截圖、自己傳畫面、
自己接收滑鼠鍵盤指令。手機或別台電腦打開 home.html，輸入 ID 和密碼即可連回。

  第一次設定：   python home_host.py --setup
  執行：         python home_host.py        （開機自動啟動時用 pythonw，不會有視窗）
  停止：         python home_host.py --stop

安全：
  - 密碼不會在網路上傳送，用 HMAC 挑戰碼在加密通道裡驗證
  - 密碼連錯 5 次鎖 10 分鐘
  - 驗證成功前只送黑畫面、不接受任何指令
  - 有人連線時，螢幕上方會出現紅色提示條，點它就能立刻踢掉對方

需要套件：pip install aiortc mss numpy websockets pyautogui
"""
import asyncio, fractions, hashlib, hmac, json, logging, os, platform, secrets, sys, threading, time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
CFG_PATH = os.path.join(HERE, "home_config.json")
PID_PATH = os.path.join(HERE, "home_host.pid")
LOG_PATH = os.path.join(HERE, "home_host.log")
PREFIX = "homerd-"
SYS = platform.system()

logging.basicConfig(filename=LOG_PATH, level=logging.INFO, encoding="utf-8",
                    format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("home")

def say(*a):
    msg = " ".join(str(x) for x in a)
    log.info(msg)
    if sys.stdout:
        try: print(msg)
        except Exception: pass

# ---------------- 設定 ----------------
def setup():
    import re, getpass
    print("=== 離家模式設定 ===")
    while True:
        hid = input("電腦 ID（英文或數字 4~32 字，例如 myhome2026）：").strip()
        if re.fullmatch(r"[A-Za-z0-9]{4,32}", hid): break
        print("格式不對，再輸入一次。")
    while True:
        pw = getpass.getpass("連線密碼（至少 8 個字，輸入時不會顯示）：")
        if len(pw) >= 8 and pw == getpass.getpass("再輸入一次密碼："): break
        print("密碼太短或兩次不一樣。")
    fps = input("每秒幾張畫面（預設 15，網路慢可改 8）：").strip() or "15"
    mw = input("畫面最大寬度（預設 1600，網路慢可改 1280）：").strip() or "1600"
    print("TURN 中繼（選填，手機網路常連不上再填；直接 Enter 跳過）")
    turn = input("  TURN 網址（例如 turn:xxx.metered.live:80）：").strip()
    tu = input("  TURN 帳號：").strip() if turn else ""
    tp = input("  TURN 密碼：").strip() if turn else ""
    cfg = {"id": hid, "password": pw, "fps": max(2, min(30, int(fps))), "max_width": max(640, int(mw)),
           "turn": {"urls": turn, "username": tu, "credential": tp} if turn else None}
    with open(CFG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    print(f"已儲存設定：{CFG_PATH}")
    if SYS == "Windows" and input("要開機自動啟動嗎？(y/n)：").strip().lower() == "y":
        startup = os.path.join(os.environ["APPDATA"], r"Microsoft\Windows\Start Menu\Programs\Startup")
        pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        bat = os.path.join(startup, "home_remote_desktop.bat")
        with open(bat, "w", encoding="mbcs") as f:
            f.write(f'@echo off\r\nstart "" "{pyw}" "{os.path.abspath(__file__)}"\r\n')
        print(f"已加入開機啟動：{bat}")
    print(f"\n完成！手機打開 home.html，輸入 ID「{hid}」和密碼即可連回。")

def load_cfg():
    try:
        with open(CFG_PATH, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        say("找不到設定檔，請先執行：python home_host.py --setup")
        sys.exit(1)

def stop_running():
    try:
        pid = int(open(PID_PATH).read().strip())
    except Exception:
        print("沒有正在執行的主機。"); return
    try:
        if SYS == "Windows":
            os.system(f"taskkill /F /PID {pid} >nul 2>nul")
        else:
            os.kill(pid, 15)
        print("已停止。")
    except Exception as e:
        print("停止失敗：", e)
    try: os.remove(PID_PATH)
    except Exception: pass

# ---------------- 防止睡眠 ----------------
def keep_awake():
    if SYS == "Windows":
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001 | 0x00000002)
    elif SYS == "Darwin":
        import subprocess
        subprocess.Popen(["caffeinate", "-dims", "-w", str(os.getpid())])

# ---------------- 主程式 ----------------
def run():
    cfg = load_cfg()
    try:
        import numpy as np, mss, websockets, pyautogui
        from av import VideoFrame
        from aiortc import (RTCPeerConnection, RTCSessionDescription, RTCConfiguration,
                            RTCIceServer, VideoStreamTrack)
    except ImportError as e:
        say("缺少套件：", e, "\n請執行：pip install aiortc mss numpy websockets pyautogui")
        sys.exit(1)
    import remote_helper as rh  # 共用滑鼠鍵盤處理

    try:  # 提高畫質（預設太糊，文字看不清楚）
        import aiortc.codecs.vpx as vpx
        vpx.DEFAULT_BITRATE = 1_500_000
        vpx.MAX_BITRATE = 4_000_000
    except Exception:
        pass

    with open(PID_PATH, "w") as f:
        f.write(str(os.getpid()))
    keep_awake()

    HOST_ID = PREFIX + cfg["id"]
    PASSWORD = cfg["password"].encode("utf-8")
    FPS = cfg.get("fps", 15)
    MAX_W = cfg.get("max_width", 1600)
    ice = [RTCIceServer(urls=["stun:stun.l.google.com:19302", "stun:stun1.l.google.com:19302"])]
    if cfg.get("turn"):
        t = cfg["turn"]
        ice.append(RTCIceServer(urls=[t["urls"]], username=t.get("username") or None,
                                credential=t.get("credential") or None))

    state = {"active": None, "online": False}
    fails = []                     # 密碼錯誤的時間
    sessions = set()
    cap_exec = ThreadPoolExecutor(1)   # 截圖
    in_exec = ThreadPoolExecutor(1)    # 滑鼠鍵盤（照順序執行）
    tl = threading.local()

    with mss.mss() as m0:
        MON = dict(m0.monitors[1])      # 主螢幕
    SW, SH = MON["width"], MON["height"]
    if SW > MAX_W:
        OW, OH = MAX_W, int(SH * MAX_W / SW)
    else:
        OW, OH = SW, SH
    OW -= OW % 2; OH -= OH % 2
    BLACK = np.zeros((OH, OW, 4), dtype=np.uint8)
    say(f"螢幕 {SW}x{SH}，傳送 {OW}x{OH} @ {FPS}fps")

    def grab(authed):
        if not authed:
            return VideoFrame.from_ndarray(BLACK, format="bgra")
        if not hasattr(tl, "sct"):
            tl.sct = mss.mss()
        shot = tl.sct.grab(MON)
        arr = np.array(shot, dtype=np.uint8)            # BGRA，可寫入
        try:                                            # 畫滑鼠游標
            cx, cy = pyautogui.position()
            cx -= MON["left"]; cy -= MON["top"]
            r = max(6, SW // 300)
            if 0 <= cx < SW and 0 <= cy < SH:
                y0, y1, x0, x1 = max(cy - r, 0), min(cy + r, SH), max(cx - r, 0), min(cx + r, SW)
                arr[y0:y1, x0:x1, :3] = 0
                arr[max(cy-r+2,0):min(cy+r-2,SH), max(cx-r+2,0):min(cx+r-2,SW), :3] = 255
        except Exception:
            pass
        fr = VideoFrame.from_ndarray(arr, format="bgra")
        if (OW, OH) != (SW, SH):
            fr = fr.reformat(width=OW, height=OH)
        return fr

    class ScreenTrack(VideoStreamTrack):
        kind = "video"
        def __init__(self, sess):
            super().__init__()
            self.sess, self.t0, self.n = sess, None, 0
        async def recv(self):
            loop = asyncio.get_running_loop()
            if self.t0 is None:
                self.t0 = time.time()
            self.n += 1
            wait = self.t0 + self.n / FPS - time.time()
            if wait > 0:
                await asyncio.sleep(wait)
            elif wait < -1:
                self.t0, self.n = time.time(), 0
            fr = await loop.run_in_executor(cap_exec, grab, self.sess.authed)
            if not hasattr(self, "p0"):
                self.p0, self.lp = time.time(), -1
            pts = max(int((time.time() - self.p0) * 90000), self.lp + 1)
            self.lp = pts
            fr.pts = pts
            fr.time_base = fractions.Fraction(1, 90000)
            return fr

    class Session:
        def __init__(self, src):
            self.src = src
            self.pc = RTCPeerConnection(RTCConfiguration(iceServers=ice))
            self.authed = False
            self.name = "?"
            self.nonce = secrets.token_hex(16)
            self.ch = None
            self.track = ScreenTrack(self)
            self.closed = False

        def send(self, obj):
            try:
                if self.ch and self.ch.readyState == "open":
                    self.ch.send(json.dumps(obj))
            except Exception:
                pass

        async def close(self):
            if self.closed: return
            self.closed = True
            sessions.discard(self)
            if self.authed:
                in_exec.submit(rh.handle, {"k": "reset"})
                if state["active"] is self:
                    state["active"] = None
                say(f"中斷連線：{self.name}")
            try: await self.pc.close()
            except Exception: pass

    def locked():
        now = time.time()
        fails[:] = [t for t in fails if now - t < 600]
        return len(fails) >= 5

    async def on_offer(ws, src, payload):
        sdp = payload.get("sdp") if isinstance(payload, dict) else None
        if not isinstance(src, str) or not isinstance(sdp, str) or len(sdp) > 30000:
            return
        if len([s for s in sessions if not s.authed]) >= 3:
            return
        s = Session(src)
        sessions.add(s)
        pc = s.pc

        @pc.on("datachannel")
        def on_dc(ch):
            s.ch = ch
            if locked():
                s.send({"t": "locked"})
                asyncio.get_running_loop().call_later(0.5, lambda: asyncio.ensure_future(s.close()))
                return
            s.send({"t": "nonce", "n": s.nonce})

            @ch.on("message")
            def on_msg(raw):
                try:
                    m = json.loads(raw)
                except Exception:
                    return
                if not isinstance(m, dict): return
                t = m.get("t")
                if t == "auth" and not s.authed:
                    good = hmac.new(PASSWORD, s.nonce.encode(), hashlib.sha256).hexdigest()
                    if not locked() and hmac.compare_digest(good, str(m.get("h", ""))):
                        s.authed = True
                        s.name = str(m.get("name", ""))[:20] or "遠端裝置"
                        for o in list(sessions):        # 一次只允許一人
                            if o is not s and o.authed:
                                o.send({"t": "kicked"}); asyncio.ensure_future(o.close())
                        state["active"] = s
                        s.send({"t": "ok", "w": SW, "h": SH})
                        say(f"連線成功：{s.name}")
                    else:
                        fails.append(time.time())
                        say("密碼錯誤")
                        s.send({"t": "locked" if locked() else "bad"})
                        asyncio.get_running_loop().call_later(0.5, lambda: asyncio.ensure_future(s.close()))
                elif t == "in" and s.authed and isinstance(m.get("e"), list):
                    for ev in m["e"][:100]:
                        if isinstance(ev, dict):
                            in_exec.submit(safe_handle, ev)

        @pc.on("connectionstatechange")
        async def on_state():
            if pc.connectionState in ("failed", "closed", "disconnected"):
                await s.close()

        try:
            await pc.setRemoteDescription(RTCSessionDescription(sdp=sdp, type="offer"))
            pc.addTrack(s.track)
            await pc.setLocalDescription(await pc.createAnswer())
            await ws.send(json.dumps({"type": "ANSWER", "dst": src,
                                      "payload": {"sdp": pc.localDescription.sdp}}))
        except Exception as e:
            say("建立連線失敗：", e)
            await s.close(); return
        await asyncio.sleep(25)                      # 25 秒內沒通過驗證就斷
        if not s.authed:
            await s.close()

    def safe_handle(ev):
        try: rh.handle(ev)
        except Exception as e: log.warning("指令錯誤：%s", e)

    async def heartbeat(ws):
        while True:
            await ws.send('{"type":"HEARTBEAT"}')
            await asyncio.sleep(5)

    async def signaling():
        while True:
            url = (f"wss://0.peerjs.com:443/peerjs?key=peerjs&id={HOST_ID}"
                   f"&token={secrets.token_hex(8)}&version=1.5.4")
            try:
                async with websockets.connect(url, ping_interval=None, max_size=2**20) as ws:
                    hb = asyncio.create_task(heartbeat(ws))
                    try:
                        async for raw in ws:
                            try: m = json.loads(raw)
                            except Exception: continue
                            t = m.get("type")
                            if t == "OPEN":
                                state["online"] = True
                                say(f"已上線，ID：{cfg['id']}")
                            elif t == "ID-TAKEN":
                                say("ID 暫時被占用（可能是剛斷線還沒釋放），15 秒後重試")
                                await asyncio.sleep(15); break
                            elif t == "OFFER":
                                asyncio.create_task(on_offer(ws, m.get("src"), m.get("payload")))
                            elif t in ("ERROR", "INVALID-KEY"):
                                say("伺服器錯誤：", m.get("payload"))
                    finally:
                        hb.cancel(); state["online"] = False
            except Exception as e:
                say("連線伺服器中斷，稍後重試：", e)
            await asyncio.sleep(5)

    loop = asyncio.new_event_loop()
    threading.Thread(target=lambda: loop.run_until_complete(signaling()), daemon=True).start()

    async def kick_all():
        for s in list(sessions):
            s.send({"t": "kicked"}); await s.close()

    # 螢幕上的提示條（有人連線才出現）
    try:
        import tkinter as tk
    except ImportError:
        while True: time.sleep(3600)
    root = tk.Tk()
    root.title("遠端桌面")
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    lbl = tk.Label(root, text="", bg="#c8402f", fg="white", padx=14, pady=6,
                   font=("Microsoft JhengHei" if SYS == "Windows" else "TkDefaultFont", 11))
    lbl.pack()
    lbl.bind("<Button-1>", lambda e: asyncio.run_coroutine_threadsafe(kick_all(), loop))
    root.withdraw()
    shown = [False]
    def poll():
        a = state["active"]
        if a and not shown[0]:
            lbl.config(text=f"「{a.name}」正在遠端操控這台電腦　（點這裡中斷）")
            root.update_idletasks()
            x = (root.winfo_screenwidth() - root.winfo_reqwidth()) // 2
            root.geometry(f"+{x}+0"); root.deiconify(); shown[0] = True
        elif not a and shown[0]:
            root.withdraw(); shown[0] = False
        root.after(700, poll)
    poll()
    say("離家模式主機已啟動。關閉：python home_host.py --stop")
    root.mainloop()

if __name__ == "__main__":
    if "--setup" in sys.argv:
        setup()
    elif "--stop" in sys.argv:
        stop_running()
    else:
        run()
