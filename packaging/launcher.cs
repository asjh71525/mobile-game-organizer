// 免安裝版的啟動檔：用同資料夾內的 Python 執行 organizer.launch。
using System;
using System.Diagnostics;
using System.IO;

class Launcher
{
    static int Main(string[] args)
    {
        Console.Title = "繪影整理工具";
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string python = Path.Combine(root, "python", "python.exe");
        int code = 1;
        if (!File.Exists(python))
            Console.WriteLine("找不到 python 資料夾。請先把整個 zip 解壓縮，再執行這個檔案。");
        else
        {
            var info = new ProcessStartInfo(python, "-m organizer.launch " + string.Join(" ", args));
            info.WorkingDirectory = root;
            info.UseShellExecute = false;
            using (var p = Process.Start(info)) { p.WaitForExit(); code = p.ExitCode; }
        }
        if (code != 0 && !Console.IsInputRedirected)
        {
            Console.WriteLine("程式異常結束（" + code + "）。請把上面的訊息截圖回報，按任意鍵關閉。");
            Console.ReadKey(true);
        }
        return code;
    }
}
