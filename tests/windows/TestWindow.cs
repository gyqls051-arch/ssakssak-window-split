// 실제 창 배치 점검용 작은 프로그램. 옵션은 명령줄(key=value) 또는 <실행 파일>.ini 에서 읽는다.
using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Text;
using System.Threading;
using System.Windows.Forms;

class TestWindow : Form
{
    static Dictionary<string, string> opt = new Dictionary<string, string>();

    static string Get(string key, string fallback)
    {
        string v;
        return opt.TryGetValue(key, out v) ? v : fallback;
    }

    static int Num(string key, int fallback)
    {
        return int.Parse(Get(key, fallback.ToString()));
    }

    static void Read(IEnumerable<string> lines)
    {
        foreach (string line in lines)
        {
            int i = line.IndexOf('=');
            if (i > 0) opt[line.Substring(0, i).Trim()] = line.Substring(i + 1).Trim();
        }
    }

    TestWindow(string title)
    {
        Text = title;
        StartPosition = FormStartPosition.Manual;
        Bounds = new Rectangle(Num("x", 120), Num("y", 90), Num("w", 420), Num("h", 300));
        MinimumSize = new Size(Num("minw", 0), Num("minh", 0));
        string state = Get("state", "normal");
        if (state == "max") WindowState = FormWindowState.Maximized;
        if (state == "min") WindowState = FormWindowState.Minimized;
        string flag = Get("hangflag", "");
        int loadHang = Num("loadhang", 0);
        System.Windows.Forms.Timer timer = new System.Windows.Forms.Timer();
        timer.Interval = 100;
        timer.Tick += delegate
        {
            if (loadHang > 0) { int ms = loadHang; loadHang = 0; Thread.Sleep(ms); }
            while (flag != "" && File.Exists(flag)) Thread.Sleep(50);
        };
        timer.Start();
    }

    [STAThread]
    static void Main(string[] args)
    {
        string exe = Application.ExecutablePath;
        string ini = Path.ChangeExtension(exe, ".ini");
        if (File.Exists(ini)) Read(File.ReadAllLines(ini, Encoding.UTF8));
        Read(args);
        File.AppendAllText(Path.ChangeExtension(exe, ".starts"), "start\r\n");
        Application.EnableVisualStyles();
        Thread.Sleep(Num("delay", 0));
        string title = Get("title", Path.GetFileNameWithoutExtension(exe));
        TestWindow main = new TestWindow(title);
        int login = Num("login", 0);
        if (login > 0)
        {
            // 로그인 창을 먼저 띄웠다가 닫지 않고 숨긴 뒤 본 창을 띄우는 앱
            Form form = new Form();
            form.Text = title + " 로그인";
            form.StartPosition = FormStartPosition.Manual;
            form.Bounds = new Rectangle(300, 200, 320, 240);
            System.Windows.Forms.Timer t = new System.Windows.Forms.Timer();
            t.Interval = login;
            t.Tick += delegate { t.Stop(); form.Hide(); main.Show(); };
            main.FormClosed += delegate { Application.Exit(); };
            form.Shown += delegate { t.Start(); };
            Application.Run(form);
            return;
        }
        Application.Run(main);
    }
}
