using System;
using System.Diagnostics;
using System.Text;
using System.IO;
using System.Threading;
using System.IO.Pipes;
using System.Security.Principal;
using System.Security.AccessControl;
using System.Runtime.InteropServices;
using System.Web.Script.Serialization;
using System.Text.RegularExpressions;
using Map=System.Collections.Generic.Dictionary<string,object>;

namespace DeskCourier {
    // A line contains only an operation name, opaque IDs and optionally one base64 field.
    // No command line, script, filename, UI selector or generic keyboard operation is accepted.
    static class Host {
        static readonly UTF8Encoding Utf8=new UTF8Encoding(false,true);
        static readonly JavaScriptSerializer Json=new JavaScriptSerializer();
        static EventWaitHandle lease;
        static string owner;
        static NamedPipeServerStream pipe;
        static StreamReader incoming;
        static StreamWriter outgoing;
        static Process endpoint;
        static readonly Stopwatch Life=Stopwatch.StartNew();
        static long lastRequest;
        static int count;
        const int MaxMillis=7200000,IdleMillis=1800000;
        [DllImport("kernel32.dll")] static extern bool GetNamedPipeClientProcessId(IntPtr h,out int pid);
        [DllImport("kernel32.dll")] static extern bool GetNamedPipeServerProcessId(IntPtr h,out int pid);
        static bool Admin {
            get {return new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator);}
        }
        static string Line(StreamReader stream) {
            var data=new StringBuilder();
            for(int i=0;i<=4096;i++){
                int c=stream.Read();
                if(c<0)return null;
                if(c=='\n')return data.ToString().TrimEnd('\r');
                data.Append((char)c);
            }
            throw new Guard("too_long");
        }
        static string Text(string b,int max) {
            return Target.Plain(Utf8.GetString(Convert.FromBase64String(b)),max);
        }
        static string Id(string s) {Guard.Check(Regex.IsMatch(s,@"\A[0-9a-f]{32}\z"),"invalid_id");return s;}
        static Map State(string state) {return new Map{{"state",state}};}
        static Map Fail(string reason) {return new Map{{"state","blocked"},{"reason",reason}};}
        static void CloseRemote() {
            if(pipe!=null)pipe.Dispose();
            pipe=null;
            if(endpoint!=null)endpoint.Dispose();
            endpoint=null;
        }
        static void Consent() {
            string nonce=Guid.NewGuid().ToString("N");
            var acl=new PipeSecurity();
            acl.SetAccessRuleProtection(true,false);
            acl.AddAccessRule(new PipeAccessRule(WindowsIdentity.GetCurrent().User,PipeAccessRights.FullControl,AccessControlType.Allow));
            acl.AddAccessRule(new PipeAccessRule(new SecurityIdentifier(WellKnownSidType.NetworkSid,null),
                PipeAccessRights.FullControl,AccessControlType.Deny));
            pipe=new NamedPipeServerStream("DeskCourier-"+nonce,PipeDirection.InOut,1,PipeTransmissionMode.Byte,
                PipeOptions.Asynchronous,4096,4096,acl);
            try {
                var start=new ProcessStartInfo(Process.GetCurrentProcess().MainModule.FileName,
                    "--session "+nonce+" "+Process.GetCurrentProcess().Id);
                start.UseShellExecute=true; start.Verb="runas";start.WorkingDirectory=Environment.SystemDirectory;
                start.WindowStyle=ProcessWindowStyle.Hidden;
                try {endpoint=Process.Start(start);}
                catch(System.ComponentModel.Win32Exception){throw new Guard("consent_not_granted");}
                var pending=pipe.BeginWaitForConnection(null,null);
                Guard.Check(pending.AsyncWaitHandle.WaitOne(8000),"session_timeout");
                pipe.EndWaitForConnection(pending);
                int remote;
                Guard.Check(GetNamedPipeClientProcessId(pipe.SafePipeHandle.DangerousGetHandle(),out remote)
                    &&remote==endpoint.Id&&!endpoint.HasExited,"wrong_endpoint");
                incoming=new StreamReader(pipe,Utf8,false);
                outgoing=new StreamWriter(pipe,Utf8){AutoFlush=true};
                Guard.Check(Line(incoming)=="ready","session_not_ready");
            } catch { CloseRemote(); throw; }
        }
        static int Session(string nonce,int parentId) {
            Guard.Check(Admin,"requires_consent");
            using(var parent=Process.GetProcessById(parentId))
            using(var client=new NamedPipeClientStream(".","DeskCourier-"+Id(nonce),PipeDirection.InOut,
                PipeOptions.None,TokenImpersonationLevel.Anonymous)) {
                client.Connect(6000);
                int remote;
                Guard.Check(GetNamedPipeServerProcessId(client.SafePipeHandle.DangerousGetHandle(),out remote)
                    &&remote==parent.Id&&!parent.HasExited&&parent.SessionId==Process.GetCurrentProcess().SessionId
                    &&String.Equals(Desktop.Image(remote,false),Process.GetCurrentProcess().MainModule.FileName,StringComparison.OrdinalIgnoreCase),
                    "wrong_parent");
                using(var read=new StreamReader(client,Utf8,false))
                using(var write=new StreamWriter(client,Utf8){AutoFlush=true})
                using(var timer=new Timer(delegate {
                    if(Life.ElapsedMilliseconds>=MaxMillis||Life.ElapsedMilliseconds-Interlocked.Read(ref lastRequest)>=IdleMillis)
                        Environment.Exit(0);
                },null,1000,1000)) {
                    write.WriteLine("ready");
                    while(!parent.HasExited) {
                        string line=Line(read);
                        if(line==null||parent.HasExited)break;
                        string op=line.Split(' ')[0];
                        if(op!="panel"&&op!="send"&&op!="stop"&&op!="forget")break;
                        string reply=Handle(line,true);
                        write.WriteLine(reply);
                        if(reply.Contains("\"state\":\"unknown\"")||(op=="forget"&&count>=72))break;
                    }
                }
            }
            return 0;
        }
        static string Operation(string[] a,bool elevated) {
            string op=a[0];
            if(!elevated) {
                if(op=="lock"&&a.Length==1){
                    Guard.Check(lease==null,"already_locked");
                    bool created;
                    var signal=new EventWaitHandle(false,EventResetMode.ManualReset,@"Local\DeskCourier.Task.v1",out created);
                    if(!created){signal.Dispose();return Json.Serialize(State("busy"));}
                    lease=signal;return Json.Serialize(State("locked"));
                }
                if(op=="unlock"&&a.Length==1) {
                    owner=null;
                    try { if(endpoint!=null&&!endpoint.HasExited){outgoing.WriteLine("forget");Line(incoming);} }
                    finally { if(lease!=null)lease.Dispose();lease=null; }
                    return Json.Serialize(State("released"));
                }
                if(op=="front"&&a.Length==1) {
                    var app=Target.Front(null);
                    return Json.Serialize(new Map{{"state","front"},{"app",app.App},{"target_id",app.Id},{"lab",app.Lab}});
                }
                if(op=="probe"&&a.Length==3)
                    return Json.Serialize(Target.Front(Id(a[1])).Probe(a[2]=="-"?"":Text(a[2],240)));
                if(op=="release"&&a.Length==1){
                    Guard.Check(lease==null,"busy");CloseRemote();return Json.Serialize(State("released"));
                }
                if(endpoint!=null&&endpoint.HasExited)CloseRemote();
                if(op=="authorize"&&a.Length==3){
                    Guard.Check(lease!=null&&pipe==null,"session_exists");
                    Desktop.Idle();Target.Front(Id(a[1]));
                    var s=new Panel();
                    Guard.Check(s.Id==Id(a[2])&&s.Consent,"unexpected_request");
                    Consent();return Json.Serialize(State("authorized"));
                }
                Guard.Check(op=="panel"||((op=="send"||op=="stop")&&lease!=null),"not_leased");
                if(pipe!=null) {
                    try {
                        outgoing.WriteLine(String.Join(" ",a));
                        var answer=Line(incoming);
                        Guard.Check(answer!=null,"session_lost");
                        return answer;
                    } catch {CloseRemote();throw;}
                }
            }
            if(op=="forget"&&a.Length==1){owner=null;return Json.Serialize(State("released"));}
            var panel=new Panel();
            if(op=="panel"&&a.Length==1) {
                var data=panel.Observe();
                data["authorized_session"]=elevated;
                return Json.Serialize(data);
            }
            if(op=="send"&&a.Length==4) {
                Guard.Check(panel.Id==Id(a[2]),"panel_changed");
                if(elevated)Guard.Check(count<72&&Life.ElapsedMilliseconds<MaxMillis&&
                    Life.ElapsedMilliseconds-lastRequest<IdleMillis,"session_limit");
                var app=Target.Front(Id(a[1]));
                string task=Text(a[3],960);
                Guard.Check(new System.Globalization.StringInfo(task).LengthInTextElements<=480,"task_too_long");
                Desktop.Idle();
                var before=panel.Observe();
                Guard.Check((string)before["state"]=="ready"||(string)before["state"]=="collapsed","not_ready");
                owner=null;
                try { panel.Submit(app,task); }
                catch(Exception e) {
                    if(!panel.MayHaveWritten)return Json.Serialize(Fail(e is Guard?e.Message:"before_edit"));
                    return Json.Serialize(new Map{{"state","unknown"},{"reason",e is Guard?e.Message:"panel_action_failed"}});
                }
                owner=panel.Id;count++;Interlocked.Exchange(ref lastRequest,Life.ElapsedMilliseconds);
                return Json.Serialize(State("submitted"));
            }
            if(op=="stop"&&a.Length==2) {
                Guard.Check(panel.Id==owner&&owner==Id(a[1]),"unowned_task");
                owner=null;panel.Stop();
                return Json.Serialize(State("stop_requested"));
            }
            throw new Guard("invalid_operation");
        }
        static string Handle(string line,bool elevated) {
            try {return Operation(line.Split(' '),elevated);}
            catch(Guard e) {return Json.Serialize(Fail(e.Message));}
            catch(Exception) {return Json.Serialize(Fail("native_error"));}
        }
        [MTAThread] static int Main(string[] args) {
            try {
                if(args.Length==3&&args[0]=="--session")return Session(args[1],Int32.Parse(args[2]));
                if(args.Length!=1||args[0]!="--stdio"||Admin)return 2;
                using(var read=new StreamReader(Console.OpenStandardInput(),Utf8,false))
                using(var write=new StreamWriter(Console.OpenStandardOutput(),Utf8){AutoFlush=true}) {
                    string line;
                    while((line=Line(read))!=null)write.WriteLine(Handle(line,false));
                }
                return 0;
            } catch {return 1;}
            finally {CloseRemote();if(lease!=null)lease.Dispose();}
        }
    }
}
