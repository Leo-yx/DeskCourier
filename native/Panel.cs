using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Threading;
using System.Text.RegularExpressions;
using System.Runtime.InteropServices;
using System.Windows.Automation;
using Map=System.Collections.Generic.Dictionary<string,object>;

namespace DeskCourier {
    // All actions are hard-coded for a single store package and a single composer.
    sealed class Panel {
        internal readonly IntPtr Window;
        internal readonly int Pid;
        internal readonly string Id;
        internal readonly bool Consent;
        static readonly int level=Desktop.Level(Process.GetCurrentProcess().Id);
        const string Host="WinUIDesktopWin32WindowClass";

        internal Panel() {
            Desktop.Interactive();
            IntPtr h=IntPtr.Zero;
            while((h=Desktop.FindWindowEx(IntPtr.Zero,h,Host,"Skydive"))!=IntPtr.Zero) {
                if(!Desktop.IsWindowVisible(h)||Desktop.IsIconic(h))continue;
                Guard.Check(Window==IntPtr.Zero,"ambiguous_panel");
                Window=h;
            }
            Guard.Check(Window!=IntPtr.Zero,"panel_closed");
            Pid=Desktop.Owner(Window);
            Id=Desktop.Stamp(Window,Pid,Desktop.Image(Pid,true));
            Consent=Desktop.Level(Pid)>level;
        }
        void Same() {
            Desktop.Interactive();
            Guard.Check(!Consent&&Desktop.Owner(Window)==Pid&&Desktop.IsWindowVisible(Window)
              && Desktop.IsWindowEnabled(Window)&&!Desktop.IsIconic(Window)&&Desktop.Caption(Window)=="Skydive"
              &&Desktop.Stamp(Window,Pid,Desktop.Image(Pid,true))==Id,"panel_changed");
        }
        sealed class Snapshot {
            internal AutomationElement Edit, Expand, Send, Stop;
            internal bool Busy, Voice, Saved, Error;
            internal string Question;
            internal string State {
                get {
                    if(Error)return "connection_error";
                    if(Voice)return "voice_active";
                    if(Busy||Stop!=null)return "working";
                    if(Saved||Send!=null)return "draft";
                    if(Edit!=null)return Read(Edit).Length==0?"ready":"draft";
                    if(Expand!=null)return "collapsed";
                    return "unrecognized";
                }
            }
        }
        static void Unique(ref AutomationElement slot, AutomationElement next) {
            Guard.Check(slot==null,"ambiguous_control");
            slot=next;
        }
        static string Read(AutomationElement e) {
            object value;
            if(e.TryGetCurrentPattern(ValuePattern.Pattern,out value))return ((ValuePattern)value).Current.Value;
            if(e.TryGetCurrentPattern(TextPattern.Pattern,out value))
                return ((TextPattern)value).DocumentRange.GetText(1100).TrimEnd('\r','\n');
            throw new Guard("cannot_read_editor");
        }
        Snapshot Scan() {
            Same();
            var root=AutomationElement.FromHandle(Window);
            Guard.Check(root.Current.ProcessId==Pid,"panel_unavailable");
            var items=root.FindAll(TreeScope.Descendants,Condition.TrueCondition);
            Guard.Check(items.Count<=256,"panel_too_complex");
            var snap=new Snapshot();
            foreach(AutomationElement item in items) {
                var v=item.Current;
                if(v.IsOffscreen||v.IsPassword||v.ProcessId!=Pid)continue;
                string id=v.AutomationId??"",text=(v.Name??"").Trim(), label=text.ToLowerInvariant();
                if(id=="SavedDraft")snap.Saved=true;
                if(id=="Orb"||Regex.IsMatch(label,@"^(?:mute|mute microphone|stop listening|disconnect voice|listening[. …]*|正在聆听|停止聆听|静音|关闭麦克风)$"))snap.Voice=true;
                if(v.ControlType==ControlType.Button) {
                    if(id=="Stop"||Regex.IsMatch(label,@"^(?:stop|stop skydive|stop task|停止|停止任务|停止操作)$"))Unique(ref snap.Stop,item);
                    else if(id=="Rest"||Regex.IsMatch(label,@"^(?:control computer|控制电脑|控制计算机)$"))Unique(ref snap.Expand,item);
                    else if(Regex.IsMatch(label,@"^(?:send|send task|send to skydive|send message|submit|发送|提交)$")||label.StartsWith("send, "))Unique(ref snap.Send,item);
                }
                if(v.ControlType==ControlType.Edit&&v.IsEnabled&&v.IsKeyboardFocusable&&
                  (id=="TaskText"||label=="control computer"||label=="控制电脑"||label=="控制计算机"))Unique(ref snap.Edit,item);
                if(v.ControlType==ControlType.Text) {
                    if(Regex.IsMatch(label,@"^(working[.… ]*|正在工作|正在操作|执行中)$"))snap.Busy=true;
                    if(Regex.IsMatch(label,@"(connection failed|reconnecting|out of usage|network error|连接失败|正在重新连接|用量已耗尽|连接断开)"))snap.Error=true;
                    if(text.Length>1&&text.Length<=180&&(text.EndsWith("?")||text.EndsWith("？"))&&
                        !Regex.IsMatch(text,@"[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]")) {
                        Guard.Check(snap.Question==null,"ambiguous_question");
                        snap.Question=text;
                    }
                }
            }
            Same();
            return snap;
        }
        internal Map Observe() {
            var result=new Map{{"panel_id",Id}};
            if(Consent){result["state"]="needs_consent";return result;}
            var state=Scan();
            result["state"]=state.State;
            if(!String.IsNullOrEmpty(state.Question))result["question"]=state.Question;
            return result;
        }
        static bool HasInvoke(AutomationElement e) {
            object p;
            return e!=null&&e.Current.IsEnabled&&e.TryGetCurrentPattern(InvokePattern.Pattern,out p);
        }
        void Invoke(AutomationElement e) {
            Same();
            Guard.Check(HasInvoke(e)&&e.Current.ProcessId==Pid&&!e.Current.IsPassword&&!e.Current.IsOffscreen,"button_unavailable");
            ((InvokePattern)e.GetCurrentPattern(InvokePattern.Pattern)).Invoke();
        }
        [StructLayout(LayoutKind.Explicit,Size=40)] struct Key {
            [FieldOffset(0)]internal int type;
            [FieldOffset(8)]internal ushort vk;
            [FieldOffset(12)]internal uint flags;
        }
        [StructLayout(LayoutKind.Sequential)] struct Gui {
            internal int cb,flags;
            internal IntPtr active,focus,capture,menu,move,caret;
            internal int l,t,r,b;
        }
        [DllImport("user32.dll")] static extern bool GetGUIThreadInfo(uint thread,ref Gui data);
        [DllImport("user32.dll")] static extern uint SendInput(uint n,Key[] inputs,int size);
        [DllImport("user32.dll")] static extern IntPtr GetAncestor(IntPtr h,uint flags);
        void CheckEditor(AutomationElement edit) {
            Same();
            var gui=new Gui();gui.cb=Marshal.SizeOf(gui);
            Desktop.KeysFree();
            Guard.Check(Desktop.GetForegroundWindow()==Window&&edit.Current.ProcessId==Pid&&
                edit.Current.HasKeyboardFocus&&!edit.Current.IsPassword&&Automation.Compare(edit,AutomationElement.FocusedElement)
                &&GetGUIThreadInfo(0,ref gui)&&gui.menu==IntPtr.Zero&&gui.active==Window&&
                Desktop.Owner(gui.focus)==Pid&&GetAncestor(gui.focus,2)==Window,"editor_focus_changed");
        }
        internal bool MayHaveWritten;
        internal void Submit(Target app,string task) {
            Guard.Check(!Consent,"needs_consent");
            Desktop.Idle();app.Check(true);
            uint stamp=Desktop.Last();
            var s=Scan();
            var clock=Stopwatch.StartNew();
            if(s.State=="collapsed") {
                Guard.Check(Desktop.Last()==stamp,"before_expand");app.Check(true);
                Invoke(s.Expand);
                do {
                    Thread.Sleep(65);
                    s=Scan();
                } while((s.State=="collapsed"||s.State=="unrecognized")&&clock.ElapsedMilliseconds<2400);
            }
            Guard.Check(s.State=="ready"&&s.Edit!=null,"editor_not_ready");
            app.Check(false);
            Guard.Check(Desktop.GetForegroundWindow()==app.Window||
                Desktop.GetForegroundWindow()==Window,"foreground_after_expand");
            if(!s.Edit.Current.HasKeyboardFocus)s.Edit.SetFocus();
            clock.Restart();
            while(!s.Edit.Current.HasKeyboardFocus&&clock.ElapsedMilliseconds<950)Thread.Sleep(35);
            CheckEditor(s.Edit);
            // UIA expansion/focus may itself register input. Respect the full idle guard
            // before any edit. Never adopt a second change or an altered draft.
            uint focused=Desktop.Last();
            if(focused!=stamp) {
                clock.Restart();
                while(unchecked((uint)Environment.TickCount-focused)<2000) {
                    Thread.Sleep(80);
                    Guard.Check(clock.ElapsedMilliseconds<2400&&Desktop.Last()==focused,"input_during_focus");
                    CheckEditor(s.Edit);
                }
                Desktop.Idle();
                var fresh=Scan();
                Guard.Check(fresh.State=="ready"&&fresh.Edit!=null&&Automation.Compare(s.Edit,fresh.Edit),"draft_after_focus");
                stamp=focused;
            }
            object pattern;
            Guard.Check(s.Edit.TryGetCurrentPattern(ValuePattern.Pattern,out pattern),"no_value_pattern");
            var input=(ValuePattern)pattern;
            Guard.Check(!input.Current.IsReadOnly&&input.Current.Value==""&&stamp==Desktop.Last(),"draft_or_input");
            app.Check(false);CheckEditor(s.Edit);
            Guard.Check(Desktop.Last()==stamp,"before_edit");
            MayHaveWritten=true;
            input.SetValue(task);
            clock.Restart();
            int stable=0;
            while(clock.ElapsedMilliseconds<2200) {
                Thread.Sleep(65);
                var now=Scan();
                Guard.Check(!now.Saved&&!now.Voice&&!now.Busy&&!now.Error&&now.Stop==null&&
                    now.Edit!=null&&Automation.Compare(now.Edit,s.Edit),"editor_changed");
                CheckEditor(now.Edit);
                Guard.Check(Desktop.Last()==stamp,"input_after_edit");
                string actual=Read(now.Edit);
                if(actual==""){stable=0;continue;}
                Guard.Check(actual==task,"draft_changed");
                if(++stable<2)continue;
                bool button=HasInvoke(now.Send);
                if(!button&&(now.Send!=null||clock.ElapsedMilliseconds<350))continue;
                app.Check(false);CheckEditor(now.Edit);
                Guard.Check(Desktop.Last()==stamp&&input.Current.Value==task,"draft_changed");
                if(button){Invoke(now.Send);return;}
                // A Return pair is the only native key fallback. Require an explicit send hint.
                string hint=(now.Edit.Current.HelpText??"").ToLowerInvariant();
                Guard.Check(now.Edit.Current.AutomationId=="TaskText"&&
                    (hint.StartsWith("enter to share your screen and send.")||
                     hint.StartsWith("按 enter 键共享屏幕并发送")||hint.StartsWith("按回车键共享屏幕并发送")),"send_not_exposed");
                CheckEditor(now.Edit);
                Guard.Check(Desktop.Last()==stamp,"input_before_enter");
                Guard.Check(SendInput(2,new[]{new Key{type=1,vk=13},new Key{type=1,vk=13,flags=2}},40)==2,"send_unknown");
                return;
            }
            throw new Guard("draft_unconfirmed");
        }
        internal void Stop() {
            var view=Scan();
            Guard.Check(!view.Voice&&view.Stop!=null,"no_stop_control");
            Invoke(view.Stop);
        }
    }
}
