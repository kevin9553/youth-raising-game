# -*- coding: utf-8 -*-
"""
網頁遠端桌面 — 遠端助手（裝在「被操控」的電腦上）

作用：
  1. 在 http://localhost:8765 提供分享端網頁（index.html 要放在同一個資料夾）
  2. 收到觀看者的滑鼠／鍵盤指令後，真的去動這台電腦的滑鼠和鍵盤

安全：
  - 只聽 127.0.0.1，區網或外網都連不到這支程式
  - 每次啟動產生隨機通行碼，只有它自己送出的網頁拿得到，其他網站無法冒用
  - 觀看者要先經過你在網頁上按「允許操控」，指令才會被轉過來
  - 關掉這個視窗，操控立刻失效

需要：Python 3.8 以上、pip install pyautogui
"""
import json, os, platform, re, secrets, sys, threading, webbrowser
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

try:
    import pyautogui
    import pyperclip
except ImportError:
    print("缺少套件，請先執行：  pip install pyautogui")
    input("按 Enter 結束…")
    sys.exit(1)

PORT = 8765
TOKEN = secrets.token_hex(16)
HERE = os.path.dirname(os.path.abspath(__file__))
SYS = platform.system()  # Windows / Darwin / Linux
pyautogui.FAILSAFE = False
pyautogui.PAUSE = 0
SCREEN_W, SCREEN_H = pyautogui.size()
MOD = "command" if SYS == "Darwin" else "ctrl"
META = "command" if SYS == "Darwin" else "win"

KEYMAP = {
    "Space": "space", "Enter": "enter", "NumpadEnter": "enter", "Backspace": "backspace",
    "Tab": "tab", "Escape": "esc", "Delete": "delete", "Insert": "insert",
    "Home": "home", "End": "end", "PageUp": "pageup", "PageDown": "pagedown",
    "ArrowUp": "up", "ArrowDown": "down", "ArrowLeft": "left", "ArrowRight": "right",
    "ShiftLeft": "shiftleft", "ShiftRight": "shiftright",
    "ControlLeft": "ctrlleft", "ControlRight": "ctrlright",
    "AltLeft": "altleft", "AltRight": "altright",
    "MetaLeft": META, "MetaRight": META, "CapsLock": "capslock",
    "Minus": "-", "Equal": "=", "BracketLeft": "[", "BracketRight": "]",
    "Backslash": "\\", "Semicolon": ";", "Quote": "'", "Comma": ",",
    "Period": ".", "Slash": "/", "Backquote": "`", "PrintScreen": "printscreen",
    "NumpadAdd": "add", "NumpadSubtract": "subtract", "NumpadMultiply": "multiply",
    "NumpadDivide": "divide", "NumpadDecimal": "decimal",
}
# 組合鍵用的名稱（網頁上的快捷按鈕）
NAMEMAP = {"mod": MOD, "meta": META, "ctrl": "ctrl", "alt": "alt", "shift": "shift",
           "enter": "enter", "esc": "esc", "tab": "tab", "backspace": "backspace",
           "delete": "delete", "up": "up", "down": "down", "left": "left", "right": "right",
           "home": "home", "end": "end", "space": "space"}

def code_to_key(c):
    if not isinstance(c, str):
        return None
    if re.fullmatch(r"Key[A-Z]", c):
        return c[3].lower()
    if re.fullmatch(r"Digit[0-9]", c):
        return c[5]
    if re.fullmatch(r"Numpad[0-9]", c):
        return "num" + c[6]
    if re.fullmatch(r"F([1-9]|1[0-2])", c):
        return c.lower()
    return KEYMAP.get(c)

def combo_key(n):
    if not isinstance(n, str):
        return None
    n = n.lower()
    if n in NAMEMAP:
        return NAMEMAP[n]
    if re.fullmatch(r"[a-z0-9]", n) or re.fullmatch(r"f([1-9]|1[0-2])", n):
        return n
    return None

held_keys, held_btns = set(), set()
lock = threading.Lock()

def pos(e):
    x = min(max(float(e["x"]), 0.0), 1.0) * (SCREEN_W - 1)
    y = min(max(float(e["y"]), 0.0), 1.0) * (SCREEN_H - 1)
    return int(round(x)), int(round(y))

def btn(e):
    b = e.get("b", "left")
    return b if b in ("left", "right", "middle") else "left"

def release_all():
    for k in list(held_keys):
        try: pyautogui.keyUp(k)
        except Exception: pass
    for b in list(held_btns):
        try: pyautogui.mouseUp(button=b)
        except Exception: pass
    held_keys.clear(); held_btns.clear()

def handle(e):
    k = e.get("k")
    if k == "m":
        pyautogui.moveTo(*pos(e))
    elif k == "d":
        b = btn(e); pyautogui.mouseDown(*pos(e), button=b); held_btns.add(b)
    elif k == "u":
        b = btn(e)
        if "x" in e: pyautogui.mouseUp(*pos(e), button=b)
        else: pyautogui.mouseUp(button=b)
        held_btns.discard(b)
    elif k == "c":
        pyautogui.click(*pos(e), button=btn(e), clicks=2 if e.get("n") == 2 else 1)
    elif k == "w":
        dy = float(e.get("dy", 0))
        if SYS == "Windows":
            amt = int(-dy * 120)          # Windows：120 = 滾輪一格
        else:
            amt = int(round(-dy)) or (-1 if dy > 0 else 1 if dy < 0 else 0)
        if amt: pyautogui.scroll(amt)
    elif k == "kd":
        key = code_to_key(e.get("c"))
        if key: pyautogui.keyDown(key); held_keys.add(key)
    elif k == "ku":
        key = code_to_key(e.get("c"))
        if key: pyautogui.keyUp(key); held_keys.discard(key)
    elif k == "combo":
        keys = [combo_key(n) for n in (e.get("keys") or [])[:4]]
        if keys and all(keys): pyautogui.hotkey(*keys)
    elif k == "t":
        s = str(e.get("s", ""))[:2000]
        if not s: return
        if s.isascii() and s.isprintable():
            pyautogui.write(s)
        else:                               # 中文等字元：用剪貼簿貼上
            pyperclip.copy(s); pyautogui.hotkey(MOD, "v")
    elif k == "reset":
        release_all()

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def host_ok(self):
        return self.headers.get("Host") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")

    def do_GET(self):
        if not self.host_ok():
            self.send_error(403); return
        if self.path.split("?")[0] not in ("/", "/index.html"):
            self.send_error(404); return
        try:
            with open(os.path.join(HERE, "index.html"), encoding="utf-8") as f:
                html = f.read().replace("__HELPER_TOKEN__", TOKEN)
        except FileNotFoundError:
            self.send_error(500, "index.html not found next to remote_helper.py"); return
        body = html.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path != "/input" or not self.host_ok() or self.headers.get("X-Token") != TOKEN:
            self.send_error(403); return
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > 65536:
            self.send_error(413); return
        try:
            data = json.loads(self.rfile.read(n).decode("utf-8"))
            events = data.get("e", [])[:200]
        except Exception:
            self.send_error(400); return
        with lock:
            for ev in events:
                try:
                    if isinstance(ev, dict): handle(ev)
                except Exception as ex:
                    print("指令錯誤：", ex)
        self.send_response(204); self.end_headers()

def main():
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        print(f"連接埠 {PORT} 已被占用，可能遠端助手已經在執行了。")
        input("按 Enter 結束…"); return
    url = f"http://localhost:{PORT}/"
    print("=" * 46)
    print(" 網頁遠端桌面 — 遠端助手已啟動")
    print(f" 分享端網頁：{url}")
    print(f" 螢幕解析度：{SCREEN_W} x {SCREEN_H}")
    print(" 關掉這個視窗 = 停止讓別人操控")
    print("=" * 46)
    if SYS == "Darwin":
        print("Mac 第一次使用：系統設定 → 隱私權與安全性 → 輔助使用，")
        print("把「終端機」打開，否則滑鼠鍵盤會沒反應。")
    threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        release_all()

if __name__ == "__main__":
    main()
