# 網頁遠端桌面（個人自用）

## 網頁
- `home.html` — 在外面用手機或電腦連回家裡電腦（輸入電腦 ID＋密碼）
- `index.html` — 臨時分享螢幕給別人看／操控（6 位數代碼）

## 家裡電腦（離家模式）
1. 下載這個儲存庫（Code → Download ZIP）並解壓縮
2. 雙擊 `setup_home_windows.bat`：安裝套件、設定 ID 和密碼、開機自動啟動
3. 停止：`python home_host.py --stop`；有問題看 `home_host.log`

注意：Windows 不能鎖定或進入螢幕保護程式，否則無法截圖和操控。

## 臨時分享（有人在電腦前）
- 只要看：電腦用瀏覽器打開 `index.html` 按「開始分享」
- 要能操控：雙擊 `start_helper_windows.bat`，在自動打開的網頁按「開始分享」

`home_config.json`（含密碼）只存在你的電腦，不會上傳。
