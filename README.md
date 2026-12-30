# 繪影整理工具

讀取手機上的繪影列表，依套裝、主詞條組合與數值篩選，並鎖定符合條件的繪影。

## 免安裝版（建議）

1. 到 [發布頁](https://github.com/asjh71525/mobile-game-organizer/releases/latest) 下載 `mobile-game-organizer-…-win64.zip`，**整個解壓縮**。
2. 手機接上 USB 並開啟偵錯，遊戲停在繪影列表。
3. 雙擊 `繪影整理工具.exe`。Windows 若跳出「已保護您的電腦」，按「其他資訊 → 仍要執行」。

不用安裝 Python 或 scrcpy。之後按「檢查更新」只會下載有變動的檔案。

## 使用

1. 手機接上 USB 並開啟偵錯，把遊戲停在繪影列表，上方的佔用選「全部」。
2. 雙擊 `start.bat`，瀏覽器會開啟操作介面。關閉黑色視窗即結束。
3. 選好條件，按「掃描並鎖定」：逐張讀取，符合條件的當場鎖定。想先看結果時，改按「只掃描不鎖定」。

只會掃勾選的套裝：工具會自動切換遊戲內的「套裝篩選」，一個套裝掃完再換下一個。「每個套裝只掃前 N 張」填 0 就掃完整個套裝。結束後，遊戲會停在最後一個套裝的篩選。

執行時不要碰手機。離開繪影頁面時，工具會自動停止。

## 更新

開啟時會自動檢查新版，也可以按「檢查更新」。按「更新並重新啟動」時，只會下載內容有變動的檔案，設定和方案不受影響；新版無法啟動時會自動還原。

GitHub 專案是私人的時候，電腦要先用 GitHub CLI 登入有權限的帳號（`gh auth login`）才能更新。

發布新版：修改 `organizer/__init__.py` 的版本號、提交並推送，執行 `.venv\Scripts\python.exe packaging/build.py`，再執行 `gh release create vX.Y.Z build/mobile-game-organizer-vX.Y.Z-win64.zip --notes "更新內容"`。

## 規則

- 只會上鎖，不會解鎖或分解。
- 讀不清楚、數值超出詞條表範圍，或等級為 2～9 的繪影，一律列為「待確認」，不自動鎖定。
- 數值範圍包含兩端。節點之間的特殊兌換值（如 8.50%）也能篩選，但畫面上兩處數字必須一致。

## 螢幕解析度

第一次用新的解析度時，工具會先自動定位（約 2 秒），存成 `data/layouts/寬x高.json`，之後直接沿用；對不上時會重新定位。定位時請讓手機橫放、停在繪影列表、收起套裝選單，而且列表至少有兩排卡片。找不到位置時會停止，不會亂點。

已用同一支手機模擬測試：2608×1200、2400×1080、1920×1080、1600×720、2048×1536。

## 從原始碼安裝

需要 Windows 與 Python 3.11。先下載 [scrcpy](https://github.com/Genymobile/scrcpy/releases) 的 Windows 版，解壓縮到這個資料夾（會用到裡面的 `adb.exe`），再執行：

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt pytest
```

測試：`.venv\Scripts\python.exe -m pytest -q`（使用模擬手機，不會操作真機）
