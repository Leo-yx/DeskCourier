using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Windows.Automation;
using Map = System.Collections.Generic.Dictionary<string,object>;

namespace DeskCourier {
    sealed class Guard : Exception {
        internal Guard(string reason) : base(reason) {}
        internal static void Check(bool pass,string why) { if (!pass) throw new Guard(why); }
    }

    // Handles and titles stay local. A title change invalidates the target fingerprint.
    static class Desktop {
        internal const string Family = "OpenAI.Codex_2p2nqsd0c76g0";
        [DllImport("user32.dll")] internal static extern IntPtr GetForegroundWindow();
        [DllImport("user32.dll")] internal static extern bool IsWindowVisible(IntPtr h);
        [DllImport("user32.dll")] internal static extern bool IsWindowEnabled(IntPtr h);
        [DllImport("user32.dll")] internal static extern bool IsIconic(IntPtr h);
        [DllImport("user32.dll")] internal static extern int GetSystemMetrics(int what);
        [DllImport("user32.dll", CharSet=CharSet.Unicode)] internal static extern IntPtr FindWindowEx(IntPtr parent, IntPtr after, string cls,string title);
        [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern int GetWindowText(IntPtr h,StringBuilder b,int n);
        [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out int pid);
        [DllImport("user32.dll")] internal static extern short GetAsyncKeyState(int key);
        [DllImport("user32.dll")] static extern bool GetLastInputInfo(ref InputTime i);
        [DllImport("user32.dll")] static extern IntPtr OpenInputDesktop(uint f,bool inherit,uint access);
        [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern bool GetUserObjectInformation(IntPtr obj,int idx,StringBuilder name,int size,out int need);
        [DllImport("user32.dll")] static extern bool CloseDesktop(IntPtr desk);
        [DllImport("kernel32.dll")] internal static extern IntPtr OpenProcess(uint access,bool inherit,int id);
        [DllImport("kernel32.dll")] internal static extern bool CloseHandle(IntPtr h);
        [DllImport("kernel32.dll",CharSet=CharSet.Unicode)] static extern bool QueryFullProcessImageName(IntPtr h,int flags,StringBuilder b,ref int size);
        [DllImport("kernel32.dll",CharSet=CharSet.Unicode,ExactSpelling=true)] static extern int GetPackageFamilyName(IntPtr h,ref int size,StringBuilder b);
        [DllImport("advapi32.dll")] static extern bool OpenProcessToken(IntPtr h,uint desired,out IntPtr token);
        [DllImport("advapi32.dll")] static extern bool GetTokenInformation(IntPtr t,int kind,IntPtr buffer,int size,out int used);
        [DllImport("advapi32.dll")] static extern IntPtr GetSidSubAuthority(IntPtr sid,uint index);
        [DllImport("advapi32.dll")] static extern IntPtr GetSidSubAuthorityCount(IntPtr sid);
        [StructLayout(LayoutKind.Sequential)] struct InputTime {public uint cb, when;}
        internal static int Owner(IntPtr h) {int n;GetWindowThreadProcessId(h,out n);return n;}
        internal static string Image(int id,bool skydive) {
            IntPtr p=OpenProcess(0x1000,false,id);
            Guard.Check(p!=IntPtr.Zero,"process_unavailable");
            try {
                int size=2048;var name=new StringBuilder(size);
                Guard.Check(QueryFullProcessImageName(p,0,name,ref size),"path_unavailable");
                string path=name.ToString();
                if(skydive) {
                    size=256; var family=new StringBuilder(size);
                    Guard.Check(GetPackageFamilyName(p,ref size,family)==0 && family.ToString()==Family &&
                        path.EndsWith(@"\app\resources\skydive\Skydive.exe",StringComparison.OrdinalIgnoreCase),"unexpected_package");
                }
                return path;
            } finally {CloseHandle(p);}
        }
        internal static int Level(int pid) {
            IntPtr p=OpenProcess(0x1000,false,pid),token=IntPtr.Zero;
            var data=Marshal.AllocHGlobal(512);
            try {
                int len;
                Guard.Check(p!=IntPtr.Zero && OpenProcessToken(p,8,out token) &&
                    GetTokenInformation(token,25,data,512,out len),"level_unknown");
                IntPtr sid=Marshal.ReadIntPtr(data);
                return Marshal.ReadInt32(GetSidSubAuthority(sid,(uint)Marshal.ReadByte(GetSidSubAuthorityCount(sid))-1));
            } finally {
                if(token!=IntPtr.Zero)CloseHandle(token);
                if(p!=IntPtr.Zero)CloseHandle(p);
                Marshal.FreeHGlobal(data);
            }
        }
        internal static string Stamp(IntPtr window,int pid,string caption) {
            using(var hash=SHA256.Create()) {
                var raw=Encoding.UTF8.GetBytes(window.ToInt64()+"|"+pid+"|"+caption);
                return BitConverter.ToString(hash.ComputeHash(raw),0,16).Replace("-","").ToLowerInvariant();
            }
        }
        internal static void Interactive() {
            var desk=OpenInputDesktop(0,false,1);
            Guard.Check(desk!=IntPtr.Zero,"desktop_locked");
            try {
                var name=new StringBuilder(128);int len;
                Guard.Check(GetUserObjectInformation(desk,2,name,256,out len) &&
                    name.ToString().Equals("Default",StringComparison.OrdinalIgnoreCase),"secure_desktop");
            } finally {CloseDesktop(desk);}
        }
        internal static void KeysFree() {
            foreach(int key in new[]{1,2,4,13,16,17,18,27,32,91,92})
                Guard.Check((GetAsyncKeyState(key)&0x8000)==0,"key_held");
        }
        internal static uint Last() {
            var info=new InputTime {cb=8};
            Guard.Check(GetLastInputInfo(ref info),"input_unknown");
            return info.when;
        }
        internal static void Idle() {
            Interactive(); KeysFree();
            Guard.Check(unchecked((uint)Environment.TickCount-Last())>=2000,"user_active");
        }
        internal static string Caption(IntPtr window) {
            var b=new StringBuilder(1024);
            int n=GetWindowText(window,b,b.Capacity);
            Guard.Check(n>0&&n<1023,"no_reliable_title");
            return b.ToString();
        }
    }

    sealed class Target {
        internal IntPtr Window;
        internal string Id, App;
        internal int Pid;
        internal bool Lab;
        static readonly Regex Apps=new Regex(@"^(?:msedge|chrome|firefox|notepad|calculatorapp|winword|excel|powerpnt|wps|et|wpp|sldworks|weixin|wechat|mspaint)$", RegexOptions.IgnoreCase);
        static readonly Regex Sensitive=new Regex(@"pass(word|code)|sign[ -]?in|log[ -]?in|payment|bank|wallet|credential|authentication|verification|midas|密码|登录|支付|验证|银行|账[本户]|证券|钱包|转账|交易|口令|密钥|授权|网银|令牌|财务",RegexOptions.IgnoreCase);
        internal static string Plain(string value,int limit) {
            Guard.Check(!String.IsNullOrWhiteSpace(value)&&value.Length<=limit &&
                !Regex.IsMatch(value,@"[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]"),"invalid_text");
            return value;
        }
        internal static Target Front(string expected) {
            Desktop.Interactive();
            IntPtr h=Desktop.GetForegroundWindow();
            Guard.Check(h!=IntPtr.Zero,"foreground_missing");
            var item=new Target();
            item.Window=h;item.Pid=Desktop.Owner(h);
            string path=Desktop.Image(item.Pid,false);
            item.App=System.IO.Path.GetFileNameWithoutExtension(path).ToLowerInvariant();
            Guard.Check(Apps.IsMatch(item.App),"unsupported_app");
            Guard.Check(Desktop.Level(item.Pid)<=0x2000,"elevated_target");
            string title=Desktop.Caption(h);
            item.Id=Desktop.Stamp(h,item.Pid,path+"|"+title);
            item.Lab=(item.App=="msedge"||item.App=="chrome"||item.App=="firefox") &&
                title.StartsWith("DeskCourier Lab",StringComparison.Ordinal);
            Guard.Check(expected==null||item.Id==expected,"target_changed");
            item.Check(true);
            return item;
        }
        internal void Check(bool focus) {
            Guard.Check(Desktop.IsWindowVisible(Window)&&!Desktop.IsIconic(Window)&&Desktop.IsWindowEnabled(Window)
                &&Desktop.Owner(Window)==Pid,"target_unavailable");
            string title=Desktop.Caption(Window);
            Guard.Check(!Sensitive.IsMatch(title),"sensitive_target");
            Guard.Check(Id==Desktop.Stamp(Window,Pid,Desktop.Image(Pid,false)+"|"+title),"target_changed");
            Guard.Check(!focus||Desktop.GetForegroundWindow()==Window,"focus_changed");
        }
        // No free-form scraping. Only a visible static label, never a text-box value.
        internal Map Probe(string expected) {
            Check(true);
            var result=new Map{{"state","observed"},{"matched",false}};
            if((expected.Length>0||Lab) && App!="weixin" && App!="wechat") {
                var root=AutomationElement.FromHandle(Window);
                var filter=new AndCondition(
                    new PropertyCondition(AutomationElement.ControlTypeProperty,ControlType.Text),
                    new PropertyCondition(AutomationElement.IsOffscreenProperty,false),
                    new PropertyCondition(AutomationElement.IsPasswordProperty,false));
                var nodes=root.FindAll(TreeScope.Descendants,filter);
                Guard.Check(nodes.Count<=1600,"target_too_complex");
                foreach(AutomationElement node in nodes) {
                    var info=node.Current;
                    if(info.IsOffscreen||info.IsPassword||info.BoundingRectangle.IsEmpty)continue;
                    string text=(info.Name??"").Trim();
                    if(expected.Length>0&&text==expected)result["matched"]=true;
                    if(Lab&&text.StartsWith("DC_QUESTION: ",StringComparison.Ordinal)){
                        Guard.Check(!result.ContainsKey("question"),"ambiguous_question");
                        result["question"]=Plain(text.Substring(13).Trim(),180);
                    }
                }
            } else if(expected.Length>0) throw new Guard("manual_check_only");
            Check(true);
            return result;
        }
    }
}
